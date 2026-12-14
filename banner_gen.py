import hashlib
import logging
import os
import re
import textwrap
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

CACHE_DIR = Path("/tmp/foxzen_banners")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# (bg_start_rgb, bg_end_rgb, accent_rgb, monogram_text)
BRAND_THEMES = {
    "chatgpt": ((6, 78, 59), (15, 23, 42), (16, 185, 129), "GPT"),
    "claude": ((124, 45, 18), (24, 24, 27), (249, 115, 22), "CL"),
    "codex": ((49, 46, 129), (15, 23, 42), (129, 140, 248), "CDX"),
    "muse": ((76, 29, 149), (15, 23, 42), (167, 139, 250), "AI"),
    "capcut": ((15, 23, 42), (22, 78, 99), (34, 211, 238), "CC"),
    "canva": ((19, 78, 74), (59, 7, 100), (45, 212, 191), "CV"),
    "gemini": ((30, 58, 138), (15, 23, 42), (96, 165, 250), "GM"),
    "grok": ((24, 24, 27), (39, 39, 42), (228, 228, 231), "GK"),
    "lovable": ((88, 28, 135), (15, 23, 42), (232, 121, 249), "LV"),
    "cursor": ((30, 41, 59), (2, 6, 23), (56, 189, 248), "CR"),
    "prime": ((12, 74, 110), (15, 23, 42), (56, 189, 248), "PV"),
    "autodesk": ((21, 94, 117), (15, 23, 42), (6, 182, 212), "AD"),
    "notion": ((39, 39, 42), (9, 9, 11), (244, 244, 245), "N"),
    "netflix": ((127, 29, 29), (9, 9, 11), (239, 68, 68), "NF"),
    "spotify": ((20, 83, 45), (9, 9, 11), (34, 197, 94), "SP"),
    "youtube": ((153, 27, 27), (15, 23, 42), (248, 113, 113), "YT"),
    "nordvpn": ((30, 58, 138), (15, 23, 42), (59, 130, 246), "VPN"),
    "expressvpn": ((127, 29, 29), (24, 24, 27), (239, 68, 68), "VPN"),
    "surfshark": ((17, 94, 89), (15, 23, 42), (20, 184, 166), "VPN"),
    "proton": ((55, 48, 163), (15, 23, 42), (129, 140, 248), "PR"),
    "adobe": ((136, 19, 55), (24, 24, 27), (244, 63, 94), "AB"),
    "office": ((124, 45, 18), (15, 23, 42), (251, 146, 60), "365"),
    "linkedin": ((30, 64, 175), (15, 23, 42), (59, 130, 246), "in"),
    "figma": ((88, 28, 135), (15, 23, 42), (244, 114, 182), "FG"),
    "jetbrains": ((112, 26, 117), (15, 23, 42), (232, 121, 249), "JB"),
    "github": ((30, 41, 59), (2, 6, 23), (148, 163, 184), "GH"),
    "coursera": ((29, 78, 216), (15, 23, 42), (96, 165, 250), "CR"),
    "udemy": ((91, 33, 182), (15, 23, 42), (192, 132, 252), "UD"),
    "heygen": ((67, 56, 202), (15, 23, 42), (129, 140, 248), "HG"),
    "kling": ((15, 118, 110), (15, 23, 42), (45, 212, 191), "KL"),
    "crunchyroll": ((154, 52, 18), (24, 24, 27), (251, 146, 60), "CR"),
    "apple_music": ((159, 18, 57), (15, 23, 42), (251, 113, 133), "AM"),
    "outlook": ((3, 105, 161), (15, 23, 42), (56, 189, 248), "ML"),
    "default": ((124, 45, 18), (15, 23, 42), (251, 146, 60), "FX"),
}


