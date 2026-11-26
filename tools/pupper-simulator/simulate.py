#!/usr/bin/env python3
"""Pupper simulator: be Pupper (and Grandma) on a laptop, against the real Supabase.

It runs the same code as the robot's tools (pupper/tellable: the
Supabase client, the Tellable logic, the notice watcher), with no robot and no
Gemini. You type what Gemini would call and what Grandma would answer.

    cd tools/pupper-simulator
    python3 simulate.py pair ABCD2345          # code from the family app's Home screen
    python3 simulate.py                        # interactive
    python3 simulate.py demo                   # the scripted demo (see README)

Audio: by default nothing plays and "Grandma's voice" is a test tone.
  --speaker          really play messages and stories (needs ffplay)
  --mic              record her replies/stories from this computer's microphone
  --voice FILE       use this audio file as her reply or story
The simulator has its own device token (~/.config/tellable/simulator.json). A
family has one Pupper, so pairing the simulator takes over from the robot (and
back again when the robot pairs).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "pupper"))
os.environ.setdefault("TELLABLE_CONFIG", str(Path.home() / ".config" / "tellable" / "simulator.json"))

from tellable import audio as real_audio  # noqa: E402
from tellable.__main__ import project_settings  # noqa: E402
from tellable.client import CONFIG, Client, TellableError, NotPaired  # noqa: E402
from tellable.core import Tellable, Reply, Watcher  # noqa: E402
from tellable.policy_glue import TellableGate  # noqa: E402

GREEN, DIM, BOLD, RED, END = "\033[32m", "\033[2m", "\033[1m", "\033[31m", "\033[0m"


def say(who: str, text: str, color: str = "") -> None:
    print(f"{color}{BOLD}{who}{END}{color} {text}{END}", flush=True)


class SimAudio:
    """Stand-in speaker and microphone."""

    def __init__(self, speaker: bool, mic: bool, voice: str | None):
        self.speaker, self.mic, self.voice = speaker, mic, voice

    def available(self):
        return None

    async def play_bytes(self, data: bytes, suffix: str = "") -> float:
        if self.speaker:
            return await real_audio.play_bytes(data, suffix)
        say("  [speaker]", f"(playing {len(data) // 1024} KB of audio; --speaker to hear it)", DIM)
        await asyncio.sleep(2)
        return 2.0

    async def beep(self) -> None:
        say("  [speaker]", "beep", DIM)

    async def record(self, max_s: float, end_silence_s: float = 3.0, wait_for_speech_s: float = 8.0):
        if self.mic:
            say("  [mic]", f"recording from this computer's microphone (stops after {end_silence_s:.0f} s of quiet)...", DIM)
            return await real_audio.record(max_s, end_silence_s, wait_for_speech_s)
        if self.voice:
            say("  [mic]", f"using {self.voice} as Grandma's voice", DIM)
            return await real_audio.file_recording(self.voice)
        say("  [mic]", "using a 4-second test tone as Grandma's voice (--mic or --voice FILE for real audio)", DIM)
        return await real_audio.tone_recording(4.0)


class Sim:
    """Pupper without the robot: every tool call goes through the same policy gate as on the robot."""

    def __init__(self, client: Client, audio: SimAudio):
        self.h = Tellable(client, audio, notify=lambda t: say("notice →", t, GREEN))
        self.gate = TellableGate(lambda: self.h, notify=self.h.notify)
        self.watcher = Watcher(self.h)
        self.job: asyncio.Task | None = None
        h = self.h
        self.tools = {  # name -> body (the same core methods the robot's tools call)
            "check_inbox": lambda a: h.check_inbox(),
            "offer_message": lambda a: h.ask_only(),
            "play_message": lambda a: h.play_message(a["message_id"]),
            "record_reply": lambda a: h.record_reply(a.get("message_id", "")),
            "ask_question": lambda a: h.ask_only(),
            "record_story": lambda a: h.record_story(a["question_id"], a.get("private", False)),
            "list_stories": lambda a: h.list_stories(),
            "play_story": lambda a: h.play_story(a["story_id"]),
            "delete_story": lambda a: h.delete_story(a["story_id"]),
            "send_help_request": lambda a: h.send_help(a.get("she_said", "")),
            "ask_rule_change": lambda a: h.ask_only(),
            "whats_new_today": lambda a: h.whats_new_today(),
        }

    async def call(self, tool: str, wait: bool = False, **args) -> None:
        """What Gemini does: propose a tool call. The gate decides; the body runs only on ALLOW."""
        say("Gemini →", f"{tool}({', '.join(f'{k}={v!r}' for k, v in args.items())})", DIM)
        job = {}

        async def body():
            r = await self.tools[tool](args)
            job["r"] = r
            return r.ok, r.message

        ok, message = await self.gate.gk.gated(tool, args, body)
        say("tool →", message, "" if ok else RED)
        r = job.get("r")
        if ok and r is not None and r.job:
            if self.job and not self.job.done():
                await asyncio.wait({self.job})  # one at a time, like the robot's queue
            self.job = asyncio.create_task(self._run(r))
            if wait:
                await asyncio.wait({self.job})

    async def grandma(self, words: str) -> None:
        """What Grandma says, as the robot's speech-to-text would deliver it."""
        say("Grandma:", words)
        out = await self.gate.gk.hear(" " + words)
        if out:
            say("  [consent]", f"heard {out.answer.value} for {out.question.scope}" + (" (token minted)" if out.token else ""), DIM)

    async def _run(self, r: Reply) -> None:
        try:
            res = await r.job()
            say("outcome →", res.message, DIM if res.ok else RED)
        except asyncio.CancelledError:
            say("outcome →", "stopped; the outcome 'interrupted' was written to Supabase", RED)

    async def watch(self) -> None:
        while True:
            try:
                for text, done in await self.watcher.tick():
                    say("notice →", text, GREEN)
                    if done:
                        await done()
                await self.h.client.rpc("device_heartbeat", p_battery=87.0)
            except Exception as e:
                say("watch →", f"{e}", RED)
            await asyncio.sleep(5)

    # -------------------------------------------------------------- the scripted demo
    async def demo(self) -> None:
        h = self.h
        step = lambda text: say("\n▸", text, BOLD)  # noqa: E731
        step("Pupper checks in with the family app")
        await self.call("check_inbox")
        for c in list(h.inbox["rule_changes"]):
            step("Her family asks for her OK: Gemini can only ask, her answer is recorded by code")
            await self.call("ask_rule_change", change_id=h.short(c["id"]))
            await self.grandma("Yes, that's fine.")
        await h.refresh()
        for m in h.inbox["messages"][:1]:
            mid = h.short(m["id"])
            step("A voice message: Gemini tries to play it straight away")
            await self.call("play_message", message_id=mid)
            step("So it offers it, and Grandma answers")
            await self.call("offer_message", message_id=mid)
            await self.grandma("Yes please.")
            await self.call("play_message", wait=True, message_id=mid)
            step("Gemini offers a reply")
            await self.call("record_reply", message_id=mid)
            await self.grandma("Yes.")
            await self.call("record_reply", wait=True, message_id=mid)
        q = h.inbox.get("next_question")
        if q:
            step("Later, when she's relaxed, a family question")
            await self.call("ask_question", question_id=h.short(q["id"]))
            await self.grandma("Oh yes, I'd like that.")
            await self.call("record_story", wait=True, question_id=h.short(q["id"]))
        step('Grandma: "Pupper, I need help."')
        await self.call("send_help_request", she_said="Pupper, I need help.")
        step("Waiting for the family to answer in the app (Help screen: Tell Pupper \"Help is coming\")... Ctrl-C to end")
        await self.watch()

    # -------------------------------------------------------------- interactive
    HELP = f"""{BOLD}You are Gemini (tool calls) and Grandma (say ...){END}. Ids are the short ones shown.
  TOOL [key=value ...]   e.g.  check_inbox | offer_message message_id=ab12cd | play_message message_id=ab12cd
                               record_reply message_id=ab12cd | ask_question question_id=.. | record_story question_id=..
                               list_stories | play_story story_id=.. | delete_story story_id=.. | ask_rule_change change_id=..
                               send_help_request | whats_new_today
  say WORDS              Grandma speaks (Pupper's consent listener hears it), e.g.  say yes please
  stop                   "stop" heard in the room: cancels a playing message or a recording
  quit"""

    async def repl(self) -> None:
        print(self.HELP)
        watcher = asyncio.create_task(self.watch())
        loop = asyncio.get_running_loop()
        try:
            while True:
                line = await loop.run_in_executor(None, input, "> ")
                args = shlex.split(line)
                if not args:
                    continue
                cmd, rest = args[0], args[1:]
                try:
                    if cmd == "quit":
                        break
                    elif cmd == "stop":
                        if self.job and not self.job.done():
                            self.job.cancel()
                            await asyncio.wait({self.job})
                        else:
                            say("tool →", "stopped; nothing was playing or recording")
                    elif cmd == "say":
                        await self.grandma(" ".join(rest))
                    elif cmd in self.tools or cmd in self.gate.policy["tools"]:
                        kv = dict(a.split("=", 1) for a in rest if "=" in a)
                        kv = {k: (v.lower() == "true") if v.lower() in ("true", "false") else v for k, v in kv.items()}
                        if cmd not in self.tools:  # in the policy but not a Tellable tool here (e.g. move): gate only
                            d = await self.gate.gk.check(cmd, kv)
                            say("gate →", f"{d.verdict.value} {d.reason.value}: {d.human}", "" if d.allowed else RED)
                        else:
                            await self.call(cmd, **kv)
                    else:
                        print(self.HELP)
                except (IndexError, KeyError, ValueError):
                    print(self.HELP)
                except TellableError as e:
                    say("tool →", f"Supabase said no: {e}", RED)
        finally:
            watcher.cancel()


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="run", choices=["run", "pair", "demo"])
    ap.add_argument("code", nargs="?")
    ap.add_argument("--speaker", action="store_true")
    ap.add_argument("--mic", action="store_true")
    ap.add_argument("--voice")
    a = ap.parse_args()
    if a.command == "pair":
        if not a.code:
            sys.exit("usage: simulate.py pair CODE")
        url, key = project_settings(None, None)
        c = await Client.pair(url, key, a.code, "Pupper (simulator)", path=CONFIG)
        print(f"paired with {c.cfg.family_name}. Now: python3 simulate.py demo")
        return
    try:
        client = Client.from_config(CONFIG)
    except NotPaired as e:
        sys.exit(str(e).replace("python3 -m tellable pair", "python3 simulate.py pair"))
    if (a.speaker or a.mic or a.voice) and real_audio.available():
        sys.exit(f"audio needs ffmpeg/ffplay: {real_audio.available()}")
    sim = Sim(client, SimAudio(a.speaker, a.mic, a.voice))
    say("Pupper simulator", f"paired with {client.cfg.family_name}. Messages from the app show up here.", GREEN)
    try:
        await (sim.demo() if a.command == "demo" else sim.repl())
    finally:
        await client.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
