# Pupper findings (read before building Tellable)

What the existing Gemini Pupper code does today, and what that means for the
Tellable tools. File references are relative to the repo root.

## 1. How tools are defined and registered

- A tool is an `async def` in a `lab/*.py` file, decorated with
  `@tool(name, description, **params)` from `robot/tool_registry.py`.
  Parameters are `Param(type, description, enum=None, required=True)`; types are
  `string | number | integer | boolean`.
- Every tool takes the `Robot` as its first argument and returns a
  `Result(ok, message)` (`robot/robot_api.py`). Gemini reads `message` word for
  word: it is the only feedback Gemini gets.
- Tools are registered **by import**. `tool_registry.load_lab()` imports the
  modules listed in `LAB_MODULES = ["basics", "part2_walk", "part3_follow",
  "part4_tricks", "part5_interactive_action"]`. A new module only exists for
  Gemini if it is on that list (or imported by a module on it).
  **Consequence:** registering Tellable tools needs a one-line change to
  `LAB_MODULES` (a provided file) or an import from a student lab file.
- `GET /tools` (robot/server.py) returns `lab/prompt.md` (minus comments) plus
  the declarations. `POST /tools/<name>` runs `tool_registry.call()`, which
  type-checks arguments against the declaration, wraps the call with the
  stop counter (`CALL_STOPS`), and turns any exception into a failed Result,
  so a buggy tool cannot crash the server.

## 2. Job queue and state machine

- `Robot.queue(name, job, seconds, then=state)` puts an async job in a single
  FIFO (`asyncio.Queue`) and returns **at once** with "X queued; the queue
  should finish in N s". The job runs later in `_run_queue`.
- The pattern is **check now, queue, check again later and act** (lab/basics.py).
- State: the robot is always in exactly one of `LOCOMOTION` (following or not),
  one trick, `MOTORS_IDLE`, or `FALLEN`. `state_now` changes only through
  `switch_to` (or a fall / e-stop); `state_after_queue` is the state once the
  queue drains, so a new request can be checked against where the robot will be.
  Jobs that don't move the legs pass `then=UNCHANGED` (see `Robot.wait`).
- Follow mode runs **outside** the queue (`robot.set_following`, a ROS person
  follower). `prepare_to_move` (lab/part3_follow.py) ends it before any motion.
  `robot.following` tells whether it is on.

## 3. Audio in and out today

- **All audio lives in the browser**, not in Python. `web/services/geminiLive.ts`
  opens the mic with `getUserMedia` (16 kHz, `echoCancellation: true`) and
  streams PCM to Gemini Live; Gemini's native audio comes back and is played
  through a 24 kHz `AudioContext`.
- On the robot, the browser is a Chromium kiosk (`robot/start.sh --kiosk`,
  driven by `robot/kiosk.py`) using the robot's own mic and speaker.
- STT and TTS are Gemini's: native-audio Live models listen and speak directly.
  The text-only Robotics ER model speaks through a browser-side `speak` tool that
  calls Gemini Flash TTS. There is no local STT/TTS.
- Python only touches audio for volume (`POST /system/volume` → `wpctl`).
- The Pi has `pw-play`, `pw-record`, `arecord`, `aplay` and `ffmpeg`, so the
  robot server **can** play and record files itself through PipeWire. That is
  what Tellable will use.
- **Implications:**
  - Playing a family message through `pw-play` goes out the same speaker the
    browser mic hears. Browser echo cancellation only cancels the browser's own
    output, so **Gemini will hear the message** and may answer it. Options:
    mute the PipeWire mic source during playback (then "stop" can't be heard by
    voice until it ends; the gamepad e-stop and the app still work), or keep it
    live and tell Gemini in the prompt to stay quiet while a message plays.
  - Recording her reply with `pw-record` shares the mic with Chromium (PipeWire
    allows this). Gemini hears her reply too; that is fine as long as the
    prompt tells it to wait for the tool to finish.
  - Her voice therefore goes to Gemini (live conversation) **and** to Supabase
    (the recording). The README must say so.

## 4. How Gemini is called

- From the browser, directly: `@google/genai` Live WebSocket, model chosen in
  Settings (default `gemini-3.1-flash-live-preview`, `web/constants.ts`). The
  API key is in browser local storage (kiosk: from
  `~/.config/gemini-pupper/api_key`).
