"""Language model calls that return JSON matching a schema.

Providers: Anthropic (default when ANTHROPIC_API_KEY is set), OpenAI, a local
Ollama model, and a fixture provider used by tests and the self test.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .config import get_settings, secret

log = logging.getLogger("arxclips.llm")

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMRefusal(LLMError):
    pass


class LLMUnavailable(LLMError):
    pass


class Provider:
    name = "base"
    model = ""

    def complete(self, system: str, user: str, schema: Dict[str, Any], schema_name: str) -> str:
        raise NotImplementedError


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, model: str, effort: str = "high"):
        import anthropic

        key = secret("ANTHROPIC_API_KEY")
        if not key:
            raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
        self.model = model
        self.effort = effort
        self._client = anthropic.Anthropic(api_key=key, max_retries=4, timeout=600)

    def complete(self, system: str, user: str, schema: Dict[str, Any], schema_name: str) -> str:
        with self._client.messages.stream(
            model=self.model,
            max_tokens=64000,
            system=system,
            messages=[{"role": "user", "content": user}],
            thinking={"type": "adaptive"},
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        ) as stream:
            message = stream.get_final_message()
        if message.stop_reason == "refusal":
            raise LLMRefusal("The model declined this request.")
        if message.stop_reason == "max_tokens":
            raise LLMError("The model ran out of output room.")
        text = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
        if not text:
            raise LLMError("The model returned no text.")
        return text


class OpenAIProvider(Provider):
    name = "openai"

    def __init__(self, model: str):
        import openai

        key = secret("OPENAI_API_KEY")
        if not key:
            raise LLMUnavailable("OPENAI_API_KEY is not set")
        self.model = model
        self._client = openai.OpenAI(api_key=key, max_retries=4, timeout=600)

    def complete(self, system: str, user: str, schema: Dict[str, Any], schema_name: str) -> str:
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            },
        )
        choice = resp.choices[0]
        refusal = getattr(choice.message, "refusal", None)
        if refusal:
            raise LLMRefusal(str(refusal))
        return choice.message.content or ""


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, model: str, url: str):
        self.model = model
        self.url = url.rstrip("/")
        try:
            r = httpx.get(f"{self.url}/api/tags", timeout=3)
            r.raise_for_status()
        except Exception as exc:
            raise LLMUnavailable(f"Ollama is not running at {self.url} ({exc})")

    def complete(self, system: str, user: str, schema: Dict[str, Any], schema_name: str) -> str:
        r = httpx.post(
            f"{self.url}/api/chat",
            json={
                "model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "format": schema,
                "stream": False,
                "options": {"temperature": 0.2, "num_ctx": 32768},
            },
            timeout=1800,
        )
        r.raise_for_status()
        return (r.json().get("message") or {}).get("content", "")


class FixtureProvider(Provider):
    """Returns canned answers from a JSON file keyed by schema name."""

    name = "fixture"

    def __init__(self, path: Path):
        self.model = Path(path).name
        self._data = json.loads(Path(path).read_text(encoding="utf-8"))

    def complete(self, system: str, user: str, schema: Dict[str, Any], schema_name: str) -> str:
        if schema_name not in self._data:
            raise LLMUnavailable(f"fixture has no answer for {schema_name}")
        return json.dumps(self._data[schema_name])


_fixture_override: Optional[Path] = None


def use_fixture(path: Optional[Path]) -> None:
    """Tests and the self test can pin the fixture provider."""
    global _fixture_override
    _fixture_override = Path(path) if path else None


def get_provider() -> Optional[Provider]:
    """Pick the provider from settings; None means rules-only mode."""
    if _fixture_override is not None:
        return FixtureProvider(_fixture_override)
    fixture_env = os.environ.get("ARXCLIPS_LLM_FIXTURE")
    if fixture_env:
        return FixtureProvider(Path(fixture_env))
    s = get_settings()
    choice = (s["llm_provider"] or "auto").lower()
    order = [choice] if choice != "auto" else ["anthropic", "openai", "ollama"]
    errors = []
    for name in order:
        try:
            if name == "anthropic":
                return AnthropicProvider(s["anthropic_model"], s["anthropic_effort"])
            if name == "openai":
                return OpenAIProvider(s["openai_model"])
            if name == "ollama":
                return OllamaProvider(s["ollama_model"], s["ollama_url"])
            if name in ("none", "off", "rules"):
                return None
        except LLMUnavailable as exc:
            errors.append(str(exc))
        except ImportError as exc:
            errors.append(f"{name}: {exc}")
    log.warning("No language model available (%s); using rules only.", "; ".join(errors))
    return None


def strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    start = t.find("{")
    end = t.rfind("}")
    if start > 0 or (end != -1 and end < len(t) - 1):
        if start != -1 and end != -1:
            t = t[start : end + 1]
    return t


def call_structured(
    provider: Provider,
    system: str,
    user: str,
    model_cls: Type[T],
    schema: Dict[str, Any],
    schema_name: str,
    validate: Optional[Callable[[T], None]] = None,
    attempts: int = 2,
) -> T:
    """Ask for JSON, parse it with pydantic, retry once with the error."""
    last_error = ""
    prompt = user
    for attempt in range(attempts):
        raw = provider.complete(system, prompt, schema, schema_name)
        try:
            parsed = model_cls.model_validate_json(strip_fences(raw))
            if validate:
                validate(parsed)
            return parsed
        except (ValidationError, ValueError) as exc:
            last_error = str(exc)[:1500]
            log.warning("%s output invalid (attempt %d): %s", schema_name, attempt + 1, last_error)
            prompt = (
                user
                + "\n\nYour previous answer was rejected for this reason:\n"
                + last_error
                + "\nReturn corrected JSON only."
            )
    raise LLMError(f"{schema_name}: invalid output after {attempts} tries: {last_error}")
