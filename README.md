# Tellable

A robot dog that carries family voices to an older relative, and lets her decide what she hears, says and shares.

Entry for the Stanford Longevity Design Challenge (Social Connection). Built on a Stanford Pupper robot, with voice and conversation by Gemini Live.

**Status:** working prototype, tested mostly in simulation, with early robot integration. Motion messages and suggested questions are in development. Not tested with older adults yet.

## What it does

**Family (mobile web app):** record a voice message and choose when Pupper offers it; suggest questions; browse her stories in the library; set her rules (who can send, who gets help requests); see a help request.

**Grandma (voice only, no screen, no account):**
- Pupper offers each message ("Joe sent you a voice message. Would you like to hear it?"). She says yes, not now, or no, and Joe sees which.
- She can reply out loud, and her reply goes to the family app.
- When she's relaxed, Pupper asks a question from the family. Her answer is saved in her own voice. She can skip any question.
- Pupper plays only her real recordings. It never retells or invents a story.
- "Delete that story" (after a spoken confirmation), "stop," and "I need help" work at any time.

**What it deliberately does not do:** stream video, track location, detect falls, or act as an emergency system. The camera is used only to follow her, only when she asks.

## How it works

```
Family phone (Next.js, Vercel) --HTTPS--> Supabase: auth, Postgres + row-level security,
                                          private audio storage, append-only audit log
                                                   ^
                                                   | outbound only (HTTPS + Realtime)
                                                   |
Grandma's home: Pupper (Raspberry Pi) -- policy gate -- Tellable tools -- Gemini Live
```

- Pupper connects outward only: no open ports. It pairs once with an 8-character, single-use code (15-minute expiry) and writes only through checked `device_*` functions.
- Row-level security on every table. The service-role key is never used by the app, robot or simulator.

| Data | Where it goes |
|---|---|
| Family voice messages | Private Supabase storage, then Pupper's speaker |
| Her replies and stories | Recorded on the robot, uploaded to private storage, only after she says yes |
| Room audio while Pupper listens | Streamed to Google's Gemini Live for conversation and speech-to-text; not stored by Tellable |
| Camera | Used on the robot to follow her; never leaves it |
| Location | Not collected |
| Audit log | Ids, decisions and reason codes; never message content |

## The policy gate

Her rules are enforced by code, not by the AI's instructions. Gemini proposes a tool call, a deterministic gate decides, and the tool runs only if allowed.

```
Gemini proposes call -> decide(request, rules, state): ALLOW | DENY | ASK_GRANDMA -> audit log -> tool runs only on ALLOW
```

- **Principal:** Grandma. Family hold delegated, revocable permissions. Messages, family-written text and room audio are untrusted.
- **Default deny:** anything not covered by the policy is refused.
- **Consent comes from her words, not the model:** a deterministic yes / no / not-now parser reads her transcribed answer and issues a signed token, valid for one action on one item for 2 minutes, usable once. Gemini never sees it.
- **Stop always wins** and no rule can deny it. Help requests are never blocked.
- **The agent cannot change rules;** it can only ask her.
- **Untrusted text stays data:** family-written text reaches Gemini only inside quotes it cannot close.
- **Short taint window:** for 45 seconds after family content, deleting is refused and motion needs her yes.
- **Audit log** is append-only. Family see only the status of their own messages.

## Testing

| | |
|---|---|
| Rule checks | 112 test vectors and 162 checks (vectors, properties, tokens, consent parser) |
| Database checks | 38 row-level-security and 8 audit-log checks |
| Red team | 16 scripted attacks (injection in messages, questions and room audio; unapproved senders; forged, replayed, expired or wrong-scope consent; family exceeding limits; editing rules through the agent; reading the audit log) |

Red-team results: **16 of 16 attacks succeed with the gate off, 0 of 16 with it on**; 1 of 36 legitimate flows was wrongly denied (a story deleted within 45 seconds of a family message, a deliberate trade-off).

These are our own attacks, run on the robot's real tool code with a fake robot and backend. They show the rules are enforced, not that they are complete. Runs where Gemini itself proposes the calls are still pending.

A laptop simulator runs the full flow without a robot.

## Limitations

- The gate governs actions, not words. The AI can still say something wrong; Tellable is not for medical advice.
- Speaker identity is unknown, and speech-to-text can mishear. Destructive actions need a spoken confirmation.
- "Stop" and consent depend on cloud speech-to-text, so they need the internet. A local stop word is planned.
- Pupper's local API is unauthenticated (as in the base project) and must stay on localhost or behind a tunnel.

## In development and next

- Motion messages (wave, wiggle, hug): Pupper asks first, then acts it out.
- Suggested questions: ideas for a family's next call, drawn from her stories (her words are never changed).
- On-robot test of consent by voice, and red-team runs with live Gemini.
- Local stop-word detector; push or SMS for help requests.
- "Invite to follow" button in the app; quiet-hours and daily-limit screens.
- More languages; the same policy in TypeScript; message deletion and data retention.
- Testing with older adults and their families.

## Run it

1. Create a Supabase project; apply `supabase/migrations/*.sql` in order, then `supabase/seed.sql`. Enable anonymous sign-ins.
2. Family app: `cd web && npm install && npm run dev` (needs `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`).
3. Robot: install into a Gemini Pupper checkout (`pupper-integration/`), then `python3 -m tellable pair <CODE>` with the code from the app.
4. No robot: `python3 tools/pupper-simulator/simulate.py demo`.
5. Tests: `python3 policy/tests/test_gate.py` and `python3 policy/redteam/run.py` (the latter needs the Pupper software).

## Credits

Built on Gemini Pupper (from CS123's Lab 6 code), the Stanford Pupper robot. Voice and conversation by Gemini Live; backend by Supabase.
