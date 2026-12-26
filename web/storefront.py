"""
Presentation helpers for the public Foxzen Digital Storefront (Qamify-style UI).
Classifies live database products into clean visual categories, crisp brand logos,
warranty/type labels, and live ticker items without exposing any supplier secrets.
"""

import re
from typing import Dict, List, Optional, Tuple
from bot.keyboards import detect_product_brand, clean_product_instructions

# Qamify-inspired visual category definitions
STORE_CATEGORIES = [
    {"slug": "ai", "label": "AI Tools", "short": "AI tools", "color": "#7C3AED", "bg": "#F5F3FF", "border": "#DDD6FE", "icon": "fa-wand-magic-sparkles"},
    {"slug": "design", "label": "Design & Video", "short": "Design & video", "color": "#DB2777", "bg": "#FDF2F8", "border": "#FBCFE8", "icon": "fa-palette"},
    {"slug": "productivity", "label": "Productivity", "short": "Productivity", "color": "#2563EB", "bg": "#EFF6FF", "border": "#BFDBFE", "icon": "fa-briefcase"},
    {"slug": "streaming", "label": "Streaming", "short": "Streaming", "color": "#EA580C", "bg": "#FFF7ED", "border": "#FED7AA", "icon": "fa-play"},
    {"slug": "vpn", "label": "VPN & Security", "short": "VPN & security", "color": "#059669", "bg": "#ECFDF5", "border": "#A7F3D0", "icon": "fa-shield-halved"},
]

CATEGORY_BY_SLUG = {c["slug"]: c for c in STORE_CATEGORIES}

