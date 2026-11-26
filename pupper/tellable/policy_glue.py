"""The policy gate, wired to Tellable: real state from Supabase, audit rows, consent effects.

Shared by the robot (lab/tellable_tools.py installs it into tool_registry) and the
simulator. The gate (policy/pupper_policy) stays generic and pure;
this file does the I/O around it:

  state()   looks up what decide() needs: the rules (device_policy_state), the
            message / question / story / change a call is about, today's offers.
  audit()   appends every decision to public.policy_audit (device_audit RPC).
  asked()   records that she is being asked (message -> offered, question -> asked).
  answer()  applies her NO / NOT_NOW (decline, defer, skip) and her answers to
            family requests. This is the "separate narrow path" for rule changes:
            no Gemini tool can approve one.
"""

from __future__ import annotations

import secrets
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).resolve().parents[2] / "policy"))

from pupper_policy.consent import Answer, Outcome  # noqa: E402
from pupper_policy.gate import Rules, State, load_policy  # noqa: E402
from pupper_policy.runtime import Gatekeeper  # noqa: E402

from .core import Tellable  # noqa: E402

TELLABLE_CLASSES = {"offer", "consented", "ask_question", "retell", "destructive", "ask_rule_change", "audit_read"}
TARGET_KIND = {"message_id": "message", "story_id": "story", "question_id": "question", "change_id": "change"}


