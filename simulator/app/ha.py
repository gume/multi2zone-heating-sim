"""Minimal Home Assistant helpers: token storage, snapshots, entity proxy."""

from __future__ import annotations

import json
import shutil
import tarfile
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from .config import Settings


class HAManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.token_file = settings.data_dir / "ha_token.json"
        self.snapshots_dir = settings.data_dir / "ha-snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.restore_dir = settings.data_dir / "ha-restore"
        self.restore_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ token
    def token_info(self) -> dict[str, Any] | None:
        if self.settings.ha_token:
            return {
                "url": self.settings.ha_url,
                "token": self.settings.ha_token,
                "client_name": "environment",
                "created_at": None,
            }
        if self.token_file.exists():
            return json.loads(self.token_file.read_text(encoding="utf-8"))
        return None

    def set_token(self, token: str, client_name: str = "multi2zone-testbed") -> dict[str, Any]:
        info = {
            "url": self.settings.ha_url,
            "token": token,
            "client_name": client_name,
            "created_at": datetime.now().astimezone().isoformat(),
        }
        self.token_file.write_text(json.dumps(info, indent=2), encoding="utf-8")
        self.token_file.chmod(0o600)
        return info

    # -------------------------------------------------------------- snapshots
    def list_snapshots(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in sorted(self.snapshots_dir.glob("*.tar.gz"), reverse=True):
            meta_path = path.with_suffix(".json")
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
            items.append(
                {
                    "id": path.name.removesuffix(".tar.gz"),
                    "file": str(path),
                    "size": path.stat().st_size,
                    **meta,
                }
            )
        return items

    def create_snapshot(self, note: str = "") -> dict[str, Any]:
        ha_config = Path("/ha-config")
        if not ha_config.exists():
            ha_config = self.settings.scenarios_dir.parent / "ha-config"
        if not ha_config.exists():
            raise FileNotFoundError("ha-config directory not found")

        snapshot_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.snapshots_dir / f"{snapshot_id}.tar.gz"
        excluded = {
            "home-assistant_v2.db",
            "home-assistant_v2.db-shm",
            "home-assistant_v2.db-wal",
            "home-assistant.log",
            "home-assistant.log.1",
            ".ha_run.lock",
            "secrets.yaml",
        }
        excluded_dirs = {".cache", "deps", "tts", ".cloud"}

        with tarfile.open(target, "w:gz") as tar:
            for path in ha_config.rglob("*"):
                rel = path.relative_to(ha_config)
                if any(part in excluded_dirs for part in rel.parts):
                    continue
                if path.name in excluded:
                    continue
                tar.add(path, arcname=str(Path("ha-config") / rel))

        meta = {
            "created_at": datetime.now().astimezone().isoformat(),
            "note": note,
            "ha_config": str(ha_config),
        }
        target.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return {"id": snapshot_id, "file": str(target), **meta}

    def delete_snapshot(self, snapshot_id: str) -> None:
        target = self.snapshots_dir / f"{snapshot_id}.tar.gz"
        if not target.exists():
            raise KeyError(snapshot_id)
        target.unlink()
        meta = target.with_suffix(".json")
        if meta.exists():
            meta.unlink()

    def request_restore(self, snapshot_id: str) -> dict[str, Any]:
        source = self.snapshots_dir / f"{snapshot_id}.tar.gz"
        if not source.exists():
            raise KeyError(snapshot_id)
        target = self.restore_dir / "pending.tar.gz"
        shutil.copy2(source, target)
        marker = self.restore_dir / "RESTORE_PENDING"
        marker.write_text(snapshot_id, encoding="utf-8")
        return {
            "status": "pending",
            "snapshot": snapshot_id,
            "message": "Stop HA and run `make ha-restore SNAPSHOT=%s`." % snapshot_id,
        }

    # -------------------------------------------------------------- HA client
    async def ha_entities(self) -> dict[str, Any]:
        info = self.token_info()
        if not info or not info.get("token"):
            raise RuntimeError("no HA token configured")
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{self.settings.ha_url.rstrip('/')}/api/states",
                headers={"Authorization": f"Bearer {info['token']}"},
            )
            response.raise_for_status()
            return {"states": response.json()}

    async def provision(self) -> dict[str, Any]:
        """Provisioning is delegated to the provisioner container.

        This endpoint reports what is configured so the UI can guide the user.
        """
        info = self.token_info()
        return {
            "status": "manual" if not info else "token_present",
            "ha_url": self.settings.ha_url,
            "has_token": bool(info and info.get("token")),
            "next": (
                "Run `make provision` or let the provisioner container complete."
                if not info
                else "HA token is configured."
            ),
        }
