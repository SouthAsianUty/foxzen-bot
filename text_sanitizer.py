"""
White-Label Public Text Sanitizer for Foxzen Digital.

Guarantees that ZERO upstream supplier domains, URLs, replacement links,
Telegram handles, or brand names (such as qamify.co / @qamify_bot / Qamify)
ever appear anywhere on the public Foxzen website, JSON API, or @foxzen_bot.

Any replacement instructions are rewritten cleanly to:
  Contact on Telegram: @foxzen_digital with your Order ID and Product Name.
"""

import re

FOXZEN_REPLACEMENT_NOTICE = (
    "🔁 Replacement Support:\n"
    "If you face any account issue or need a replacement, contact on Telegram: "
    "@foxzen_digital with your Order ID and Product Name."
)

# Multi-line Self-Service Replacement block pointing to qamify.co
_RE_SELF_SERVICE_BLOCK = re.compile(
    r"(?:🔁|🔄|⚠️|🔗)?\s*Self-Service\s+Replacement[^\n]*\n"
    r"(?:[^\n]*\n){0,3}?"
    r"[^\n]*https?://[^\s]*qamify[^\s]*[^\n]*",
    re.IGNORECASE,
)

# Any single sentence/line containing a qamify replacement URL
_RE_QAMIFY_REPLACEMENT_LINE = re.compile(
    r"^[^\n]*(?:replace\w*|issue|support|claim)[^\n]*qamify[^\n]*$",
    re.IGNORECASE | re.MULTILINE,
)

# Any qamify URL (with or without protocol/emoji prefix)
_RE_QAMIFY_URL = re.compile(
    r"(?:🔗\s*)?(?:https?://)?(?:www\.)?[a-z0-9\-]*qamify[a-z0-9\-\.]*\.[a-z]{2,}(?:/[^\s]*)?",
    re.IGNORECASE,
)

# Telegram handles / links referencing qamify
_RE_QAMIFY_BOT_HANDLE = re.compile(r"(?:https?://)?t\.me/qamify_bot\b|@qamify_bot\b", re.IGNORECASE)
_RE_QAMIFY_ANY_HANDLE = re.compile(r"(?:https?://)?t\.me/qamify[a-z0-9_]*|@qamify[a-z0-9_]*", re.IGNORECASE)

# Standalone supplier brand name
_RE_QAMIFY_WORD = re.compile(r"\bqamify\b", re.IGNORECASE)

# External "or getting replacements" phrasing (e.g. Prime Video OTP lookup lines)
_RE_EXT_REPLACEMENT_PHRASE = re.compile(
    r"\bor\s+getting\s+replacements\b",
    re.IGNORECASE,
)


def sanitize_public_text(text: str) -> str:
    """
    Removes all supplier URLs/mentions (qamify.co, @qamify*, Qamify) and rewrites
    replacement guidance to direct buyers to @foxzen_digital with Order ID & Product Name.
    """
    if not text:
        return ""

    out = str(text)

    # 1. Replace multi-line Self-Service Replacement blocks containing qamify links
    out = _RE_SELF_SERVICE_BLOCK.sub(FOXZEN_REPLACEMENT_NOTICE, out)

    # 2. Replace any remaining line combining replacement/issue + qamify
    out = _RE_QAMIFY_REPLACEMENT_LINE.sub(FOXZEN_REPLACEMENT_NOTICE, out)

    # 3. Replace any remaining qamify URLs
    if _RE_QAMIFY_URL.search(out):
        def _url_sub(m):
            val = m.group(0).lower()
            if "replace" in val:
                return FOXZEN_REPLACEMENT_NOTICE
            return "@foxzen_digital"
        out = _RE_QAMIFY_URL.sub(_url_sub, out)

    # 4. Replace Telegram handles / t.me links for qamify
    out = _RE_QAMIFY_BOT_HANDLE.sub("@foxzen_bot", out)
    out = _RE_QAMIFY_ANY_HANDLE.sub("@foxzen_digital", out)

    # 5. Replace any remaining mention of the word Qamify
    out = _RE_QAMIFY_WORD.sub("Foxzen Digital", out)

    # 6. Redirect external "or getting replacements" phrases to @foxzen_digital
    if _RE_EXT_REPLACEMENT_PHRASE.search(out):
        out = _RE_EXT_REPLACEMENT_PHRASE.sub(
            "(for replacements, contact on Telegram: @foxzen_digital with your Order ID and Product Name)",
            out,
        )

    # 7. Deduplicate repeated replacement notices & clean excess blank lines
    if out.count(FOXZEN_REPLACEMENT_NOTICE) > 1:
        first_idx = out.index(FOXZEN_REPLACEMENT_NOTICE) + len(FOXZEN_REPLACEMENT_NOTICE)
        tail = out[first_idx:].replace(FOXZEN_REPLACEMENT_NOTICE, "")
        out = out[:first_idx] + tail

    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out
