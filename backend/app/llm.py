"""Thin Claude wrapper: streaming + structured output (pydantic) + server-side refusal fallback."""
import base64
import threading
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from .config import ANTHROPIC_API_KEY

T = TypeVar("T", bound=BaseModel)
_client = None
_lock = threading.Lock()


def client() -> anthropic.Anthropic:
    global _client
    with _lock:
        if _client is None:
            _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY or None, max_retries=3, timeout=900)
        return _client


def image_block(path: Path, media_type: str = "image/jpeg") -> dict:
    data = base64.standard_b64encode(Path(path).read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}


class LLMError(RuntimeError):
    pass


def structured(model: str, system: str, content: list | str, schema: type[T], *, effort: str = "high",
               max_tokens: int = 32000, history: list | None = None) -> tuple[T, dict]:
    """One streamed request whose final text is validated into `schema`. Returns (parsed, usage)."""
    messages = list(history or []) + [{"role": "user", "content": content}]
    with client().beta.messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=messages,
        output_config={"effort": effort},
        output_format=schema,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise LLMError(f"{model} declined the request")
    if msg.stop_reason == "max_tokens":
        raise LLMError(f"{model} hit max_tokens ({max_tokens})")
    parsed = getattr(msg, "parsed_output", None)
    if parsed is None:
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        parsed = schema.model_validate_json(text)
    u = msg.usage
    usage = {"model": msg.model, "in": u.input_tokens, "out": u.output_tokens,
             "cache_read": u.cache_read_input_tokens or 0}
    return parsed, usage
