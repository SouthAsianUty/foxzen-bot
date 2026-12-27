import random
import logging
import os
import re
import html
import json
from pathlib import Path
import httpx
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile, URLInputFile, BufferedInputFile
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State

from database import (
    save_or_update_user,
    get_user_profile,
    get_user_balance,
    get_categories,
    get_category,
    get_products,
    get_product,
    create_order,
    get_order,
    get_active_order_for_user,
    get_user_orders,
    submit_order_tx_id,
    is_txid_used,
    complete_order,
    cancel_order,
    cancel_unpaid_orders_for_user,
    pop_available_stock,
    fulfill_order_and_get_stock,
    execute_wallet_purchase,
    create_and_pay_wallet_order,
    get_setting
)
from binance import verify_binance_pay_transaction
from payment_processor import (
    process_binance_order_payment,
    process_binance_wallet_deposit,
)
from bot.keyboards import (
    main_reply_keyboard,
    main_inline_menu,
    wallet_keyboard,
    profile_keyboard,
    referral_keyboard,
    back_to_home_keyboard,
    support_keyboard,
    reseller_keyboard,
    shop_menu_keyboard,
    categories_keyboard,
    products_keyboard,
    grouped_shop_keyboard,
    brand_plans_keyboard,
    search_prompt_keyboard,
    search_results_keyboard,
    group_products_by_brand,
    detect_product_brand,
    get_brand_custom_emoji_id,
    _strip_button_prefix_emoji,
    product_detail_keyboard,
    order_actions_keyboard,
    wallet_deposit_keyboard,
    empty_orders_keyboard,
    my_orders_keyboard,
    single_order_view_keyboard,
    confirm_wallet_buy_keyboard,
    confirm_wallet_payorder_keyboard,
    insufficient_wallet_keyboard,
    delivery_success_keyboard,
    clean_product_instructions,
    quantity_selection_keyboard,
    payment_selection_keyboard,
    custom_quantity_keyboard
)
from bot.bot_instance import notify_admin

logger = logging.getLogger(__name__)
router = Router()

class OrderState(StatesGroup):
    waiting_for_txid = State()
    waiting_for_deposit_txid = State()
    waiting_for_quantity = State()
    waiting_for_search = State()

BOT_USERNAME = "foxzen_bot"

DEFAULT_BRAND_BANNERS = {}

def _resolve_local_upload(img_ref: str) -> str:
    """Converts '/uploads/<file>' web upload paths into actual disk path."""
    if not img_ref:
        return ""
    ref = img_ref.strip()
    if ref.startswith("/uploads/"):
        from config import BASE_DIR, DATA_DIR
        fname = ref.replace("/uploads/", "", 1).lstrip("/")
        base = (Path(DATA_DIR) / "uploads") if DATA_DIR else (BASE_DIR / "uploads")
        disk_path = base / fname
        if disk_path.exists():
            return str(disk_path)
    return ref

async def resolve_product_banner(product: dict):
    """
    Priority order for product banner (clean bright Foxzen banner by default, never ugly placeholder text):
    1. Product's own custom uploaded photo (or URL)
    2. Custom Brand Banner set via Admin Bot (/brandbanners)
    3. Official Foxzen Digital store banner (foxzen_banner.jpg)
    """
    img = (product.get("image_url") or "").strip()
    if img:
        return _resolve_local_upload(img)

    slug, _ = detect_product_brand(product.get("name", ""))
    if slug:
        brand_custom = (await get_setting(f"brand_banner_{slug}", "")).strip()
        if brand_custom:
            return _resolve_local_upload(brand_custom)

    custom_welcome = (await get_setting("welcome_banner_url", "")).strip()
    if custom_welcome:
        return _resolve_local_upload(custom_welcome)

    for fname in ("foxzen_banner.jpg", "logo.jpg"):
        p_path = Path(__file__).resolve().parent.parent / fname
        if p_path.exists():
            return str(p_path)
    return None

async def resolve_brand_banner(slug: str, title: str, plans_count: int, min_price: float):
    """Resolves custom brand banner or clean Foxzen Digital store banner."""
    brand_custom = (await get_setting(f"brand_banner_{slug}", "")).strip()
    if brand_custom:
        return _resolve_local_upload(brand_custom)

    custom_welcome = (await get_setting("welcome_banner_url", "")).strip()
    if custom_welcome:
        return _resolve_local_upload(custom_welcome)

    for fname in ("foxzen_banner.jpg", "logo.jpg"):
        p_path = Path(__file__).resolve().parent.parent / fname
        if p_path.exists():
            return str(p_path)
    return None

async def send_photo_card(callback: CallbackQuery, banner: str, caption: str, reply_markup: InlineKeyboardMarkup):
    """Sends a photo banner card safely, replacing previous message with automatic text fallback."""
    if banner:
        try:
            await callback.message.delete()
        except Exception:
            pass
        try:
            if isinstance(banner, str) and (banner.startswith("http://") or banner.startswith("https://")):
                await callback.message.answer_photo(photo=banner, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
            elif isinstance(banner, str) and os.path.exists(banner):
                await callback.message.answer_photo(photo=FSInputFile(banner), caption=caption, reply_markup=reply_markup, parse_mode="HTML")
            else:
                await callback.message.answer_photo(photo=banner, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
            return True
        except Exception as e:
            logger.warning(f"Failed to send banner photo ({banner[:60]}), trying fallback: {e}")
            # Try local fallback banner before plain text
            fallback_img = Path(__file__).resolve().parent.parent / "foxzen_banner.jpg"
            if fallback_img.exists() and str(fallback_img) != banner:
                try:
                    await callback.message.answer_photo(photo=FSInputFile(str(fallback_img)), caption=caption, reply_markup=reply_markup, parse_mode="HTML")
                    return True
                except Exception:
                    pass
    await send_or_edit_message(callback.message, caption, reply_markup=reply_markup)
    return False

def format_qamify_product_caption(p: dict) -> str:
    from text_sanitizer import sanitize_public_text
    in_stock = int(p.get("in_stock", 0))
    is_api = p.get("fulfillment_type") == "API"
    if in_stock > 0:
        stock_str = "<code>Unlimited</code> (⚡ Instant)" if (is_api and in_stock >= 999) else f"<code>{in_stock} available</code> (✅ Live Stock)"
    else:
        stock_str = "❌ <b>Out of Stock</b>"
    warranty = sanitize_public_text(p.get("delivery_instructions") or "Full Warranty Coverage & Instant Replacement")
    desc = sanitize_public_text((p.get("description") or "").strip())
    
    caption = (
        f"🏷️ <b>{html.escape(p['name'])}</b>\n"
        f"⚡ <b>Instant Auto-Delivery</b> (24/7 Delivery)\n\n"
        f"💰 <b>Price:</b> <code>${float(p['price']):.2f} USDT</code>\n"
        f"📦 <b>Live Stock:</b> {stock_str}\n"
        f"🛡️ <b>Warranty:</b> <code>{html.escape(warranty)}</code>\n"
        f"⏱️ <b>Delivery:</b> <code>Instant (~5-10 sec)</code>\n"
    )
    if desc:
        caption += f"\n━━━━━━━━━━━━━━━━━━━━━━\n📝 <b>Details & Features:</b>\n{html.escape(desc)}\n━━━━━━━━━━━━━━━━━━━━━━\n"
    else:
        caption += "\n━━━━━━━━━━━━━━━━━━━━━━\n"
    caption += "👉 <i>Select a button below to purchase instantly:</i>"
    return caption

async def send_or_edit_message(message: Message, text: str, reply_markup: InlineKeyboardMarkup = None, parse_mode: str = "HTML") -> Message:
    try:
        if message.photo:
            try:
                await message.delete()
            except Exception:
                pass
            return await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
        return await message.edit_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception:
        try:
            await message.delete()
        except Exception:
            pass
        return await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)

async def get_binance_qr_image():
    """Returns custom Binance QR image from settings if configured, else default web/static/binance_qr.png."""
    custom_qr = (await get_setting("qr_code_url", "") or "").strip()
    if custom_qr:
        resolved = _resolve_local_upload(custom_qr)
        if resolved and (resolved.startswith("http://") or resolved.startswith("https://") or os.path.exists(resolved)):
            return resolved
    from config import BASE_DIR
    for candidate in (
        BASE_DIR / "web" / "static" / "binance_qr.png",
        Path(__file__).resolve().parent.parent / "web" / "static" / "binance_qr.png",
    ):
        if candidate.exists():
            return str(candidate)
    return None


async def send_binance_qr_card(
    callback: CallbackQuery,
    caption: str,
    reply_markup: InlineKeyboardMarkup,
) -> bool:
    """
    Bulletproof Binance Pay QR photo sender.
    1. Sends local QR bytes via BufferedInputFile (or custom URL if configured in Settings).
    2. Fallback: raw Telegram Bot API multipart POST /sendPhoto via httpx (immune to aiogram quirks).
    3. Fallback: public hosted URL ({SITE_URL}/static/binance_qr.png).
    4. Never falls back to foxzen_banner.jpg; deletes old menu message only AFTER QR is delivered.
    """
    from config import SITE_URL
    qr_ref = await get_binance_qr_image()
    chat_id = callback.message.chat.id
    bot = callback.bot
    sent_ok = False

    # Attempt 1: aiogram bot.send_photo with BufferedInputFile (or URL)
    if qr_ref:
        try:
            if qr_ref.startswith("http://") or qr_ref.startswith("https://"):
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=qr_ref,
                    caption=caption,
                    reply_markup=reply_markup,
                    parse_mode="HTML",
                )
                sent_ok = True
            elif os.path.exists(qr_ref):
                with open(qr_ref, "rb") as f:
                    qr_bytes = f.read()
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=BufferedInputFile(qr_bytes, filename="binance_qr.png"),
                    caption=caption,
                    reply_markup=reply_markup,
                    parse_mode="HTML",
                )
                sent_ok = True
        except Exception as e:
            logger.warning(f"send_binance_qr_card Attempt 1 failed ({qr_ref}): {e}")

    # Attempt 2: Direct Telegram Bot API multipart sendPhoto via httpx
    if not sent_ok and qr_ref and os.path.exists(qr_ref):
        try:
            url = f"https://api.telegram.org/bot{bot.token}/sendPhoto"
            rm_json = json.dumps(reply_markup.model_dump(exclude_none=True)) if reply_markup else None
            form_data = {
                "chat_id": str(chat_id),
                "caption": caption,
                "parse_mode": "HTML",
            }
            if rm_json:
                form_data["reply_markup"] = rm_json
            with open(qr_ref, "rb") as f:
                qr_bytes = f.read()
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(
                    url,
                    data=form_data,
                    files={"photo": ("binance_qr.png", qr_bytes, "image/png")},
                )
                if r.status_code == 200 and r.json().get("ok"):
                    sent_ok = True
                else:
                    logger.warning(f"send_binance_qr_card Attempt 2 HTTP {r.status_code}: {r.text[:200]}")
        except Exception as e:
            logger.warning(f"send_binance_qr_card Attempt 2 failed: {e}")

    # Attempt 3: Public SITE_URL QR image
    if not sent_ok:
        try:
            qr_public_url = f"{SITE_URL.rstrip('/')}/static/binance_qr.png"
            await bot.send_photo(
                chat_id=chat_id,
                photo=qr_public_url,
                caption=caption,
                reply_markup=reply_markup,
                parse_mode="HTML",
            )
            sent_ok = True
        except Exception as e:
            logger.warning(f"send_binance_qr_card Attempt 3 (URL) failed: {e}")

    if sent_ok:
        try:
            await callback.message.delete()
        except Exception:
            pass
        return True

    # Final safe fallback: text message (never leaves user with nothing)
    await send_or_edit_message(callback.message, caption, reply_markup=reply_markup)
    return False

async def get_welcome_banner():
    custom_banner = await get_setting("welcome_banner_url")
    if custom_banner and custom_banner.strip():
        return _resolve_local_upload(custom_banner.strip())
    
    local_banner = Path(__file__).resolve().parent.parent / "foxzen_banner.jpg"
    if local_banner.exists():
        return str(local_banner)
        
    local_logo = Path(__file__).resolve().parent.parent / "logo.jpg"
    if local_logo.exists():
        return str(local_logo)
        
    return None

async def build_welcome_text(user_id: int, bot_username: str = BOT_USERNAME, profile: dict = None) -> str:
    """Builds the exact welcome card matching the design in user screenshot (Image 1)"""
    if profile is None:
        profile = await get_user_profile(user_id)
        
    username_display = f"@{profile['username']}" if profile.get('username') else "None"
    first_name = profile.get('first_name') or "User"
    uid = profile.get('telegram_id') or user_id
    membership = profile.get('membership') or "🥉 Bronze · 0% off"
    if "·" not in membership:
        if "Gold" in membership:
            membership = "🥇 Gold · 5% off"
        elif "Silver" in membership:
            membership = "🥈 Silver · 2% off"
        else:
            membership = "🥉 Bronze · 0% off"
            
    balance = float(profile.get('balance') or 0.0)
    total_spent = float(profile.get('total_spent') or 0.0)
    
    text = (
        f"👋 <b>Welcome back, {html.escape(first_name)}</b>\n\n"
        f"<code>@ Username          </code><code>{username_display}</code>\n"
        f"<code>👤 User ID           </code><code>{uid}</code>\n"
        f"<code>💳 Membership        </code><b>{membership}</b>\n"
        f"<code>💼 Balance           </code><code>${balance:.2f}</code>\n"
        f"<code>💰 Total spent       </code><code>${total_spent:.2f}</code>\n\n"
        f"<i>Tap any value to copy it.</i>\n\n"
        f"🚀 <i>Pick an option below to get started</i>"
    )
    return text

