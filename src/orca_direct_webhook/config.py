from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field

from .custom import CustomSource, SourceConfigError, default_payload_dir, parse_sources
from .events import DEFAULT_EVENTS, parse_event_filter

DEFAULT_MAX_BODY_BYTES = 10 * 1024 * 1024
DEFAULT_PAYLOAD_INLINE_MAX_BYTES = 32 * 1024
DEFAULT_DEDUPE_SECONDS = 600.0
DEFAULT_PAYLOAD_RETENTION_SECONDS = 7 * 24 * 3600.0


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
    notify_workflows: frozenset[str] = frozenset()  # lower case
    events: Mapping[str, frozenset[str] | None] = field(
        default_factory=lambda: parse_event_filter(DEFAULT_EVENTS)
    )
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    custom_sources: Mapping[str, CustomSource] = field(default_factory=dict)
    payload_inline_max_bytes: int = DEFAULT_PAYLOAD_INLINE_MAX_BYTES
    payload_dir: str = field(default_factory=lambda: default_payload_dir(os.environ))
    dedupe_seconds: float = DEFAULT_DEDUPE_SECONDS
    payload_retention_seconds: float = DEFAULT_PAYLOAD_RETENTION_SECONDS
    payload_dir_max_bytes: int = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        try:
            sources = parse_sources(_csv(env.get("CUSTOM_SOURCES")), env)
        except SourceConfigError as exc:
            raise ConfigError(str(exc)) from exc
        secret = env.get("GH_WEBHOOK_SECRET", "")
        if not secret.strip():
            if not sources:
                raise ConfigError("GH_WEBHOOK_SECRET is required")
            secret = ""  # custom sources only: /gh-webhook/ answers 404
        try:
            port = int(env.get("LISTEN_PORT", "8787"))
        except ValueError as exc:
            raise ConfigError("LISTEN_PORT must be an integer") from exc
        if not 0 <= port <= 65535:
            raise ConfigError("LISTEN_PORT out of range")
        debounce = _seconds(env, "DEBOUNCE_SECONDS", "10")
        coalesce = _seconds(env, "COALESCE_SECONDS", "60")
        max_body = _positive_int(env, "MAX_BODY_BYTES", DEFAULT_MAX_BODY_BYTES)
        inline_max = _positive_int(
            env, "PAYLOAD_INLINE_MAX_BYTES", DEFAULT_PAYLOAD_INLINE_MAX_BYTES
        )
        dedupe = _seconds(env, "DEDUPE_SECONDS", str(DEFAULT_DEDUPE_SECONDS))
        retention = _seconds(
            env, "PAYLOAD_RETENTION_SECONDS", str(DEFAULT_PAYLOAD_RETENTION_SECONDS)
        )
        try:
            dir_max = int(env.get("PAYLOAD_DIR_MAX_BYTES", "").strip() or 0)
        except ValueError as exc:
            raise ConfigError("PAYLOAD_DIR_MAX_BYTES must be an integer") from exc
        if dir_max < 0:
            raise ConfigError("PAYLOAD_DIR_MAX_BYTES must be >= 0")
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
            notify_workflows=frozenset(w.lower() for w in _csv(env.get("NOTIFY_WORKFLOWS"))),
            events=events,
            max_body_bytes=max_body,
            custom_sources=sources,
            payload_inline_max_bytes=inline_max,
            payload_dir=env.get("PAYLOAD_DIR", "").strip() or default_payload_dir(env),
            dedupe_seconds=dedupe,
            payload_retention_seconds=retention,
            payload_dir_max_bytes=dir_max,
        )


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    try:
        value = int(env.get(name, "").strip() or default)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if value <= 0:
        raise ConfigError(f"{name} must be > 0")
    return value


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
