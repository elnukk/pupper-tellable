"""Tellable: family voice messages, Grandma's replies and stories, and help requests.

The logic lives in tellable-app/pupper/tellable/ (shared with the laptop
simulator); this file is the robot's half, in the lab's usual two halves:

  WHAT THE ROBOT DOES: refuse what can't happen now (not paired, following
  her), and put audio jobs in robot.queue (then=UNCHANGED: audio doesn't move
  the legs). So the stop tool and a fall cancel a playing message or a
  recording exactly as they cancel a walk, and the job writes "interrupted"
  to Supabase on its way out.

  WHAT GEMINI READS: the @tools below.

Closing the completion gap: a job's outcome goes to Supabase (the family app
sees it), and also into NOTICES, which the web app fetches (GET /notices) and
hands to Gemini as text, so Gemini hears "her reply was sent" without polling.
A background worker (start(), called by robot/server.py) polls the inbox,
listens on Supabase Realtime, sends a heartbeat, and adds notices for new
messages, Grandma's-OK requests and help-request updates.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path
from typing import Awaitable, Callable

sys.path.append(str(Path(__file__).resolve().parent.parent / "tellable-app" / "pupper"))

import re  # noqa: E402

import tool_registry  # noqa: E402
from tellable import audio, realtime  # noqa: E402
from tellable.client import Client, NotPaired  # noqa: E402
from tellable.core import Tellable, Reply, Watcher  # noqa: E402
from tellable.policy_glue import TellableGate  # noqa: E402
from robot_api import UNCHANGED, Result, Robot  # noqa: E402
from tool_registry import Param, tool  # noqa: E402

log = logging.getLogger("tellable")

POLL_S = 5.0
HEARTBEAT_S = 30.0
OFFLINE = ("couldn't reach the family app ({e}). Tell her honestly that it didn't go through"
           " and that it will work again once Pupper is back online.")

# Notices for Gemini: (number, text, run once it is delivered, when). The web app
# asks for the ones after the last number it saw.
NOTICES: list[tuple[int, str, Callable[[], Awaitable] | None, float]] = []
_state: dict = {"tellable": None, "task": None}


def notify(text: str, on_delivered: Callable[[], Awaitable] | None = None) -> None:
    n = NOTICES[-1][0] + 1 if NOTICES else 1
    NOTICES.append((n, text, on_delivered, time.monotonic()))
    del NOTICES[:-50]
    log.info("notice %d: %s", n, text)


async def take_notices(after: int, max_age_s: float | None = None) -> list[dict]:
    """The notices after ``after`` (GET /notices), running their on_delivered. A browser that
    just (re)connected passes max_age_s, so it doesn't replay old news."""
    out = []
    now = time.monotonic()
    for n, text, done, at in list(NOTICES):
        if n > after and (max_age_s is None or now - at <= max_age_s):
            out.append({"n": n, "text": text})
            if done:
                try:
                    await done()
                except Exception as e:
                    log.warning("after notice %d: %s", n, e)
    return out


def tellable() -> Tellable:
    """The paired Tellable, or NotPaired with how to pair."""
    if _state["tellable"] is None:
        _state["tellable"] = Tellable(Client.from_config(), audio, notify)
    return _state["tellable"]


# The policy gate, Tellable-aware: every tool call (tool_registry.call) goes through it.
GATE = TellableGate(tellable, notify=notify)
tool_registry.set_gate(GATE.gk)

# "Stop" heard in the room stops Pupper before, and whatever, Gemini decides.
STOP_WORDS = re.compile(r"(?<![\w'])(stop|freeze|pupper,? stop)(?![\w'])", re.I)
_heard = {"tail": "", "last_stop": 0.0}


async def on_transcript(robot: Robot, text: str) -> dict:
    """POST /transcript: what was said in the room, as speech-to-text (Gemini Live's input
    transcription, forwarded by the web app). Stop first, then consent."""
    window = (_heard["tail"] + " " + text)[-60:]  # "st" + "op" split across pieces still counts
    _heard["tail"] = window
    stopped = False
    if (STOP_WORDS.search(text) or STOP_WORDS.search(window.replace("  ", " "))) and time.monotonic() - _heard["last_stop"] > 2.0:
        _heard["last_stop"] = time.monotonic()
        _heard["tail"] = ""
        await robot.immediate_stop(relax_playing_trick=True)
        await GATE.gk._audit({"actor": "GRANDMA_VOICE", "tool": "stop:heard", "arg_summary": "",
                              "decision": "ALLOW", "reason_code": "STOP_ALWAYS", "consent_token_id": None,
                              "rules_version": None, "content_ids": list(GATE.gk.origin_ids()), "target": ""})
        notify("Pupper heard \"stop\" and stopped everything (motion, any message or recording). Tell her you've stopped.")
        stopped = True
    out = await GATE.gk.hear(text)
    return {"stopped": stopped, "consent": out.answer.value if out else None}


# ============================================================ what the robot does
async def _run(robot: Robot, name: str, step: Callable[[Tellable], Awaitable[Reply]], *, audio_now: bool = False) -> Result:
    """Check now (paired, not following her, audio works), then queue the job if there is one."""
    try:
        h = tellable()
    except NotPaired as e:
        return Result(False, f"Tellable isn't set up on this Pupper yet. {e}")
    if audio_now:  # (following her, quiet hours, her yes: the policy gate already checked those)
        missing = audio.available()
        if missing:
            return Result(False, f"Pupper can't play or record audio here ({missing})")
    try:
        r = await step(h)
    except Exception as e:  # network, Supabase refusal
        return Result(False, OFFLINE.format(e=e))
    if not r.ok or r.job is None:
        return Result(r.ok, r.message)

    async def job() -> Result:
        res = await r.job()
        return Result(res.ok, res.message)

    queued = await robot.queue(name, job, r.seconds, then=UNCHANGED)
    if not queued.ok:
        return queued
    return Result(True, f"{r.message} ({queued.message})")


