from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field

from .events import DEFAULT_EVENTS, parse_event_filter

DEFAULT_MAX_BODY_BYTES = 10 * 1024 * 1024


class ConfigError(ValueError):
    pass


def _csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


@dataclass(frozen=True)
class Config:
    secret: bytes = field(repr=False)
    allowed_bots: frozenset[str]
    allowed_projects: frozenset[str] = frozenset()
    orca_cli: str = "orca"
    orca_from: str = "orca-direct-webhook"
    listen_host: str = "127.0.0.1"
    listen_port: int = 8787
    debounce_seconds: float = 10.0
    coalesce_seconds: float = 60.0
    ignore_senders: frozenset[str] = frozenset()
    events: Mapping[str, frozenset[str] | None] = field(
        default_factory=lambda: parse_event_filter(DEFAULT_EVENTS)
    )
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        secret = env.get("GH_WEBHOOK_SECRET", "")
        if not secret.strip():
            raise ConfigError("GH_WEBHOOK_SECRET is required")
        try:
            port = int(env.get("LISTEN_PORT", "8787"))
        except ValueError as exc:
            raise ConfigError("LISTEN_PORT must be an integer") from exc
        if not 0 <= port <= 65535:
            raise ConfigError("LISTEN_PORT out of range")
        debounce = _seconds(env, "DEBOUNCE_SECONDS", "10")
        coalesce = _seconds(env, "COALESCE_SECONDS", "60")
        try:
            max_body = int(env.get("MAX_BODY_BYTES", "").strip() or DEFAULT_MAX_BODY_BYTES)
        except ValueError as exc:
            raise ConfigError("MAX_BODY_BYTES must be an integer") from exc
        if max_body <= 0:
            raise ConfigError("MAX_BODY_BYTES must be > 0")
        events_raw = env.get("EVENTS", "").strip() or DEFAULT_EVENTS
        try:
            events = parse_event_filter(events_raw)
        except ValueError as exc:
            raise ConfigError(f"EVENTS: {exc}") from exc
        return cls(
            secret=secret.encode("utf-8"),
            allowed_bots=frozenset(_csv(env.get("ALLOWED_BOTS"))),
            allowed_projects=frozenset(_csv(env.get("ALLOWED_PROJECTS"))),
            orca_cli=check_cli(env.get("ORCA_CLI", "").strip() or "orca"),
            orca_from=env.get("ORCA_FROM", "").strip() or "orca-direct-webhook",
            listen_host=env.get("LISTEN_HOST", "").strip() or "127.0.0.1",
            listen_port=port,
            debounce_seconds=debounce,
            coalesce_seconds=coalesce,
            ignore_senders=frozenset(s.lower() for s in _csv(env.get("IGNORE_SENDERS"))),
            events=events,
            max_body_bytes=max_body,
        )


def _seconds(env: Mapping[str, str], name: str, default: str) -> float:
    try:
        value = float(env.get(name, "").strip() or default)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if not 0 <= value < float("inf"):
        raise ConfigError(f"{name} must be >= 0")
    return value


def check_cli(cli: str, platform: str = os.name) -> str:
    """Refuse a batch file as the Orca CLI on Windows.

    Windows runs .bat and .cmd files through cmd.exe, which re-parses the arguments, and the
    message subject carries text from GitHub (label names, for example). An .exe is run directly.
    """
    if platform == "nt":
        resolved = shutil.which(cli) or cli
        if resolved.lower().endswith((".bat", ".cmd")):
            raise ConfigError(
                f"ORCA_CLI resolves to a batch file ({resolved}); on Windows it must be an "
                ".exe, because cmd.exe would re-parse text from GitHub in the arguments"
            )
    return cli
