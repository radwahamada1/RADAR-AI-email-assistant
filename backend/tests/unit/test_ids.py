import time

from app.core.ids import uuid7, uuid7_timestamp_ms


def test_uuid7_has_version_and_variant():
    value = uuid7()
    assert value.version == 7
    assert value.variant == "specified in RFC 4122"


def test_uuid7_embeds_current_timestamp():
    before = time.time_ns() // 1_000_000
    value = uuid7()
    after = time.time_ns() // 1_000_000
    assert before <= uuid7_timestamp_ms(value) <= after


def test_uuid7_is_unique_and_time_ordered_across_milliseconds():
    first = uuid7()
    time.sleep(0.002)
    second = uuid7()
    assert first != second
    assert first < second
    assert len({uuid7() for _ in range(10_000)}) == 10_000
