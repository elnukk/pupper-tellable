"""Play and record audio on the machine Pupper's code runs on (robot or laptop).

ffplay plays anything the browser recorded (webm/opus, mp4/aac, ogg). ffmpeg
records the default microphone (PipeWire/Pulse on the Pi, avfoundation on a
Mac) and encodes Grandma's voice as m4a (AAC), which every browser plays.

Everything here is cancellable: cancelling the task (the stop tool, a fall)
kills the player or recorder at once and re-raises CancelledError.
"""

from __future__ import annotations

import array
import asyncio
import math
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

RATE = 16000
CHUNK_S = 0.1
SPEECH_RMS = float(os.environ.get("TELLABLE_SPEECH_RMS", "600"))  # of 32768; raise it in a noisy room


def _mic_input() -> list[str]:
    custom = os.environ.get("TELLABLE_MIC_INPUT")  # e.g. "-f pulse -i default"
    if custom:
        return custom.split()
    if sys.platform == "darwin":
        return ["-f", "avfoundation", "-i", ":0"]
    return ["-f", "pulse", "-i", "default"]


async def _run(*cmd: str, stdin: bytes | None = None) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await proc.communicate(stdin)
    except asyncio.CancelledError:
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {err.decode(errors='ignore').strip()[-200:]}")
    return out


def available() -> str | None:
    """None if audio works here, else what is missing."""
    missing = [t for t in ("ffmpeg", "ffplay") if shutil.which(t) is None]
    return f"missing {', '.join(missing)}" if missing else None


async def play_bytes(data: bytes, suffix: str = "") -> float:
    """Play a recording to the end. Returns how long it played (s)."""
    with tempfile.NamedTemporaryFile(suffix=suffix or ".audio", delete=False) as f:
        f.write(data)
        path = f.name
    loop = asyncio.get_running_loop()
    start = loop.time()
    try:
        await _run("ffplay", "-nodisp", "-autoexit", "-loglevel", "error", path)
    finally:
        Path(path).unlink(missing_ok=True)
    return loop.time() - start


async def beep() -> None:
    """A short tone: 'recording starts now'."""
    await _run("ffplay", "-nodisp", "-autoexit", "-loglevel", "error", "-f", "lavfi", "sine=frequency=880:duration=0.25")


@dataclass
class Recording:
    data: bytes  # m4a
    duration_s: float
    content_type: str = "audio/mp4"
    ext: str = "m4a"


async def record(max_s: float, end_silence_s: float = 3.0, wait_for_speech_s: float = 8.0) -> Recording | None:
    """Record until she stops talking (end_silence_s of quiet after speech), or max_s.
    None if nobody spoke within wait_for_speech_s."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", *_mic_input(), "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-",
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    chunk = int(RATE * CHUNK_S) * 2
    pcm = bytearray()
    heard = False
    quiet = 0.0
    try:
        while len(pcm) / 2 / RATE < max_s:
            block = await proc.stdout.readexactly(chunk)
            pcm += block
            samples = array.array("h", block)
            rms = math.sqrt(sum(s * s for s in samples) / len(samples))
            if rms > SPEECH_RMS:
                heard, quiet = True, 0.0
            else:
                quiet += CHUNK_S
            elapsed = len(pcm) / 2 / RATE
            if not heard and elapsed > wait_for_speech_s:
                return None
            if heard and quiet >= end_silence_s:
                break
    except asyncio.IncompleteReadError:
        err = (await proc.stderr.read()).decode(errors="ignore").strip()
        if not pcm:
            raise RuntimeError(f"microphone not available: {err[-200:]}")
    finally:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
    if not heard:
        return None
    trim = int(max(0.0, quiet - 1.0) / CHUNK_S) * chunk  # keep 1 s of the closing quiet
    if trim:
        del pcm[-trim:]
    return Recording(await encode_m4a(bytes(pcm)), round(len(pcm) / 2 / RATE, 1))


async def encode_m4a(pcm: bytes) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".m4a", delete=False) as f:
        out = f.name
    try:
        await _run("ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-",
                   "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out, stdin=pcm)
        return Path(out).read_bytes()
    finally:
        Path(out).unlink(missing_ok=True)


async def file_recording(path: str) -> Recording:
    """A recording from a file (the simulator's stand-in for her voice)."""
    data = Path(path).read_bytes()
    if not path.endswith(".m4a"):
        pcm = await _run("ffmpeg", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-")
        return Recording(await encode_m4a(pcm), round(len(pcm) / 2 / RATE, 1))
    probe = await _run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path)
    return Recording(data, round(float(probe.decode().strip() or 0), 1))


async def tone_recording(seconds: float = 4.0) -> Recording:
    """A stand-in recording when there is no microphone and no file (simulator)."""
    pcm = await _run("ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}",
                     "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-")
    return Recording(await encode_m4a(pcm), seconds)
