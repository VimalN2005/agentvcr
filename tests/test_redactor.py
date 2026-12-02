"""Tests for SecretRedactor (headers, API keys, JWTs, PII, and custom patterns)."""

from __future__ import annotations

from agentvcr.models import RedactionConfig
from agentvcr.redactor import SecretRedactor


def test_redact_headers_and_secrets() -> None:
    redactor = SecretRedactor()
    headers = {
        "Authorization": "Bearer sk-proj-abcdef1234567890abcdef",
        "x-api-key": "sk-ant-secretkeyvalue12345678",
        "Content-Type": "application/json",
    }
    clean_headers, count = redactor.redact_headers(headers)
    assert count == 2
    assert clean_headers["Authorization"] == "[REDACTED:HEADER:AUTHORIZATION]"
    assert clean_headers["x-api-key"] == "[REDACTED:HEADER:X-API-KEY]"
    assert clean_headers["Content-Type"] == "application/json"


def test_redact_nested_keys_and_pii() -> None:
    redactor = SecretRedactor()
    payload = {
        "password": "my-secret-password",
        "messages": [
            {
                "role": "user",
                "content": (
                    "Email alice@example.com or call 555-123-4567, SSN 123-45-6789, "
                    "AWS AKIAIOSFODNN7EXAMPLE"
                ),
            }
        ],
    }
    clean, count = redactor.redact_value(payload)
    assert count >= 5
    assert clean["password"] == "[REDACTED:KEY:PASSWORD]"
    msg = clean["messages"][0]["content"]
    assert "alice@example.com" not in msg
    assert "555-123-4567" not in msg
    assert "123-45-6789" not in msg
    assert "AKIAIOSFODNN7EXAMPLE" not in msg
    assert "[REDACTED:EMAIL]" in msg
    assert "[REDACTED:SSN]" in msg


def test_custom_pattern_and_disable_toggle() -> None:
    custom = SecretRedactor(
        RedactionConfig(redact_pii=False, custom_patterns={"INTERNAL_ID": r"\bEMP-\d{4}\b"})
    )
    txt, count = custom.redact_string("User alice@example.com is EMP-4242")
    assert count == 1
    assert "alice@example.com" in txt
    assert "[REDACTED:INTERNAL_ID]" in txt

    disabled = SecretRedactor(RedactionConfig(enabled=False))
    raw, zero = disabled.redact_value({"password": "raw"})
    assert zero == 0
    assert raw == {"password": "raw"}
