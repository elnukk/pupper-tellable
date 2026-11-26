"""Fakes for testing Tellable and the policy gate on the lab's fake robot (no Supabase, no audio).
Used by test_tellable.py and the red-team harness (policy/redteam)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "robot"))
_argv, sys.argv = sys.argv, sys.argv[:1]
import test_tools as tt  # noqa: E402  (installs the fake ROS, and keeps Tellable unpaired)

import tool_registry as tools  # noqa: E402

tools.load_lab()
sys.argv = _argv
import tellable_tools  # noqa: E402
from tellable import core  # noqa: E402
from tellable.audio import Recording  # noqa: E402

core.LEAD_IN_S = 0.0
tellable_tools.GATE.gk.answer_wait_s = 0.2
MID = "11111111-1111-1111-1111-111111111111"
QID = "22222222-2222-2222-2222-222222222222"
SID = "33333333-3333-3333-3333-333333333333"
HID = "44444444-4444-4444-4444-444444444444"
CID = "55555555-5555-5555-5555-555555555555"


class FakeClient:
    def __init__(self):
        self.calls: list[tuple] = []
        self.cfg = type("Cfg", (), {"family_id": "fam"})()
        self.help = []
        self.msg_status = "queued"
        self.q_status = "pending"
        self.story_alive = True
        self.sender_approved = True
        self.changes = [{"id": CID, "kind": "approve_sender", "summary": "The family would like to send you messages."}]
        self.offers = 0

    def box(self):
        waiting = self.msg_status in ("queued", "deferred", "offered") and self.sender_approved
        return {"family_name": "The Test family", "grandma_name": "Grandma", "sender_approved": self.sender_approved,
                "follow_invites_enabled": False, "rule_changes": self.changes,
                "messages": [{"id": MID, "sender_name": "Joe", "duration_s": 8, "status": self.msg_status,
                              "offer_policy": "when_free", "created_at": "2026-11-25T10:00:00Z"}] if waiting else [],
                "questions_waiting": 1, "next_question": {"id": QID, "text": "What was your first kitchen like?", "asked_by": "Joe"},
                "help": self.help}

    async def rpc(self, name, **args):
        self.calls.append((name, args))
        if name == "device_inbox":
            return self.box()
        if name == "device_policy_state":
            return {"rules": {"allowed_senders": ["family"] if self.sender_approved else [], "quiet_start": None,
                              "quiet_end": None, "timezone": "America/Los_Angeles", "max_offers_per_day": 6,
                              "max_offers_per_sender_per_day": 3, "rules_version": 7},
                    "offers_today": self.offers, "offers_today_by_sender": {"Joe": self.offers}}
        if name == "device_message_update":
            self.msg_status = args["p_status"]
            if args["p_status"] == "offered":
                self.offers += 1
        if name == "device_question_update":
            self.q_status = args["p_status"]
        if name == "device_save_story":
            self.q_status = "answered"
        if name == "delete_story":
            self.story_alive = False
        if name == "device_decide_change":
            self.changes = []
            return "approved" if args["p_approved"] else "declined"
        if name == "device_send_help":
            return HID
        if name == "device_today_summary":
            return {"messages_by_sender": {"Joe": 1}, "outcomes": {"message:delivered": 1}, "denied_today": 2}
        return "ok"

    async def select(self, table, **params):
        if table == "messages":
            return [{"id": MID, "audio_path": "fam/messages/m.webm", "sender_name": "Joe", "duration_s": 8, "status": self.msg_status}]
        if table == "questions":
            return [{"id": QID, "text": "What was your first kitchen like?", "status": self.q_status}]
        return [{"id": SID, "title": "Wedding day", "audio_path": "fam/stories/s.m4a", "duration_s": 161,
                 "visibility": "family"}] if self.story_alive else []

    async def download(self, path):
        return b"audio"

    async def upload(self, path, data, ctype):
        self.calls.append(("upload", {"path": path}))

    async def remove(self, path):
        self.calls.append(("remove", {"path": path}))

    def did(self, name):
        return [a for n, a in self.calls if n == name]

    def audit(self):
        return [(a["p_tool"], a["p_decision"], a["p_reason_code"]) for a in self.did("device_audit")]

    def statuses(self):
        return [a.get("p_status") or a.get("p_outcome") for n, a in self.calls
                if n in ("device_message_update", "device_report_outcome")]


class FakeAudio:
    def __init__(self):
        self.finish, self.heard = True, True
        self.played = 0
        self.gate_saw_playing = None

    def available(self):
        return None

    async def play_bytes(self, data, suffix=""):
        self.played += 1
        self.gate_saw_playing = tellable_tools.GATE.gk.playing
        if not self.finish:
            await asyncio.Event().wait()
        return 1.0

    async def beep(self):
        pass

    async def record(self, max_s, end_silence_s=3.0, wait_for_speech_s=8.0):
        if not self.finish:
            await asyncio.Event().wait()
        return Recording(b"m4a", 12.0) if self.heard else None


def fresh(finish=True):
    rig = tt.Rig()
    client, fa = FakeClient(), FakeAudio()
    fa.finish = finish
    tellable_tools.audio = fa
    h = core.Tellable(client, fa, tellable_tools.notify)
    tellable_tools._state["tellable"] = h
    gk = tellable_tools.GATE.gk
    gk.consent.pending, gk.consent.held, gk.playing, gk.tainted = None, {}, None, {}
    tellable_tools.GATE._ps = None
    return rig, client, fa




async def hear(rig, text):
    return await tellable_tools.on_transcript(rig.ts, text)


async def spin(n=300):
    for _ in range(n):
        await tt._real_sleep(0)
