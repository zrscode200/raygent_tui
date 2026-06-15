from __future__ import annotations


SAFE_TOKEN_COUNTER_KEYS = frozenset(
    {
        "token_budget",
        "token_count",
        "tokens_used",
    }
)

UNSAFE_METADATA_KEYS = frozenset(
    {
        "api_key",
        "body",
        "content",
        "credential",
        "credentials",
        "input",
        "output",
        "password",
        "payload",
        "private_key",
        "prompt",
        "raw",
        "raw_payload",
        "request",
        "response",
        "secret",
        "secrets",
        "token",
        "tool_args",
        "tool_input",
    }
)

UNSAFE_METADATA_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "password",
    "payload",
    "private_key",
    "prompt",
    "secret",
)


def is_unsafe_metadata_key(
    key: str,
    *,
    allow_token_counters: bool = True,
) -> bool:
    lowered = key.lower()
    if lowered in UNSAFE_METADATA_KEYS:
        return True
    if "token" in lowered and (
        not allow_token_counters or lowered not in SAFE_TOKEN_COUNTER_KEYS
    ):
        return True
    if lowered.startswith("raw_"):
        return True
    return any(part in lowered for part in UNSAFE_METADATA_KEY_PARTS)
