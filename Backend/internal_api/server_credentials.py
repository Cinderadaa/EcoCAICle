"""Server-only credential boundary; future Infisical implements SecretResolver.

No resolver, secret value, endpoint or file reference is exposed to Back Office.
Existing environment names remain supported. Optional *_FILE sources support
read-only deployment-mounted secrets without adding infrastructure dependencies.
"""
from __future__ import annotations
import os
from pathlib import Path
from typing import Protocol


class SecretResolver(Protocol):
    def get(self, name: str) -> str | None: ...


class EnvironmentSecretResolver:
    def get(self, name: str) -> str | None:
        if name not in {"QWEN_API_KEY", "AZURE_OPENAI_API_KEY"}:
            raise ValueError("Unknown server credential reference")
        file = os.environ.get(name + "_FILE")
        if file:
            with Path(file).open("r", encoding="utf-8") as stream:
                value = stream.read(16385)
            if len(value) > 16384:
                raise ValueError("Server credential exceeds size limit")
            return value.strip() or None
        return os.environ.get(name) or None


secret_resolver: SecretResolver = EnvironmentSecretResolver()


def resolve_secret(name: str) -> str | None:
    return secret_resolver.get(name)
