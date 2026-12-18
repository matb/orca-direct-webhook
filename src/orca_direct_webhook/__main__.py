from __future__ import annotations

import logging
import os
import signal
import sys
import threading

from . import __version__
from .coalesce import Coalescer
from .config import Config, ConfigError
from .logging_setup import log, setup_logging
from .server import WebhookServer
from .wake import OrcaSender

logger = logging.getLogger("orca_direct_webhook")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V"):
        print(__version__)
        return 0
    if argv:
        print(
            "usage: orca-direct-webhook [--version]  (configure with environment variables)",
            file=sys.stderr,
        )
        return 2
    setup_logging(os.environ.get("LOG_LEVEL", "INFO"))
    try:
        config = Config.from_env()
    except ConfigError as exc:
        log(logger, logging.ERROR, "invalid configuration", error=str(exc))
        return 2
    if not config.allowed_bots and not config.allowed_projects:
        log(
            logger,
            logging.WARNING,
            "ALLOWED_BOTS and ALLOWED_PROJECTS are empty: every webhook will get 404",
        )

    sender = OrcaSender(config.orca_cli, config.orca_from)
    coalescer = Coalescer(config.debounce_seconds, sender.send, max_wait=config.coalesce_seconds)
    try:
        server = WebhookServer(config, coalescer)
    except OSError as exc:
        log(
            logger,
            logging.ERROR,
            "cannot listen",
            host=config.listen_host,
            port=config.listen_port,
            error=str(exc),
        )
        return 1
    coalescer.start()
    server.cleaner.start()

    def _shutdown(signum: int, _frame: object) -> None:
        log(logger, logging.INFO, "shutting down", signal=signal.Signals(signum).name)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    log(
        logger,
        logging.INFO,
        "listening",
        version=__version__,
        host=config.listen_host,
        port=server.server_address[1],
        bots=sorted(config.allowed_bots),
        projects=sorted(config.allowed_projects),
        debounce_seconds=config.debounce_seconds,
        coalesce_seconds=config.coalesce_seconds,
        orca_cli=config.orca_cli,
        orca_from=config.orca_from,
        events=sorted(config.events),
        github=bool(config.secret),
        custom_sources=sorted(config.custom_sources),
        payload_retention_seconds=config.payload_retention_seconds,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
        server.cleaner.stop()
        coalescer.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
