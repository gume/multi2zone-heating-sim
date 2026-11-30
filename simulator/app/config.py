"""Environment configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _path(value: str | None, default: Path) -> Path:
    return Path(value) if value else default


@dataclass
class Settings:
    scenarios_dir: Path
    data_dir: Path
    api_token: str
    ha_url: str
    ha_token: str
    mqtt_url: str
    mqtt_base: str
    bridge_mode: str
    controller_mqtt_base: str = ""
    auto_start: bool = True
    loop_interval_s: float = 0.1

    @classmethod
    def from_env(cls) -> "Settings":
        root = Path(__file__).resolve().parents[2]
        return cls(
            scenarios_dir=_path(os.getenv("SCENARIOS_DIR"), root / "scenarios"),
            data_dir=_path(os.getenv("DATA_DIR"), root / "sim-data"),
            api_token=os.getenv("SIM_API_TOKEN", ""),
            ha_url=os.getenv("HA_URL", "http://localhost:8123"),
            ha_token=os.getenv("HA_TOKEN", ""),
            mqtt_url=os.getenv("MQTT_URL", ""),
            mqtt_base=os.getenv("MQTT_BASE", "m2z"),
            bridge_mode=os.getenv("BRIDGE_MODE", "rest"),
            controller_mqtt_base=os.getenv("HPN_MQTT_BASE", ""),
            auto_start=os.getenv("SIM_AUTO_START", "1") not in {"0", "false", "False"},
        )

    def ensure_dirs(self) -> None:
        self.scenarios_dir.mkdir(parents=True, exist_ok=True)
        (self.scenarios_dir / "templates").mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
