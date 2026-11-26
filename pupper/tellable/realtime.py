"""Supabase Realtime, just enough to wake Pupper up when its family's rows change.

A minimal Phoenix-channel client over one outbound WebSocket: join one channel
with postgres_changes for the family's tables (RLS applies, with the device
token), send a heartbeat every 25 s, and set ``wake`` on every change. Polling
keeps running underneath, so if this drops, nothing is lost but speed.
"""

from __future__ import annotations

import asyncio
import json
import logging

import websockets

from .client import Client

log = logging.getLogger("tellable.realtime")
TABLES = ["messages", "questions", "rule_changes", "help_requests", "rules"]


async def listen(client: Client, wake: asyncio.Event) -> None:
    url = client.cfg.url.replace("https://", "wss://").replace("http://", "ws://")
    url = f"{url}/realtime/v1/websocket?apikey={client.cfg.key}&vsn=1.0.0"
    delay = 2.0
    while True:
        try:
            async with websockets.connect(url, open_timeout=15) as ws:
                fid = client.cfg.family_id
                changes = [{"event": "*", "schema": "public", "table": t, "filter": f"family_id=eq.{fid}"} for t in TABLES]
                await ws.send(json.dumps({"topic": "realtime:tellable", "event": "phx_join", "ref": "1",
                                          "payload": {"config": {"postgres_changes": changes}, "access_token": await client.token()}}))
                ref = 1
                delay = 2.0
                loop = asyncio.get_running_loop()
                next_beat = loop.time() + 25
                while True:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, next_beat - loop.time()))
                    except asyncio.TimeoutError:
                        ref += 1
                        await ws.send(json.dumps({"topic": "phoenix", "event": "heartbeat", "payload": {}, "ref": str(ref)}))
                        # keep the channel's token fresh (it expires hourly)
                        await ws.send(json.dumps({"topic": "realtime:tellable", "event": "access_token", "ref": str(ref + 1),
                                                  "payload": {"access_token": await client.token()}}))
                        ref += 1
                        next_beat = loop.time() + 25
                        continue
                    msg = json.loads(raw)
                    if msg.get("event") == "postgres_changes":
                        wake.set()
                    elif msg.get("event") == "phx_reply" and msg.get("payload", {}).get("status") == "error":
                        log.warning("realtime join refused: %s", msg["payload"].get("response"))
                    elif msg.get("event") == "system" and msg.get("payload", {}).get("status") == "ok":
                        log.info("realtime: subscribed")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.info("realtime disconnected (%s); polling continues, retrying in %.0f s", e, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60.0)
