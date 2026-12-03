import random

from app.repositories.job_repository import (
    BACKOFF_BASE_S,
    BACKOFF_CAP_S,
    backoff_delay,
    safe_error_text,
)


def test_backoff_grows_exponentially_within_jitter():
    rng = random.Random(0)
    for attempt in range(1, 8):
        expected = min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (attempt - 1))
        delay = backoff_delay(attempt, rng).total_seconds()
        assert expected * 0.75 <= delay <= expected * 1.25


def test_backoff_is_capped():
    assert backoff_delay(50, random.Random(1)).total_seconds() <= BACKOFF_CAP_S * 1.25


def test_error_text_is_scrubbed_and_truncated():
    exc = RuntimeError("token ya29.abcdefghijklmnop leaked " + "x" * 2000)
    text = safe_error_text(exc)
    assert text.startswith("RuntimeError: ")
    assert "ya29." not in text
    assert len(text) <= 500


def test_worker_stop_handlers_degrade_gracefully_without_signal_support():
    """Windows' asyncio loop raises NotImplementedError for add_signal_handler."""
    from app.workers.__main__ import install_stop_handlers

    class NoSignals:
        def add_signal_handler(self, *args: object) -> None:
            raise NotImplementedError

    assert install_stop_handlers(NoSignals(), lambda: None) is False  # type: ignore[arg-type]
