import json

import pytest
import structlog

from app.core.logging import REDACTED, configure_logging, get_logger, scrub


def test_sensitive_keys_are_redacted_recursively():
    event = {
        "Authorization": "Bearer abc.def.ghi",
        "headers": {"cookie": "sid=1", "x-request-id": "r1"},
        "body": "Dear candidate, your interview is on Monday",
        "items": [{"refresh_token": "1//xyz"}, {"subject_length": 12}],
        "email_text": "secret content",
        "snippet": "preview of the email",
        "access_token": "ya29.whatever",
        "client_secret": "s3cr3t",
        "code": "4/0AY0e-g",
        "state": "random-state",
    }
    out = scrub(event)
    assert out["Authorization"] == REDACTED
    assert out["headers"]["cookie"] == REDACTED
    assert out["headers"]["x-request-id"] == "r1"
    assert out["body"] == REDACTED
    assert out["items"][0]["refresh_token"] == REDACTED
    assert out["items"][1]["subject_length"] == 12
    for key in ("email_text", "snippet", "access_token", "client_secret", "code", "state"):
        assert out[key] == REDACTED, key


def test_token_shaped_strings_are_masked_in_free_text():
    text = (
        "call failed with Bearer abcdefghijkl and ya29.a0AfH6SMBxxxxxxxxxxxx "
        "refresh 1//0gAbCdEfGhIjKlMn key sk-ant-api03-abcdefghijk "
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJlLXZhbHVl"  # gitleaks:allow
    )
    out = scrub(text)
    assert "abcdefghijkl" not in out
    assert "ya29." not in out
    assert "1//0g" not in out
    assert "sk-ant-" not in out
    assert "eyJhbGci" not in out
    assert out.count(REDACTED) == 5


def test_usage_metrics_are_not_over_redacted():
    out = scrub({"input_tokens": 120, "output_tokens": 40})
    assert out == {"input_tokens": 120, "output_tokens": 40}


def test_rendered_log_line_contains_no_secrets(capsys: pytest.CaptureFixture[str]):
    configure_logging("INFO", json=True)
    get_logger("test").info(
        "oauth exchange with Bearer zzzzzzzzzzzz",
        authorization="Bearer topsecretvalue",
        body="private email body",
        account="acct-1",
    )
    line = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(line)
    assert "topsecretvalue" not in line
    assert "private email body" not in line
    assert "zzzzzzzzzzzz" not in line
    assert record["account"] == "acct-1"
    structlog.reset_defaults()
