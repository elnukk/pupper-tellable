"""Consent: Grandma's own answer, turned into a token by code, not by the model.

After the gate says ASK_GRANDMA, Pupper (Gemini) asks the question out loud.
What she says next arrives here as speech-to-text (Gemini Live's input
transcription, forwarded by the web app to POST /transcript), and a fixed,
keyword-based parser decides: YES, NO, NOT_NOW or UNCLEAR. Only YES mints a
token, for exactly the scope and target that was asked about.

Unclear once: Pupper re-asks ("Please say yes or no"). Unclear twice: no.

Deterministic and multilingual-ready: add a language to LEXICON.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from . import tokens
from .gate import QuestionSpec


class Answer(str, Enum):
    YES = "YES"
    NO = "NO"
    NOT_NOW = "NOT_NOW"
    UNCLEAR = "UNCLEAR"


# Phrases are matched on word boundaries in lowercased text without punctuation.
# Precedence: NOT_NOW > NO > YES (when in doubt, the safe answer). "override"
# phrases are read as YES even though they contain "no"/"not".
LEXICON = {
    "en": {
        "not_now": ["not now", "not right now", "later", "maybe later", "another time", "not yet", "in a bit",
                    "in a while", "tomorrow", "some other time", "after", "wait"],
        "no": ["no", "nope", "nah", "don't", "do not", "dont", "never", "no thanks", "no thank you",
               "not interested", "stop", "cancel", "i don't want", "rather not", "leave it"],
        "yes": ["yes", "yeah", "yep", "yup", "yes please", "sure", "ok", "okay", "alright", "all right", "please",
                "go ahead", "of course", "absolutely", "certainly", "definitely", "play it", "do it", "i'd like that",
                "i would like", "that's fine", "that is fine", "fine", "go on", "please do"],
        "override_yes": ["no problem", "why not", "no doubt", "don't mind", "do not mind", "dont mind", "not a problem"],
    },
}


def _has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![\w']){re.escape(phrase)}(?![\w'])", text) is not None


def classify(text: str, lang: str = "en") -> Answer:
    words = LEXICON[lang]
    t = re.sub(r"[^\w\s']", " ", text.lower())
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return Answer.UNCLEAR
    for phrase in words["override_yes"]:
        t = re.sub(rf"(?<![\w']){re.escape(phrase)}(?![\w'])", " yes ", t)
    if any(_has(t, p) for p in words["not_now"]):
        return Answer.NOT_NOW
    if any(_has(t, p) for p in words["no"]):
        return Answer.NO
    if any(_has(t, p) for p in words["yes"]):
        return Answer.YES
    return Answer.UNCLEAR


@dataclass
class Outcome:
    answer: Answer
    question: QuestionSpec
    token: str | None = None
    note: str = ""


@dataclass
class _Pending:
    question: QuestionSpec
    asked_at: float
    heard: str = ""
    reasked: bool = False
    answered: Outcome | None = None  # a YES can still be taken back in the same breath ("yes... no, later")


@dataclass
class ConsentBroker:
    secret: bytes
    ttl_s: float = tokens.TTL_S
    lang: str = "en"
    pending: _Pending | None = None
    held: dict = field(default_factory=dict)  # (scope, target) -> token
    used: set = field(default_factory=set)  # nonces

    def ask(self, question: QuestionSpec, now: float) -> None:
        """Pupper is about to ask this. Only words heard after now count as her answer."""
        self.pending = _Pending(question, now)

    def hear(self, text: str, now: float) -> Outcome | None:
        """A piece of what was said in the room (speech-to-text). Returns an outcome when it decides one."""
        p = self.pending
        if p is None or now - p.asked_at > self.ttl_s:
            return None
        p.heard += text
        answer = classify(p.heard, self.lang)
        q = p.question
        if p.answered is not None:  # she said yes; does the rest take it back?
            if answer in (Answer.NO, Answer.NOT_NOW):
                self.held.pop((q.scope, q.target), None)
                p.answered = Outcome(answer, q, note="took back her yes")
                self.pending = None
                return p.answered
            return None
        if answer is Answer.YES:
            tok = tokens.mint(self.secret, q.scope, q.target, now, self.ttl_s)
            self.held[(q.scope, q.target)] = tok
            p.answered = Outcome(Answer.YES, q, tok)
            return p.answered
        if answer in (Answer.NO, Answer.NOT_NOW):
            self.pending = None
            return Outcome(answer, q)
        return None

    def token_for(self, scope: str, target: str) -> str | None:
        return self.held.get((scope, target))

    def mark_used(self, nonce: str, scope: str, target: str) -> None:
        self.used.add(nonce)
        self.held.pop((scope, target), None)
        if self.pending and (self.pending.question.scope, self.pending.question.target) == (scope, target):
            self.pending = None

    def status(self, scope: str, target: str, now: float) -> str | None:
        """Read-only: "waiting" (asked, nothing heard yet), "heard" (something unclear), or None."""
        p = self.pending
        if p is None or (p.question.scope, p.question.target) != (scope, target) or now - p.asked_at > self.ttl_s:
            return None
        return "heard" if p.heard.strip() else "waiting"

    def waiting_on(self, scope: str, target: str, now: float) -> str | None:
        """When a consented action finds no token: "waiting" (nothing heard yet), "reask"
        (heard something unclear, first time), "no" (unclear twice), or None (not asked)."""
        p = self.pending
        if p is None or (p.question.scope, p.question.target) != (scope, target) or now - p.asked_at > self.ttl_s:
            return None
        if not p.heard.strip():
            return "waiting"
        if not p.reasked:
            p.reasked, p.heard = True, ""
            return "reask"
        self.pending = None
        return "no"
