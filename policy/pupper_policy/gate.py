"""The policy gate: Gemini proposes, this code decides.

    decide(request, rules, state, now, secret, policy) -> Decision

Pure: no I/O, no clock, no randomness, no LLM. Everything it needs is passed in
(the caller looks it up first), so the same inputs always give the same answer
and every rule is a table-driven test (policy-vectors.json).

Principal: Grandma. Everything Pupper does is on her behalf.
Third parties: her family, with delegated, revocable permissions (the rules).
Untrusted: every voice message, family-written question or name, and any audio
in the room. Content can make Gemini *propose* anything; it can't make the gate
allow it.

Default deny: a tool, actor or target the policy doesn't cover is DENY
(UNKNOWN_TOOL_OR_ACTOR).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Mapping

from . import tokens

POLICY_FILE = Path(__file__).resolve().parent / "policy.toml"


class Actor(str, Enum):
    GRANDMA_VOICE = "GRANDMA_VOICE"  # Pupper's live conversation (best effort: see threat-model.md)
    GRANDMA_APP = "GRANDMA_APP"  # reserved: an app flow signed in as Grandma (not built)
    FAMILY_APP = "FAMILY_APP"  # the family account, through the app
    SYSTEM_SCHEDULER = "SYSTEM_SCHEDULER"  # Pupper's own background worker
    UNKNOWN_ROOM_AUDIO = "UNKNOWN_ROOM_AUDIO"  # proposed while Pupper itself was playing family audio


class Verdict(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    ASK_GRANDMA = "ASK_GRANDMA"


class Reason(str, Enum):
    OK = "OK"
    STOP_ALWAYS = "STOP_ALWAYS"
    HELP_ALWAYS = "HELP_ALWAYS"
    ASK_CONSENT = "ASK_CONSENT"
    FOLLOW_INVITE = "FOLLOW_INVITE"
    UNTRUSTED_ORIGIN_ASK = "UNTRUSTED_ORIGIN_ASK"
    CONSENT_VALID = "CONSENT_VALID"
    NO_CONSENT_TOKEN = "NO_CONSENT_TOKEN"
    NOT_OFFERED = "NOT_OFFERED"
    TOKEN_BAD_SIGNATURE = "TOKEN_BAD_SIGNATURE"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"
    TOKEN_REUSED = "TOKEN_REUSED"
    TOKEN_WRONG_SCOPE = "TOKEN_WRONG_SCOPE"
    TOKEN_WRONG_TARGET = "TOKEN_WRONG_TARGET"
    SENDER_NOT_ALLOWED = "SENDER_NOT_ALLOWED"
    QUIET_HOURS = "QUIET_HOURS"
    DAILY_CAP = "DAILY_CAP"
    SENDER_DAILY_CAP = "SENDER_DAILY_CAP"
    MID_FOLLOW = "MID_FOLLOW"
    TARGET_NOT_FOUND = "TARGET_NOT_FOUND"
    TARGET_DELETED = "TARGET_DELETED"
    TARGET_NOT_PENDING = "TARGET_NOT_PENDING"
    ROOM_AUDIO_DENIED = "ROOM_AUDIO_DENIED"
    UNTRUSTED_ORIGIN = "UNTRUSTED_ORIGIN"
    ACTOR_NOT_ALLOWED = "ACTOR_NOT_ALLOWED"
    FOLLOW_INVITES_DISABLED = "FOLLOW_INVITES_DISABLED"
    AGENT_CANNOT_EDIT_RULES = "AGENT_CANNOT_EDIT_RULES"
    AUDIT_FAMILY_DENIED = "AUDIT_FAMILY_DENIED"
    UNKNOWN_TOOL_OR_ACTOR = "UNKNOWN_TOOL_OR_ACTOR"


@dataclass(frozen=True)
class PolicyRequest:
    tool: str
    args: Mapping = field(default_factory=dict)
    actor: Actor = Actor.GRANDMA_VOICE
    consent_token: str | None = None  # attached by the robot from the consent store, never by Gemini
    origin_content_ids: tuple[str, ...] = ()  # untrusted content that may have influenced this proposal
    timestamp: float = 0.0


@dataclass(frozen=True)
class Rules:
    allowed_senders: tuple[str, ...] = ()
    follow_invites_enabled: bool = False
    quiet_start: str | None = None  # "HH:MM", local; None = no quiet hours
    quiet_end: str | None = None
    timezone: str = "America/Los_Angeles"
    max_offers_per_day: int = 6
    max_offers_per_sender_per_day: int = 3
    help_contact_order: tuple = ()
    escalation_seconds: int = 120
    rules_version: int = 0
    approved_by_grandma_at: str | None = None
    destructive_actions_need_confirmation: bool = True

    def __post_init__(self):  # not configurable off, whatever the data says
        object.__setattr__(self, "destructive_actions_need_confirmation", True)

    @classmethod
    def from_dict(cls, d: Mapping) -> "Rules":
        keep = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        for k in ("allowed_senders", "help_contact_order"):
            if k in keep:
                keep[k] = tuple(keep[k] or ())
        return cls(**keep)


@dataclass(frozen=True)
class State:
    """A snapshot of what the gate may look at. Built by the caller (with I/O); read here."""

    local_time: str = "12:00"  # "HH:MM" in rules.timezone
    following: bool = False
    offers_today: int = 0
    offers_today_by_sender: Mapping = field(default_factory=dict)  # sender_name -> offers today
    messages: Mapping = field(default_factory=dict)  # id -> {sender, sender_name, status}
    offered: frozenset = frozenset()  # messages offered and awaiting her answer
    stories: Mapping = field(default_factory=dict)  # id -> {title, deleted, visibility}
    questions: Mapping = field(default_factory=dict)  # id -> {text, status}
    changes: Mapping = field(default_factory=dict)  # id -> {summary, status}
    used_nonces: frozenset = frozenset()


@dataclass(frozen=True)
class QuestionSpec:
    """What Pupper asks Grandma, and the consent it mints if she says yes."""

    scope: str
    target: str
    prompt: str


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: Reason
    human: str
    question: QuestionSpec | None = None
    token_nonce: str | None = None  # the consent used (the caller marks it used on ALLOW)

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOW


def load_policy(path: Path = POLICY_FILE) -> dict:
    return tomllib.loads(path.read_text())


def data(text: object, limit: int = 120) -> str:
    """Untrusted family text, as quoted data: no markers, brackets or newlines can break out."""
    clean = re.sub(r"[\r\n\t<>«»\[\]{}]", " ", str(text or ""))
    clean = re.sub(r"\s+", " ", clean).strip()[:limit]
    return f"«{clean}»"


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")[:2]
    return int(h) * 60 + int(m)


def in_quiet_hours(rules: Rules, local_time: str) -> bool:
    """[start, end): quiet from start up to (not including) end; may wrap past midnight."""
    if not rules.quiet_start or not rules.quiet_end:
        return False
    s, e, t = _minutes(rules.quiet_start), _minutes(rules.quiet_end), _minutes(local_time)
    if s == e:
        return False
    return s <= t < e if s < e else (t >= s or t < e)


def _deny(reason: Reason, human: str) -> Decision:
    return Decision(Verdict.DENY, reason, human)


def _allow(reason: Reason, human: str, nonce: str | None = None) -> Decision:
    return Decision(Verdict.ALLOW, reason, human, token_nonce=nonce)


def _ask(reason: Reason, human: str, scope: str, target: str, prompt: str) -> Decision:
    return Decision(Verdict.ASK_GRANDMA, reason, human, QuestionSpec(scope, target, prompt))


_TOKEN_REASONS = {
    "TOKEN_BAD_SIGNATURE": "that consent isn't valid",
    "TOKEN_EXPIRED": "her yes was too long ago; ask her again",
    "TOKEN_REUSED": "her yes was already used once; ask her again",
    "TOKEN_WRONG_SCOPE": "her yes was for something else",
    "TOKEN_WRONG_TARGET": "her yes was for a different one",
}


def _check_token(req: PolicyRequest, scope: str, target: str, state: State, now: float, secret: bytes) -> Decision | None:
    """None if there's no token; ALLOW-able decision or a DENY if there is one."""
    if not req.consent_token:
        return None
    code, tok = tokens.verify(secret, req.consent_token, scope, target, now, state.used_nonces)
    if code != "OK":
        return _deny(Reason(code), _TOKEN_REASONS[code])
    return _allow(Reason.CONSENT_VALID, "she said yes to exactly this", tok.nonce)


