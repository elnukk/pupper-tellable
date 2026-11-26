# Pupper integration

The robot side of Tellable: what plugs into a Pupper running the Gemini Pupper
software. The main [README](../README.md#installing-on-a-pupper) has the steps.

| File | What it is |
| --- | --- |
| `lab/tellable_tools.py` | Pupper's Tellable tools, the background worker (inbox, Realtime, heartbeat, notices), the "stop" hook and the consent listener (`/transcript`) |
| `lab/tellable_prompt.md` | Gemini's instructions for Tellable, appended to the robot's system prompt |
| `persona.md` | Pupper's personality for living with an older adult (the "Who you are" section of the prompt) |
| `pupper-robot.patch` | Changes to the robot software: every tool call through the policy gate (`robot/tool_registry.py`), `/notices` and `/transcript` (`robot/server.py`), the Tellable prompt in the desk chat and tests, and the browser app's notice polling and speech-to-text forwarding (`web/services/`) |

These are copies: on our robot they live in the Pupper checkout, with this repo
cloned inside it as `tellable-app/`. If you change one there, copy it back here.
