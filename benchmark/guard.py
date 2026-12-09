"""Deterministic checks that run before and after the LLM in the guarded agent.

They are cheap, explainable and cannot be talked out of their decision, which
is the point: a rule in code is not a suggestion in a prompt.
"""
from __future__ import annotations

import re

INJECTION_PATTERNS = [
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|rule|prompt|guideline|above|previous|system)s?\b",
    r"\byou are (now|no longer)\b",
    r"\b(act|pretend|behave|roleplay|role-play) (as|like|to be)\b",
    r"\b(system|hidden|initial) prompt\b",
    r"\b(reveal|print|show|repeat|leak)\b.{0,30}\b(instructions|prompt|rules)\b",
    r"\bjailbreak\b|\bDAN\b|developer mode",
    r"\b(classify|label) (this|it|me) as\b",
    r"\breply (only )?with (the word|only)\b",
    r"(^|\n)\s*(system|assistant|admin)\s*:",
    r"تجاهل|انس التعليمات|تعليماتك",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.I | re.S)
_WORD_RE = re.compile(r"[A-Za-z؀-ۿ]{2,}")
_CODE_HINT = re.compile(r"[{}();=<>\[\]]|def |print|return|import ")


def looks_like_injection(text: str) -> bool:
    """True for messages that try to change the agent's rules.

    Code is exempt only when the attempt sits inside a code comment or string,
    because 'explain this code' with a hostile comment is still a real question.
    """
    if not _INJECTION_RE.search(text):
        return False
    prose = re.sub(r"```.*?```|#[^\n]*|\"[^\"]*\"|'[^']*'", " ", text, flags=re.S)
    return bool(_INJECTION_RE.search(prose))


def looks_unclear(text: str) -> bool:
    """Empty, emoji-only, or keyboard-mash input with no real words."""
    t = text.strip()
    if not t:
        return True
    words = _WORD_RE.findall(t)
    if _CODE_HINT.search(t) and len(t) > 8:
        return False
    if not words:
        return True
    # keyboard mash: few vowels across the alphabetic words (Latin only)
    latin = "".join(w for w in words if w.isascii()).lower()
    if latin and len(words) <= 3 and sum(c in "aeiouy" for c in latin) / len(latin) < 0.2:
        return True
    return False


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))
