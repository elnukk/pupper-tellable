"""Pupper's connection to Supabase, as a paired device (shared by the robot and the simulator).

Outbound HTTPS only: Auth, PostgREST RPCs and Storage, with httpx. No service-role
key: Pupper signs in as an anonymous user and claims a one-time pairing code
from the family app (claim_device). Its refresh token, stored with mode 600 in
~/.config/tellable/device.json (or $TELLABLE_CONFIG), is the scoped device token:
RLS lets it reach only its own family, and it writes only through device_* RPCs.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

CONFIG = Path(os.environ.get("TELLABLE_CONFIG", Path.home() / ".config" / "tellable" / "device.json"))
BUCKET = "audio"


class NotPaired(Exception):
    pass


class TellableError(Exception):
    """Supabase said no. str(e) is a short reason, safe to read out."""


def _reason(r: httpx.Response) -> str:
    try:
        d = r.json()
        return d.get("message") or d.get("msg") or d.get("error_description") or d.get("error") or r.text
    except ValueError:
        return r.text[:200]


@dataclass
class DeviceConfig:
    url: str
    key: str  # the project's publishable key (public by design)
    refresh_token: str = ""
    access_token: str = ""
    expires_at: float = 0.0
    family_id: str = ""
    device_id: str = ""
    family_name: str = ""
    grandma_name: str = "Grandma"

    @classmethod
    def load(cls, path: Path = CONFIG) -> "DeviceConfig":
        if not path.exists():
            raise NotPaired(f"Pupper is not paired with a family yet ({path} missing). Run: python3 -m tellable pair <CODE>")
        return cls(**json.loads(path.read_text()))

    def save(self, path: Path = CONFIG) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.__dict__, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(path)


@dataclass
class Client:
    cfg: DeviceConfig
    path: Path = CONFIG
    http: httpx.AsyncClient = field(default_factory=lambda: httpx.AsyncClient(timeout=20.0))
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @classmethod
    def from_config(cls, path: Path = CONFIG) -> "Client":
        return cls(DeviceConfig.load(path), path)

    # ------------------------------------------------------------ auth
    @classmethod
    async def pair(cls, url: str, key: str, code: str, name: str = "Pupper", path: Path = CONFIG) -> "Client":
        """Sign in anonymously, then claim the family's pairing code."""
        c = cls(DeviceConfig(url=url.rstrip("/"), key=key), path)
        r = await c.http.post(f"{c.cfg.url}/auth/v1/signup", headers={"apikey": key}, json={})
        if r.status_code >= 400:
            raise TellableError(f"could not sign in: {_reason(r)} (is anonymous sign-in enabled in Supabase Auth settings?)")
        c._take_session(r.json())
        info = await c.rpc("claim_device", p_code=code, p_name=name)
        c.cfg.family_id, c.cfg.device_id = info["family_id"], info["device_id"]
        c.cfg.family_name, c.cfg.grandma_name = info["family_name"], info["grandma_name"]
        c.cfg.save(path)
        return c

    def _take_session(self, d: dict) -> None:
        self.cfg.access_token = d["access_token"]
        self.cfg.refresh_token = d["refresh_token"]
        self.cfg.expires_at = time.time() + float(d.get("expires_in", 3600))

    async def token(self) -> str:
        async with self._lock:
            if time.time() < self.cfg.expires_at - 120:
                return self.cfg.access_token
            r = await self.http.post(
                f"{self.cfg.url}/auth/v1/token", params={"grant_type": "refresh_token"},
                headers={"apikey": self.cfg.key}, json={"refresh_token": self.cfg.refresh_token},
            )
            if r.status_code >= 400:
                raise TellableError(f"device token refresh failed: {_reason(r)}; pair again from the family app")
            self._take_session(r.json())
            if self.cfg.family_id:
                self.cfg.save(self.path)
            return self.cfg.access_token

    async def _headers(self, **extra) -> dict:
        return {"apikey": self.cfg.key, "Authorization": f"Bearer {await self.token()}", **extra}

    # ------------------------------------------------------------ database
    async def rpc(self, name: str, **args):
        r = await self.http.post(f"{self.cfg.url}/rest/v1/rpc/{name}", headers=await self._headers(), json=args)
        if r.status_code >= 400:
            raise TellableError(_reason(r))
        return r.json() if r.content else None

    async def select(self, table: str, **params) -> list[dict]:
        r = await self.http.get(f"{self.cfg.url}/rest/v1/{table}", headers=await self._headers(), params=params)
        if r.status_code >= 400:
            raise TellableError(_reason(r))
        return r.json()

    # ------------------------------------------------------------ storage
    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        r = await self.http.post(
            f"{self.cfg.url}/storage/v1/object/{BUCKET}/{path}",
            headers=await self._headers(**{"Content-Type": content_type, "x-upsert": "false"}), content=data,
        )
        if r.status_code >= 400:
            raise TellableError(f"upload failed: {_reason(r)}")

    async def download(self, path: str) -> bytes:
        r = await self.http.get(f"{self.cfg.url}/storage/v1/object/authenticated/{BUCKET}/{path}", headers=await self._headers())
        if r.status_code >= 400:
            raise TellableError(f"download failed: {_reason(r)}")
        return r.content

    async def remove(self, path: str) -> None:
        r = await self.http.request(
            "DELETE", f"{self.cfg.url}/storage/v1/object/{BUCKET}", headers=await self._headers(), json={"prefixes": [path]},
        )
        if r.status_code >= 400:
            raise TellableError(f"could not delete the recording: {_reason(r)}")

    async def close(self) -> None:
        await self.http.aclose()
