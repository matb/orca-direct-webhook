from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from . import signature
from .coalesce import Coalescer, DeliveryDedup
from .config import Config
from .custom import (
    DEFAULT_EVENT,
    DeliveryWindow,
    PayloadCleaner,
    build_custom_wake,
    header_value,
    save_payload,
)
from .events import EventRecord, extract, passes_filter
from .logging_setup import log

logger = logging.getLogger("orca_direct_webhook.server")

ROUTE_PREFIX = "/gh-webhook/"
CUSTOM_PREFIX = "/hook/"


@dataclass(frozen=True)
class TargetKind:
    """What /gh-webhook/<kind>/<name> wakes. Add a kind by adding an entry to TARGET_KINDS."""

    allowed: Callable[[Config, str], bool]
    deliver: Callable[[WebhookServer, str, EventRecord], None]


TARGET_KINDS: dict[str, TargetKind] = {
    "bot": TargetKind(
        allowed=lambda cfg, name: name in cfg.allowed_bots,
        deliver=lambda srv, name, record: srv.coalescer.add("bot", name, record),
    ),
    "project": TargetKind(
        allowed=lambda cfg, name: name in cfg.allowed_projects,
        deliver=lambda srv, name, record: srv.coalescer.add("project", name, record),
    ),
}


def parse_target(path: str, prefix: str = ROUTE_PREFIX) -> tuple[str, str] | None:
    """Return (kind, decoded name) for <prefix><kind>/<name>, else None."""
    if not path.startswith(prefix):
        return None
    kind, sep, raw_name = path[len(prefix) :].partition("/")
    if not sep or not raw_name or "/" in raw_name:
        return None
    try:
        name = unquote(raw_name, errors="strict")
    except UnicodeDecodeError:
        return None
    return kind, name


def parse_custom_target(path: str) -> tuple[str, str, str] | None:
    """Return (source, kind, decoded name) for /hook/<source>/<kind>/<name>, else None."""
    if not path.startswith(CUSTOM_PREFIX):
        return None
    source, sep, rest = path[len(CUSTOM_PREFIX) :].partition("/")
    if not sep or not source:
        return None
    parsed = parse_target("/" + rest, "/")
    if parsed is None:
        return None
    return source, *parsed


class WebhookServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        config: Config,
        coalescer: Coalescer,
        dedup: DeliveryDedup | None = None,
        window: DeliveryWindow | None = None,
        cleaner: PayloadCleaner | None = None,
    ):
        self.config = config
        self.coalescer = coalescer
        self.dedup = dedup or DeliveryDedup()
        self.window = window or DeliveryWindow(config.dedupe_seconds)
        self.cleaner = cleaner or PayloadCleaner(
            config.payload_dir, config.payload_retention_seconds, config.payload_dir_max_bytes
        )
        super().__init__((config.listen_host, config.listen_port), WebhookHandler)


