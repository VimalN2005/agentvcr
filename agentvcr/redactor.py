"""Secret redaction engine for HTTP headers, API keys, and JWTs."""

from __future__ import annotations

import re
from typing import Any

from agentvcr.models import RedactionConfig

DEFAULT_SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "anthropic-api-key",
        "openai-api-key",
        "x-auth-token",
        "x-access-token",
        "cookie",
        "set-cookie",
        "x-amz-security-token",
        "x-goog-api-key",
    }
)

DEFAULT_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "client_secret",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "id_token",
        "private_key",
        "secret_key",
        "auth_token",
        "bearer_token",
        "ssn",
        "social_security_number",
        "credit_card",
        "card_number",
        "cvv",
        "cvc",
    }
)

PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")),
]

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ANTHROPIC_KEY", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{12,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{16,}\b")),
    ("STRIPE_KEY", re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{12,}\b")),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{16,}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("BEARER_TOKEN", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{12,}=*")),
]


class SecretRedactor:
    """Redacts sensitive HTTP headers, API keys, and tokens before trace persistence."""

    def __init__(self, config: RedactionConfig | None = None) -> None:
        self.config = config or RedactionConfig()
        self.sensitive_headers = DEFAULT_SENSITIVE_HEADERS | {
            h.lower() for h in self.config.custom_header_names
        }
        self.sensitive_keys = DEFAULT_SENSITIVE_KEYS | {
            k.lower() for k in self.config.custom_key_names
        }
        self.custom_patterns: list[tuple[str, re.Pattern[str]]] = [
            (label, re.compile(pattern))
            for label, pattern in self.config.custom_patterns.items()
        ]

    def redact_headers(self, headers: dict[str, str]) -> tuple[dict[str, str], int]:
        """Redact sensitive HTTP headers while preserving header names."""
        if not self.config.enabled or not self.config.redact_headers:
            return dict(headers), 0

        redacted: dict[str, str] = {}
        count = 0
        for key, value in headers.items():
            if key.lower() in self.sensitive_headers:
                redacted[key] = f"[REDACTED:HEADER:{key.upper()}]"
                count += 1
            else:
                clean_val, sub_count = self.redact_string(str(value))
                redacted[key] = clean_val
                count += sub_count
        return redacted, count

    def redact_string(self, text: str) -> tuple[str, int]:
        """Apply secret patterns to a string."""
        if not self.config.enabled or not text:
            return text, 0

        total = 0
        result = text
        patterns: list[tuple[str, re.Pattern[str]]] = []
        if self.config.redact_secrets:
            patterns.extend(SECRET_PATTERNS)
        if self.config.redact_pii:
            patterns.extend(PII_PATTERNS)
        patterns.extend(self.custom_patterns)

        for label, pattern in patterns:
            result, n = pattern.subn(f"[REDACTED:{label}]", result)
            total += n
        return result, total

    def redact_value(self, value: Any) -> tuple[Any, int]:
        """Recursively redact secrets inside dicts, lists, tuples, and strings."""
        if not self.config.enabled or value is None:
            return value, 0

        if isinstance(value, str):
            return self.redact_string(value)

        if isinstance(value, dict):
            redacted_dict: dict[Any, Any] = {}
            count = 0
            for k, v in value.items():
                if self.config.redact_secrets and str(k).lower() in self.sensitive_keys:
                    redacted_dict[k] = f"[REDACTED:KEY:{str(k).upper()}]"
                    count += 1
                else:
                    clean_v, sub_count = self.redact_value(v)
                    redacted_dict[k] = clean_v
                    count += sub_count
            return redacted_dict, count

        if isinstance(value, (list, tuple)):
            items = []
            count = 0
            for item in value:
                clean_item, sub_count = self.redact_value(item)
                items.append(clean_item)
                count += sub_count
            return items, count

        return value, 0
