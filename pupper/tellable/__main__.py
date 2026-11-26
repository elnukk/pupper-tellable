"""Pair this machine as a family's Pupper, or check its connection.

    cd pupper
    python3 -m tellable pair ABCD2345      # the code from the family app (Home > Connect Pupper)
    python3 -m tellable status             # who it's paired with, and what's waiting

The Supabase URL and publishable key come from --url/--key, or from
TELLABLE_SUPABASE_URL / TELLABLE_SUPABASE_KEY, or from .env.local.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from .client import CONFIG, Client, TellableError, NotPaired

ENV_FILE = Path(__file__).resolve().parents[2] / ".env.local"


def project_settings(url: str | None, key: str | None) -> tuple[str, str]:
    env = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    url = url or os.environ.get("TELLABLE_SUPABASE_URL") or env.get("NEXT_PUBLIC_SUPABASE_URL")
    key = key or os.environ.get("TELLABLE_SUPABASE_KEY") or env.get("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY")
    if not url or not key:
        sys.exit("need the Supabase URL and publishable key: --url/--key, TELLABLE_SUPABASE_URL/KEY, or .env.local")
    return url, key


async def main() -> None:
    ap = argparse.ArgumentParser(prog="python3 -m tellable")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pair", help="pair with a family, using the code from the family app")
    p.add_argument("code")
    p.add_argument("--name", default="Pupper")
    p.add_argument("--url")
    p.add_argument("--key")
    sub.add_parser("status", help="show the pairing and the inbox")
    a = ap.parse_args()
    try:
        if a.cmd == "pair":
            url, key = project_settings(a.url, a.key)
            c = await Client.pair(url, key, a.code, a.name)
            print(f"paired with {c.cfg.family_name} (device token saved to {CONFIG}, mode 600)")
            print("Next: Pupper will ask Grandma if this family may send messages through it.")
        else:
            c = Client.from_config()
            print(f"paired with {c.cfg.family_name} ({c.cfg.grandma_name})")
            print(json.dumps(await c.rpc("device_inbox"), indent=2))
        await c.close()
    except (TellableError, NotPaired) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    asyncio.run(main())
