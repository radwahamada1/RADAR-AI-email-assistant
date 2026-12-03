"""Worker process entrypoint: ``python -m app.workers``."""

from __future__ import annotations

import asyncio
import signal
from collections.abc import Callable

from app.ai.llm import build_gateway
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.database.session import create_engine, create_session_factory
from app.main import build_http_client, build_vault
from app.services.google_access import GoogleAccess
from app.workers.jobs.gmail import gmail_periodic_tasks, register_gmail_handlers
from app.workers.runner import HandlerRegistry, PeriodicTask, Worker

log = get_logger("radar.worker")


def install_stop_handlers(loop: asyncio.AbstractEventLoop, stop: Callable[[], None]) -> bool:
    """Graceful stop on SIGTERM/SIGINT. Windows' event loop has no signal handlers: there Ctrl+C
    raises KeyboardInterrupt, which ``asyncio.run`` turns into cancellation (jobs left running are
    reclaimed by the next worker via their lease). Returns whether handlers were installed."""
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop)
    except (NotImplementedError, RuntimeError):
        return False
    return True


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    engine = create_engine(settings)
    http = build_http_client()
    registry = HandlerRegistry()
    periodic: list[PeriodicTask] = []
    vault = build_vault(settings)
    if settings.google_configured and vault is not None:
        llm = build_gateway(settings)
        if llm is None:
            log.warning("ai_disabled", reason=f"{settings.llm_key_setting} not configured")
        register_gmail_handlers(registry, settings, GoogleAccess(settings, http, vault), llm)
        periodic.extend(gmail_periodic_tasks(settings))
    else:
        log.warning("gmail_handlers_disabled", reason="Google OAuth or token keys not configured")

    worker = Worker(
        session_factory=create_session_factory(engine),
        registry=registry,
        poll_interval_s=settings.worker_poll_interval_s,
        periodic=periodic,
    )
    install_stop_handlers(asyncio.get_running_loop(), worker.stop)
    try:
        await worker.run_forever()
    finally:
        await http.aclose()
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:  # Windows Ctrl+C
        log.info("worker_stopped", reason="keyboard_interrupt")
