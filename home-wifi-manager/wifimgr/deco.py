"""Talking to the Deco mesh (via the open-source `tplinkrouterc6u` library)."""
from __future__ import annotations

import json
import logging
from typing import Protocol

from .macs import norm

log = logging.getLogger(__name__)


class DecoController(Protocol):
    def mesh_nodes(self) -> list[dict]: ...
    def reboot_node(self, mac: str) -> None: ...
    def reboot_mesh(self) -> None: ...


class RealDeco:
    """Local API of the main Deco. Same API the Home Assistant integrations use."""

    def __init__(self, host: str, password: str, username: str = "admin"):
        from tplinkrouterc6u import TPLinkDecoClient  # imported lazily so tests don't need it
        self._make = lambda: TPLinkDecoClient(f"http://{host}", password, username=username, verify_ssl=False)
        self._client = None

    def _c(self):
        if self._client is None:
            self._client = self._make()
            self._client.authorize()
        return self._client

    def _call(self, fn):
        try:
            return fn(self._c())
        except Exception:
            self._client = None   # force a fresh login next time
            raise

    def mesh_nodes(self) -> list[dict]:
        def go(c):
            out = []
            for n in c.get_mesh_nodes():
                out.append({
                    "mac": norm(str(n.macaddress)) if n.macaddress else None,
                    "name": n.name, "role": n.role, "model": n.model, "status": n.status,
                    "ip": str(n.ipaddress) if n.ipaddress else None,
                    "firmware": n.firmware_version, "internet": n.internet_status,
                    "signal_2g": n.signal_2g, "signal_5g": n.signal_5g,
                    "parent": norm(str(n.parent_macaddress)) if n.parent_macaddress else None,
                })
            return [n for n in out if n["mac"]]
        return self._call(go)

    def reboot_node(self, mac: str) -> None:
        def go(c):
            devices = c.request("admin/device?form=device_list", json.dumps({"operation": "read"}))
            raw = [d["mac"] for d in devices.get("device_list", []) if norm(d.get("mac")) == norm(mac)]
            if not raw:
                raise RuntimeError(f"Deco {mac} not found in the mesh")
            c.request("admin/device?form=system",
                      json.dumps({"operation": "reboot", "params": {"mac_list": [{"mac": raw[0]}]}}))
        self._call(go)
        self._client = None

    def reboot_mesh(self) -> None:
        self._call(lambda c: c.reboot())
        self._client = None


class FakeDeco:
    """Stand-in used by --demo and tests."""

    def __init__(self, nodes: list[dict]):
        self.nodes = nodes
        self.calls: list[tuple[str, str]] = []

    def mesh_nodes(self) -> list[dict]:
        return [dict(n) for n in self.nodes]

    def reboot_node(self, mac: str) -> None:
        self.calls.append(("reboot_node", mac))

    def reboot_mesh(self) -> None:
        self.calls.append(("reboot_mesh", "mesh"))
