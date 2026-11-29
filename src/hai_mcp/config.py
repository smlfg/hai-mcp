from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ARTIFACT_DIR = "Projek-Managment"
MAX_ACTIVE_LANES = 2
SERVER_NAME = "hai-mcp"
SERVER_VERSION = "0.1.0"

# Owner gate: the owner is a separate principal from the agent (see owner_gate.py).
DEFAULT_OWNER_GATE = "nonce"  # "nonce" (one-time code via owner channel) | "ack_legacy" (honor system)
DEFAULT_OWNER_CHANNEL = "file"  # "file" (HAI_OWNER_HOME) | "ntfy" (push) | "touchid" (macOS biometric)
OWNER_CHANNELS = frozenset({"file", "ntfy", "touchid"})
DEFAULT_OWNER_NTFY_URL = "https://ntfy.sh"
DEFAULT_OWNER_CODE_TTL_SECONDS = 600
DEFAULT_OWNER_TOUCHID_TIMEOUT_SECONDS = 60
# How many session slots one owner release asks for when the client does not say.
DEFAULT_CAPACITY_GRANT_SESSIONS = 1
MAX_CAPACITY_GRANT_SESSIONS = 50
_OWNER_GATE_ALIASES = {"nonce": "nonce", "ack": "ack_legacy", "ack_legacy": "ack_legacy"}