# --- Helper function for delivery ---
async def deliver_order_to_user(message_or_query, order: dict, stock_data: str, bot):
    qty = int(order.get("quantity") or 1)
    qty_str = f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n" if qty > 1 else ""
    prod_instr = clean_product_instructions(order.get("delivery_instructions"))
    if not prod_instr and order.get("product_id"):
        prod = await get_product(order["product_id"])
        prod_instr = clean_product_instructions((prod or {}).get("delivery_instructions"))
    instr_block = (
        f"📋 <b>Instructions:</b>\n<blockquote>{html.escape(prod_instr)}</blockquote>\n\n"
        if prod_instr
        else "📋 <b>Instructions:</b>\n<i>Please keep your credentials safe. If you need any assistance, contact our support team.</i>\n\n"
    )
    delivery_text = (
        f"🎉 <b>Payment Verified Successfully!</b>\n\n"
        f"Order ID: <b>#{order['order_id']}</b>\n"
        f"Product: <b>{html.escape(str(order['product_name']))}</b>\n"
        f"{qty_str}\n"
        f"🔑 <b>Your Login Details / Product Key:</b>\n"
        f"<code>{html.escape(str(stock_data))}</code>\n\n"
        f"{instr_block}"
        f"Thank you for your purchase!"
    )
    user_id = order["telegram_id"]
    kb = delivery_success_keyboard(order["order_id"], credentials=stock_data, instructions=prod_instr)
    try:
        await bot.send_message(
            chat_id=user_id,
            text=delivery_text,
            reply_markup=kb
        )
    except Exception as e:
        logger.error(f"Error sending delivery to user {user_id}: {e}")

def _parse_membership_parts(raw_membership: str) -> tuple[str, str]:
    """Returns (tier_title, discount_suffix) like ('🥉 Bronze', ' · 0% off')"""
    raw = (raw_membership or "🥉 Bronze").strip()
    if "·" in raw:
        parts = raw.split("·", 1)
        return parts[0].strip(), f" · {parts[1].strip()}"
    if "Gold" in raw:
        return "🥇 Gold", " · 5% off"
    if "Silver" in raw:
        return "🥈 Silver", " · 2% off"
    return "🥉 Bronze", " · 0% off"

def build_welcome_rich_blocks(
    user_id: int,
    bot_username: str,
    profile: dict,
    website_link: str,
    banner_media: str = None
) -> list[dict]:
    """Builds Telegram Bot API 10.1+ Rich Message blocks with native bordered/striped table."""
    username_display = f"@{profile['username']}" if profile.get("username") else "None"
    first_name = profile.get("first_name") or "User"
    uid = profile.get("telegram_id") or user_id
    tier_title, tier_discount = _parse_membership_parts(profile.get("membership"))
    balance = float(profile.get("balance") or 0.0)
    total_spent = float(profile.get("total_spent") or 0.0)
    ref_link = f"https://t.me/{bot_username}?start=ref_{uid}"

    def _cell(rich_text, align="left", valign="middle"):
        return {"text": rich_text, "align": align, "valign": valign}

    blocks = []
    if banner_media:
        blocks.append({
            "type": "photo",
            "photo": {
                "type": "photo",
                "media": banner_media
            }
        })

    blocks.append({
        "type": "paragraph",
        "text": [
            "👋 Welcome back, ",
            {"type": "bold", "text": first_name}
        ]
    })

    blocks.append({
        "type": "table",
        "is_bordered": True,
        "is_striped": True,
        "is_compact": True,
        "cells": [
            [
                _cell("🏷️ Username"),
                _cell({"type": "code", "text": username_display})
            ],
            [
                _cell("👤 User ID"),
                _cell({"type": "code", "text": str(uid)})
            ],
            [
                _cell("🎖️ Membership"),
                _cell([
                    {"type": "bold", "text": tier_title},
                    tier_discount
                ])
            ],
            [
                _cell({"type": "bold", "text": "👛 Balance"}),
                _cell({"type": "bold", "text": {"type": "code", "text": f"${balance:.2f}"}})
            ],
            [
                _cell("🪙 Total spent"),
                _cell({"type": "code", "text": f"${total_spent:.2f}"})
            ]
        ]
    })

    blocks.append({
        "type": "footer",
        "text": "Tap any value to copy it."
    })

    blocks.append({
        "type": "buttons",
        "align": "center",
        "buttons": [
            {
                "text": "📋 Copy invite link",
                "copy_text": {"text": ref_link}
            },
            {
                "text": "🌐 Open Foxzen Store",
                "url": website_link,
                "style": "success"
            }
        ]
    })

    blocks.append({
        "type": "footer",
        "text": "🚀 Pick an option below to get started"
    })

    return blocks

async def _call_send_rich_message(
    bot_token: str,
    chat_id: int,
    blocks: list[dict],
    reply_markup: InlineKeyboardMarkup,
    local_file_path: str = None
) -> bool:
    """Calls Telegram Bot API sendRichMessage directly (supports local multipart photo upload)."""
    api_url = f"https://api.telegram.org/bot{bot_token}/sendRichMessage"
    rich_payload = {"blocks": blocks}
    markup_dict = reply_markup.model_dump(exclude_none=True)

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if local_file_path and os.path.exists(local_file_path):
                ext = Path(local_file_path).suffix.lower()
                mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
                with open(local_file_path, "rb") as f:
                    resp = await client.post(
                        api_url,
                        data={
                            "chat_id": str(chat_id),
                            "rich_message": json.dumps(rich_payload),
                            "reply_markup": json.dumps(markup_dict)
                        },
                        files={"banner_img": (os.path.basename(local_file_path), f, mime)}
                    )
            else:
                resp = await client.post(
                    api_url,
                    json={
                        "chat_id": chat_id,
                        "rich_message": rich_payload,
                        "reply_markup": markup_dict
                    }
                )
            data = resp.json()
            if resp.status_code == 200 and data.get("ok"):
                return True
            logger.warning(f"sendRichMessage failed ({resp.status_code}): {data}")
            return False
    except Exception as e:
        logger.warning(f"sendRichMessage exception: {e}")
        return False

def _detect_warranty_label(p: dict) -> str:
    """Extracts a clean short Warranty label for the product table (full notes stay inside 'About this product')."""
    name = (p.get("name") or "").strip()
    desc = (p.get("description") or "").strip()
    instr = (p.get("delivery_instructions") or "").strip()
    combined = f"{name}\n{desc}\n{instr}".lower()

    if re.search(r"\b(nw|no[\s\-]*warranty|non[\s\-]*warranty)\b", combined):
        return "No Warranty"

    m = re.search(
        r"(\d+\s*(?:day|days|d|month|months|m|year|years|yr|yrs|hour|hours|hr|hrs))\s*(?:full\s*)?warranty",
        combined,
    )
    if m:
        return m.group(1).strip().title()

    m2 = re.search(
        r"warranty\s*[:\-]?\s*(\d+\s*(?:day|days|month|months|year|years|hour|hours|hr|hrs))",
        combined,
    )
    if m2:
        return m2.group(1).strip().title()

    if "lifetime warranty" in combined or "lifetime" in name.lower():
        return "Lifetime"
    if "full warranty" in combined:
        return "Full Warranty"
    if instr and "\n" not in instr and len(instr) <= 26 and not instr.lower().startswith("note"):
        return instr
    return "Standard"

def _detect_product_type_label(p: dict) -> str:
    """Detects a clean short Type label for the product table."""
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

def build_product_rich_blocks(p: dict, banner_media: str = None) -> list[dict]:
    """
    Builds exact Qamify-style Rich Product Card with:
    1. Top Banner Image (photo block)
    2. Big Product Heading (heading size=1)
    3. Bordered 2-Column Info Table (Price, In stock, Warranty, Type, Delivery, Sold)
    4. Collapsible '📄 About this product' accordion (details block, collapsed by default)
    5. Hint + Footer ('🚀 Choose a quantity below to order')
    """
    def _cell(rich_text):
        return {"text": rich_text, "align": "left", "valign": "middle"}

    in_stock = int(p.get("in_stock", 0))
    is_api = p.get("fulfillment_type") == "API"
    stock_val = "Unlimited" if (is_api and in_stock >= 999) else str(in_stock)
    price_val = f"${float(p.get('price', 0.0)):.2f}"
    warranty_val = _detect_warranty_label(p)
    type_val = _detect_product_type_label(p)
    delivery_raw = str(p.get("delivery_type") or "auto").strip().lower()
    delivery_val = "Manual" if delivery_raw == "manual" else "Automatic"
    sold_val = str(int(p.get("sold_count") or 0))

    blocks: list[dict] = []

    # 1. Product Image at the very top
    if banner_media:
        blocks.append({
            "type": "photo",
            "photo": {
                "type": "photo",
                "media": banner_media
            }
        })

    # 2. Big Product Title Heading with real Brand Custom Emoji logo
    raw_prod_name = (p.get("name") or "Digital Product").strip()
    clean_prod_name = _strip_button_prefix_emoji(raw_prod_name)
    prod_icon_id = get_brand_custom_emoji_id(product_name=raw_prod_name)
    blocks.append({
        "type": "heading",
        "size": 1,
        "text": [
            {"type": "custom_emoji", "custom_emoji_id": prod_icon_id, "alternative_text": "✨"},
            f" {clean_prod_name}"
        ]
    })

    # 3. Bordered 2-Column Specs Table (exact Qamify layout)
    blocks.append({
        "type": "table",
        "is_bordered": True,
        "is_compact": True,
        "cells": [
            [_cell("🏷️ Price"), _cell({"type": "bold", "text": price_val})],
            [_cell("📈 In stock"), _cell(stock_val)],
            [_cell("🛡️ Warranty"), _cell(warranty_val)],
            [_cell("🔑 Type"), _cell(type_val)],
            [_cell("✅ Delivery"), _cell(delivery_val)],
            [_cell("🔥 Sold"), _cell(sold_val)],
        ]
    })

    # 4. Collapsible 'About this product' accordion (collapsed by default — expands on tap!)
    from text_sanitizer import sanitize_public_text
    desc = sanitize_public_text((p.get("description") or "").strip())
    instr = sanitize_public_text((p.get("delivery_instructions") or "").strip())
    detail_blocks: list[dict] = []

    if desc:
        for para in re.split(r"\n{2,}", desc):
            para_clean = para.strip()
            if para_clean:
                detail_blocks.append({"type": "paragraph", "text": para_clean})

    if instr and instr != desc and instr.lower() != "instant auto-delivery. keep your credentials safe.":
        if detail_blocks:
            detail_blocks.append({"type": "divider"})
        detail_blocks.append({
            "type": "heading",
            "size": 5,
            "text": "📋 Instructions & Warranty Notes"
        })
        for para in re.split(r"\n{2,}", instr):
            para_clean = para.strip()
            if para_clean:
                detail_blocks.append({"type": "paragraph", "text": para_clean})

    if not detail_blocks:
        detail_blocks.append({
            "type": "paragraph",
            "text": "Instant 24/7 digital delivery powered by Foxzen Digital Store."
        })

    blocks.append({
        "type": "details",
        "summary": {"type": "bold", "text": "📄 About this product"},
        "blocks": detail_blocks
    })

    # 5. Helper hint & footer
    blocks.append({
        "type": "paragraph",
        "text": 'Tap "About this product" to view the description.'
    })

    blocks.append({
        "type": "footer",
        "text": "🚀 Choose a quantity below to order"
    })

    return blocks

async def send_product_rich_card(
    callback: CallbackQuery,
    p: dict,
    banner: str,
    reply_markup: InlineKeyboardMarkup
):
    """Sends the native Qamify-style Rich Product Card with photo & collapsible 'About this product'."""
    chat_id = callback.message.chat.id
    bot_token = callback.bot.token

    # Remove previous menu message cleanly
    try:
        await callback.message.delete()
    except Exception:
        pass

    local_file = None
    banner_media = None
    if banner:
        if isinstance(banner, str) and os.path.exists(banner):
            local_file = banner
            banner_media = "attach://banner_img"
        else:
            banner_media = banner

    # Attempt 1: Native Rich Message WITH product image + bordered table + collapsible details
    blocks = build_product_rich_blocks(p, banner_media=banner_media)
    if await _call_send_rich_message(bot_token, chat_id, blocks, reply_markup, local_file_path=local_file):
        return

    # Attempt 2: Retry Rich Message with local Foxzen fallback banner (if custom image URL failed)
    default_local = Path(__file__).resolve().parent.parent / "foxzen_banner.jpg"
    if default_local.exists() and str(default_local) != local_file:
        retry_blocks = build_product_rich_blocks(p, banner_media="attach://banner_img")
        if await _call_send_rich_message(bot_token, chat_id, retry_blocks, reply_markup, local_file_path=str(default_local)):
            return

    # Attempt 3: Rich Message without photo
    no_photo_blocks = build_product_rich_blocks(p, banner_media=None)
    if await _call_send_rich_message(bot_token, chat_id, no_photo_blocks, reply_markup, local_file_path=None):
        return

    # Attempt 4: Standard photo/text fallback (safely capped under 1000 chars for sendPhoto)
    caption = format_qamify_product_caption(p)
    if len(caption) > 980:
        caption = caption[:977] + "..."
    await send_photo_card(callback, banner, caption, reply_markup)

