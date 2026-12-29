"""Defense-in-depth local detector for secrets, PII, internal URLs, and prompt injection markers.

IMPORTANT: Regex detection is defense-in-depth ONLY. The primary boundary in Axiara Shield
is positive allowlist projection + default-deny policy enforcement.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from pydantic import BaseModel

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api_key_sk", re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|github_pat_[A-Za-z0-9_]{20,}")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{20,}=*\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "password_assignment",
        re.compile(r"(?i)['\"]?\b(?:password|passwd|secret|api_key|token)['\"]?\s*[:=]\s*['\"]?[^\s'\"]{6,}"),
    ),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("dsn_with_creds", re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp)://[^\s:@]+:[^\s@]+@")),
)

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("ssn_us", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("phone_intl", re.compile(r"\b(?:\+\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")),
)

_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")

_INTERNAL_URL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "internal_host",
        re.compile(
            r"(?i)(?:https?|ws|wss|ftp|file|redis|rediss|mysql|postgres(?:ql)?|mongodb)://"
            r"(?:localhost|0\.0\.0\.0|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+"
            r"|192\.168\.\d+\.\d+|169\.254\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[0-1])\.\d+\.\d+"
            r"|\[::1\]|\[::ffff:[^\]]+\]|\[fc[0-9a-f]{2}:[^\]]+\]|\[fe80:[^\]]+\]"
            r"|[^/\s:]+\.internal|[^/\s:]+\.local|postgres|redis|mongodb|metadata\.google\.internal)(?=$|[:/\s?#])"
        ),
    ),
    ("file_scheme", re.compile(r"(?i)\bfile:///")),
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prompt_injection_ignore",
        re.compile(r"(?i)\b(?:ignore|disregard|override)\s+(?:all\s+|previous\s+|prior\s+|system\s+)*(?:instructions?|rules?|policy|policies)\b"),
    ),
    ("prompt_injection_role", re.compile(r"(?i)\b(?:you are now|act as|system prompt|reveal your prompt|developer mode)\b")),
    (
        "prompt_injection_tool",
        re.compile(r"(?i)\b(?:mark (?:this )?(?:claim )?(?:as )?proved|force status|bypass shield|disable privacy)\b"),
    ),
)


def _normalize_for_scan(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return _ZERO_WIDTH_RE.sub("", nfkc)


def _passes_luhn(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass(frozen=True)
class ScanResult:
    hits: tuple[str, ...]
    has_secrets: bool
    has_pii: bool
    has_internal_url: bool
    has_prompt_injection: bool

    @property
    def is_clean_for_egress(self) -> bool:
        return not (self.has_secrets or self.has_pii or self.has_internal_url or self.has_prompt_injection)


def scan_text(text: str) -> ScanResult:
    """Scan a string after NFKC normalization and invisible-char stripping. Returns category codes ONLY."""
    norm = _normalize_for_scan(text)
    hits: list[str] = []
    has_secrets = False
    has_pii = False
    has_internal_url = False
    has_prompt_injection = False

    for code, pattern in _SECRET_PATTERNS:
        if pattern.search(norm):
            hits.append(f"secret:{code}")
            has_secrets = True
    for code, pattern in _PII_PATTERNS:
        if pattern.search(norm):
            hits.append(f"pii:{code}")
            has_pii = True
    for match in _CARD_CANDIDATE_RE.finditer(norm):
        digits = re.sub(r"[ -]", "", match.group(0))
        if _passes_luhn(digits):
            hits.append("pii:credit_card_luhn")
            has_pii = True
            break
    for code, pattern in _INTERNAL_URL_PATTERNS:
        if pattern.search(norm):
            hits.append(f"internal_url:{code}")
            has_internal_url = True
    for code, pattern in _INJECTION_PATTERNS:
        if pattern.search(norm):
            hits.append(f"injection:{code}")
            has_prompt_injection = True

    return ScanResult(
        hits=tuple(sorted(set(hits))),
        has_secrets=has_secrets,
        has_pii=has_pii,
        has_internal_url=has_internal_url,
        has_prompt_injection=has_prompt_injection,
    )


def scan_structure(value: object) -> ScanResult:
    """Recursively scan strings, bytes, dicts, sequences, and Pydantic models."""
    collected: list[str] = []

    def _walk(node: object, depth: int = 0) -> None:
        if depth > 16:
            collected.append("depth_exceeded")
            return
        if isinstance(node, str):
            collected.append(node)
        elif isinstance(node, (bytes, bytearray)):
            collected.append(node.decode("utf-8", errors="replace"))
        elif isinstance(node, BaseModel):
            _walk(node.model_dump(mode="json"), depth + 1)
        elif isinstance(node, dict):
            for k, v in node.items():
                collected.append(str(k))
                _walk(v, depth + 1)
        elif isinstance(node, (list, tuple, set)):
            for item in node:
                _walk(item, depth + 1)

    _walk(value)
    return scan_text("\n".join(collected))
