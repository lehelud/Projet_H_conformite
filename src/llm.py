"""Passerelle UNIQUE vers le LLM.  ⚠️ Règle du jeu : tous les appels LLM passent par ce fichier,
avec le modèle fixé par l'organisation. Le jour J, REMPLACER ce fichier par celui du kit officiel
et adapter seulement l'adaptateur `chat()` ci-dessous si sa signature diffère.

Backends supportés (variable LLM_BACKEND) :
  - "openai"    : toute API compatible OpenAI (OpenAI, Azure via passerelle, Mistral, vLLM, Ollama, LiteLLM, Albert...)
  - "anthropic" : API Anthropic native
  - "mock"      : aucun appel réseau (tests / CI) — renvoie une abstention
Format interne des messages et des outils : celui d'OpenAI (role/content/tool_calls, tools=[{"type":"function",...}]).
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field

BACKEND = os.getenv("LLM_BACKEND", "openai")
if BACKEND == "openai" and not (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or os.getenv("LLM_BASE_URL")):
    BACKEND = "mock"  # aucune clé : on bascule en mock plutôt que de planter (l'UI l'affiche)
MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0"))
MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "1500"))


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens


_local = threading.local()


def usage() -> Usage:
    if not hasattr(_local, "u"):
        _local.u = Usage()
    return _local.u


def reset_usage() -> None:
    _local.u = Usage()


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[dict] = field(default_factory=list)  # [{"id","name","arguments"(dict)}]
    raw: object = None


# ----------------------------------------------------------------------------- backends
_clients: dict[str, object] = {}


def _openai(messages, tools):
    from openai import OpenAI

    cli = _clients.setdefault("openai", OpenAI(base_url=os.getenv("LLM_BASE_URL") or None, api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")))
    kw = {"model": MODEL, "messages": messages, "temperature": TEMPERATURE, "max_tokens": MAX_TOKENS}
    if tools:
        kw["tools"] = tools
    r = cli.chat.completions.create(**kw)
    m = r.choices[0].message
    calls = [{"id": c.id, "name": c.function.name, "arguments": _loads(c.function.arguments)} for c in (m.tool_calls or [])]
    if r.usage:
        usage().prompt_tokens += r.usage.prompt_tokens or 0
        usage().completion_tokens += r.usage.completion_tokens or 0
    return LLMResponse(m.content, calls, r)


def _anthropic(messages, tools):
    import anthropic

    cli = _clients.setdefault("anthropic", anthropic.Anthropic(api_key=os.getenv("LLM_API_KEY") or os.getenv("ANTHROPIC_API_KEY")))
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    conv = []
    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "tool":
            conv.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            blocks = ([{"type": "text", "text": m["content"]}] if m.get("content") else []) + [
                {"type": "tool_use", "id": c["id"], "name": c["function"]["name"], "input": _loads(c["function"]["arguments"])} for c in m["tool_calls"]]
            conv.append({"role": "assistant", "content": blocks})
        else:
            conv.append({"role": m["role"], "content": m["content"]})
    # fusion des messages user consécutifs (tool_results multiples)
    merged = []
    for m in conv:
        if merged and merged[-1]["role"] == m["role"] == "user" and isinstance(m["content"], list) and isinstance(merged[-1]["content"], list):
            merged[-1]["content"] += m["content"]
        else:
            merged.append(m)
    kw = {"model": MODEL, "system": system, "messages": merged, "max_tokens": MAX_TOKENS, "temperature": TEMPERATURE}
    if tools:
        kw["tools"] = [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]} for t in tools]
    r = cli.messages.create(**kw)
    text = "".join(b.text for b in r.content if b.type == "text") or None
    calls = [{"id": b.id, "name": b.name, "arguments": b.input} for b in r.content if b.type == "tool_use"]
    usage().prompt_tokens += r.usage.input_tokens
    usage().completion_tokens += r.usage.output_tokens
    return LLMResponse(text, calls, r)


def _mock(messages, tools):
    return LLMResponse("Mode mock : aucun LLM configuré.\nRéponse courte: Je ne sais pas")


def _loads(s):
    if isinstance(s, dict):
        return s
    try:
        return json.loads(s or "{}")
    except json.JSONDecodeError:
        return {"_raw": s}


def chat(messages: list[dict], tools: list[dict] | None = None) -> LLMResponse:
    """Point d'entrée unique. Comptabilise appels, tokens et temps (critères de départage)."""
    t0 = time.time()
    fn = {"openai": _openai, "anthropic": _anthropic, "mock": _mock}[BACKEND]
    try:
        return fn(messages, tools)
    finally:
        usage().calls += 1
        usage().seconds += time.time() - t0