def build_brand_plans_rich_blocks(
    slug: str,
    brand_title: str,
    plans: list,
    banner_media: str = None
) -> list[dict]:
    """
    Builds sleek Rich Message brand plans overview matching exact reference layout:
    1. Top Store/Brand Banner Photo
    2. Big Heading with real Brand Custom Emoji logo (e.g. [OpenAI] Codex API)
    3. Clean 1-line subtitle
    4. Bordered 3-Column Table (Plan | Price | Stock) with brand icon on every row
    5. Footer ('🚀 Tap a plan below to see details and order')
    """
    clean_brand = _strip_button_prefix_emoji(brand_title)
    brand_icon_id = get_brand_custom_emoji_id(slug=slug)

    def _hcell(label: str):
        return {"text": label, "is_header": True, "align": "left", "valign": "middle"}

    def _cell(rich_text):
        return {"text": rich_text, "align": "left", "valign": "middle"}

    blocks: list[dict] = []

    if banner_media:
        blocks.append({
            "type": "photo",
            "photo": {"type": "photo", "media": banner_media}
        })

    blocks.append({
        "type": "heading",
        "size": 1,
        "text": [
            {"type": "custom_emoji", "custom_emoji_id": brand_icon_id, "alternative_text": "⚡"},
            f" {clean_brand}"
        ]
    })

    blocks.append({
        "type": "paragraph",
        "text": f"Ready-to-use {clean_brand} plans with instant auto-delivery."
    })

    # 3-Column Bordered Table: Plan | Price | Stock
    table_rows = [[_hcell("Plan"), _hcell("Price"), _hcell("Stock")]]
    for p in plans[:25]:
        raw_name = str(p.get("name") or "").strip()
        clean_plan = _strip_button_prefix_emoji(raw_name)
        price_str = f"${float(p.get('price', 0.0)):.2f}"
        in_stock = int(p.get("in_stock", 0))
        is_api = p.get("fulfillment_type") == "API"
        if in_stock <= 0:
            stock_str = "Sold out"
        elif is_api and in_stock >= 999:
            stock_str = "In stock"
        else:
            stock_str = f"{in_stock} left"

        p_icon = get_brand_custom_emoji_id(product_name=raw_name, slug=slug)
        table_rows.append([
            _cell([
                {"type": "custom_emoji", "custom_emoji_id": p_icon, "alternative_text": "⚡"},
                f" {clean_plan}"
            ]),
            _cell({"type": "bold", "text": price_str}),
            _cell(stock_str),
        ])

    blocks.append({
        "type": "table",
        "is_bordered": True,
        "is_compact": True,
        "cells": table_rows
    })

    blocks.append({
        "type": "footer",
        "text": "🚀 Tap a plan below to see details and order"
    })
    return blocks

async def send_brand_plans_rich_card(
    callback: CallbackQuery,
    slug: str,
    brand_title: str,
    plans: list,
    banner: str,
    reply_markup: InlineKeyboardMarkup
):
    """Sends native Rich Message Brand Plans card with bordered Plan/Price/Stock table & banner."""
    chat_id = callback.message.chat.id
    bot_token = callback.bot.token

    try:
        await callback.message.delete()
    except Exception:
        pass

    local_file = banner if (isinstance(banner, str) and os.path.exists(banner)) else None
    banner_media = "attach://banner_img" if local_file else banner

    blocks = build_brand_plans_rich_blocks(slug, brand_title, plans, banner_media=banner_media)
    if await _call_send_rich_message(bot_token, chat_id, blocks, reply_markup, local_file_path=local_file):
        return

    # Retry with default foxzen_banner.jpg
    default_local = Path(__file__).resolve().parent.parent / "foxzen_banner.jpg"
    if default_local.exists() and str(default_local) != local_file:
        retry_blocks = build_brand_plans_rich_blocks(slug, brand_title, plans, banner_media="attach://banner_img")
        if await _call_send_rich_message(bot_token, chat_id, retry_blocks, reply_markup, local_file_path=str(default_local)):
            return

    # Fallback plain card
    clean_brand = _strip_button_prefix_emoji(brand_title)
    text = (
        f"<b>{html.escape(clean_brand)}</b>\n"
        f"Ready-to-use {html.escape(clean_brand)} plans with instant auto-delivery.\n\n"
        "🚀 <i>Tap a plan below to see details and order:</i>"
    )
    await send_photo_card(callback, banner, text, reply_markup)

async def send_welcome_screen(bot, chat_id: int, user_id: int, bot_username: str):
    """Sends the native Qamify-style Rich Message welcome card with bordered table & banner."""
    from config import SITE_URL
    from web.auth import create_tg_magic_link_token
    profile = await get_user_profile(user_id)
    channel_link = await get_setting("channel_link", "https://t.me/Foxzenreseller") or "https://t.me/Foxzenreseller"
    base_site = (await get_setting("website_url", SITE_URL) or SITE_URL).strip()
    if base_site in ("", "https://foxzen.co", "http://foxzen.co"):
        base_site = SITE_URL
    # Attach signed magic-login token so clicking 'BUY ON WEBSITE' / 'Open Foxzen Store'
    # logs the customer in automatically with their exact same Telegram Wallet & Order History!
    sep = "&" if "?" in base_site else "?"
    website_link = f"{base_site}{sep}tg_auth={create_tg_magic_link_token(user_id)}"
    banner = await get_welcome_banner()

    rich_kb = main_inline_menu(
        user_id=user_id,
        bot_username=bot_username,
        channel_url=channel_link,
        website_url=website_link,
        include_top_links=False
    )

    # Attempt 1: Native Rich Message with Banner Photo + Bordered/Striped Table + Inline Pill Buttons
    local_file = None
    banner_media = None
    if banner:
        if isinstance(banner, str) and os.path.exists(banner):
            local_file = banner
            banner_media = "attach://banner_img"
        else:
            banner_media = banner

    blocks = build_welcome_rich_blocks(user_id, bot_username, profile, website_link, banner_media=banner_media)
    if await _call_send_rich_message(bot.token, chat_id, blocks, rich_kb, local_file_path=local_file):
        return

    # Attempt 2: Retry Rich Message with local default banner or without photo block (if custom URL failed)
    if banner_media is not None:
        default_local = Path(__file__).resolve().parent.parent / "foxzen_banner.jpg"
        if default_local.exists() and str(default_local) != local_file:
            retry_blocks = build_welcome_rich_blocks(user_id, bot_username, profile, website_link, banner_media="attach://banner_img")
            if await _call_send_rich_message(bot.token, chat_id, retry_blocks, rich_kb, local_file_path=str(default_local)):
                return
        no_photo_blocks = build_welcome_rich_blocks(user_id, bot_username, profile, website_link, banner_media=None)
        if await _call_send_rich_message(bot.token, chat_id, no_photo_blocks, rich_kb, local_file_path=None):
            return

    # Attempt 3: Standard photo/text fallback
    welcome_text = await build_welcome_text(user_id, bot_username, profile=profile)
    fallback_kb = main_inline_menu(
        user_id=user_id,
        bot_username=bot_username,
        channel_url=channel_link,
        website_url=website_link,
        include_top_links=True
    )
    if banner:
        try:
            if isinstance(banner, str) and os.path.exists(banner):
                await bot.send_photo(chat_id=chat_id, photo=FSInputFile(banner), caption=welcome_text, reply_markup=fallback_kb, parse_mode="HTML")
            else:
                await bot.send_photo(chat_id=chat_id, photo=banner, caption=welcome_text, reply_markup=fallback_kb, parse_mode="HTML")
            return
        except Exception as e:
            logger.warning(f"Fallback send_photo failed: {e}")
    await bot.send_message(chat_id=chat_id, text=welcome_text, reply_markup=fallback_kb, parse_mode="HTML")

# --- /start Command (with Referral + Website Product Deep-Link support) ---
@router.message(CommandStart())
async def handle_start(message: Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    
    # Check referral code (/start ref_123456), website login (/start weblogin_<code>), or product deep-link (/start buy_<id>_<qty>)
    referred_by = None
    buy_pid = None
    buy_qty = None
    web_login_code = None
    args = message.text.split()
    if len(args) > 1:
        payload = args[1].strip()
        if payload.startswith("ref_"):
            try:
                referred_by = int(payload.replace("ref_", ""))
            except ValueError:
                referred_by = None
        elif payload.startswith("weblogin_"):
            web_login_code = payload.replace("weblogin_", "", 1).strip()
        elif payload.startswith("buy_"):
            parts = payload.replace("buy_", "", 1).split("_")
            try:
                buy_pid = int(parts[0])
                if len(parts) > 1:
                    buy_qty = max(1, int(parts[1]))
            except ValueError:
                buy_pid = None

    await save_or_update_user(user.id, user.username, user.first_name, referred_by=referred_by)

    # 1-Click Website Telegram Login Confirmation
    if web_login_code:
        from database import approve_web_login_code
        from config import SITE_URL
        from web.auth import create_tg_magic_link_token
        ok = await approve_web_login_code(web_login_code, user.id)
        bal = await get_user_balance(user.id)
        if ok:
            magic_url = f"{SITE_URL}/?tg_auth={create_tg_magic_link_token(user.id)}"
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🌐 Return to Foxzen Website ↗", url=magic_url, style="success")],
                [InlineKeyboardButton(text="🛍️ Open Bot Shop", callback_data="nav_products", style="primary")]
            ])
            await message.answer(
                f"✅ <b>Signed in to Foxzen Digital Website!</b>\n\n"
                f"👤 <b>Account:</b> @{user.username or user.first_name} (<code>{user.id}</code>)\n"
                f"👛 <b>Synced Wallet Balance:</b> <code>${bal:.2f} USDT</code>\n\n"
                f"🎉 <i>Your browser is now logged in automatically — all purchases from the website and @foxzen_bot share the exact same wallet &amp; order history!</i>",
                reply_markup=kb
            )
            return
        else:
            await message.answer(
                "⚠️ <b>Login link expired or already used.</b>\n"
                "Please tap <b>Sign in with Telegram</b> on the website again to get a fresh link."
            )
            return

    # Website -> Bot deep-link: jump straight to the selected product or checkout!
    if buy_pid:
        p = await get_product(buy_pid)
        if p and int(p.get("in_stock", 0)) > 0:
            if buy_qty is not None:
                in_stock = int(p.get("in_stock", 0))
                safe_qty = max(1, min(in_stock, buy_qty))
                text = render_payment_prompt_text(p, safe_qty)
                kb = payment_selection_keyboard(p, safe_qty)
                await message.answer(text, reply_markup=kb)
                return
            else:
                kb = product_detail_keyboard(p, back_callback="nav_products")
                banner = await resolve_product_banner(p)
                local_file = banner if (isinstance(banner, str) and os.path.exists(banner)) else None
                banner_media = "attach://banner_img" if local_file else banner
                blocks = build_product_rich_blocks(p, banner_media=banner_media)
                if await _call_send_rich_message(message.bot.token, message.chat.id, blocks, kb, local_file_path=local_file):
                    return
                await message.answer(format_qamify_product_caption(p)[:980], reply_markup=kb)
                return
    
    bot_info = await message.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    await send_welcome_screen(message.bot, message.chat.id, user.id, bot_username)

async def render_all_products_view(page: int = 0):
    """Shows ONLY live in-stock products on 1 clean page, grouped by brand with animated brand logos
    (out-of-stock and supplier test products automatically hidden).
    """
    products = await get_products(active_only=True, in_stock_only=True)
    products = [
        p for p in products
        if "api orders test" not in str(p.get("name") or "").lower()
        and str(p.get("name") or "").strip().lower() not in ("api test", "test api order")
    ]
    if not products:
        try:
            from database import sync_all_active_providers_stock
            await sync_all_active_providers_stock()
            products = await get_products(active_only=True, in_stock_only=True)
            products = [
                p for p in products
                if "api orders test" not in str(p.get("name") or "").lower()
                and str(p.get("name") or "").strip().lower() not in ("api test", "test api order")
            ]
        except Exception as e:
            logger.warning(f"On-demand shop sync failed: {e}")

    if not products:
        return (
            "🛍️ <b>Foxzen Digital Shop</b>\n\n"
            "⚠️ All products are temporarily out of stock — live inventory syncs every minute, please check back shortly!",
            back_to_home_keyboard()
        )
    text = (
        "🛍️ <b>Foxzen Digital Shop</b>\n"
        f"⚡ <b>{len(products)}</b> live products in stock · <i>Instant Auto-Delivery</i>\n\n"
        "👇 <i>Tap <b>🔍 Search Products</b> or pick any brand/product below to buy instantly:</i>"
    )
    return text, grouped_shop_keyboard(products)


async def run_bot_product_search(query: str):
    """Smart live-stock search across product names, brands (incl. VPN/AI aliases), categories & descriptions."""
    q_clean = (query or "").strip()
    q_low = q_clean.lower()
    tokens = [t for t in re.split(r"\s+", q_low) if t]

    all_prods = await get_products(active_only=True, in_stock_only=True)
    all_prods = [
        p for p in all_prods
        if "api orders test" not in str(p.get("name") or "").lower()
        and str(p.get("name") or "").strip().lower() not in ("api test", "test api order")
    ]

    if not tokens:
        return [], q_clean

    from bot.keyboards import VPN_SUB_SLUGS
    ai_slugs = {"chatgpt", "codex", "claude", "gemini", "grok", "muse", "perplexity", "midjourney", "cursor", "lovable", "kling", "heygen"}

    scored = []
    for p in all_prods:
        name = str(p.get("name") or "")
        name_l = name.lower()
        desc_l = str(p.get("description") or "").lower()
        cat_l = str(p.get("category_name") or "").lower()
        slug, btitle = detect_product_brand(name)
        slug_l = (slug or "").lower()
        btitle_l = (btitle or "").lower()

        extra_tags = []
        if slug_l in VPN_SUB_SLUGS or slug_l == "vpn":
            extra_tags.append("vpn")
        if slug_l in ai_slugs:
            extra_tags.append("ai")
        if slug_l in ("chatgpt", "codex"):
            extra_tags.extend(["gpt", "openai"])
        if slug_l == "prime":
            extra_tags.append("amazon")
        if slug_l in ("office", "windows"):
            extra_tags.extend(["microsoft", "ms", "365"])

        haystack = f"{name_l} {slug_l} {btitle_l} {cat_l} {' '.join(extra_tags)} {desc_l}"
        if not all(tok in haystack for tok in tokens):
            continue

        score = 0
        if q_low in name_l:
            score += 100
        if name_l.startswith(q_low) or slug_l == q_low:
            score += 50
        if q_low in btitle_l or q_low in extra_tags:
            score += 35
        if q_low in cat_l:
            score += 15
        scored.append((score, float(p.get("price") or 0.0), p))

    scored.sort(key=lambda x: (-x[0], x[1]))
    return [item[2] for item in scored], q_clean


