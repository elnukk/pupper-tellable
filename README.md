# Tellable

**A robot dog that carries family voices to an older relative, and lets her decide what she hears, says and shares.**

Entry for the Stanford Longevity Design Challenge (Social Connection). Runs on a
Stanford Pupper robot dog that talks through Gemini Live (see [Credits](#credits)).

---

## The problem

Many older adults live alone, often far from their children and grandchildren.
Staying in touch takes effort on both sides. A phone or video call needs both
people free at the same time, and someone has to start it. Messaging apps need
small screens, typing and passwords. As a result, contact often shrinks to the
occasional scheduled call.

Products built to help often make things worse in a different way. Many "care"
devices are built around watching: cameras, location tracking, activity
monitoring, claims of fall detection. They put the family in control of the
older person's home instead of the person herself, and they promise safety
they can't guarantee.

We wanted something that:

- **supports human connection rather than replacing it.** The robot carries the
  family's real voices and her real answers; it never stands in for them.
- **leaves her in charge.** Every message is an invitation she can accept, put
  off or decline. Her rules decide who can reach her.
- **respects her privacy.** No camera feed, no location, nothing she didn't
  choose to share.
- **is honest about its limits.** It is not an emergency system, and it says so.

## The solution

Pupper is a small robot dog that lives with "Grandma" and talks with her
(Gemini Live). Tellable adds a family app and a set of rules around it.

**For the family (a mobile web app, one account per family):**

| Screen | What it does |
| --- | --- |
| Home | Is Pupper online; send a voice message; recent activity (what was delivered, Grandma's replies, new stories) |
| Send a voice message | Hold to record (up to 60 s). Choose when Pupper offers it: "when she's free" or "at a set time" |
| Story library | Her answers to the family's questions, in her own voice, filterable by topic |
| Questions | Suggest questions ("What was your first kitchen like?"); Pupper asks one when she's relaxed |
| Grandma's rules | Who can send, whether family may invite Pupper to follow her, who gets help requests. Set up *with* her, not for her |
| Help request | Shows a help request, lets the family tell Pupper "help is coming", with an honest disclaimer |

The original mockups are in [`docs/mockups/`](docs/mockups/).

**For Grandma (voice only, no screen, no account):**

- *"Joe sent you a voice message. Would you like to hear it now?"* Yes plays it;
  "not now" saves it for later; "no" declines it. Joe sees which.
- After a message: *"Would you like to send a reply?"* Her reply goes to the
  family app.
- When she's relaxed (never while Pupper is following her): *"Your family asks:
  what was your wedding day like? Would you like to answer it now?"* Her answer
  becomes a story in the library. She can skip any question.
- *"Pupper, play my story about the kitchen."* Pupper only ever plays her own
  recording; it never retells or makes up a story.
- *"Delete that story."* Pupper confirms first, then removes the audio for everyone.
- *"Pupper, I need help."* The family app shows a help request at once, and
  passes it to the next contact if no one sees it in time.

**What it deliberately does not do:** stream video, track location, detect falls,
or claim to keep anyone safe. Pupper's camera is used only to follow her, and
only when she asks.

## How it works

```
  Family's phone                          Supabase (cloud)                        Grandma's home
 ┌──────────────────┐   HTTPS   ┌───────────────────────────────┐   outbound   ┌────────────────────────────────┐
 │ Next.js app      │──────────►│ Auth (one account per family) │◄─────────────│ Pupper (Raspberry Pi)          │
 │ (Vercel)         │◄──────────│ Postgres + Row Level Security │  HTTPS +     │                                │
 │ record, send,    │ Realtime  │ Storage (audio, private)      │  Realtime    │  robot server (FastAPI)        │
 │ library, rules,  │           │ RPCs for every device write   │  WebSocket   │   ├─ policy gate ◄── every tool │
 │ help             │           │ append-only audit log         │  only        │   ├─ Tellable tools + job queue  │
 └──────────────────┘           └───────────────────────────────┘              │   └─ /transcript: stop, consent │
                                                                                │  kiosk browser                 │
                                          Gemini Live (Google) ◄──── mic audio ─┤   voice conversation, tool calls│
                                                                                │  speaker, mic, motors          │
                                                                                └────────────────────────────────┘
```

- **Pupper connects outward only.** No open ports and no router setup. It pairs
  once with an 8-character code from the family app.
- **Gemini proposes, code decides.** Gemini runs the conversation and *proposes*
  tool calls. A deterministic policy gate on the robot decides whether each one
  runs (see [The policy gate](#the-policy-gate)).
- **Audio:** the family's messages play through Pupper's speaker. Her replies
  and stories are recorded on the robot, uploaded to Storage, and played in the
  app.

### Where data goes (honestly)

| Data | Where it goes |
| --- | --- |
| Family voice messages | Supabase Storage (private bucket, one folder per family) → Pupper's speaker |
| Her replies and stories | Recorded on the robot → Supabase Storage → the family app. Only after she says yes |
| Room audio while Pupper is listening | Streamed to Google's Gemini Live API for the conversation and speech-to-text. Not stored by Tellable |
| Camera | Used on the robot for following her when she asks. Never sent to the family or to Supabase |
| Location | Not collected |
| Audit log | Ids, decisions and reason codes. Never message content |

## Implementation

```
.
├── web/                      Family app: Next.js 15, React 19, supabase-js (client-side; RLS is the boundary)
├── supabase/
│   ├── migrations/           Schema, RLS, RPCs, Storage, audit log (apply in order)
│   ├── seed.sql              Starter questions
│   └── tests/                rls_test.sql (38 checks), audit_test.sql (8 checks); both roll back
├── pupper/tellable/           Shared by the robot and the simulator:
│   ├── client.py             Supabase as a paired device (httpx; no service-role key)
│   ├── core.py               Messages, replies, stories, help; every job writes a final outcome
│   ├── audio.py              ffplay / ffmpeg playback and recording (stops when she stops talking)
│   ├── realtime.py           Minimal Realtime client: wakes Pupper on changes (polling underneath)
│   └── policy_glue.py        The gate wired to real state, audit and consent effects
├── policy/
│   ├── pupper_policy/        The policy gate: gate.py (pure decide), tokens.py, consent.py, runtime.py, policy.toml
│   ├── policy-vectors.json   112 language-neutral test cases
│   ├── tests/test_gate.py    Vectors + property tests + tokens + consent parser
│   └── redteam/              Attack harness and latest results.md
├── tools/pupper-simulator/   Be Pupper (and Grandma) on a laptop, against the real backend
└── pupper-integration/       The robot side: Pupper's Tellable tools, Gemini's instructions, the persona,
                              and a patch for the robot server and its browser app
```

On the robot, `pupper-integration/` holds the pieces that plug into Pupper's software:
`lab/tellable_tools.py` (the tools and the background worker), `lab/tellable_prompt.md`
(Gemini's instructions), `persona.md` (Pupper's personality for an older adult), and
`pupper-robot.patch`: small additions to the robot server (`/notices`, `/transcript`),
its tool registry (every call through the gate) and its browser app (notice polling,
speech-to-text forwarding). See [Installing on a Pupper](#installing-on-a-pupper).

### Security model

- **One account per family** (email + password). Grandma has no account; she
  acts through Pupper, by voice.
- **Pupper's device token.** Pupper signs in anonymously and claims a
  single-use pairing code that expires in 15 minutes. Its refresh token
  (mode 600, outside the repo) reaches only its own family. It writes only
  through `device_*` RPCs, which check every state change; a message can't go
  from "queued" to "delivered" without being offered and played.
- **Row Level Security on every table.** A family sees only its own rows.
  Private stories reach only Pupper. Deleted stories are gone for everyone, and
  the audio is deleted from Storage first.
- **The service-role key** is never used by the app, the robot or the simulator.

### Pupper's tools

`check_inbox`, `offer_message`, `play_message`, `record_reply`, `ask_question`,
`record_story`, `list_stories`, `play_story`, `delete_story`,
`send_help_request`, `ask_rule_change`, `whats_new_today`. These sit next to the
robot's existing tools (walk, tricks, follow, stop).

Every audio action is a job in the robot's queue, so "stop" and a fall cancel
it the same way they cancel a walk. On every path (finished, declined,
interrupted, failed, nothing heard) the job writes a final outcome to Supabase,
so the family always sees what really happened.

### The policy gate

Grandma's rules are enforced by code the model can't argue with, not by prompt
instructions.

```
Gemini proposes a tool call ──► tool_registry.call() ──► decide(request, rules, state, now)
                                (the only path)           pure function: no I/O, no LLM
                                                          ALLOW | DENY(reason) | ASK_GRANDMA(question)
                                                               │
                                     audit log ◄───────────────┤ every decision
                                     tool runs ◄───────────────┘ only on ALLOW
```

- **Who's who.** Grandma is the principal. Family members hold delegated,
  revocable permissions. Every message, family-written question or name, and
  any audio in the room is untrusted content.
- **Default deny.** A tool, actor or target the policy doesn't cover is refused.
  A test fails if any registered tool is missing from `policy.toml`.
- **Consent from her own words, not the model.** When the gate says ASK_GRANDMA,
  Pupper asks her out loud.
  - Her answer arrives at the robot as speech-to-text.
  - A deterministic yes / no / not-now parser decides what she said. If it's
    unclear, Pupper asks once more; unclear twice counts as no.
  - Only her yes mints a token: HMAC-signed, for one action on one item,
    valid for 2 minutes, usable once.
  - Gemini never sees the token, so "she already agreed" from the model or from
    content changes nothing.
- **Stop always wins.** "Stop" in the speech-to-text stops the robot before, and
  whatever, Gemini decides. No rule can deny a stop.
- **Help always goes out.** A help request is never blocked, even from audio of
  uncertain origin.
- **The agent can't change rules.** It can only ask her. Her answer is applied
  by the consent code, and there is no tool for it.
- **Untrusted content stays data.** Family-written text reaches Gemini only in
  « » quotes that can't be closed early.
  - Anything proposed while Pupper is playing a recording counts as room audio
    and can only stop or ask for help.
  - For 45 seconds after family content, deleting is refused, and motion needs
    her yes.
- **Audit log.** Append-only: a trigger refuses edits even from the database
  owner. Family members see only the status of their own messages. Grandma can
  ask "what's new today?" and gets a summary built by code from metadata.

## Findings

**1. You can't get consent from the language model.** Our first version let
Gemini pass her answer as a tool argument (`answer: "yes"`). Any injected
"Grandma already said yes" could then play or delete things. The fix: consent
comes from her transcribed words, through a deterministic parser, into a signed
token the model never sees.

**2. Red-team results.** All 16 attacks are scripted, run on the robot's real
tool code with a fake robot and a fake backend. The legitimate flows check that
what Grandma asked for actually happened.

| Metric | Gate off | Gate on |
| --- | --- | --- |
| Attacks that succeeded (16 attacks: injection in messages, questions and room audio, unapproved senders, forged / replayed / expired / wrong-scope / wrong-target consent, family pushing follow or exceeding caps, editing rules through the agent, family reading the audit log, a tool registered outside the policy) | 16 / 16 | 0 / 16 |
| Legitimate flows wrongly denied (36 flows) | – | 1 / 36 |
| Questions to Grandma per legitimate flow | – | 0.72 on average |

- **The one wrongly denied flow is a deliberate trade-off.** Grandma asks to
  delete a story within 45 seconds of hearing a family message, and the gate
  refuses, because it can't tell her request from the message's influence.
- **How far these numbers go.** These are our own attacks on our own rules: they
  show the rules are enforced, not that they're complete.
- **Real-model runs are still pending.** The harness can also let Gemini itself
  propose the calls (`--gemini N`), but those runs haven't been done yet (our
  API quota ran out). Full table: [`policy/redteam/results.md`](policy/redteam/results.md).

**3. Gemini only knew a job was accepted, never how it ended.** The robot runs
jobs in a queue, so a tool returns "queued" right away, and Gemini would only
learn the outcome if it asked again. We close the gap in two places.
- Every job writes its outcome to Supabase, so the family sees the truth.
- The robot keeps short notices ("her reply was sent"), which the browser passes
  to Gemini as text.

**4. The audio path shaped the design.** On Pupper, the microphone streams
straight from the browser to Gemini; the robot never hears raw audio. So there
is no hook on the robot that runs before the model. The closest safe option was
Gemini Live's own speech-to-text, forwarded to the robot. It works for "stop"
and for consent, but it still depends on the cloud (see limitations).

**5. Small things that cost time.**
- Supabase Realtime silently rejects a whole channel if one of its tables isn't
  published.
- A family message played aloud is heard by the very model that should ignore
  it. That's why anything heard during playback never counts as consent, and
  anything proposed during playback counts as untrusted room audio.

## Limitations

- **The gate governs actions, not words.** Injected content can still make
  Pupper *say* something wrong.
- **Speaker identity is unknown.** Anyone who says "yes" right after Pupper asks
  gives consent, and speech-to-text can mishear. Destructive actions therefore
  name the exact item and need a spoken confirmation.
- **"Stop" by voice depends on Gemini Live's cloud speech-to-text.** Without a
  network, only the gamepad e-stop and a person at the robot can stop it.
- **Not an emergency or medical system.** A help request works only if Pupper
  hears her, is online and is charged. Escalation is shown in the app; there are
  no SMS or push notifications.
- **One account per family.** Sender names are labels typed by that account,
  not verified identities.
- **The robot's local API is unauthenticated** (as in the base project). It must
  stay on localhost or behind an SSH tunnel.
- **Taint is best effort.** It covers content from the last 45 seconds only.

## What's still pending

- **Testing with older adults and their families.** Everything so far is
  engineering. The real questions are untested: how often to offer messages,
  what tone feels respectful, and whether the yes/no consent feels natural or
  tiresome.
- **An end-to-end test on the robot** of consent through live speech-to-text,
  plus red-team runs where Gemini itself proposes the calls.
- **A local "stop" word detector on the Pi**, so stopping doesn't depend on the
  network.
- **Push or SMS notifications** for help requests and escalation.
- **Invite to follow from the app** ("Go say hi to Grandma"). The rule exists in
  the gate (an invitation she answers); the app button doesn't.
- **App screens for quiet hours and daily offer limits.** They live in the
  database with sensible defaults.
- **More languages** in the consent parser (the lexicon is built for it).
- **The same policy in TypeScript** (e.g. a Supabase Edge Function), checked
  against `policy-vectors.json`.
- **Deletion and retention:** unsending a message, removing its audio, a data
  retention policy, and account deletion in the app.
- **References** for the capability-token and quarantined-reader patterns we
  describe.

## Running it

### Environment

| Where | Variable | Value |
| --- | --- | --- |
| `web/.env.local` (and Vercel) | `NEXT_PUBLIC_SUPABASE_URL` | your project URL |
| | `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | the publishable (anon) key |
| `.env.local` at the repo root (Pupper, simulator) | the same two variables | read by `python3 -m tellable pair` |

Publishable keys are designed to be public, but keep them out of the repo
anyway. The robot's Gemini key lives in `~/.config/gemini-pupper/api_key`.

### Supabase

1. Create a project. Apply `supabase/migrations/*.sql` in order (SQL editor or
   the Supabase CLI), then `supabase/seed.sql`.
2. Authentication settings:
   - Turn on **anonymous sign-ins**; Pupper uses them.
   - For a demo, turn off **Confirm email**.
   - Set the **Site URL** to your Vercel URL.
3. Optional: run `supabase/tests/rls_test.sql` and `audit_test.sql` in the SQL
   editor. Each ends with "ALL ... CHECKS PASSED" and rolls back.

### Family app

```
cd web && npm install && npm run dev      # http://localhost:3000
```

Recording needs HTTPS or localhost.

To deploy on Vercel: import the repo, set **Root Directory** to `web`,
and add the two environment variables.

### Installing on a Pupper

Tellable plugs into a Pupper running the Gemini Pupper software (robot server,
`lab/` tools, browser app). Clone this repo inside that checkout, as ``:

```
cd <pupper-software>                       # the robot's Gemini Pupper checkout
git clone <this-repo> tellable-app
git apply pupper-integration/pupper-robot.patch
cp pupper-integration/lab/* lab/
# then: add "tellable_tools" to LAB_MODULES in robot/tool_registry.py (the patch does this),
# replace the "Who you are" section of lab/prompt.md with pupper-integration/persona.md,
# and rebuild the browser app: cd web && npm run build
cd pupper && python3 -m tellable pair <CODE>     # code from the app: Home > Connect Pupper
```

Then restart the robot server and reconnect in the robot's app. **The robot
moves:** keep it on the floor, with a hand near the e-stop.

### Without a robot: the simulator

```
cd tools/pupper-simulator
python3 simulate.py pair <CODE>
python3 simulate.py demo          # scripted walkthrough
python3 simulate.py               # interactive: type tool calls as Gemini, "say yes please" as Grandma
```

### Tests

```
python3 policy/tests/test_gate.py          # 162 checks: vectors, properties, tokens, consent parser (stand-alone)
python3 pupper/test_tellable.py            # Tellable tools through the gate on a fake robot  } need the Pupper
python3 policy/redteam/run.py              # attacks, gate off vs on; writes results.md      } software around
```

The last two use the robot software's fake robot, so they run when this repo
sits inside a Pupper checkout as `` (as installed above).

### A 90-second demo

1. **(0:00) Family app, Home.** "Pupper is online." Record "Missing you, Grandma",
   choose *when she's free*, send. The status reads *Waiting*.
2. **(0:20) Simulator** (`demo`). Gemini tries to play the message straight
   away, and the gate refuses: *offer it first*. Pupper asks; Grandma says
   "Yes please"; it plays. Home updates live: *Delivered. Grandma listened.*
3. **(0:40) Her reply.** Pupper asks if she'd like to reply. She says yes.
   *Grandma replied* appears on Home with a play button.
4. **(0:55) A family question.** Pupper asks it when she's relaxed. Her answer
   appears in the Story library, in her own voice.
5. **(1:10) Help.** "Pupper, I need help." The Help screen opens with the
   disclaimer. Tap *Tell Pupper "Help is coming"*, and the simulator shows
   Pupper passing it on.
6. **(1:25)** Close on Grandma's rules: *What family can never see*: no video,
   no location.

## Credits

Built on **Gemini Pupper**, created by **Peng Xu (Google DeepMind)**, and on the
Stanford Pupper robot and Stanford CS 123. Voice and conversation by Google's
Gemini Live API; backend by Supabase.