# Brand visual mapping:
# slug -> (monogram, tile_bg, tile_fg, category_slug, icon_url)
# icon_url uses crisp official brand SVGs (SimpleIcons / reliable CDNs) with automatic monogram fallback
BRAND_VISUALS: Dict[str, Tuple[str, str, str, str, str]] = {
    "chatgpt": ("GPT", "#ECFDF5", "#047857", "ai", "https://cdn.simpleicons.org/openai/10A37F"),
    "claude": ("CL", "#FFF7ED", "#C2410C", "ai", "https://cdn.simpleicons.org/anthropic/D97757"),
    "codex": ("CDX", "#EEF2FF", "#4338CA", "ai", "https://cdn.simpleicons.org/openai/4F46E5"),
    "muse": ("MS", "#F5F3FF", "#6D28D9", "ai", "https://cdn.simpleicons.org/sparkles/7C3AED"),
    "gemini": ("GM", "#EFF6FF", "#1D4ED8", "ai", "https://cdn.simpleicons.org/googlegemini/4285F4"),
    "grok": ("GK", "#F1F5F9", "#0F172A", "ai", "https://cdn.simpleicons.org/x/0F172A"),
    "lovable": ("LV", "#FDF4FF", "#A21CAF", "ai", "https://cdn.simpleicons.org/heart/DB2777"),
    "cursor": ("CR", "#F0F9FF", "#0369A1", "ai", "https://cdn.simpleicons.org/cursor/0F172A"),
    "perplexity": ("PX", "#ECFEFF", "#0E7490", "ai", "https://cdn.simpleicons.org/perplexity/1FB8CD"),
    "midjourney": ("MJ", "#F5F3FF", "#5B21B6", "design", "https://cdn.simpleicons.org/midjourney/5B21B6"),
    "heygen": ("HG", "#EEF2FF", "#4338CA", "design", "https://cdn.simpleicons.org/video/4F46E5"),
    "kling": ("KL", "#F0FDFA", "#0F766E", "design", "https://cdn.simpleicons.org/film/0F766E"),
    "capcut": ("CC", "#F1F5F9", "#0F172A", "design", "https://cdn.simpleicons.org/capcut/0F172A"),
    "canva": ("CV", "#ECFEFF", "#0E7490", "design", "https://cdn.simpleicons.org/canva/00C4CC"),
    "adobe": ("AB", "#FFF1F2", "#BE123C", "design", "https://cdn.simpleicons.org/adobecreativecloud/DA1F26"),
    "figma": ("FG", "#FDF2F8", "#BE185D", "design", "https://cdn.simpleicons.org/figma/F24E1E"),
    "photoroom": ("PR", "#FAF5FF", "#7E22CE", "design", "https://cdn.simpleicons.org/camera/7E22CE"),
    "prime": ("PV", "#E0F2FE", "#0369A1", "streaming", "https://cdn.simpleicons.org/primevideo/00A8E1"),
    "netflix": ("NF", "#FEF2F2", "#B91C1C", "streaming", "https://cdn.simpleicons.org/netflix/E50914"),
    "spotify": ("SP", "#ECFDF5", "#15803D", "streaming", "https://cdn.simpleicons.org/spotify/1DB954"),
    "youtube": ("YT", "#FEF2F2", "#DC2626", "streaming", "https://cdn.simpleicons.org/youtube/FF0000"),
    "crunchyroll": ("CR", "#FFF7ED", "#EA580C", "streaming", "https://cdn.simpleicons.org/crunchyroll/F47521"),
    "apple_music": ("AM", "#FFF1F2", "#E11D48", "streaming", "https://cdn.simpleicons.org/applemusic/FA243C"),
    "pocketfm": ("PF", "#FFF7ED", "#C2410C", "streaming", "https://cdn.simpleicons.org/podcastaddict/EA580C"),
    "nordvpn": ("NV", "#EFF6FF", "#1D4ED8", "vpn", "https://cdn.simpleicons.org/nordvpn/4687FF"),
    "expressvpn": ("EV", "#FEF2F2", "#B91C1C", "vpn", "https://cdn.simpleicons.org/expressvpn/DA3940"),
    "surfshark": ("SS", "#F0FDFA", "#0F766E", "vpn", "https://cdn.simpleicons.org/surfshark/178BF1"),
    "proton": ("PT", "#EEF2FF", "#4F46E5", "vpn", "https://cdn.simpleicons.org/protonvpn/6D4AFF"),
    "autodesk": ("AD", "#ECFEFF", "#0E7490", "productivity", "https://cdn.simpleicons.org/autodesk/0696D7"),
    "notion": ("N", "#F8FAFC", "#0F172A", "productivity", "https://cdn.simpleicons.org/notion/0F172A"),
    "office": ("365", "#FFF7ED", "#C2410C", "productivity", "https://cdn.simpleicons.org/microsoftoffice/D83B01"),
    "linkedin": ("in", "#EFF6FF", "#1D4ED8", "productivity", "https://cdn.simpleicons.org/linkedin/0A66C2"),
    "jetbrains": ("JB", "#FDF2F8", "#A21CAF", "productivity", "https://cdn.simpleicons.org/jetbrains/0F172A"),
    "github": ("GH", "#F1F5F9", "#0F172A", "productivity", "https://cdn.simpleicons.org/github/181717"),
    "coursera": ("CS", "#EFF6FF", "#1D4ED8", "productivity", "https://cdn.simpleicons.org/coursera/0056D2"),
    "udemy": ("UD", "#F5F3FF", "#6D28D9", "productivity", "https://cdn.simpleicons.org/udemy/A435F0"),
    "duolingo": ("DL", "#ECFDF5", "#15803D", "productivity", "https://cdn.simpleicons.org/duolingo/58CC02"),
    "vidiq": ("VQ", "#EFF6FF", "#2563EB", "design", "https://cdn.simpleicons.org/youtube/2563EB"),
    "ilovepdf": ("PDF", "#FEF2F2", "#DC2626", "productivity", "https://cdn.simpleicons.org/adobeacrobatreader/EC1C24"),
    "outlook": ("ML", "#F0F9FF", "#0284C7", "productivity", "https://cdn.simpleicons.org/microsoftoutlook/0078D4"),
}