def start(robot: Robot, battery: Callable[[], float | None] = lambda: None) -> None:
    """Start the background worker (robot/server.py calls this at startup)."""
    if _state["task"] is None:
        _state["task"] = asyncio.get_running_loop().create_task(_worker(robot, battery))


async def _worker(robot: Robot, battery: Callable[[], float | None]) -> None:
    while True:  # wait until paired (pairing can happen while the server runs)
        try:
            h = tellable()
            break
        except NotPaired:
            await asyncio.sleep(30)
    wake = asyncio.Event()
    rt = asyncio.create_task(realtime.listen(h.client, wake))
    watcher = Watcher(h, busy=lambda: "following her" if robot.following else None)
    last_beat = 0.0
    try:
        while True:
            loop = asyncio.get_running_loop()
            try:
                if loop.time() - last_beat > HEARTBEAT_S:
                    pct = await asyncio.to_thread(battery)
                    await h.client.rpc("device_heartbeat", p_battery=pct)
                    last_beat = loop.time()
                for text, done in await watcher.tick():
                    notify(text, done)
            except Exception as e:
                log.warning("tellable worker: %s", e)
            try:
                await asyncio.wait_for(wake.wait(), POLL_S)
            except asyncio.TimeoutError:
                pass
            wake.clear()
    finally:
        rt.cancel()


# ============================================================ what Gemini reads
# Grandma decides. Tools that need her yes are first answered by the policy gate
# with a question to ask her; her spoken answer is heard by Pupper itself
# (on_transcript), never taken from Gemini.


@tool("check_inbox", "See what her family has sent (voice messages, questions), requests for her OK, and help-request"
      " updates. Use it when she asks if there's anything new, and when a notice says something arrived.")
async def check_inbox_tool(robot: Robot) -> Result:
    return await _run(robot, "check inbox", lambda h: h.check_inbox())


@tool("offer_message", "Offer her a family voice message: Pupper gives you a question to ask her. Always the first step;"
      " nothing plays without her yes.", message_id=Param("string", "The message id from check_inbox or a notice."))
async def offer_message_tool(robot: Robot, message_id: str) -> Result:
    return await _run(robot, "offer message", lambda h: h.ask_only())


@tool("play_message", "Play a family voice message after she said yes to hearing it. Stop cancels it while playing.",
      message_id=Param("string", "The message id."))
async def play_message_tool(robot: Robot, message_id: str) -> Result:
    return await _run(robot, f"play message {message_id}", lambda h: h.play_message(message_id), audio_now=True)


@tool("record_reply", "Record her spoken reply and send it to her family. Pupper asks her first.",
      message_id=Param("string", "The message she is replying to, if any.", required=False))
async def record_reply_tool(robot: Robot, message_id: str = "") -> Result:
    return await _run(robot, "record reply", lambda h: h.record_reply(message_id), audio_now=True)


@tool("ask_question", "Ask her the next question from her family for her story library: Pupper gives you the question"
      " to ask. Only when she's relaxed, not while following her. She can always skip.",
      question_id=Param("string", "The question id from check_inbox."))
async def ask_question_tool(robot: Robot, question_id: str) -> Result:
    return await _run(robot, "ask question", lambda h: h.ask_only())


@tool("record_story", "Record her answer to a family question, in her own voice, after she said yes to answering.",
      question_id=Param("string", "The question id."),
      private=Param("boolean", "True if she wants the story kept just for her, not shared with family.", required=False))
async def record_story_tool(robot: Robot, question_id: str, private: bool = False) -> Result:
    return await _run(robot, "record story", lambda h: h.record_story(question_id, private), audio_now=True)


@tool("list_stories", "List the stories she has recorded. Use before play_story or delete_story.")
async def list_stories_tool(robot: Robot) -> Result:
    return await _run(robot, "list stories", lambda h: h.list_stories())


@tool("play_story", "Play one of her own recorded stories. Never retell or summarize a story yourself: only her"
      " recording may be played.", story_id=Param("string", "The story id from list_stories."))
async def play_story_tool(robot: Robot, story_id: str) -> Result:
    return await _run(robot, "play story", lambda h: h.play_story(story_id), audio_now=True)


@tool("delete_story", "Delete one of her stories when she asks: the recording is removed for everyone. Pupper asks"
      " her to confirm first.", story_id=Param("string", "The story id from list_stories."))
async def delete_story_tool(robot: Robot, story_id: str) -> Result:
    return await _run(robot, "delete story", lambda h: h.delete_story(story_id))


@tool("send_help_request", "When she asks for help (\"Pupper, I need help\"), send a help request to her family's app"
      " right away, whatever else is happening. It is not an emergency service.",
      she_said=Param("string", "Her words, briefly.", required=False))
async def send_help_request_tool(robot: Robot, she_said: str = "") -> Result:
    return await _run(robot, "send help", lambda h: h.send_help(she_said))


@tool("ask_rule_change", "Ask her about something her family requested (from check_inbox or a notice): Pupper gives you"
      " the question. Her answer is recorded by Pupper itself.", change_id=Param("string", "The change id."))
async def ask_rule_change_tool(robot: Robot, change_id: str) -> Result:
    return await _run(robot, "ask about a change", lambda h: h.ask_only())


@tool("whats_new_today", "Tell her who sent her things today and what happened, when she asks.")
async def whats_new_today_tool(robot: Robot) -> Result:
    return await _run(robot, "what's new today", lambda h: h.whats_new_today())