class WebhookHandler(BaseHTTPRequestHandler):
    server: WebhookServer
    server_version = "orca-direct-webhook"
    sys_version = ""
    timeout = 30  # per socket read, so slow clients cannot hold a thread

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _reply(self, status: int, text: str, **fields: object) -> None:
        body = (text + "\n").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if status >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)
        log(
            logger,
            logging.INFO,
            "request",
            method=self.command,
            path=urlsplit(self.path).path[:200],
            status=status,
            result=text,
            **fields,
        )

    def do_GET(self) -> None:  # noqa: N802
        if urlsplit(self.path).path == "/healthz":
            self._reply(200, "ok")
        else:
            self._reply(404, "not found")

    def do_HEAD(self) -> None:  # noqa: N802
        self._reply(404, "not found")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD  # noqa: N815

    def _read_body(self, target: dict[str, object]) -> bytes | None:
        """Read the body, or reply with an error and return None. Checks the size first."""
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            self._reply(411, "length required", **target)
            return None
        try:
            length = int(length_header)
        except ValueError:
            self._reply(400, "bad content-length", **target)
            return None
        if length < 0:
            self._reply(400, "bad content-length", **target)
            return None
        if length > self.server.config.max_body_bytes:
            self._reply(413, "payload too large", size=length, **target)
            return None
        body = self.rfile.read(length)
        if len(body) != length:
            self._reply(400, "incomplete body", **target)
            return None
        return body

    def do_POST(self) -> None:  # noqa: N802
        cfg = self.server.config
        path = urlsplit(self.path).path
        if path.startswith(CUSTOM_PREFIX):
            self._custom_post(path)
            return
        parsed = parse_target(path)
        kind = TARGET_KINDS.get(parsed[0]) if parsed else None
        if not cfg.secret or parsed is None or kind is None or not kind.allowed(cfg, parsed[1]):
            self._reply(404, "not found")
            return
        kind_name, name = parsed
        target = {"kind": kind_name, "target": name}

        body = self._read_body(target)
        if body is None:
            return

        if not signature.verify(cfg.secret, body, self.headers.get("X-Hub-Signature-256")):
            self._reply(401, "bad signature", **target)
            return

        event = self.headers.get("X-GitHub-Event", "")
        delivery = self.headers.get("X-GitHub-Delivery", "")
        fields = {**target, "event": event, "delivery": delivery}

        if event == "ping":
            self._reply(200, "pong", **fields)
            return
        # GitHub sends one delivery GUID to every hook that gets the event (e.g. an org hook and a
        # repo hook), so the key includes the decoded target: only a redelivery is a duplicate.
        if delivery and self.server.dedup.seen((kind_name, name, delivery)):
            self._reply(200, "duplicate", **fields)
            return
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._reply(400, "body is not JSON (set content type application/json)", **fields)
            return
        if not isinstance(payload, dict):
            self._reply(400, "body is not a JSON object", **fields)
            return
        action = payload.get("action")
        fields["action"] = action if isinstance(action, str) else None
        sender = payload.get("sender") or {}
        login = sender.get("login") if isinstance(sender, dict) else None
        if isinstance(login, str) and login.lower() in cfg.ignore_senders:
            self._reply(200, "ignored sender", sender=login, **fields)
            return
        if not passes_filter(event, payload, cfg.events, cfg.notify_workflows):
            self._reply(200, "ignored event", **fields)
            return
        try:
            record = extract(event, payload)
        except Exception:
            logger.exception("could not extract event")
            self._reply(200, "ignored unparseable event", **fields)
            return
        kind.deliver(self.server, name, record)
        self._reply(202, "accepted", repo=record.repo, number=record.number, **fields)

    def _custom_post(self, path: str) -> None:
        cfg = self.server.config
        parsed = parse_custom_target(path)
        source = cfg.custom_sources.get(parsed[0]) if parsed else None
        kind = TARGET_KINDS.get(parsed[1]) if parsed else None
        if parsed is None or source is None or kind is None or not kind.allowed(cfg, parsed[2]):
            self._reply(404, "not found")
            return
        _, kind_name, name = parsed
        target = {"source": source.name, "kind": kind_name, "target": name}

        body = self._read_body(target)
        if body is None:
            return
        received = self.headers.get(source.signature_header)
        if not signature.verify(source.secret, body, received, source.signature_prefix):
            self._reply(401, "bad signature", **target)
            return

        event = DEFAULT_EVENT
        if source.event_header:
            event = header_value(self.headers.get(source.event_header)) or DEFAULT_EVENT
        delivery = ""
        if source.delivery_header:
            delivery = (self.headers.get(source.delivery_header) or "").strip()
        shown_delivery = header_value(delivery)
        fields = {**target, "event": event, "delivery": shown_delivery, "size": len(body)}
        if delivery and self.server.window.seen(source.name, delivery):
            self._reply(200, "duplicate", **fields)
            return

        text: str | None = None
        if len(body) <= cfg.payload_inline_max_bytes:
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                text = None
        saved = None
        if text is None:
            content_type = (self.headers.get("Content-Type") or "").lower()
            try:
                saved = save_payload(cfg.payload_dir, source.name, body, "json" in content_type)
            except OSError as exc:
                if delivery:
                    self.server.window.forget(source.name, delivery)
                log(logger, logging.ERROR, "could not save payload", error=str(exc), **fields)
                self._reply(500, "could not store payload", **fields)
                return
        if saved is not None and self.server.cleaner.max_bytes > 0:
            self.server.cleaner.run(protect=str(saved))  # keep the folder under its size cap now
        wake = build_custom_wake(
            kind_name, name, source.name, event, shown_delivery, body, text=text, path=saved
        )
        self.server.coalescer.enqueue(wake)
        self._reply(202, "accepted", saved=saved is not None, **fields)