def _strip_emojis(text: str) -> str:
    """Removes emoji/non-ASCII symbols so standard fonts never render tofu boxes."""
    cleaned = re.sub(r"[^\x20-\x7E]+", " ", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _load_font(size: int, bold: bool = False):
    from PIL import ImageFont

    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _blend(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _render_banner_card(
    cache_key: str,
    brand_slug: Optional[str],
    title: str,
    subtitle: str,
    pill_1: str,
    pill_2: str,
) -> Optional[str]:
    out_path = CACHE_DIR / f"{cache_key}.png"
    if out_path.exists() and out_path.stat().st_size > 1000:
        return str(out_path)

    try:
        from PIL import Image, ImageDraw
    except ImportError:
        logger.debug("Pillow not installed; skipping dynamic banner generation.")
        return None

    try:
        w, h = 1200, 480
        c_start, c_end, accent, monogram = BRAND_THEMES.get(brand_slug or "default", BRAND_THEMES["default"])

        img = Image.new("RGB", (w, h), c_end)
        draw = ImageDraw.Draw(img)

        # Smooth diagonal-feel gradient background
        for x in range(w):
            t = x / float(w - 1)
            col = _blend(c_start, c_end, t)
            draw.line([(x, 0), (x, h)], fill=col)

        # Decorative subtle glow rings on right side
        ring_col_outer = _blend(c_end, accent, 0.16)
        ring_col_inner = _blend(c_end, accent, 0.28)
        draw.ellipse([w - 430, -90, w + 90, 430], fill=ring_col_outer)
        draw.ellipse([w - 350, 50, w - 10, 390], fill=ring_col_inner)

        # Rounded emblem card on the right
        card_box = [w - 310, 115, w - 70, 355]
        draw.rounded_rectangle(card_box, radius=44, fill=(255, 255, 255), outline=accent, width=5)

        font_mono = _load_font(86 if len(monogram) <= 2 else 66, bold=True)
        bbox_m = draw.textbbox((0, 0), monogram, font=font_mono)
        mw, mh = bbox_m[2] - bbox_m[0], bbox_m[3] - bbox_m[1]
        cx = (card_box[0] + card_box[2]) // 2
        cy = (card_box[1] + card_box[3]) // 2
        draw.text((cx - mw // 2, cy - mh // 2 - 8), monogram, font=font_mono, fill=c_start)

        # Top brand live pill
        top_pill_box = [56, 44, 520, 92]
        draw.rounded_rectangle(top_pill_box, radius=24, fill=_blend(c_start, (255, 255, 255), 0.12), outline=accent, width=2)
        draw.ellipse([78, 60, 94, 76], fill=accent)
        font_badge = _load_font(22, bold=True)
        draw.text((108, 55), "FOXZEN DIGITAL  |  INSTANT DELIVERY", font=font_badge, fill=(248, 250, 252))

        # Main product / brand title (wrapped cleanly to max 2 lines)
        clean_title = _strip_emojis(title) or "Foxzen Digital Product"
        wrapped = textwrap.wrap(clean_title, width=24)[:2]
        if len(wrapped) == 2 and len(clean_title) > 50:
            wrapped[1] = wrapped[1][:21].rstrip() + "..."
        font_title = _load_font(56 if len(wrapped) == 1 else 48, bold=True)
        y_cursor = 132 if len(wrapped) == 2 else 155
        for line in wrapped:
            draw.text((58, y_cursor), line, font=font_title, fill=(255, 255, 255))
            y_cursor += 64

        # Subtitle
        clean_sub = _strip_emojis(subtitle)
        if clean_sub:
            font_sub = _load_font(25, bold=False)
            draw.text((60, y_cursor + 10), clean_sub[:62], font=font_sub, fill=(203, 213, 225))

        # Bottom pills: Price + Live Stock
        font_pill = _load_font(26, bold=True)
        px = 58
        py = 368

        if pill_1:
            p1_clean = _strip_emojis(pill_1)
            b1 = draw.textbbox((0, 0), p1_clean, font=font_pill)
            w1 = (b1[2] - b1[0]) + 48
            draw.rounded_rectangle([px, py, px + w1, py + 56], radius=28, fill=accent)
            draw.text((px + 24, py + 13), p1_clean, font=font_pill, fill=(15, 23, 42))
            px += w1 + 18

        if pill_2:
            p2_clean = _strip_emojis(pill_2)
            b2 = draw.textbbox((0, 0), p2_clean, font=font_pill)
            w2 = (b2[2] - b2[0]) + 48
            draw.rounded_rectangle(
                [px, py, px + w2, py + 56],
                radius=28,
                fill=_blend(c_end, (255, 255, 255), 0.14),
                outline=(148, 163, 184),
                width=2,
            )
            draw.text((px + 24, py + 13), p2_clean, font=font_pill, fill=(248, 250, 252))

        img.save(out_path, format="PNG", optimize=True)
        return str(out_path)
    except Exception as e:
        logger.warning(f"Banner generation failed: {e}")
        return None


def generate_product_banner(product: dict, brand_slug: Optional[str] = None) -> Optional[str]:
    name = str(product.get("name") or "Digital Product")
    price = float(product.get("price") or 0.0)
    in_stock = int(product.get("in_stock") or 0)
    is_api = product.get("fulfillment_type") == "API"

    stock_pill = "UNLIMITED STOCK" if (is_api and in_stock >= 999) else (f"{in_stock} IN STOCK" if in_stock > 0 else "OUT OF STOCK")
    price_pill = f"${price:.2f} USDT"
    subtitle = "Automated 24/7 Delivery  |  Warranty Included"

    sig = hashlib.md5(f"prod|{brand_slug}|{name}|{price:.2f}|{stock_pill}".encode("utf-8")).hexdigest()[:16]
    return _render_banner_card(f"p_{sig}", brand_slug, name, subtitle, price_pill, stock_pill)


def generate_brand_banner(brand_slug: str, brand_title: str, plans_count: int, min_price: float) -> Optional[str]:
    pill_1 = f"FROM ${min_price:.2f} USDT"
    pill_2 = f"{plans_count} LIVE PLANS"
    subtitle = "Select your preferred plan below for instant delivery"

    sig = hashlib.md5(f"brand|{brand_slug}|{brand_title}|{plans_count}|{min_price:.2f}".encode("utf-8")).hexdigest()[:16]
    return _render_banner_card(f"b_{sig}", brand_slug, brand_title, subtitle, pill_1, pill_2)