- Tool calls: `message.toolCall.functionCalls` → `robotBridge.callTool()` →
  `POST /tools/<name>` → `sendToolResponse`. The browser `await`s the robot's
  reply, so a tool that blocks keeps Gemini waiting (Gemini Live pauses its
  turn until the function response arrives).
- `lab/chat.py` is a text-only version of the same loop for desk testing, with
  a fake robot from `robot/test_tools.py`.

## 5. How outcomes get back to Gemini (the completion gap)

- A queued tool's reply only says the job was **accepted**. The job's outcome
  (`Result` returned by the job) goes to the server log and nowhere else
  (`_run_queue` logs it).
- Gemini learns how a job went only if it **polls** (`robot_status` tool, which
  reports the current mode, not the job's outcome). Nothing pushes an outcome
  into the Live session; doing so would need a robot → browser channel and a
  `sendClientContent` call in `web/` (out of scope: we don't touch `web/`).
- **Tellable's answer:** every Tellable job writes its terminal outcome
  (`delivered | declined | deferred | failed | interrupted | answered | skipped`)
  to Supabase itself, including from the cancellation path. The family app sees
  the true status regardless of what Gemini knows, and `check_inbox` reports
  recent outcomes so Gemini can catch up when it next looks.

## 6. Falls, stop and interruptions

- **Stop** (`stop` tool, `/stop/immediate`, gamepad e-stop): `immediate_stop()`
  bumps `robot.stops`, clears the queue, **cancels the running job task**
  (`asyncio.CancelledError` inside the job), stops following and sends zero
  speed. Requests still in their "now" half refuse to queue afterwards
  (`stopped_during_call`).
- **Falls**: a tilt e-stop in a controller shows up on `/rosout`; `_on_fall`
  sets `robot.fallen` and calls `immediate_stop()`. Motion is refused until a
  safe `stand_up`.
- **Consequence for Tellable:** if playback and recording run as queued jobs,
  "stop" and falls cancel them through the existing path. The job catches
  `CancelledError`, kills `pw-play` / `pw-record`, writes `interrupted`, and
  re-raises. No new stop mechanism is needed, and "stop always wins" holds.
- No fall detection is added or claimed by Tellable; the existing tilt e-stop
  is about motor safety, not about the person.

## 7. Network access

- The robot server listens on `127.0.0.1:8000` by default; access from a
  laptop is through an SSH tunnel. CORS allows only localhost. There are no
  inbound ports to the internet and none should be added.
- The robot reaches the internet outbound (Gemini from the kiosk;
  `/system/status` tests `1.1.1.1:53`). So an **outbound** Supabase connection
  (HTTPS REST + Realtime WebSocket) works with no router changes.
- Python has `httpx` and `websockets` installed; `supabase-py` is not
  installed. Tellable's Python client uses `httpx` against PostgREST/Storage
  and polls, with Realtime as an optional upgrade, to avoid new dependencies on
  the robot.

## 8. Decisions this leads to

| Question | Decision |
| --- | --- |
| Who asks consent? | Gemini, in conversation, after `check_inbox` tells it a message is waiting. The play tool refuses unless called with her answer; it writes `declined/deferred` on no. |
| Where does audio play/record? | Robot server via `pw-play`/`pw-record`, as queued jobs (`then=UNCHANGED`), so stop and falls cancel them. |
| Follow mode | Tellable never starts follow. Questions are refused while `robot.following`; messages can be offered but not played mid-follow. |
| Outcomes | Written to Supabase by the job itself, on every path (done, refused, cancelled, error). |
| Credentials on the robot | A per-device token (not the service-role key), in `~/.config/tellable/device.json`, outside the repo. |

## 9. Update: the policy gate

Consent and the rules are now enforced by a deterministic policy gate between
Gemini and every tool (`robot/tool_registry.py` → `policy/`). Two
findings above shaped it:

- Audio reaches Gemini directly from the browser, so there is no pre-model audio
  hook on the robot. The closest safe alternative: the web app turns on Gemini
  Live's *input transcription* and forwards it to `POST /transcript`. The robot
  stops on "stop" there, before and whatever Gemini decides, and parses
  Grandma's yes/no answers there to mint consent tokens. It still depends on
  cloud speech-to-text.
- Consent no longer comes from a tool argument (`answer`, `she_confirmed`): the
  model saying "she agreed" has no effect.

See [policy-gate.md](policy-gate.md) and [threat-model.md](threat-model.md).