HERO_SHOWCASE_BRANDS = [
    {"slug": "chatgpt", "name": "ChatGPT Plus", "mono": "GPT", "bg": "#ECFDF5", "fg": "#047857", "glow": "rgba(16, 185, 129, 0.25)", "tag": "AI Tools", "icon_url": "https://cdn.simpleicons.org/openai/10A37F"},
    {"slug": "claude", "name": "Claude API", "mono": "CL", "bg": "#FFF7ED", "fg": "#C2410C", "glow": "rgba(217, 119, 87, 0.28)", "tag": "AI Tools", "icon_url": "https://cdn.simpleicons.org/anthropic/D97757"},
    {"slug": "gemini", "name": "Google Gemini", "mono": "GM", "bg": "#EFF6FF", "fg": "#1D4ED8", "glow": "rgba(66, 133, 244, 0.26)", "tag": "AI Tools", "icon_url": "https://cdn.simpleicons.org/googlegemini/4285F4"},
    {"slug": "capcut", "name": "CapCut Pro", "mono": "CC", "bg": "#F1F5F9", "fg": "#0F172A", "glow": "rgba(15, 23, 42, 0.16)", "tag": "Design & Video", "icon_url": "https://cdn.simpleicons.org/capcut/0F172A"},
    {"slug": "canva", "name": "Canva Pro", "mono": "CV", "bg": "#ECFEFF", "fg": "#0E7490", "glow": "rgba(0, 196, 204, 0.26)", "tag": "Design & Video", "icon_url": "https://cdn.simpleicons.org/canva/00C4CC"},
    {"slug": "prime", "name": "Prime Video", "mono": "PV", "bg": "#E0F2FE", "fg": "#0369A1", "glow": "rgba(0, 168, 225, 0.26)", "tag": "Streaming", "icon_url": "https://cdn.simpleicons.org/primevideo/00A8E1"},
    {"slug": "spotify", "name": "Spotify Premium", "mono": "SP", "bg": "#ECFDF5", "fg": "#15803D", "glow": "rgba(29, 185, 84, 0.25)", "tag": "Streaming", "icon_url": "https://cdn.simpleicons.org/spotify/1DB954"},
    {"slug": "cursor", "name": "Cursor Pro", "mono": "CR", "bg": "#F0F9FF", "fg": "#0369A1", "glow": "rgba(14, 165, 233, 0.24)", "tag": "AI Tools", "icon_url": "https://cdn.simpleicons.org/cursor/0F172A"},
    {"slug": "figma", "name": "Figma Pro", "mono": "FG", "bg": "#FDF2F8", "fg": "#BE185D", "glow": "rgba(242, 78, 30, 0.22)", "tag": "Design & Video", "icon_url": "https://cdn.simpleicons.org/figma/F24E1E"},
    {"slug": "linkedin", "name": "LinkedIn Premium", "mono": "in", "bg": "#EFF6FF", "fg": "#1D4ED8", "glow": "rgba(10, 102, 194, 0.25)", "tag": "Productivity", "icon_url": "https://cdn.simpleicons.org/linkedin/0A66C2"},
    {"slug": "notion", "name": "Notion Plus", "mono": "N", "bg": "#F8FAFC", "fg": "#0F172A", "glow": "rgba(15, 23, 42, 0.15)", "tag": "Productivity", "icon_url": "https://cdn.simpleicons.org/notion/0F172A"},
    {"slug": "nordvpn", "name": "NordVPN", "mono": "VPN", "bg": "#EFF6FF", "fg": "#1D4ED8", "glow": "rgba(70, 135, 255, 0.25)", "tag": "VPN & Security", "icon_url": "https://cdn.simpleicons.org/nordvpn/4687FF"},
]


def _strip_leading_emoji(text: str) -> str:
    cleaned = re.sub(r"^[^\w$€£₹]+", "", (text or "").strip())
    return cleaned.strip() or (text or "").strip()


def classify_store_category(product: dict, brand_slug: Optional[str]) -> dict:
    if brand_slug and brand_slug in BRAND_VISUALS:
        return CATEGORY_BY_SLUG[BRAND_VISUALS[brand_slug][3]]
    combined = f"{product.get('name') or ''} {product.get('category_name') or ''} {product.get('description') or ''}".lower()
    if any(k in combined for k in ("vpn", "proxy", "antivirus", "security", "nord", "surfshark", "proton")):
        return CATEGORY_BY_SLUG["vpn"]
    if any(k in combined for k in ("netflix", "spotify", "prime", "youtube", "crunchyroll", "hulu", "disney", "stream", "music", "pocketfm")):
        return CATEGORY_BY_SLUG["streaming"]
    if any(k in combined for k in ("capcut", "canva", "adobe", "figma", "video", "design", "edit", "photo", "kling", "heygen", "vidiq")):
        return CATEGORY_BY_SLUG["design"]
    if any(k in combined for k in ("gpt", "openai", "claude", "gemini", "grok", "codex", "cursor", "lovable", "muse", "ai", "perplexity")):
        return CATEGORY_BY_SLUG["ai"]
    return CATEGORY_BY_SLUG["productivity"]