@dataclass(frozen=True)
class Config:
    hai_home: Path
    artifact_dir_name: str = DEFAULT_ARTIFACT_DIR
    max_active_lanes: int = MAX_ACTIVE_LANES
    owner_gate: str = DEFAULT_OWNER_GATE
    owner_channel: str = DEFAULT_OWNER_CHANNEL
    owner_home: Path | None = None  # None → ~/.hai-owner (must NOT be inside hai_home)
    owner_ntfy_url: str = DEFAULT_OWNER_NTFY_URL
    owner_ntfy_topic: str | None = None
    owner_ntfy_token: str | None = None
    owner_code_ttl_seconds: int = DEFAULT_OWNER_CODE_TTL_SECONDS
    # Touch ID: how long the native prompt waits, optional file fallback, optional helper path.
    owner_touchid_timeout_seconds: int = DEFAULT_OWNER_TOUCHID_TIMEOUT_SECONDS
    owner_touchid_fallback: str | None = None  # only "file", and only when explicitly configured
    owner_touchid_helper: Path | None = None  # None → packaged touchid_prompt.swift
    # Slots one owner release asks for: how many parallel sessions the owner
    # frees per approval. Set it to the size of the crew (4 for four panes) so
    # the owner approves once per project and day instead of once per pane.
    capacity_grant_sessions: int = DEFAULT_CAPACITY_GRANT_SESSIONS
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_env(cls) -> Config:
        raw = os.environ.get("HAI_HOME", "").strip()
        home = Path(raw).expanduser().resolve() if raw else (Path.home() / ".hai").resolve()
        warnings: list[str] = []

        gate_raw = os.environ.get("HAI_OWNER_GATE", DEFAULT_OWNER_GATE).strip().lower() or DEFAULT_OWNER_GATE
        gate = _OWNER_GATE_ALIASES.get(gate_raw)
        if gate is None:
            # Unknown value → fail closed to the secure mode, but say so in hai_health.
            warnings.append(f"HAI_OWNER_GATE={gate_raw!r} unknown; using 'nonce'")
            gate = DEFAULT_OWNER_GATE

        channel = os.environ.get("HAI_OWNER_CHANNEL", DEFAULT_OWNER_CHANNEL).strip().lower() or DEFAULT_OWNER_CHANNEL
        if channel not in OWNER_CHANNELS:
            warnings.append(f"HAI_OWNER_CHANNEL={channel!r} unknown; using 'file'")
            channel = DEFAULT_OWNER_CHANNEL
        elif channel == "touchid" and sys.platform != "darwin":
            warnings.append(
                "HAI_OWNER_CHANNEL=touchid is only available on macOS; owner-gated actions will fail closed"
            )

        owner_home_raw = os.environ.get("HAI_OWNER_HOME", "").strip()
        owner_home = Path(owner_home_raw).expanduser().resolve() if owner_home_raw else None

        ttl_raw = os.environ.get("HAI_OWNER_CODE_TTL", "").strip()
        ttl = DEFAULT_OWNER_CODE_TTL_SECONDS
        if ttl_raw:
            try:
                ttl = int(ttl_raw)
            except ValueError:
                warnings.append(f"HAI_OWNER_CODE_TTL={ttl_raw!r} is not an integer; using {ttl}")
            else:
                if ttl < 30:
                    warnings.append(f"HAI_OWNER_CODE_TTL={ttl} too small; using 30")
                    ttl = 30

        touch_timeout = DEFAULT_OWNER_TOUCHID_TIMEOUT_SECONDS
        touch_raw = os.environ.get("HAI_OWNER_TOUCHID_TIMEOUT", "").strip()
        if touch_raw:
            try:
                touch_timeout = int(touch_raw)
            except ValueError:
                warnings.append(
                    f"HAI_OWNER_TOUCHID_TIMEOUT={touch_raw!r} is not an integer; using {touch_timeout}"
                )
                touch_timeout = DEFAULT_OWNER_TOUCHID_TIMEOUT_SECONDS
            else:
                if touch_timeout < 5:
                    warnings.append(f"HAI_OWNER_TOUCHID_TIMEOUT={touch_timeout} too small; using 5")
                    touch_timeout = 5
                elif touch_timeout > 180:
                    warnings.append(f"HAI_OWNER_TOUCHID_TIMEOUT={touch_timeout} too large; using 180")
                    touch_timeout = 180

        fallback_raw = os.environ.get("HAI_OWNER_TOUCHID_FALLBACK", "").strip().lower()
        touch_fallback: str | None = None
        if fallback_raw:
            if fallback_raw == "file" and channel == "touchid":
                touch_fallback = "file"
            elif fallback_raw == "file":
                warnings.append("HAI_OWNER_TOUCHID_FALLBACK=file applies only when HAI_OWNER_CHANNEL=touchid; ignoring")
            else:
                warnings.append(
                    f"HAI_OWNER_TOUCHID_FALLBACK={fallback_raw!r} is not supported; only 'file' is allowed. "
                    "Touch ID will fail closed when the prompt cannot run."
                )

        helper_raw = os.environ.get("HAI_OWNER_TOUCHID_HELPER", "").strip()
        touch_helper = Path(helper_raw).expanduser().resolve() if helper_raw else None

        grant_raw = os.environ.get("HAI_CAPACITY_GRANT_SESSIONS", "").strip()
        grant_sessions = DEFAULT_CAPACITY_GRANT_SESSIONS
        if grant_raw:
            try:
                grant_sessions = int(grant_raw)
            except ValueError:
                warnings.append(
                    f"HAI_CAPACITY_GRANT_SESSIONS={grant_raw!r} is not an integer; using {grant_sessions}"
                )
            else:
                if grant_sessions < 1:
                    warnings.append(f"HAI_CAPACITY_GRANT_SESSIONS={grant_sessions} too small; using 1")
                    grant_sessions = 1
                elif grant_sessions > MAX_CAPACITY_GRANT_SESSIONS:
                    warnings.append(
                        f"HAI_CAPACITY_GRANT_SESSIONS={grant_sessions} too large; "
                        f"using {MAX_CAPACITY_GRANT_SESSIONS}"
                    )
                    grant_sessions = MAX_CAPACITY_GRANT_SESSIONS

        return cls(
            hai_home=home,
            owner_gate=gate,
            owner_channel=channel,
            owner_home=owner_home,
            owner_ntfy_url=os.environ.get("HAI_OWNER_NTFY_URL", DEFAULT_OWNER_NTFY_URL).strip() or DEFAULT_OWNER_NTFY_URL,
            owner_ntfy_topic=os.environ.get("HAI_OWNER_NTFY_TOPIC", "").strip() or None,
            owner_ntfy_token=os.environ.get("HAI_OWNER_NTFY_TOKEN", "").strip() or None,
            owner_code_ttl_seconds=ttl,
            owner_touchid_timeout_seconds=touch_timeout,
            owner_touchid_fallback=touch_fallback,
            owner_touchid_helper=touch_helper,
            capacity_grant_sessions=grant_sessions,
            warnings=tuple(warnings),
        )

    def resolved_owner_home(self) -> Path:
        return (self.owner_home or (Path.home() / ".hai-owner")).expanduser().resolve()


def ensure_hai_home(cfg: Config) -> Path:
    home = cfg.hai_home
    home.mkdir(parents=True, exist_ok=True)
    (home / "inbox").mkdir(exist_ok=True)
    (home / "history" / "checkpoints").mkdir(parents=True, exist_ok=True)
    active = home / "ACTIVE_CONTEXT.json"
    if not active.exists():
        active.write_text(
            '{\n  "version": 1,\n  "focus_id": null,\n  "active": []\n}\n',
            encoding="utf-8",
        )
    owner = home / "OWNER_CONTRACT.json"
    if not owner.exists():
        owner.write_text(
            "{\n"
            '  "version": 1,\n'
            '  "max_active_lanes": 2,\n'
            '  "require_owner_ack_for": ["accept_next_step"]\n'
            "}\n",
            encoding="utf-8",
        )
    return home
