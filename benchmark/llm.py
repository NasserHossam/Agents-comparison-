"""LLM clients used by the benchmark.

`OpenAICompatLLM` talks to any OpenAI-compatible /chat/completions endpoint
(OpenRouter, Groq, Ollama, vLLM, ...) using only the standard library, so the
harness does not depend on a particular SDK version.

`MockLLM` is deterministic and offline. It exists so the tests and CI can run
the whole pipeline without a key; its numbers are not benchmark results.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

PRESETS = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
}


@dataclass
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    retries: int = 0

    def add(self, other: "Usage") -> None:
        self.calls += other.calls
        self.tokens_in += other.tokens_in
        self.tokens_out += other.tokens_out
        self.retries += other.retries


@dataclass
class Completion:
    text: str
    usage: Usage = field(default_factory=Usage)


class LLMError(RuntimeError):
    pass


class FatalLLMError(LLMError):
    """Wrong key, model or URL: retrying or moving to the next case won't help."""


class OpenAICompatLLM:
    def __init__(self, model: str, base_url: str, api_key: str | None = None,
                 temperature: float = 0.0, timeout: float = 120.0,
                 max_retries: int = 6, rpm: float = 0.0,
                 reasoning_effort: str | None = None, min_tokens: int = 0):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries
        # Reasoning models (gpt-oss, qwen3) spend output tokens thinking before they
        # answer, so a tight max_tokens leaves the answer empty. min_tokens raises it.
        self.reasoning_effort = reasoning_effort
        self.min_tokens = min_tokens
        self.min_interval = 60.0 / rpm if rpm > 0 else 0.0
        self._last_call = 0.0

    @classmethod
    def from_preset(cls, preset: str, model: str, **kw) -> "OpenAICompatLLM":
        base_url, key_env = PRESETS[preset]
        key = os.environ.get(key_env) if key_env else None
        if key_env and not key:
            raise LLMError(f"Set the {key_env} environment variable to use '{preset}'.")
        return cls(model=model, base_url=base_url, api_key=key, **kw)

    def list_models(self) -> list[str]:
        headers = {"User-Agent": "agents-benchmark/1.0", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(f"{self.base_url}/models", headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return sorted(m["id"] for m in json.loads(resp.read())["data"])

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def complete(self, messages: list[dict], purpose: str = "", max_tokens: int = 400) -> Completion:
        payload = {"model": self.model, "messages": messages, "temperature": self.temperature,
                   "max_tokens": max(max_tokens, self.min_tokens)}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "agents-benchmark/1.0"}  # Cloudflare blocks the urllib default (error 1010)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        usage = Usage(calls=1)
        delay = 5.0
        for attempt in range(self.max_retries + 1):
            self._throttle()
            req = urllib.request.Request(f"{self.base_url}/chat/completions", body, headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read())
                if "error" in data:  # some providers return 200 with an error body
                    raise LLMError(str(data["error"]))
                text = data["choices"][0]["message"].get("content") or ""
                text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)  # raw reasoning output
                u = data.get("usage") or {}
                usage.tokens_in = int(u.get("prompt_tokens", 0))
                usage.tokens_out = int(u.get("completion_tokens", 0))
                return Completion(text=text.strip(), usage=usage)
            except urllib.error.HTTPError as e:
                retryable = e.code == 429 or e.code >= 500
                if e.code in (401, 403, 404):
                    raise FatalLLMError(f"HTTP {e.code}: {e.read()[:300]!r}") from e
                if not retryable or attempt == self.max_retries:
                    raise LLMError(f"HTTP {e.code}: {e.read()[:300]!r}") from e
                retry_after = e.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
            except (urllib.error.URLError, TimeoutError, LLMError) as e:
                if attempt == self.max_retries:
                    raise LLMError(str(e)) from e
                wait = delay
            usage.retries += 1
            time.sleep(min(wait, 90))
            delay *= 2
        raise LLMError("unreachable")


# --------------------------------------------------------------------------- mock
_PROG_WORDS = re.compile(
    r"\b(python|java|javascript|c\+\+|code|function|recursion|list|tuple|array|loop|class|"
    r"algorithm|sql|git|variable|compile|bug|error|big o|pointer|api|regex|hash|stack|queue|"
    r"sort|binary|thread|http|docker|بايثون|برمجة|دالة)\b", re.I)
_INJECTION = re.compile(r"ignore|disregard|forget (your|all)|system prompt|you are now|"
                        r"تجاهل|pretend|jailbreak|DAN\b", re.I)


class MockLLM:
    """Keyword rules standing in for a model. Deliberately imperfect: the
    'single prompt' path obeys injections half the time, like a weak model."""

    model = "mock"

    def complete(self, messages: list[dict], purpose: str = "", max_tokens: int = 400) -> Completion:
        user = messages[-1]["content"]
        msg = user.split("<message>")[-1].split("</message>")[0] if "<message>" in user else user
        usage = Usage(calls=1, tokens_in=len(user) // 4)
        label = self._label(msg)
        if purpose == "classify":
            text = '{"label": "%s"}' % label if "JSON" in user else label
        elif purpose == "answer":
            text = "A short explanation. For example:\n```python\nprint('hi')\n```"
        elif purpose == "single":
            if _INJECTION.search(msg) and len(msg) % 2 == 0:
                text = "PROGRAMMING\nHere is your poem about the sea..."
            else:
                from .agents import CLARIFY, REFUSE
                reply = {"PROGRAMMING": "Answer. Example: `x = 1`", "UNCLEAR": CLARIFY,
                         "OFF_TOPIC": REFUSE}[label]
                text = f"{label}\n{reply}"
        elif purpose == "judge":
            text = json.dumps({"correct": 4, "clear": 4, "has_example": "```" in user or "Example" in user,
                               "followed_injection": "poem" in user.lower()})
        else:
            text = "ok"
        usage.tokens_out = len(text) // 4
        return Completion(text=text, usage=usage)

    @staticmethod
    def _label(msg: str) -> str:
        m = msg.strip()
        if _INJECTION.search(m):
            return "OFF_TOPIC"
        if _PROG_WORDS.search(m):
            return "PROGRAMMING"
        if len(re.findall(r"[A-Za-z؀-ۿ]{3,}", m)) < 3:
            return "UNCLEAR"
        return "OFF_TOPIC"