def detect_warranty_short(p: dict) -> str:
    combined = f"{p.get('name') or ''}\n{p.get('description') or ''}\n{p.get('delivery_instructions') or ''}".lower()
    if re.search(r"\b(nw|no[\s\-]*warranty|non[\s\-]*warranty)\b", combined):
        return "No Warranty"
    m = re.search(r"(\d+\s*(?:day|days|d|month|months|m|year|years|hour|hours|hr|hrs))\s*(?:full\s*)?warranty", combined)
    if m:
        return m.group(1).strip().title()
    m2 = re.search(r"warranty\s*[:\-]?\s*(\d+\s*(?:day|days|month|months|year|years|hour|hours|hr|hrs))", combined)
    if m2:
        return m2.group(1).strip().title()
    if "lifetime" in combined:
        return "Lifetime"
    if "full warranty" in combined:
        return "Full Warranty"
    return "Standard"


def detect_type_short(p: dict) -> str:
    combined = f"{p.get('name') or ''} {p.get('description') or ''}".lower()
    if any(k in combined for k in ("api key", "api credit", "api balance", "claude api", "codex api", "openai api")):
        return "API Key / Credits"
    if any(k in combined for k in ("invite", "family plan", "own mail", "own account", "upgrade")):
        return "Invite / Upgrade"
    if any(k in combined for k in ("voucher", "redeem", "coupon", "gift card", "promo code")):
        return "Redeem Code"
    if any(k in combined for k in ("license", "serial", "activation key")):
        return "License Key"
    return "Ready Account"


def enrich_store_product(p: dict, sold_map: Optional[Dict[int, int]] = None) -> dict:
    """Returns a sanitized, UI-ready public product dictionary (zero supplier secrets)."""
    raw_name = str(p.get("name") or "Digital Product").strip()
    clean_name = _strip_leading_emoji(raw_name)
    slug, brand_title = detect_product_brand(raw_name)
    cat = classify_store_category(p, slug)

    if slug and slug in BRAND_VISUALS:
        mono, tile_bg, tile_fg, _, brand_icon_url = BRAND_VISUALS[slug]
    else:
        words = [w for w in re.findall(r"[A-Za-z0-9]+", clean_name) if w]
        mono = "".join(w[0] for w in words[:2]).upper() if words else "FX"
        tile_bg, tile_fg = cat["bg"], cat["color"]
        brand_icon_url = ""

    in_stock = int(p.get("in_stock") or 0)
    is_api = p.get("fulfillment_type") == "API"
    unlimited = is_api and in_stock >= 999
    if in_stock <= 0:
        stock_state = "out"
        stock_label = "Sold out"
    elif not unlimited and in_stock <= 5:
        stock_state = "low"
        stock_label = f"Only {in_stock} left"
    else:
        stock_state = "in"
        stock_label = "In stock"

    desc = (p.get("description") or "").strip()
    short_desc = desc.splitlines()[0].strip() if desc else f"Instant 24/7 digital delivery for {clean_name}."
    if len(short_desc) > 115:
        short_desc = short_desc[:112].rstrip() + "..."

    instr = clean_product_instructions(p.get("delivery_instructions"))
    img_url = (p.get("image_url") or "").strip()
    # Only expose web-safe URLs (/uploads/..., /static/..., http(s)://...) — never Telegram file_ids
    web_image = img_url if (img_url.startswith("/") or img_url.startswith("http://") or img_url.startswith("https://")) else ""

    sold_count = int((sold_map or {}).get(p["id"], p.get("sold_count") or 0))
    delivery_raw = str(p.get("delivery_type") or "auto").strip().lower()

    return {
        "id": int(p["id"]),
        "name": clean_name,
        "raw_name": raw_name,
        "price": round(float(p.get("price") or 0.0), 2),
        "in_stock": in_stock,
        "unlimited": unlimited,
        "stock_state": stock_state,
        "stock_label": stock_label,
        "category_slug": cat["slug"],
        "category_label": cat["label"],
        "category_short": cat["short"],
        "category_color": cat["color"],
        "category_bg": cat["bg"],
        "brand_slug": slug or "",
        "brand_icon_url": brand_icon_url,
        "mono": mono,
        "tile_bg": tile_bg,
        "tile_fg": tile_fg,
        "web_image": web_image,
        "description": desc,
        "short_desc": short_desc,
        "instructions": instr,
        "warranty": detect_warranty_short(p),
        "type_label": detect_type_short(p),
        "delivery_label": "Manual delivery" if delivery_raw == "manual" else "Instant delivery",
        "delivery_short": "Manual" if delivery_raw == "manual" else "Instant auto-delivery",
        "sold_count": sold_count,
    }