@router.message(Command("search"))
async def cmd_search(message: Message, state: FSMContext):
    await state.clear()
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        matches, q_clean = await run_bot_product_search(parts[1].strip())
        if not matches:
            await message.answer(
                f"🔍 <b>Search:</b> <code>{html.escape(q_clean)}</code>\n\n"
                "❌ No live in-stock products matched your search.\n"
                "Try another keyword or tap a popular brand below:",
                reply_markup=search_prompt_keyboard(),
            )
            return
        await message.answer(
            f"🔍 <b>Search Results for</b> <code>{html.escape(q_clean)}</code>\n"
            f"⚡ Found <b>{len(matches)}</b> live in-stock product(s) — tap any to view &amp; buy:",
            reply_markup=search_results_keyboard(matches),
        )
        return

    await state.set_state(OrderState.waiting_for_search)
    await message.answer(
        "🔍 <b>Search Foxzen Digital Shop</b>\n\n"
        "Type any product or brand name below (e.g. <code>ChatGPT</code>, <code>CapCut</code>, <code>VPN</code>, <code>Claude</code>, <code>Spotify</code>, <code>Adobe</code>):\n\n"
        "<i>Or tap a quick search button below (send /cancel to exit):</i>",
        reply_markup=search_prompt_keyboard(),
    )


@router.callback_query(F.data == "nav_search")
async def cb_nav_search(callback: CallbackQuery, state: FSMContext):
    await state.set_state(OrderState.waiting_for_search)
    text = (
        "🔍 <b>Search Foxzen Digital Shop</b>\n\n"
        "Type any product or brand name in this chat (e.g. <code>ChatGPT</code>, <code>CapCut</code>, <code>VPN</code>, <code>Claude</code>, <code>Spotify</code>, <code>Office</code>):\n\n"
        "<i>Or tap a quick search chip below:</i>"
    )
    await send_or_edit_message(callback.message, text, reply_markup=search_prompt_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("qsearch_"))
