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
from .events import EventRecord, extract, passes_filter
from .logging_setup import log

logger = logging.getLogger("orca_direct_webhook.server")

ROUTE_PREFIX = "/gh-webhook/"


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


def parse_target(path: str) -> tuple[str, str] | None:
    """Return (kind, decoded name) for /gh-webhook/<kind>/<name>, else None."""
    if not path.startswith(ROUTE_PREFIX):
        return None
    kind, sep, raw_name = path[len(ROUTE_PREFIX) :].partition("/")
    if not sep or not raw_name or "/" in raw_name:
        return None
    try:
        name = unquote(raw_name, errors="strict")
    except UnicodeDecodeError:
        return None
    return kind, name


class WebhookServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, config: Config, coalescer: Coalescer, dedup: DeliveryDedup | None = None):
        self.config = config
        self.coalescer = coalescer
        self.dedup = dedup or DeliveryDedup()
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

    def do_POST(self) -> None:  # noqa: N802
        cfg = self.server.config
        parsed = parse_target(urlsplit(self.path).path)
        kind = TARGET_KINDS.get(parsed[0]) if parsed else None
        if parsed is None or kind is None or not kind.allowed(cfg, parsed[1]):
            self._reply(404, "not found")
            return
        kind_name, name = parsed
        target = {"kind": kind_name, "target": name}

        length_header = self.headers.get("Content-Length")
        if length_header is None:
            self._reply(411, "length required", **target)
            return
        try:
            length = int(length_header)
        except ValueError:
            self._reply(400, "bad content-length", **target)
            return
        if length < 0:
            self._reply(400, "bad content-length", **target)
            return
        if length > cfg.max_body_bytes:
            self._reply(413, "payload too large", size=length, **target)
            return
        body = self.rfile.read(length)
        if len(body) != length:
            self._reply(400, "incomplete body", **target)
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
        if delivery and self.server.dedup.seen(delivery):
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
        if not passes_filter(event, payload, cfg.events):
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