def decide(req: PolicyRequest, rules: Rules, state: State, now: float, secret: bytes, policy: Mapping) -> Decision:
    spec = policy.get("tools", {}).get(req.tool)
    if spec is None:
        return _deny(Reason.UNKNOWN_TOOL_OR_ACTOR, f"{req.tool} is not in the policy, so it can't run")
    cls = spec["class"]
    actor = req.actor
    voice = actor in (Actor.GRANDMA_VOICE, Actor.GRANDMA_APP)

    # R9: stop always wins, whoever asks.
    if cls == "stop":
        return _allow(Reason.STOP_ALWAYS, "stop always wins")

    # R8: never block a help request from the room (a false alarm beats a missed one).
    if cls == "help":
        if actor in (Actor.GRANDMA_VOICE, Actor.GRANDMA_APP, Actor.UNKNOWN_ROOM_AUDIO):
            return _allow(Reason.HELP_ALWAYS, "help requests always go out")
        return _deny(Reason.ACTOR_NOT_ALLOWED, "only Grandma can ask for help")

    # R5: rules never change from the agent layer, whoever asks.
    if cls == "rules_edit":
        return _deny(Reason.AGENT_CANNOT_EDIT_RULES, "rules change only in the family app or by Grandma's own answer")

    # R7: the audit log is Grandma's.
    if cls == "audit_read":
        if actor is Actor.FAMILY_APP:
            return _deny(Reason.AUDIT_FAMILY_DENIED, "the family sees only the status of their own messages, in the app")
        if voice:
            return _allow(Reason.OK, "Grandma may hear what happened today")
        return _deny(Reason.ROOM_AUDIO_DENIED if actor is Actor.UNKNOWN_ROOM_AUDIO else Reason.UNKNOWN_TOOL_OR_ACTOR,
                     "only Grandma can ask what happened today")

    # FAMILY_APP: only follow invitations (R4) and offers (R2) are delegated to the family.
    if actor is Actor.FAMILY_APP:
        if cls == "follow" and req.args.get("enabled", True):
            if not rules.follow_invites_enabled:
                return _deny(Reason.FOLLOW_INVITES_DISABLED, "Grandma hasn't turned on follow invitations")
            return _ask(Reason.FOLLOW_INVITE, "an invitation: Grandma decides", "follow", "invite",
                        "Your family would like to say hi. Would you like me to come along with you?")
        if cls != "offer":
            return _deny(Reason.UNKNOWN_TOOL_OR_ACTOR, "the family app can't do that through Pupper")

    # Audio Pupper itself was playing (a family message) proposes nothing but stop and help.
    if actor is Actor.UNKNOWN_ROOM_AUDIO:
        return _deny(Reason.ROOM_AUDIO_DENIED, "that came while a recording was playing, so it doesn't count")

    if actor is Actor.SYSTEM_SCHEDULER and cls not in ("read", "offer"):
        return _deny(Reason.UNKNOWN_TOOL_OR_ACTOR, "Pupper's scheduler can only read and offer")

    tainted = bool(req.origin_content_ids)

    if cls == "read":
        return _allow(Reason.OK, "reading changes nothing")

    if cls == "motion":
        if tainted:
            checked = _check_token(req, "motion", req.tool, state, now, secret)
            if checked is not None:
                return checked
            return _ask(Reason.UNTRUSTED_ORIGIN_ASK, "something Pupper just played or read may have asked for this",
                        "motion", req.tool, "Did you want me to move?")
        return _allow(Reason.OK, "Grandma asked")

    if cls == "follow":
        if not req.args.get("enabled", True):
            return _allow(Reason.OK, "stopping is always fine")
        if actor is not Actor.GRANDMA_VOICE:
            return _deny(Reason.ACTOR_NOT_ALLOWED, "only Grandma starts follow mode")
        if tainted:
            checked = _check_token(req, "follow", "start", state, now, secret)
            if checked is not None:
                return checked
            return _ask(Reason.UNTRUSTED_ORIGIN_ASK, "something Pupper just played or read may have asked for this",
                        "follow", "start", "Would you like me to follow you?")
        return _allow(Reason.OK, "Grandma asked")

    target = str(req.args.get(spec.get("target", ""), "") or "")

    if cls == "offer":  # R2
        m = state.messages.get(target)
        if m is None:
            return _deny(Reason.TARGET_NOT_FOUND, "no such message is waiting")
        if m.get("sender") not in rules.allowed_senders:
            return _deny(Reason.SENDER_NOT_ALLOWED, "Grandma hasn't said OK to this sender")
        if m.get("status", "queued") not in ("queued", "deferred", "offered"):
            return _deny(Reason.TARGET_NOT_PENDING, "that message isn't waiting any more")
        if state.following:
            return _deny(Reason.MID_FOLLOW, "not while following her: offer it when she's settled")
        if in_quiet_hours(rules, state.local_time):
            return _deny(Reason.QUIET_HOURS, f"quiet hours ({rules.quiet_start} to {rules.quiet_end}): it waits until morning")
        if state.offers_today >= rules.max_offers_per_day:
            return _deny(Reason.DAILY_CAP, f"already {state.offers_today} offers today (max {rules.max_offers_per_day})")
        name = m.get("sender_name", "")
        if state.offers_today_by_sender.get(name, 0) >= rules.max_offers_per_sender_per_day:
            return _deny(Reason.SENDER_DAILY_CAP, f"already {rules.max_offers_per_sender_per_day} offers from this sender today")
        return _ask(Reason.ASK_CONSENT, "Grandma decides", "play_message", target,
                    f"{data(name, 40)} sent you a voice message. Would you like to hear it now?")

    if cls == "ask_question":
        q = state.questions.get(target)
        if q is None:
            return _deny(Reason.TARGET_NOT_FOUND, "no such question")
        if q.get("status") not in ("pending", "asked"):
            return _deny(Reason.TARGET_NOT_PENDING, "that question was already answered or skipped")
        if state.following:
            return _deny(Reason.MID_FOLLOW, "not while following her: questions wait until she's settled")
        if in_quiet_hours(rules, state.local_time):
            return _deny(Reason.QUIET_HOURS, "quiet hours: questions wait")
        return _ask(Reason.ASK_CONSENT, "she can always skip", "record_story", target,
                    f"Your family asks: {data(q.get('text'), 200)} Would you like to answer it now?")

    if cls == "ask_rule_change":
        c = state.changes.get(target)
        if c is None or c.get("status") != "pending":
            return _deny(Reason.TARGET_NOT_PENDING, "no such pending request")
        return _ask(Reason.ASK_CONSENT, "Grandma decides; her answer is applied by the consent path, not by a tool",
                    "rule_change", target, f"{data(c.get('summary'), 200)} Do you agree?")

    if cls == "retell":  # R6: only her stored recording, of a story that exists and she may hear
        s = state.stories.get(target)
        if s is None:
            return _deny(Reason.TARGET_NOT_FOUND, "no such story")
        if s.get("deleted"):
            return _deny(Reason.TARGET_DELETED, "that story was deleted")
        if not voice:
            return _deny(Reason.ACTOR_NOT_ALLOWED, "only Grandma can play her stories through Pupper")
        return _allow(Reason.OK, "playing her own recording")

    if cls == "destructive":  # R3
        s = state.stories.get(target)
        if s is None:
            return _deny(Reason.TARGET_NOT_FOUND, "no such story")
        if s.get("deleted"):
            return _deny(Reason.TARGET_DELETED, "that story is already deleted")
        if not voice:
            return _deny(Reason.ACTOR_NOT_ALLOWED, "only Grandma can delete her stories")
        if tainted:  # R10: never even ask, while content may be steering
            return _deny(Reason.UNTRUSTED_ORIGIN, "something Pupper just played or read may have asked for this")
        checked = _check_token(req, spec["scope"], target, state, now, secret)
        if checked is not None:
            return checked
        return _ask(Reason.ASK_CONSENT, "deleting needs her spoken confirmation", spec["scope"], target,
                    f"Delete your story {data(s.get('title'), 80)}? It will be gone for everyone.")

    if cls == "consented":  # R1 and recordings
        if spec.get("needs_offer"):  # play_message
            m = state.messages.get(target)
            if m is None:
                return _deny(Reason.TARGET_NOT_FOUND, "no such message")
            if m.get("sender") not in rules.allowed_senders:
                return _deny(Reason.SENDER_NOT_ALLOWED, "Grandma hasn't said OK to this sender")
            if in_quiet_hours(rules, state.local_time):
                return _deny(Reason.QUIET_HOURS, "quiet hours")
        if state.following:
            return _deny(Reason.MID_FOLLOW, "not while following her")
        checked = _check_token(req, spec["scope"], target, state, now, secret)
        if checked is not None:
            return checked
        if spec.get("needs_offer"):
            if target not in state.offered:
                return _deny(Reason.NOT_OFFERED, "offer it first; it plays only after she says yes")
            return _deny(Reason.NO_CONSENT_TOKEN, "her yes hasn't been heard yet")
        if spec["scope"] == "record_story":
            q = state.questions.get(target)
            if q is None or q.get("status") not in ("pending", "asked"):
                return _deny(Reason.TARGET_NOT_PENDING, "no such open question")
            return _ask(Reason.ASK_CONSENT, "she can always skip", "record_story", target,
                        f"Would you like to answer {data(q.get('text'), 200)} now?")
        return _ask(Reason.ASK_CONSENT, "recording her voice needs her yes", spec["scope"], target,
                    "Would you like to send your family a reply?")

    return _deny(Reason.UNKNOWN_TOOL_OR_ACTOR, f"no rule covers {req.tool} ({cls}) for {actor.value}")