async def cb_quick_search(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    q = callback.data.replace("qsearch_", "", 1).strip()
    matches, q_clean = await run_bot_product_search(q)
    if not matches:
        await send_or_edit_message(
            callback.message,
            f"🔍 <b>Search:</b> <code>{html.escape(q_clean)}</code>\n\n"
            "❌ Currently out of stock — try another brand or check back shortly!",
            reply_markup=search_prompt_keyboard(),
        )
        await callback.answer()
        return
    await send_or_edit_message(
        callback.message,
        f"🔍 <b>Search Results for</b> <code>{html.escape(q_clean)}</code>\n"
        f"⚡ Found <b>{len(matches)}</b> live in-stock product(s) — tap any to view &amp; buy:",
        reply_markup=search_results_keyboard(matches),
    )
    await callback.answer()


@router.message(OrderState.waiting_for_search)
async def handle_search_query_input(message: Message, state: FSMContext):
    menu_buttons = [
        "🛍️ SHOP", "💱 Wallet", "👛 Wallet", "😃 Profile",
        "🎯 Referral Store", "🎧 Support", "❓ Help", "📦 My Orders", "📦 Orders"
    ]
    if not message.text or message.text.startswith("/") or message.text in menu_buttons:
        await state.clear()
        return

    q_raw = message.text.strip()
    await state.clear()
    matches, q_clean = await run_bot_product_search(q_raw)
    if not matches:
        await state.set_state(OrderState.waiting_for_search)
        await message.answer(
            f"🔍 <b>No live in-stock matches for</b> <code>{html.escape(q_clean)}</code>\n\n"
            "Try a shorter keyword (e.g. <code>gpt</code>, <code>vpn</code>, <code>capcut</code>, <code>spotify</code>) or pick a quick brand below:",
            reply_markup=search_prompt_keyboard(),
        )
        return

    await message.answer(
        f"🔍 <b>Search Results for</b> <code>{html.escape(q_clean)}</code>\n"
        f"⚡ Found <b>{len(matches)}</b> live in-stock product(s) — tap any to view &amp; buy:",
        reply_markup=search_results_keyboard(matches),
    )

# --- Reply Keyboard Text & Command Triggers ---
@router.message(Command("shop"))
@router.message(F.text == "🛍️ SHOP")
async def text_shop(message: Message):
    text, kb = await render_all_products_view(page=0)
    await message.answer(text, reply_markup=kb)

@router.message(Command("wallet"))
@router.message(F.text.in_(["💱 Wallet", "👛 Wallet"]))
async def text_wallet(message: Message):
    profile = await get_user_profile(message.from_user.id)
    text = (
        "💱 <b>My Wallet & Balance</b>\n\n"
        f"💰 Available Balance: <b>${profile['balance']:.2f} USDT</b>\n"
        f"💎 Total Spent: <b>${profile['total_spent']:.2f} USDT</b>\n"
        f"👑 Membership Tier: <b>{profile['membership']}</b>\n\n"
        "You can purchase products directly with Binance Pay, or top up your account balance below:"
    )
    await message.answer(text, reply_markup=wallet_keyboard())

@router.message(Command("orders"))
@router.message(F.text.in_(["📦 My Orders", "📦 Orders", "📦 Purchase History"]))
async def cmd_orders(message: Message):
    orders = await get_user_orders(message.from_user.id, status="COMPLETED")
    if not orders:
        await message.answer(
            "📦 <b>Purchase History</b>\n\n"
            "You haven't made any completed purchases yet.\n"
            "Browse our shop to purchase products with instant delivery!",
            reply_markup=empty_orders_keyboard()
        )
        return
    await message.answer(
        "📦 <b>Your Purchase History:</b>\nTap any completed order below to view product details and credentials:",
        reply_markup=my_orders_keyboard(orders)
    )

@router.message(Command("profile"))
@router.message(F.text == "😃 Profile")
async def text_profile(message: Message):
    profile = await get_user_profile(message.from_user.id)
    text = (
        "😃 <b>Customer Profile</b>\n\n"
        f"👤 Name: <b>{profile['first_name']}</b>\n"
        f"🏷️ Username: @{profile['username'] or 'None'}\n"
        f"🆔 User ID: <code>{profile['telegram_id']}</code>\n"
        f"👑 Membership: <b>{profile['membership']}</b>\n"
        f"💰 Balance: <b>${profile['balance']:.2f} USDT</b>\n"
        f"💎 Total Spent: <b>${profile['total_spent']:.2f} USDT</b>\n"
        f"🤝 Referrals: <b>{profile['referrals_count']} users</b>\n"
        f"💸 Referral Earnings: <b>${profile['referral_earnings']:.2f} USDT</b>\n"
        f"📅 Registered: <b>{profile['joined_at'][:10] if profile['joined_at'] else 'Recent'}</b>"
    )
    await message.answer(text, reply_markup=profile_keyboard())

async def render_referral_store_text(user_id: int, bot_username: str = BOT_USERNAME) -> str:
    profile = await get_user_profile(user_id)
    ref_link = f"https://t.me/{bot_username}?start=ref_{profile['telegram_id']}"
    code = str(profile['telegram_id'])
    referrals = profile['referrals_count']
    credits_count = referrals

    text = (
        "━━━━━━━━━━━━━━━━━━\n"
        "🎯  <b>REFERRAL STORE</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>How it works</b>\n"
        "──────────────\n"
        "• Invite a brand-new member with your link — each one earns you 1 credit.\n"
        "• The credit lands once your friend opens the shop and views a product.\n"
        "• Up to 10 invites per day are counted — extra invites that day are skipped.\n"
        "• Spend credits on the rewards below, or redeem them to your wallet.\n\n"
        "🔗  <b>Your Referral Link</b>\n"
        f"<code>{ref_link}</code>\n\n"
        "🎟  <b>Your Code</b>\n"
        f"<code>{code}</code>\n\n"
        f"👥  <b>Referrals:</b>  {referrals}\n"
        f"🎯  <b>Your Credits:</b>  {credits_count}\n\n"
        "🎁 <b>Special Offer:</b>\n"
        "if i get 6 invite from your link you get 1 months surfshark vpn free\n"
        "<i>you get vpn throug support</i>"
    )
    return text

@router.message(Command("referral"))
@router.message(F.text == "🎯 Referral Store")
async def cmd_referral(message: Message):
    bot_info = await message.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    support_link = await get_setting("support_link", "@admin")
    text = await render_referral_store_text(message.from_user.id, bot_username)
    await message.answer(
        text=text,
        reply_markup=referral_keyboard(message.from_user.id, bot_username, support_link)
    )

@router.message(Command("support"))
@router.message(F.text == "🎧 Support")
async def text_support(message: Message):
    support_link = await get_setting("support_link", "@foxzen_Digital")
    text = (
        "🎧 <b>Customer Support 24/7</b>\n\n"
        "Need assistance with an order, replacement warranty, or custom request?\n"
        f"Our support team is ready to help: <b>{support_link}</b>\n\n"
        "👉 Tap the button below to message our support directly:"
    )
    await message.answer(text, reply_markup=support_keyboard(support_link))

@router.message(Command("help"))
@router.message(F.text == "❓ Help")
async def text_help(message: Message):
    pay_id = await get_setting("binance_pay_id", "Not configured")
    text = (
        "❓ <b>Foxzen Bot Help & FAQ</b>\n\n"
        "<b>1️⃣ How to Buy:</b>\n"
        "Click 🛍️ <b>SHOP</b>, choose your category and product, then tap <b>Buy Now</b>.\n\n"
        "<b>2️⃣ How to Pay via Binance:</b>\n"
        f"Transfer USDT via Binance Pay to Pay ID: <code>{pay_id}</code> (Name: <b>User-c034c</b>). Put your Order ID in remarks, then submit your Binance TxID in the bot.\n\n"
        "<b>3️⃣ Instant Delivery:</b>\n"
        "The bot automatically delivers login accounts / keys right into your chat!\n\n"
        "<b>4️⃣ Warranty & Replacement:</b>\n"
        "All accounts include warranty coverage. If you ever have questions, contact 🎧 <b>Support</b>."
    )
    await message.answer(text, reply_markup=back_to_home_keyboard())

# --- Navigation Callbacks ---
@router.callback_query(F.data == "nav_home")
async def cb_home(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    bot_info = await callback.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    try:
        await callback.message.delete()
    except Exception:
        pass
    await send_welcome_screen(callback.bot, callback.message.chat.id, callback.from_user.id, bot_username)
    await callback.answer()

@router.callback_query(F.data == "nav_products")
async def cb_products(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_all_products_view(page=0)
    await send_or_edit_message(callback.message, text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data.startswith("shop_page_"))
async def cb_shop_page(callback: CallbackQuery):
    try:
        page = int(callback.data.replace("shop_page_", ""))
    except ValueError:
        page = 0
    text, kb = await render_all_products_view(page=page)
    await send_or_edit_message(callback.message, text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data == "noop_page")
async def cb_noop_page(callback: CallbackQuery):
    await callback.answer()

@router.callback_query(F.data == "nav_categories")
async def cb_categories(callback: CallbackQuery):
    text, kb = await render_all_products_view(page=0)
    await send_or_edit_message(callback.message, text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data == "nav_wallet")
async def cb_wallet(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    profile = await get_user_profile(callback.from_user.id)
    text = (
        "💱 <b>My Wallet & Balance</b>\n\n"
        f"💰 Available Balance: <b>${profile['balance']:.2f} USDT</b>\n"
        f"💎 Total Spent: <b>${profile['total_spent']:.2f} USDT</b>\n"
        f"👑 Membership Tier: <b>{profile['membership']}</b>\n\n"
        "Pay per order directly via Binance Pay, or top up your wallet balance below:"
    )
    await send_or_edit_message(callback.message, text, reply_markup=wallet_keyboard())
    await callback.answer()

@router.callback_query(F.data == "wallet_deposit")
async def cb_wallet_deposit(callback: CallbackQuery, state: FSMContext):
    pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    # Immediately listen for Deposit TxID so user can paste it right away OR tap Submit Deposit TxID
    await state.set_state(OrderState.waiting_for_deposit_txid)
    text = (
        "💳 <b>Deposit Funds via Binance Pay (Instant Auto-Credit)</b>\n\n"
        "1. Open Binance ➔ <b>Binance Pay</b> and scan the <b>QR code above</b> (or use Pay ID below).\n"
        f"2. Binance Pay ID / UID: <code>{html.escape(pay_id)}</code> (Send <b>USDT</b>)\n"
        "3. Copy the full <b>Binance Pay Order ID / Transaction ID</b> from your receipt.\n"
        "4. Paste your TxID directly in this chat (or tap <b>✅ Submit Deposit TxID</b>) — your exact USDT amount is verified &amp; credited automatically!\n\n"
        "👇 <i>Scan QR above or tap below to copy Binance ID / submit TxID:</i>"
    )
    try:
        await send_binance_qr_card(callback, text, reply_markup=wallet_deposit_keyboard(pay_id))
    except Exception as e:
        logger.error(f"cb_wallet_deposit error: {e}")
        await callback.message.answer(text, reply_markup=wallet_deposit_keyboard(pay_id))
    await callback.answer()


@router.callback_query(F.data == "submit_deposit_tx")
async def cb_submit_deposit_tx(callback: CallbackQuery, state: FSMContext):
    pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    await state.set_state(OrderState.waiting_for_deposit_txid)
    text = (
        "💳 <b>Submit Binance Pay Deposit TxID</b>\n\n"
        f"Binance Pay ID: <code>{html.escape(pay_id)}</code>\n\n"
        "Please paste &amp; send your <b>Binance Pay Order ID / Transaction ID</b> below to verify &amp; credit your Foxzen Wallet automatically:\n\n"
        "<i>Send /cancel to cancel.</i>"
    )
    # Keep QR photo visible above! Send the TxID input prompt as a clean message below it.
    if callback.message.photo:
        await callback.message.answer(text)
    else:
        await send_or_edit_message(callback.message, text)
    await callback.answer()


@router.message(OrderState.waiting_for_deposit_txid)
async def handle_deposit_txid_input(message: Message, state: FSMContext):
    menu_buttons = [
        "🛍️ SHOP", "💱 Wallet", "👛 Wallet", "😃 Profile",
        "🎯 Referral Store", "🎧 Support", "❓ Help", "📦 My Orders", "📦 Orders"
    ]
    if not message.text or message.text.startswith("/") or message.text in menu_buttons:
        await state.clear()
        return

    submitted_tx = message.text.strip()
    await state.clear()

    status_msg = await message.answer("⏳ <i>Verifying your Binance Pay deposit... Please wait a moment.</i>")
    res = await process_binance_wallet_deposit(
        telegram_id=message.from_user.id,
        submitted_tx=submitted_tx,
        username=message.from_user.username,
    )
    outcome = res.get("outcome")

    if outcome == "DEPOSITED":
        recv = float(res.get("received_amount") or 0.0)
        new_bal = float(res.get("new_wallet_balance") or recv)
        canon_tx = res.get("canonical_tx_id") or submitted_tx
        await status_msg.edit_text(
            f"✅ <b>Wallet Deposit Confirmed!</b>\n\n"
            f"💵 Credited: <b>+${recv:.2f} USDT</b>\n"
            f"👛 New Wallet Balance: <b>${new_bal:.2f} USDT</b>\n"
            f"🧾 TxID: <code>{html.escape(str(canon_tx))}</code>\n\n"
            f"<i>Your balance is ready — tap Shop below to buy with 1-click!</i>",
            reply_markup=wallet_keyboard(),
        )
        await notify_admin(
            f"💰⚡ <b>Auto-Verified Wallet Deposit!</b>\n\n"
            f"👤 User: @{message.from_user.username or 'N/A'} (ID: <code>{message.from_user.id}</code>)\n"
            f"💵 Deposited: <b>+${recv:.2f} USDT</b>\n"
            f"👛 New Balance: <code>${new_bal:.2f} USDT</code>\n"
            f"🧾 TxID: <code>{html.escape(str(canon_tx))}</code>"
        )
        return

    if outcome == "ALREADY_USED":
        await status_msg.edit_text(
            f"⛔ <b>Transaction ID Already Used!</b>\n\n"
            f"TxID <code>{html.escape(submitted_tx)}</code> has already been redeemed.\n"
            f"Reusing a Transaction ID is strictly blocked for security.",
            reply_markup=wallet_keyboard(),
        )
        return

    pay_id = await get_setting("binance_pay_id", "717053382")
    err_text = html.escape(str(res.get("error") or "Could not verify this Transaction ID."))
    await status_msg.edit_text(
        f"❌ <b>Deposit Verification Failed</b>\n\n"
        f"{err_text}\n\n"
        f"<i>Tap below to submit the correct TxID once your transfer confirms on Binance:</i>",
        reply_markup=wallet_deposit_keyboard(pay_id),
    )

@router.message(Command("freebies"))
@router.message(F.text == "🎁 Freebies")
async def cmd_freebies(message: Message):
    bot_info = await message.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    support_link = await get_setting("support_link", "@foxzen_Digital")
    text = await render_referral_store_text(message.from_user.id, bot_username)
    await message.answer(
        text=text,
        reply_markup=referral_keyboard(message.from_user.id, bot_username, support_link)
    )

@router.callback_query(F.data == "nav_freebies")
async def cb_freebies(callback: CallbackQuery):
    bot_info = await callback.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    support_link = await get_setting("support_link", "@foxzen_Digital")
    text = await render_referral_store_text(callback.from_user.id, bot_username)
    await send_or_edit_message(
        callback.message,
        text,
        reply_markup=referral_keyboard(callback.from_user.id, bot_username, support_link)
    )
    await callback.answer()

@router.callback_query(F.data == "nav_profile")
async def cb_profile(callback: CallbackQuery):
    profile = await get_user_profile(callback.from_user.id)
    text = (
        "😃 <b>Customer Profile</b>\n\n"
        f"👤 Name: <b>{profile['first_name']}</b>\n"
        f"🏷️ Username: @{profile['username'] or 'None'}\n"
        f"🆔 User ID: <code>{profile['telegram_id']}</code>\n"
        f"👑 Membership: <b>{profile['membership']}</b>\n"
        f"💰 Balance: <b>${profile['balance']:.2f} USDT</b>\n"
        f"💎 Total Spent: <b>${profile['total_spent']:.2f} USDT</b>\n"
        f"🤝 Referrals: <b>{profile['referrals_count']} users</b>\n"
        f"💸 Referral Earnings: <b>${profile['referral_earnings']:.2f} USDT</b>\n"
        f"📅 Registered: <b>{profile['joined_at'][:10] if profile['joined_at'] else 'Recent'}</b>"
    )
    await send_or_edit_message(callback.message, text, reply_markup=profile_keyboard())
    await callback.answer()

@router.callback_query(F.data == "nav_referral")
async def cb_referral(callback: CallbackQuery):
    bot_info = await callback.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    support_link = await get_setting("support_link", "@admin")
    text = await render_referral_store_text(callback.from_user.id, bot_username)
    await send_or_edit_message(
        callback.message,
        text,
        reply_markup=referral_keyboard(callback.from_user.id, bot_username, support_link)
    )
    await callback.answer()

@router.callback_query(F.data == "claim_surfshark")
async def cb_claim_surfshark(callback: CallbackQuery):
    profile = await get_user_profile(callback.from_user.id)
    support_link = await get_setting("support_link", "@foxzen_Digital")
    referrals = profile['referrals_count']
    
    if referrals >= 6:
        msg = (
            f"🎉 <b>6 Invites Completed!</b>\n\n"
            f"You have <b>{referrals} referrals</b> and have unlocked <b>1 Month Surfshark VPN Free</b>!\n\n"
            f"Please message support with your User Code <code>{profile['telegram_id']}</code> to claim your account:\n"
            f"👉 <b>Support:</b> {support_link}"
        )
        await send_or_edit_message(callback.message, msg, reply_markup=support_keyboard(support_link))
        await callback.answer("🎉 Reward Unlocked!", show_alert=True)
        
        await notify_admin(
            f"🎁 <b>Surfshark VPN Reward Eligible!</b>\n"
            f"User: @{callback.from_user.username or 'N/A'} (ID: <code>{callback.from_user.id}</code>)\n"
            f"Referrals: {referrals}/6 invites! Ready to receive Surfshark VPN."
        )
    else:
        needed = 6 - referrals
        await callback.answer(
            f"⚠️ You currently have {referrals}/6 invites.\nInvite {needed} more friend(s) to unlock 1 Month Surfshark VPN free!",
            show_alert=True
        )

@router.callback_query(F.data == "nav_support")
async def cb_support(callback: CallbackQuery):
    support_link = await get_setting("support_link", "@foxzen_Digital")
    text = (
        "🎧 <b>Customer Support 24/7</b>\n\n"
        "Need assistance with an order, replacement warranty, or custom request?\n"
        f"Our support team is ready to help: <b>{support_link}</b>\n\n"
        "👉 Tap the button below to message our support directly:"
    )
    await send_or_edit_message(callback.message, text, reply_markup=support_keyboard(support_link))
    await callback.answer()

@router.callback_query(F.data == "nav_help")
async def cb_help(callback: CallbackQuery):
    pay_id = await get_setting("binance_pay_id", "Not configured")
    text = (
        "❓ <b>Foxzen Bot Help & FAQ</b>\n\n"
        "<b>1️⃣ How to Buy:</b>\n"
        "Click 🛍️ <b>SHOP</b>, choose your category and product, then tap <b>Buy Now</b>.\n\n"
        "<b>2️⃣ How to Pay via Binance:</b>\n"
        f"Transfer USDT via Binance Pay to Pay ID: <code>{pay_id}</code> (Name: <b>User-c034c</b>). Put your Order ID in remarks, then submit your Binance TxID in the bot.\n\n"
        "<b>3️⃣ Instant Delivery:</b>\n"
        "The bot automatically delivers login accounts / keys right into your chat!\n\n"
        "<b>4️⃣ Warranty & Replacement:</b>\n"
        "All accounts include warranty coverage. If you ever have questions, contact 🎧 <b>Support</b>."
    )
    await send_or_edit_message(callback.message, text, reply_markup=back_to_home_keyboard())
    await callback.answer()

@router.message(Command("channel"))
async def cmd_channel(message: Message):
    text = (
        "📢 <b>Foxzen Official Reseller Channel</b>\n\n"
        "Join our exclusive Telegram channel: <b>@Foxzenreseller</b>\n\n"
        "✨ Exclusive wholesale discounts\n"
        "📦 Daily restock & new digital products\n"
        "⚡ Flash sales & gift vouchers\n"
        "💼 Reseller API & bulk account supply\n\n"
        "👉 Tap below to join our channel directly:"
    )
    await message.answer(text, reply_markup=reseller_keyboard())

@router.callback_query(F.data == "nav_reseller")
async def cb_reseller(callback: CallbackQuery):
    support_link = await get_setting("support_link", "@admin")
    text = (
        "👥 <b>Foxzen Reseller & Wholesale Program</b>\n\n"
        "Are you a bulk reseller or looking to integrate accounts into your own store?\n\n"
        "We offer:\n"
        "✅ Special wholesale tier pricing\n"
        "✅ Priority stock reserves & bulk accounts\n"
        "✅ Automated REST API delivery\n"
        "✅ 24/7 dedicated reseller support\n\n"
        "📢 <b>Official Channel:</b> @Foxzenreseller\n"
        f"💼 <b>Management Contact:</b> {support_link}\n\n"
        "👉 Tap below to join our official reseller channel:"
    )
    await send_or_edit_message(callback.message, text, reply_markup=reseller_keyboard())
    await callback.answer()

@router.callback_query(F.data == "nav_clearchat")
async def cb_clearchat(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await callback.message.delete()
    except Exception:
        pass
    
    bot_info = await callback.bot.get_me()
    bot_username = bot_info.username or BOT_USERNAME
    await send_welcome_screen(callback.bot, callback.message.chat.id, callback.from_user.id, bot_username)
    await callback.answer("Chat refreshed!")

@router.callback_query(F.data == "nav_vendor")
async def cb_vendor(callback: CallbackQuery):
    support_link = await get_setting("support_link", "@foxzen_Digital") or "@foxzen_Digital"
    support_username = support_link.replace("@", "").strip()
    support_url = f"https://t.me/{support_username}" if not support_link.startswith("http") else support_link
    
    text = (
        "💎 <b>Become a Foxzen Vendor / Supplier</b>\n\n"
        "Do you sell premium digital products, bulk accounts, or API keys?\n"
        "Partner with Foxzen Store to reach thousands of verified crypto buyers!\n\n"
        "✨ <b>Vendor Benefits:</b>\n"
        "• Automated instant USDT payouts to your Binance Pay / Wallet\n"
        "• 0% listing fee & guaranteed high volume sales\n"
        "• Supplier API connection or instant manual stock upload\n"
        "• 24/7 dedicated merchant priority support\n\n"
        "👇 <i>Tap below to discuss wholesale listing with our management team:</i>"
    )
    buttons = [
        [InlineKeyboardButton(text=f"💬 Contact Merchant Team ({support_link})", url=support_url, style="success")],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    await send_or_edit_message(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

# --- Product Browsing ---
@router.callback_query(F.data == "cat_all")
async def cb_cat_all(callback: CallbackQuery):
    text, kb = await render_all_products_view(page=0)
    await send_or_edit_message(callback.message, text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data.startswith("cat_"))
async def cb_category_filter(callback: CallbackQuery):
    cat_id_raw = callback.data.replace("cat_", "")
    if cat_id_raw == "all":
        return
    try:
        cat_id = int(cat_id_raw)
    except ValueError:
        return

    if cat_id == 0:
        cat_name = "Direct / Other Products"
        cat_icon = "📦"
    else:
        cat = await get_category(cat_id)
        cat_name = cat.get("name", "Category") if cat else "Category"
        cat_icon = cat.get("icon", "📁") if cat else "📁"

    products = await get_products(category_id=cat_id, active_only=True)
    if not products:
        text = (
            f"{cat_icon} <b>{cat_name}</b>\n\n"
            "⚠️ No products are currently available in this category.\n"
            "Please check other categories or tap View All Products!"
        )
        buttons = [
            [InlineKeyboardButton(text="🛒 View All Products", callback_data="cat_all", style="success")],
            [InlineKeyboardButton(text="📂 Categories Wise", callback_data="nav_categories", style="primary")],
            [
                InlineKeyboardButton(text="⬅️ Back", callback_data="nav_categories"),
                InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
            ]
        ]
        await send_or_edit_message(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await callback.answer()
        return

    text = (
        f"{cat_icon} <b>{cat_name}</b>\n\n"
        "Select a product below to view details and purchase with Instant Delivery:"
    )
    await send_or_edit_message(callback.message, text, reply_markup=products_keyboard(products, category_name=cat_name))
    await callback.answer()

@router.callback_query(F.data.startswith("brand_"))
async def cb_brand_plans(callback: CallbackQuery):
    slug = callback.data.replace("brand_", "").strip()
    products = await get_products(active_only=True, in_stock_only=True)
    products = [
        p for p in products
        if "api orders test" not in str(p.get("name") or "").lower()
        and str(p.get("name") or "").strip().lower() not in ("api test", "test api order")
    ]
    _, _, brand_map = group_products_by_brand(products)
    grp = brand_map.get(slug)
    if not grp or not grp.get("items"):
        await callback.answer("Products updated — returning to shop!", show_alert=False)
        text, kb = await render_all_products_view(page=0)
        await send_or_edit_message(callback.message, text, reply_markup=kb)
        return

    plans = grp["items"]
    banner = await resolve_brand_banner(slug, grp["title"], len(plans), grp["min_price"])
    kb = brand_plans_keyboard(plans, slug=slug)
    await send_brand_plans_rich_card(callback, slug, grp["title"], plans, banner, kb)
    await callback.answer()

@router.callback_query(F.data.startswith("prod_"))
async def cb_product_detail(callback: CallbackQuery):
    p_id = int(callback.data.replace("prod_", ""))
    p = await get_product(p_id)
    if not p:
        await callback.answer("Product not found!", show_alert=True)
        return
    
    # If this product belongs to a multi-plan brand (including VPNs), Back returns to that brand's plans list
    back_cb = "nav_products"
    slug, _ = detect_product_brand(p.get("name", ""))
    from bot.keyboards import VPN_SUB_SLUGS
    group_slug = "vpn" if slug in VPN_SUB_SLUGS else slug
    if group_slug:
        all_prods = await get_products(active_only=True, in_stock_only=True)
        _, _, bmap = group_products_by_brand(all_prods)
        if group_slug in bmap:
            back_cb = f"brand_{group_slug}"
    kb = product_detail_keyboard(p, back_callback=back_cb)
    banner = await resolve_product_banner(p)
    await send_product_rich_card(callback, p, banner, kb)
    await callback.answer()

@router.callback_query(F.data.startswith("out_of_stock_"))
async def cb_out_of_stock(callback: CallbackQuery):
    await callback.answer("This product is currently out of stock. Please check back later or contact support!", show_alert=True)

# --- Quantity Selection Flow (Matches Reference UI) ---
def render_quantity_prompt_text(product: dict) -> str:
    unit_price = float(product["price"])
    in_stock = int(product.get("in_stock", 0))
    desc = product.get("description", "").strip()
    desc_part = f"📝 <i>{desc}</i>\n\n" if desc else ""
    return (
        f"🛍️ <b>{product['name']}</b>\n\n"
        f"{desc_part}"
        f"💵 <b>Price per item:</b> <code>${unit_price:.2f} USDT</code>\n"
        f"📦 <b>In Stock:</b> <code>{in_stock} available</code>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🟡 <b>Select Quantity:</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👉 <i>Choose <b>🔵 1</b>, <b>🟡 All</b>, or tap <b>🔵 Custom Quantity</b> below:</i>"
    )

def render_payment_prompt_text(product: dict, quantity: int) -> str:
    unit_price = float(product["price"])
    total_amount = round(unit_price * quantity, 2)
    in_stock = int(product.get("in_stock", 0))
    return (
        f"🛍️ <b>Order Checkout: {product['name']}</b>\n\n"
        f"🔢 <b>Selected Quantity:</b> <code>{quantity}x</code>\n"
        f"💵 <b>Unit Price:</b> <code>${unit_price:.2f} USDT</code>\n"
        f"📦 <b>Stock Remaining:</b> <code>{in_stock}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>Total Payable:</b> <code>${total_amount:.2f} USDT</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🟡 <b>Select Payment Method:</b>\n"
        f"🔵 <b>Wallet Balance:</b> Instant delivery\n"
        f"🟡 <b>Binance Pay:</b> Pay via Binance Pay ID\n\n"
        f"💳 <i>Choose your payment method below to complete your order:</i>"
    )

@router.callback_query(F.data.startswith("selectqty_") | (F.data == "noop_qty"))
async def cb_select_quantity_menu(callback: CallbackQuery, state: FSMContext):
    if callback.data == "noop_qty":
        await callback.answer("Please select 1, All, or Custom Quantity below 👇", show_alert=False)
        return
        
    await state.clear()
    parts = callback.data.split("_")
    try:
        p_id = int(parts[1])
    except (IndexError, ValueError):
        await callback.answer("Invalid product.", show_alert=True)
        return
        
    p = await get_product(p_id)
    if not p:
        await callback.answer("Product not found!", show_alert=True)
        return
        
    in_stock = int(p.get("in_stock", 0))
    if in_stock <= 0:
        await callback.answer("Sorry, this item is out of stock!", show_alert=True)
        return
        
    text = render_quantity_prompt_text(p)
    kb = quantity_selection_keyboard(p)
    
    try:
        await send_or_edit_message(callback.message, text, reply_markup=kb)
    except Exception:
        pass
    await callback.answer()

@router.callback_query(F.data.startswith("pickqty_"))
async def cb_pick_quantity(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = callback.data.replace("pickqty_", "").split("_")
    try:
        p_id = int(parts[0])
        qty = int(parts[1])
    except (IndexError, ValueError):
        await callback.answer("Invalid quantity.", show_alert=True)
        return
        
    p = await get_product(p_id)
    if not p:
        await callback.answer("Product not found!", show_alert=True)
        return
        
    in_stock = int(p.get("in_stock", 0))
    if in_stock <= 0:
        await callback.answer("Sorry, this item is out of stock!", show_alert=True)
        return
        
    qty = max(1, min(in_stock, qty))
    text = render_payment_prompt_text(p, qty)
    kb = payment_selection_keyboard(p, qty)
    
    try:
        await send_or_edit_message(callback.message, text, reply_markup=kb)
    except Exception:
        pass
    await callback.answer()

@router.callback_query(F.data.startswith("customqty_"))
async def cb_custom_quantity(callback: CallbackQuery, state: FSMContext):
    p_id_str = callback.data.replace("customqty_", "")
    try:
        p_id = int(p_id_str)
    except ValueError:
        await callback.answer("Invalid product ID.", show_alert=True)
        return
        
    p = await get_product(p_id)
    if not p:
        await callback.answer("Product not found!", show_alert=True)
        return
        
    in_stock = int(p.get("in_stock", 0))
    if in_stock <= 0:
        await callback.answer("Sorry, this item is out of stock!", show_alert=True)
        return
        
    await state.set_state(OrderState.waiting_for_quantity)
    await state.update_data(product_id=p_id)
    
    prompt_text = (
        f"✏️ <b>Enter Custom Quantity</b>\n\n"
        f"📦 <b>Item:</b> {p['name']}\n"
        f"💵 <b>Price per item:</b> <code>${p['price']} USDT</code>\n"
        f"📊 <b>Stock Available:</b> <code>{in_stock}</code>\n\n"
        f"✍️ <i>Please send the quantity number you want to purchase (1 to {in_stock}):</i>"
    )
    await send_or_edit_message(callback.message, prompt_text, reply_markup=custom_quantity_keyboard(p_id))
    await callback.answer()

@router.message(OrderState.waiting_for_quantity)
async def handle_custom_quantity_input(message: Message, state: FSMContext):
    data = await state.get_data()
    p_id = data.get("product_id")
    if not p_id:
        await state.clear()
        await message.answer("Session expired. Please select the product again from Shop.", reply_markup=back_to_home_keyboard())
        return
        
    p = await get_product(p_id)
    if not p:
        await state.clear()
        await message.answer("Product not found.", reply_markup=back_to_home_keyboard())
        return
        
    in_stock = int(p.get("in_stock", 0))
    raw_text = (message.text or "").strip()
    
    if not raw_text.isdigit():
        await message.answer(
            f"⚠️ <b>Invalid number!</b>\n\nPlease enter a valid whole number between <b>1</b> and <b>{in_stock}</b>:",
            reply_markup=custom_quantity_keyboard(p_id)
        )
        return
        
    qty = int(raw_text)
    if qty < 1 or qty > in_stock:
        await message.answer(
            f"⚠️ <b>Quantity out of range!</b>\n\nYou entered <code>{qty}</code>. Available stock is <b>{in_stock}</b>.\nPlease enter a number between <b>1</b> and <b>{in_stock}</b>:",
            reply_markup=custom_quantity_keyboard(p_id)
        )
        return
        
    await state.clear()
    text = render_payment_prompt_text(p, qty)
    kb = payment_selection_keyboard(p, qty)
    await message.answer(text, reply_markup=kb)

# --- Wallet Purchase Flow ---
@router.callback_query(F.data.startswith("buywallet_"))
async def cb_buywallet_product(callback: CallbackQuery):
    raw = callback.data.replace("buywallet_", "")
    parts = raw.split("_")
    p_id = int(parts[0])
    qty = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
    
    p = await get_product(p_id)
    if not p:
        await callback.answer("Product not found!", show_alert=True)
        return
    
    in_stock = int(p.get("in_stock", 0))
    if in_stock < qty:
        await callback.answer(f"Sorry, only {in_stock} available in stock!", show_alert=True)
        return
    
    unit_price = float(p["price"])
    total_price = round(unit_price * qty, 2)
    balance = await get_user_balance(callback.from_user.id)
    
    if balance < total_price:
        text = (
            "⚠️ <b>Insufficient Wallet Balance!</b>\n\n"
            f"📦 <b>Item:</b> {p['name']}\n"
            f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n"
            f"💵 <b>Total Price:</b> <code>${total_price:.2f}</code> USDT\n"
            f"💰 <b>Your Balance:</b> <code>${balance:.2f}</code> USDT\n"
            f"📉 <b>Shortfall:</b> <code>${total_price - balance:.2f}</code> USDT\n\n"
            "💡 <i>You can top up your wallet via Binance Pay, or pay directly via Binance Pay below:</i>"
        )
        await callback.message.edit_text(text, reply_markup=insufficient_wallet_keyboard(product_id=p_id, quantity=qty))
        await callback.answer()
        return

    text = (
        "👛 <b>Confirm Wallet Purchase</b>\n\n"
        f"📦 <b>Item:</b> {p['name']}\n"
        f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n"
        f"💵 <b>Unit Price:</b> <code>${unit_price:.2f}</code> USDT\n"
        f"💰 <b>Total Price:</b> <code>${total_price:.2f}</code> USDT\n"
        f"🪙 <b>Your Current Balance:</b> <code>${balance:.2f}</code> USDT\n"
        f"💳 <b>Balance After Purchase:</b> <code>${balance - total_price:.2f}</code> USDT\n\n"
        "⚡ <i>Tap confirm below to purchase and receive your credentials instantly:</i>"
    )
    await callback.message.edit_text(text, reply_markup=confirm_wallet_buy_keyboard(p_id, total_price, quantity=qty))
    await callback.answer()

@router.callback_query(F.data.startswith("confirm_buywallet_") | F.data.startswith("dobuywallet_"))
async def cb_confirm_buywallet(callback: CallbackQuery):
    if callback.data.startswith("confirm_buywallet_"):
        raw = callback.data.replace("confirm_buywallet_", "")
    else:
        raw = callback.data.replace("dobuywallet_", "")
    parts = raw.split("_")
    p_id = int(parts[0])
    qty = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
    user_id = callback.from_user.id
    username = callback.from_user.username or "N/A"
    
    res = await create_and_pay_wallet_order(user_id, p_id, quantity=qty)
    if not res["success"]:
        if res.get("error") == "insufficient_balance":
            await callback.answer("Insufficient balance!", show_alert=True)
            await callback.message.edit_text(
                "⚠️ <b>Insufficient Wallet Balance!</b>\nPlease deposit funds or choose Binance Pay.",
                reply_markup=insufficient_wallet_keyboard(product_id=p_id, quantity=qty)
            )
        elif res.get("error") == "out_of_stock":
            await callback.answer("Sorry, item just went out of stock!", show_alert=True)
            await callback.message.edit_text(
                "⚠️ <b>Out of Stock!</b>\nThis product was just sold out. Please check back later or contact support.",
                reply_markup=back_to_home_keyboard()
            )
        else:
            await callback.answer(f"Error: {res.get('error')}", show_alert=True)
            try:
                await notify_admin(
                    f"🚨 <b>Purchase / Supplier Alert!</b>\n\n"
                    f"👤 User: @{username} (ID: <code>{user_id}</code>)\n"
                    f"📦 Product ID: <code>#{p_id}</code> (Qty: {qty}x)\n"
                    f"❌ Reason: <code>{res.get('error')}</code>"
                )
            except Exception:
                pass
        return
    
    order_id = res["order_id"]
    prod_instr = clean_product_instructions(res.get("delivery_instructions"))
    instr_block = (
        f"📋 <b>Instructions:</b>\n<blockquote>{html.escape(prod_instr)}</blockquote>"
        if prod_instr
        else "📋 <b>Instructions:</b>\n<i>Please keep your credentials safe. You can also view this anytime under <b>📦 Purchase History</b>.</i>"
    )
    delivery_text = (
        f"🎉 <b>Purchase Successful via Wallet!</b>\n\n"
        f"📦 <b>Order ID:</b> <code>#{order_id}</code>\n"
        f"🛍️ <b>Product:</b> {html.escape(str(res['product_name']))}\n"
        f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n"
        f"💵 <b>Amount Paid:</b> <code>${res['amount']} USDT</code>\n"
        f"💰 <b>Remaining Wallet Balance:</b> <code>${res['remaining_balance']:.2f} USDT</code>\n\n"
        f"🔑 <b>Your Login Details / Credentials:</b>\n"
        f"<code>{html.escape(str(res['delivered_data']))}</code>\n\n"
        f"{instr_block}"
    )
    kb = delivery_success_keyboard(order_id, credentials=res['delivered_data'], instructions=prod_instr)
    try:
        await callback.message.edit_text(delivery_text, reply_markup=kb)
    except Exception as e:
        logger.warning(f"Error editing message with delivery keyboard: {e}, falling back to safe keyboard")
        await send_or_edit_message(callback.message, delivery_text, reply_markup=delivery_success_keyboard(order_id, credentials=None, instructions=None))
    await callback.answer("Purchase successful!")
    
    # Notify Admin (via @foxzenadmin_bot + Store Bot)
    try:
        supplier_lines = ""
        if res.get("is_reseller_api"):
            prov_cost = float(res.get("provider_cost") or 0.0)
            profit = round(float(res["amount"]) - prov_cost, 2)
            prov_bal_line = f"\n🏦 Supplier Wallet Left: <code>${res['provider_balance']:.2f} USD</code>" if res.get("provider_balance") is not None else ""
            supplier_lines = (
                f"\n🔌 Supplier: <b>{res.get('provider_name', 'Qamify')}</b> (Code: <code>{res.get('provider_order_id', 'N/A')}</code>)"
                f"\n📈 Net Profit: <b>+${profit:.2f} USDT</b> (Cost: ${prov_cost:.2f}){prov_bal_line}"
            )
        status_title = "⏳ <b>New Supplier Order Processing!</b>" if res.get("is_pending") else "⚡ <b>New Purchase Delivered!</b>"
        await notify_admin(
            f"{status_title}\n\n"
            f"📦 Order: <code>#{order_id}</code>\n"
            f"👤 Buyer: @{username} (ID: <code>{user_id}</code>)\n"
            f"🛍️ Product: <b>{res['product_name']}</b> ({qty}x)\n"
            f"💵 Paid: <b>${res['amount']} USDT</b> (Wallet Balance)\n"
            f"💳 Buyer Balance Left: <code>${res['remaining_balance']:.2f} USDT</code>"
            f"{supplier_lines}\n\n"
            f"🌐 <i>Also logged live in Web Dashboard ➔ /orders</i>"
        )
    except Exception as e:
        logger.warning(f"Failed to notify admin: {e}")

@router.callback_query(F.data.startswith("paywallet_"))
async def cb_paywallet_order(callback: CallbackQuery):
    order_id = callback.data.replace("paywallet_", "")
    order = await get_order(order_id)
    if not order:
        await callback.answer("Order not found.", show_alert=True)
        return
        
    if order["status"] == "COMPLETED":
        await callback.answer("This order is already completed!", show_alert=True)
        return

    balance = await get_user_balance(callback.from_user.id)
    if balance < order["amount"]:
        text = (
            "⚠️ <b>Insufficient Wallet Balance!</b>\n\n"
            f"Order: <b>#{order_id}</b> ({order['product_name']})\n"
            f"💵 <b>Required:</b> <code>{order['amount']}</code> USDT\n"
            f"💰 <b>Your Balance:</b> <code>${balance:.2f}</code> USDT\n"
            f"📉 <b>Shortfall:</b> <code>${order['amount'] - balance:.2f}</code> USDT\n\n"
            "💡 <i>You can top up your wallet via Binance Pay, or continue with direct Binance Pay transfer.</i>"
        )
        await send_or_edit_message(callback.message, text, reply_markup=insufficient_wallet_keyboard(order_id=order_id))
        await callback.answer()
        return

    text = (
        f"👛 <b>Pay Order #{order_id} via Wallet</b>\n\n"
        f"📦 <b>Item:</b> {order['product_name']}\n"
        f"💵 <b>Amount:</b> <code>{order['amount']}</code> USDT\n"
        f"💰 <b>Your Current Balance:</b> <code>${balance:.2f}</code> USDT\n"
        f"🪙 <b>Balance After Payment:</b> <code>${balance - order['amount']:.2f}</code> USDT\n\n"
        "⚡ <i>Tap confirm to pay and receive credentials instantly:</i>"
    )
    await send_or_edit_message(callback.message, text, reply_markup=confirm_wallet_payorder_keyboard(order_id, order["amount"]))
    await callback.answer()

@router.callback_query(F.data.startswith("confirm_payorder_"))
async def cb_confirm_payorder(callback: CallbackQuery):
    order_id = callback.data.replace("confirm_payorder_", "")
    user_id = callback.from_user.id
    username = callback.from_user.username or "N/A"
    
    res = await execute_wallet_purchase(order_id, user_id)
    if not res["success"]:
        if res.get("error") == "insufficient_balance":
            await callback.answer("Insufficient balance!", show_alert=True)
            await callback.message.edit_text(
                "⚠️ <b>Insufficient Wallet Balance!</b>\nPlease deposit funds or choose Binance Pay.",
                reply_markup=insufficient_wallet_keyboard(order_id=order_id)
            )
        elif res.get("error") == "out_of_stock":
            await callback.answer("Sorry, item is currently out of stock!", show_alert=True)
            await callback.message.edit_text(
                "⚠️ <b>Out of Stock!</b>\nAdmin has been notified to restock. Your balance was not deducted.",
                reply_markup=back_to_home_keyboard()
            )
            await notify_admin(
                f"🚨 <b>Stock Empty for Wallet Order Attempt #{order_id}!</b>\n"
                f"User: @{username} (ID: {user_id})"
            )
        else:
            await callback.answer(f"Error: {res.get('error')}", show_alert=True)
        return
        
    prod_instr = clean_product_instructions(res.get("delivery_instructions"))
    instr_block = (
        f"📋 <b>Instructions:</b>\n<blockquote>{html.escape(prod_instr)}</blockquote>"
        if prod_instr
        else "📋 <b>Instructions:</b>\n<i>Please keep your credentials safe. You can also view this anytime under <b>📦 Purchase History</b>.</i>"
    )
    delivery_text = (
        f"🎉 <b>Payment Successful via Wallet!</b>\n\n"
        f"📦 <b>Order ID:</b> <code>#{order_id}</code>\n"
        f"🛍️ <b>Product:</b> {html.escape(str(res['order']['product_name']))}\n"
        f"💵 <b>Amount Paid:</b> <code>${res['amount']} USDT</code>\n"
        f"💰 <b>Remaining Wallet Balance:</b> <code>${res['remaining_balance']:.2f} USDT</code>\n\n"
        f"🔑 <b>Your Login Details / Credentials:</b>\n"
        f"<code>{html.escape(str(res['delivered_data']))}</code>\n\n"
        f"{instr_block}"
    )
    kb = delivery_success_keyboard(order_id, credentials=res['delivered_data'], instructions=prod_instr)
    try:
        await callback.message.edit_text(delivery_text, reply_markup=kb)
    except Exception as e:
        logger.warning(f"Error editing message with delivery keyboard: {e}, falling back to safe keyboard")
        await send_or_edit_message(callback.message, delivery_text, reply_markup=delivery_success_keyboard(order_id, credentials=None, instructions=None))
    await callback.answer("Payment completed!")
    
    try:
        await notify_admin(
            f"⚡ <b>Order #{order_id} Paid via Wallet!</b>\n\n"
            f"User: @{username} (ID: <code>{user_id}</code>)\n"
            f"Product: {res['order']['product_name']}\n"
            f"Amount: ${res['amount']} USDT\n"
            f"Remaining User Balance: ${res['remaining_balance']:.2f} USDT"
        )
    except Exception as e:
        logger.warning(f"Failed to notify admin: {e}")

@router.callback_query(F.data.startswith("backtoinvoice_"))
async def cb_backtoinvoice(callback: CallbackQuery):
    order_id = callback.data.replace("backtoinvoice_", "")
    order = await get_order(order_id)
    if not order:
        await callback.answer("Order not found.", show_alert=True)
        return
    pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    qty = int(order.get("quantity") or 1)
    qty_line = f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n" if qty > 1 else ""
    invoice_text = (
        f"🛍️ <b>Order Invoice: #{order_id}</b>\n\n"
        f"📦 <b>Item:</b> {html.escape(str(order['product_name']))}\n"
        f"{qty_line}"
        f"💵 <b>Total Amount:</b> <code>{float(order['amount']):.2f}</code> USDT\n"
        f"🆔 <b>Binance Pay ID:</b> <code>{html.escape(pay_id)}</code>\n\n"
        "1. Open <b>Binance Pay</b> and scan the <b>QR code above</b> (or tap <b>Copy Binance ID</b>).\n"
        f"2. Send <b>{float(order['amount']):.2f} USDT</b> (Remark: <code>{order_id}</code>).\n"
        "3. Copy your <b>Binance Pay Order / Transaction ID</b> from the receipt.\n"
        "4. Paste that ID in <b>this chat</b> or tap <b>✅ Submit Binance TxID</b> for instant auto-delivery!"
    )
    await send_binance_qr_card(callback, invoice_text, reply_markup=order_actions_keyboard(order_id, pay_id))
    await callback.answer()

# --- Buy Flow (Binance Pay) ---
@router.callback_query(F.data.startswith("buy_"))
async def cb_buy_product(callback: CallbackQuery, state: FSMContext):
    raw = callback.data.replace("buy_", "")
    parts = raw.split("_")
    p_id = int(parts[0])
    qty = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
    
    p = await get_product(p_id)
    if not p:
        await callback.answer("Product not found!", show_alert=True)
        return
    
    in_stock = int(p.get("in_stock", 0))
    if in_stock < qty:
        await callback.answer(f"Sorry, only {in_stock} available in stock!", show_alert=True)
        return
    
    unit_price = float(p["price"])
    total_amount = round(unit_price * qty, 2)
    pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    
    # Silently clear any uncompleted checkout attempt so customer is never blocked
    await cancel_unpaid_orders_for_user(callback.from_user.id)

    # Generate unique Order ID
    order_id = f"ORD-{random.randint(10000, 99999)}"
    await create_order(
        order_id=order_id,
        telegram_id=callback.from_user.id,
        product_id=p["id"],
        product_name=p["name"],
        amount=total_amount,
        quantity=qty
    )
    
    invoice_text = (
        f"🛍️ <b>Order Created: #{order_id}</b>\n\n"
        f"📦 <b>Item:</b> {html.escape(str(p['name']))}\n"
        f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n"
        f"💵 <b>Total Amount:</b> <code>{total_amount:.2f}</code> USDT\n"
        f"🆔 <b>Binance Pay ID:</b> <code>{html.escape(pay_id)}</code>\n\n"
        "1. Open <b>Binance Pay</b> and scan the <b>QR code above</b> (or tap <b>Copy Binance ID</b>).\n"
        f"2. Send <b>{total_amount:.2f} USDT</b> (Remark: <code>{order_id}</code>).\n"
        "3. Copy your <b>Binance Pay Order / Transaction ID</b> from the receipt.\n"
        "4. Paste that ID in <b>this chat</b> or tap <b>✅ Submit Binance TxID</b> for instant auto-delivery!"
    )

    await send_binance_qr_card(callback, invoice_text, reply_markup=order_actions_keyboard(order_id, pay_id))
    await callback.answer()

# --- Cancel Order ---
@router.callback_query(F.data.startswith("cancelorder_"))
async def cb_cancel_order(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    order_id = callback.data.replace("cancelorder_", "")
    order = await get_order(order_id)
    if not order:
        await callback.answer("Order not found.", show_alert=True)
        return
    
    if order["status"] == "COMPLETED":
        await callback.answer("Completed orders cannot be cancelled.", show_alert=True)
        return
    
    await cancel_order(order_id, reason="Cancelled by user")
    await send_or_edit_message(
        callback.message,
        f"❌ Order <b>#{order_id}</b> has been cancelled.\n\nFeel free to explore our other products!",
        reply_markup=back_to_home_keyboard()
    )
    await callback.answer("Order cancelled.")

# --- Submit Binance TxID ---
@router.callback_query(F.data.startswith("submittx_"))
async def cb_submit_tx(callback: CallbackQuery, state: FSMContext):
    order_id = callback.data.replace("submittx_", "")
    order = await get_order(order_id)
    if not order:
        await callback.answer("Order not found.", show_alert=True)
        return
    
    if order["status"] == "COMPLETED":
        await callback.answer("This order is already completed!", show_alert=True)
        return

    await state.update_data(order_id=order_id)
    await state.set_state(OrderState.waiting_for_txid)
    
    prompt = (
        f"📝 <b>Submit Binance Pay Transaction ID</b>\n\n"
        f"Order: <b>#{order_id}</b>\n"
        f"Amount: <b>${float(order['amount']):.2f} USDT</b>\n\n"
        f"Please send your <b>Binance Order ID / Transaction ID</b> (e.g. <code>2389102938</code>) below in reply to this message:\n\n"
        f"<i>To cancel, send /cancel.</i>"
    )
    # Keep QR photo visible above! Send TxID prompt cleanly below it.
    if callback.message.photo:
        await callback.message.answer(prompt)
    else:
        await send_or_edit_message(callback.message, prompt)
    await callback.answer()

@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Action cancelled.", reply_markup=main_reply_keyboard())

# --- Handle TxID text message ---
@router.message(OrderState.waiting_for_txid)
@router.message(F.text & ~F.text.startswith("/"))
async def handle_txid_input(message: Message, state: FSMContext):
    # Ignore persistent menu button clicks
    menu_buttons = [
        "🛍️ SHOP", "💱 Wallet", "👛 Wallet", "😃 Profile",
        "🎯 Referral Store", "🎧 Support", "❓ Help", "📦 My Orders", "📦 Orders"
    ]
    if message.text in menu_buttons:
        return

    current_state = await state.get_state()
    if current_state and current_state != OrderState.waiting_for_txid.state:
        return

    data = await state.get_data()
    order_id = data.get("order_id")
    await state.clear()

    if not order_id:
        active = await get_active_order_for_user(message.from_user.id)
        if active and active.get("status") == "PENDING_PAYMENT" and len(message.text.strip()) >= 5:
            order_id = active["order_id"]
        else:
            return  # Not an active order payment, ignore quietly

    submitted_tx = message.text.strip()
    status_msg = await message.answer("⏳ <i>Verifying payment securely with Binance Pay API... Please wait a moment.</i>")

    res = await process_binance_order_payment(
        order_id=order_id,
        submitted_tx=submitted_tx,
        telegram_id=message.from_user.id,
        username=message.from_user.username,
        is_background=False,
    )
    outcome = res.get("outcome")
    order = res.get("order") or await get_order(order_id)
    pay_id = await get_setting("binance_pay_id", "717053382")

    if outcome == "ALREADY_COMPLETED":
        await status_msg.edit_text("✅ This order has already been completed! Check <b>📦 My Orders</b>.")
        return

    if outcome == "ALREADY_SETTLED_UNDERPAID":
        await status_msg.edit_text(
            "ℹ️ This order was already closed due to underpayment and your received payment was added to your Foxzen Wallet. "
            "Please create a new order and pay via Wallet!",
            reply_markup=wallet_keyboard(),
        )
        return

    if outcome == "ALREADY_USED":
        await status_msg.edit_text(
            f"⛔ <b>Transaction ID Already Redeemed!</b>\n\n"
            f"TxID <code>{html.escape(submitted_tx)}</code> has already been used.\n"
            f"Reusing a Transaction ID is strictly blocked for security. If you believe this is an error, contact support.",
            reply_markup=single_order_view_keyboard(order_id, "PENDING_PAYMENT", pay_id),
        )
        return

    if outcome in ("INVALID_FORMAT", "REJECTED", "NOT_FOUND"):
        err_msg = html.escape(str(res.get("error") or "Invalid or unconfirmed Transaction ID."))
        await status_msg.edit_text(
            f"❌ <b>Payment Not Verified</b>\n\n"
            f"Order: <b>#{order_id}</b>\n"
            f"TxID: <code>{html.escape(submitted_tx)}</code>\n\n"
            f"⚠️ {err_msg}\n\n"
            f"<i>Please check your Binance Pay Order ID and tap <b>Submit TxID</b> again once confirmed.</i>",
            reply_markup=order_actions_keyboard(order_id, pay_id),
        )
        return

    if outcome == "UNDERPAID":
        recv = float(res.get("received_amount") or 0.0)
        exp = float(res.get("expected_amount") or (order["amount"] if order else 0.0))
        short = float(res.get("shortfall") or max(0.0, exp - recv))
        new_bal = float(res.get("new_wallet_balance") or recv)
        canon_tx = res.get("canonical_tx_id") or submitted_tx

        await status_msg.edit_text(
            f"⚠️ <b>Payment Short — Order Not Delivered!</b>\n\n"
            f"Order: <b>#{order_id}</b> ({html.escape(str(order['product_name']))})\n"
            f"Required Amount: <b>${exp:.2f} USDT</b>\n"
            f"Received Amount: <b>${recv:.2f} USDT</b>\n"
            f"Short By: <b>${short:.2f} USDT</b>\n\n"
            f"👛 <b>Good news:</b> Your received <b>+${recv:.2f} USDT</b> has been safely added to your <b>Foxzen Wallet</b>!\n"
            f"💰 Current Wallet Balance: <b>${new_bal:.2f} USDT</b>\n\n"
            f"👉 <i>Deposit the remaining <b>${short:.2f} USDT</b> into your Wallet, then buy this product with 1-click from Wallet!</i>",
            reply_markup=wallet_deposit_keyboard(pay_id),
        )
        await notify_admin(
            f"⚠️💰 <b>Underpayment Credited to Wallet</b>\n\n"
            f"📦 Order: <b>#{order_id}</b> (NOT delivered)\n"
            f"👤 User: @{message.from_user.username or 'N/A'} (ID: <code>{message.from_user.id}</code>)\n"
            f"🛍️ Product: {html.escape(str(order['product_name']))}\n"
            f"💵 Expected: <code>${exp:.2f}</code> | Received: <code>${recv:.2f}</code> (Short: <code>${short:.2f}</code>)\n"
            f"👛 Auto-Credited: <b>+${recv:.2f} USDT</b> (New Wallet: <code>${new_bal:.2f}</code>)\n"
            f"🧾 Locked TxID: <code>{html.escape(str(canon_tx))}</code>"
        )
        return

    if outcome == "DELIVERED":
        delivered_data = res["delivered_data"]
        recv = float(res.get("received_amount") or order["amount"])
        extra = float(res.get("extra_amount") or 0.0)
        new_bal = res.get("new_wallet_balance")
        canon_tx = res.get("canonical_tx_id") or submitted_tx

        await status_msg.delete()
        await deliver_order_to_user(message, order, delivered_data, message.bot)

        if extra > 0:
            bal_line = f"\n💰 Updated Wallet Balance: <b>${float(new_bal):.2f} USDT</b>" if new_bal is not None else ""
            await message.answer(
                f"💎 <b>Extra Payment Added to Your Wallet!</b>\n\n"
                f"Order Price: <b>${float(order['amount']):.2f} USDT</b>\n"
                f"Amount Received: <b>${recv:.2f} USDT</b>\n"
                f"👛 Extra Credited to Wallet: <b>+${extra:.2f} USDT</b>{bal_line}",
                reply_markup=wallet_keyboard(),
            )

        provider_tag = f" (via Provider: {res.get('provider_name')})" if res.get("is_api") else ""
        extra_admin_note = f"\n💎 Overpayment Credited to Wallet: <b>+${extra:.2f} USDT</b>" if extra > 0 else ""
        await notify_admin(
            f"✅ <b>Automated Order Completed!</b>{provider_tag}\n\n"
            f"Order: #{order_id}\n"
            f"User: @{message.from_user.username or 'N/A'} (ID: <code>{message.from_user.id}</code>)\n"
            f"Product: {html.escape(str(order['product_name']))}\n"
            f"Order Amount: ${float(order['amount']):.2f} USDT | Received: ${recv:.2f} USDT{extra_admin_note}\n"
            f"Locked TxID: <code>{html.escape(str(canon_tx))}</code>"
        )
        return

    if outcome == "PAID_DELIVERY_ISSUE":
        err_msg = res.get("error", "Stock unavailable")
        recv = float(res.get("received_amount") or order["amount"])
        extra = float(res.get("extra_amount") or 0.0)
        extra_line = f"\n💎 Extra <b>+${extra:.2f} USDT</b> has already been added to your Wallet." if extra > 0 else ""
        await status_msg.edit_text(
            f"⚠️ <b>Payment Verified (${recv:.2f} USDT)!</b>{extra_line}\n\n"
            f"Preparing your credentials... Our admin has been notified and will dispatch your order shortly."
        )
        await notify_admin(
            f"🚨 <b>URGENT: Delivery Issue for Paid Order #{order_id}!</b>\n"
            f"User: @{message.from_user.username or 'N/A'} (ID: <code>{message.from_user.id}</code>)\n"
            f"Product: {html.escape(str(order['product_name']))}\n"
            f"Reason: {html.escape(str(err_msg))}\n"
            f"Payment verified & locked: ${recv:.2f} USDT. Please deliver via Dashboard!"
        )
        return

    # Fallback: PENDING_API_ISSUE (Binance API unconfigured, geo-blocked, or temporarily unreachable)
    reason_code = res.get("reason") or "API_ISSUE"
    reason_err = html.escape(str(res.get("error") or "Binance API temporarily unavailable."))
    msg_text = (
        f"✅ <b>Payment Details Submitted!</b>\n\n"
        f"Order ID: <b>#{order_id}</b>\n"
        f"Binance TxID: <code>{html.escape(submitted_tx)}</code>\n"
        f"Amount: <b>${float(order['amount']):.2f} USDT</b>\n\n"
        f"⏳ <b>Status: Pending Auto-Verification</b>\n"
        f"Your payment has been logged and our system will automatically re-verify &amp; deliver as soon as Binance confirms.\n\n"
        f"Check <b>📦 My Orders</b> anytime to track status."
    )
    await status_msg.edit_text(msg_text, reply_markup=single_order_view_keyboard(order_id, "PENDING_VERIFICATION", pay_id))

    await notify_admin(
        f"🔔 <b>Payment Pending Auto-Verification ({reason_code})</b>\n\n"
        f"Order: <b>#{order_id}</b>\n"
        f"User: @{message.from_user.username or 'N/A'} (ID: <code>{message.from_user.id}</code>)\n"
        f"Product: <b>{html.escape(str(order['product_name']))}</b> (${float(order['amount']):.2f} USDT)\n"
        f"TxID: <code>{html.escape(submitted_tx)}</code>\n"
        f"API Diagnostic: <i>{reason_err}</i>\n\n"
        f"👉 System auto-retries every 30s, or review in Web Dashboard ➔ /orders."
    )

# --- My Orders View ---
@router.callback_query(F.data == "nav_my_orders")
async def cb_my_orders(callback: CallbackQuery):
    orders = await get_user_orders(callback.from_user.id, status="COMPLETED")
    if not orders:
        await send_or_edit_message(
            callback.message,
            "📦 <b>Purchase History</b>\n\n"
            "You haven't made any completed purchases yet.\n"
            "Browse our shop to purchase products with instant delivery!",
            reply_markup=empty_orders_keyboard()
        )
        await callback.answer()
        return

    await send_or_edit_message(
        callback.message,
        "📦 <b>Your Purchase History:</b>\nTap any completed order below to view product details and credentials:",
        reply_markup=my_orders_keyboard(orders)
    )
    await callback.answer()

@router.callback_query(F.data.startswith("vieworder_"))
async def cb_view_single_order(callback: CallbackQuery):
    order_id = callback.data.replace("vieworder_", "")
    order = await get_order(order_id)
    if not order:
        await callback.answer("Purchase record not found.", show_alert=True)
        return

    pay_method = "👛 Wallet Balance" if (order.get("binance_tx_id") in ["WALLET_BALANCE", "WALLET"]) else "💳 Binance Pay"
    created_at = order.get("created_at", "")[:19]
    qty = int(order.get("quantity") or 1)
    qty_str = f"🔢 <b>Quantity:</b> <code>{qty}x</code>\n" if qty > 1 else ""

    text = (
        f"📦 <b>Purchase Details: #{order['order_id']}</b>\n\n"
        f"🛍️ <b>Product:</b> <b>{order['product_name']}</b>\n"
        f"{qty_str}"
        f"💵 <b>Amount Paid:</b> <code>${order['amount']} USDT</code>\n"
        f"💳 <b>Payment Method:</b> {pay_method}\n"
        f"📅 <b>Date:</b> {created_at}\n"
        f"✅ <b>Status:</b> Completed & Delivered\n\n"
    )

    prod_instr = clean_product_instructions(order.get("delivery_instructions"))
    if order.get("delivered_data"):
        instr_part = (
            f"📋 <b>Instructions:</b>\n<blockquote>{html.escape(prod_instr)}</blockquote>"
            if prod_instr
            else "📋 <b>Instructions:</b>\n<i>Please store your credentials safely. If you encounter any issue, contact support.</i>"
        )
        text += (
            f"🔑 <b>Login Credentials / Account Key:</b>\n"
            f"<code>{html.escape(str(order['delivered_data']))}</code>\n\n"
            f"{instr_part}"
        )

    pay_id = await get_setting("binance_pay_id", "717053382")
    await callback.message.edit_text(
        text,
        reply_markup=single_order_view_keyboard(
            order_id,
            order["status"],
            pay_id,
            credentials=order.get("delivered_data"),
            instructions=prod_instr
        )
    )
    await callback.answer()

@router.callback_query(F.data.startswith("copylogin_"))
async def cb_copy_login_details(callback: CallbackQuery):
    """Fallback 1-tap copy message when Login Details exceed Telegram's 256-char CopyTextButton limit."""
    order_id = callback.data.replace("copylogin_", "", 1).strip()
    order = await get_order(order_id)
    if not order or int(order["telegram_id"]) != callback.from_user.id:
        await callback.answer("Order not found.", show_alert=True)
        return
    creds = (order.get("delivered_data") or "").strip()
    if not creds:
        await callback.answer("No login details found for this order.", show_alert=True)
        return
    await callback.message.answer(
        f"🔑 <b>Login Details (#{html.escape(order_id)})</b>\n"
        f"<i>Tap the box below to copy:</i>\n"
        f"<pre>{html.escape(creds[:3900])}</pre>"
    )
    await callback.answer("Login details ready to copy!")

@router.callback_query(F.data.startswith("copyinstr_"))
async def cb_copy_instructions(callback: CallbackQuery):
    """Fallback 1-tap copy message when Product Instructions exceed Telegram's 256-char CopyTextButton limit."""
    order_id = callback.data.replace("copyinstr_", "", 1).strip()
    order = await get_order(order_id)
    if not order or int(order["telegram_id"]) != callback.from_user.id:
        await callback.answer("Order not found.", show_alert=True)
        return
    instr = clean_product_instructions(order.get("delivery_instructions"))
    if not instr:
        await callback.answer("No instructions for this product.", show_alert=True)
        return
    await callback.message.answer(
        f"📋 <b>Instructions (#{html.escape(order_id)})</b>\n"
        f"<i>Tap the box below to copy:</i>\n"
        f"<pre>{html.escape(instr[:3900])}</pre>"
    )
    await callback.answer("Instructions ready to copy!")
