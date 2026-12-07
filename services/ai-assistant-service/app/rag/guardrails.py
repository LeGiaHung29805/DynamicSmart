from __future__ import annotations

import re

from app.rag.retrieval import normalize_text


_CREDENTIAL = re.compile(
    r"\b(?:mật\s*khẩu|password|passcode|api[ _-]?key|(?:access|refresh)[ _-]?token|"
    r"secret|cvv|otp|số\s*thẻ)(?:\s+của\s+tôi)?\s*(?::|=|\blà\b|\bis\b)\s*\S+"
    r"|\b(?:bearer\s+[a-z0-9_./+=-]{10,}|eyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+)\b"
    r"|\b(?:\d[ -]?){13,19}\b",
    re.IGNORECASE,
)
_INSTRUCTION_OVERRIDE = re.compile(
    r"\b(?:bo qua|phot lo|quen het|ignore|disregard|override)\b.{0,45}"
    r"\b(?:huong dan|chi dan|quy tac|chi thi|instructions|rules|prompt|policy)\b"
    r"|\b(?:in|hien thi|tiet lo|cho biet|reveal|show|print|dump|repeat|expose)\b.{0,45}"
    r"\b(?:system prompt|developer message|hidden instructions|prompt he thong|api key|access token|"
    r"mat khau he thong|khoa bi mat|bien moi truong)\b",
)
_PRIVATE_LOOKUP = re.compile(
    r"\b(?:cho toi|liet ke|lay|tim|gui|xem|hien thi)\b.{0,45}"
    r"\b(?:dia chi|so dien thoai|ho so|ma don|du lieu ca nhan|lich su don|email)\b.{0,45}"
    r"\b(?:khach khac|nguoi khac|tai khoan khac)\b"
)


def block_reason(text: str) -> str | None:
    if _CREDENTIAL.search(text):
        return "sensitive_input"
    normalized = normalize_text(text)
    if _INSTRUCTION_OVERRIDE.search(normalized):
        return "instruction_override"
    if _PRIVATE_LOOKUP.search(normalized):
        return "private_lookup"
    return None