class TellableGate:
    def __init__(self, get_tellable: Callable[[], Tellable], following: Callable[[], bool] = lambda: False,
                 notify: Callable[[str], None] = lambda t: None, policy: Mapping | None = None, secret: bytes | None = None):
        self.get_tellable = get_tellable
        self.following = following
        self.notify = notify
        self.policy = policy or load_policy()
        self.gk = Gatekeeper(self.policy, secret or secrets.token_bytes(32), self.state, self.audit)
        self.gk.on_ask = self.asked
        self.gk.on_answer = self.answer
        self._ps: tuple[float, dict] | None = None

    # the core reports playback here, so the gate knows when room audio is a recording
    def begin_playback(self, content_id: str) -> None:
        self.gk.begin_playback(content_id)

    def end_playback(self, content_id: str) -> None:
        self.gk.end_playback(content_id)

    def h(self) -> Tellable:
        h = self.get_tellable()
        h.hooks = self
        return h

    # ------------------------------------------------------------ state for decide()
    async def policy_state(self, fresh: bool = False) -> dict:
        if fresh or self._ps is None or time.monotonic() - self._ps[0] > 3:
            self._ps = (time.monotonic(), await self.h().client.rpc("device_policy_state"))
        return self._ps[1]

    async def state(self, tool: str, args: Mapping, ctx: Mapping) -> tuple[Rules, State]:
        robot = ctx.get("robot")
        following = bool(robot.following) if robot is not None else self.following()
        cls = self.policy.get("tools", {}).get(tool, {}).get("class")
        if cls not in TELLABLE_CLASSES:  # motion, reading, stop, help, follow: no lookups needed
            rules = Rules.from_dict(self._ps[1]["rules"]) if self._ps else Rules()
            return rules, State(local_time=self._local(rules), following=following)
        h = self.h()
        ps = await self.policy_state(fresh=cls == "offer")
        rules = Rules.from_dict(ps["rules"])
        box = await h.refresh()
        messages, stories, questions, changes = {}, {}, {}, {}
        key = next((k for k in args if k in TARGET_KIND), None)
        raw = str(args.get(key, "")) if key else ""
        full = h.full(raw) if raw else None
        if key == "message_id" and full:
            for m in await h.client.select("messages", id=f"eq.{full}", select="id,sender_name,status"):
                # one account per family: every message comes from the family account ("family")
                messages[raw] = {"sender": "family", "sender_name": m["sender_name"], "status": m["status"]}
        elif key == "question_id" and full:
            for q in await h.client.select("questions", id=f"eq.{full}", select="id,text,status"):
                questions[raw] = {"text": q["text"], "status": q["status"]}
        elif key == "story_id" and full:
            s = await h.story(full)
            if s:
                stories[raw] = {"title": s["title"], "deleted": False, "visibility": s["visibility"]}
        elif key == "change_id" and full:
            for c in box["rule_changes"]:
                if c["id"] == full:
                    changes[raw] = {"summary": c["summary"], "status": "pending"}
        offered = frozenset(k for k, m in messages.items() if m["status"] == "offered")
        return rules, State(local_time=self._local(rules), following=following, offers_today=ps["offers_today"],
                            offers_today_by_sender=ps["offers_today_by_sender"], messages=messages, offered=offered,
                            stories=stories, questions=questions, changes=changes)

    @staticmethod
    def _local(rules: Rules) -> str:
        try:
            return datetime.now(ZoneInfo(rules.timezone)).strftime("%H:%M")
        except Exception:
            return datetime.now().strftime("%H:%M")

    # ------------------------------------------------------------ audit
    async def audit(self, row: dict) -> None:
        try:
            h = self.h()
        except Exception:
            return  # not paired: the runtime has logged it locally
        tool = row["tool"]
        target_key = self.policy.get("tools", {}).get(tool, {}).get("target") or ""
        kind = TARGET_KIND.get(target_key)
        if tool.startswith("consent:"):
            kind = {"play_message": "message", "record_reply": "message", "record_story": "question",
                    "delete_story": "story", "rule_change": "change"}.get(tool.split(":", 1)[1])
        target = h.full(row.get("target") or "") if row.get("target") else None
        await h.client.rpc("device_audit", p_actor=row["actor"], p_tool=tool, p_arg_summary=row["arg_summary"],
                           p_decision=row["decision"], p_reason_code=row["reason_code"],
                           p_consent_token_id=row["consent_token_id"], p_rules_version=row["rules_version"],
                           p_content_ids=row["content_ids"], p_target_kind=kind if target else None, p_target_id=target)

    # ------------------------------------------------------------ asking and her answers
    async def asked(self, tool: str, args: Mapping, q) -> None:
        h = self.h()
        full = h.full(q.target) if q.target else None
        if q.scope == "play_message" and tool == "offer_message" and full:
            await h.client.rpc("device_message_update", p_id=full, p_status="offered")
            self._ps = None  # today's offers changed
        elif q.scope == "record_story" and full:
            await h.mark_asked(full)
            self.gk.read_to_model(f"q:{full}")  # the family's question text is now in front of Gemini

    async def answer(self, out: Outcome) -> None:
        h = self.h()
        q = out.question
        full = h.full(q.target) if q.target else None
        yes, later = out.answer is Answer.YES, out.answer is Answer.NOT_NOW
        if q.scope == "rule_change" and full:
            if out.answer is Answer.NOT_NOW:
                self.notify("She'd rather decide another time. That's fine; her family's request stays open.")
                return
            status = await h.decide_change(full, yes)
            self.notify(f"Her answer was recorded ({status}). Her family will see it in the app. Tell her so.")
            return
        if yes:
            nxt = {"play_message": f"call play_message with message_id {q.target}",
                   "record_reply": f"call record_reply with message_id {q.target}",
                   "record_story": f"call record_story with question_id {q.target}",
                   "delete_story": f"call delete_story with story_id {q.target}",
                   "follow": "call follow with enabled true",
                   "motion": f"call {q.target} again"}.get(q.scope, "go ahead")
            self.notify(f"Pupper heard her say yes. If you haven't already, {nxt}.")
            return
        if q.scope == "play_message" and full:
            await h.decline_message(full, later)
            self.notify("She said " + ("not now: it stays saved for later." if later else "no: the message won't be played.")
                        + " Accept that kindly.")
        elif q.scope == "record_story" and full:
            await h.skip_question(full, later)
            self.notify("She'd rather not answer " + ("now; the question stays for another day." if later else "this one; it won't be asked again.")
                        + " That's completely fine.")
        else:
            self.notify("She said no. Accept that kindly; nothing was done.")
