import asyncio
import os
import uuid
from pathlib import Path
from fastapi import FastAPI, Request, Form, Depends, HTTPException, status, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import BASE_DIR, ADMIN_USERNAME, DATA_DIR, UPLOADS_DIR
from cloud_backup import (
    get_backup_status,
    sync_backup_to_cloud,
    create_backup_archive,
    restore_from_bytes,
    schedule_cloud_backup,
    VAULT_FILENAME
)
from database import (
    get_db,
    verify_password,
    hash_password,
    get_dashboard_stats,
    get_all_orders,
    get_order,
    get_products,
    get_product,
    add_product,
    update_product,
    delete_product,
    get_categories,
    add_category,
    delete_category,
    get_stock_items,
    add_stock_items,
    pop_available_stock,
    fulfill_order_and_get_stock,
    delete_stock_item,
    create_order,
    submit_order_tx_id,
    is_txid_used,
    complete_order,
    cancel_order,
    get_setting,
    get_all_settings,
    update_settings,
    get_all_user_ids,
    get_all_users,
    get_user_orders,
    update_user_balance,
    set_user_balance,
    get_user_profile,
    save_or_update_user,
    create_and_pay_wallet_order,
    create_web_login_code,
    get_web_login_status,
    consume_web_login_code,
    get_providers,
    get_provider,
    add_provider,
    update_provider,
    delete_provider,
    update_provider_balance,
    update_provider_sync_settings,
    set_provider_auto_import_new,
    get_qamify_provider,
    upsert_qamify_provider,
    get_excluded_provider_products,
    clear_excluded_provider_products,
    sync_provider_catalog,
    sync_all_active_providers_stock
)
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from binance import test_binance_api_credentials, verify_binance_pay_transaction
from payment_processor import process_binance_order_payment
from reseller_api import (
    test_provider_connection,
    check_provider_balance,
    fetch_provider_products,
    get_sample_provider_products
)
from web.auth import (
    create_session_token,
    get_current_admin,
    COOKIE_NAME,
    USER_COOKIE_NAME,
    create_user_session_token,
    verify_tg_magic_link_token,
    get_logged_in_telegram_id
)
from bot.bot_instance import get_bot, send_user_notification, notify_admin
from web.storefront import (
    STORE_CATEGORIES,
    HERO_SHOWCASE_BRANDS,
    enrich_store_product
)

web_app = FastAPI(title="Foxzen Bot Web Admin")

# Templates & Static Files
templates_dir = BASE_DIR / "web" / "templates"
templates = Jinja2Templates(directory=str(templates_dir))
static_dir = BASE_DIR / "web" / "static"
web_app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# Persistent uploads folder (auto-backed up in Cloud Vault & survives persistent volume mounts)
uploads_dir = UPLOADS_DIR
uploads_dir.mkdir(parents=True, exist_ok=True)
web_app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

async def _save_uploaded_image(image_file: UploadFile) -> str:
    """Saves an uploaded image file to persistent uploads_dir and returns '/uploads/<filename>'."""
    if not image_file or not image_file.filename:
        return ""
    content = await image_file.read()
    if not content:
        return ""
    ext = Path(image_file.filename).suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        ext = ".jpg"
    fname = f"prod_{uuid.uuid4().hex[:12]}{ext}"
    out_path = uploads_dir / fname
    with open(out_path, "wb") as f:
        f.write(content)
    schedule_cloud_backup(reason="image_upload", urgent=True)
    return f"/uploads/{fname}"

# --- Public Auth Routes ---
@web_app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = None):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": error})

@web_app.post("/login")
async def login_action(username: str = Form(...), password: str = Form(...)):
    stored_username = await get_setting("admin_username", ADMIN_USERNAME)
    stored_password_hash = await get_setting("admin_password_hash")
    
    if username == stored_username and verify_password(password, stored_password_hash):
        response = RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
        token = create_session_token(username)
        response.set_cookie(
            key=COOKIE_NAME,
            value=token,
            max_age=7 * 24 * 3600,
            httponly=True,
            samesite="lax"
        )
        return response
    else:
        return RedirectResponse(url="/login?error=Invalid+username+or+password", status_code=status.HTTP_303_SEE_OTHER)

@web_app.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(COOKIE_NAME)
    return response

# --- Public Qamify-Style Foxzen Digital Storefront & Unified Telegram Account ---
async def _get_web_user_profile(request: Request):
    uid = get_logged_in_telegram_id(request)
    if not uid:
        return None
    try:
        return await get_user_profile(uid)
    except Exception:
        return None

async def _load_store_context(request: Request = None) -> dict:
    """Loads sanitized live products, sold counts, support link, live ticker & logged-in Telegram user."""
    raw_products = await get_products(active_only=True)
    sold_map = {}
    total_completed = 0
    try:
        async with get_db() as db:
            cur = await db.execute(
                "SELECT product_id, COALESCE(SUM(COALESCE(quantity, 1)), 0) FROM orders WHERE status = 'COMPLETED' GROUP BY product_id"
            )
            for pid, cnt in await cur.fetchall():
                if pid is not None:
                    sold_map[int(pid)] = int(cnt or 0)
            c2 = await db.execute("SELECT COALESCE(SUM(COALESCE(quantity, 1)), 0) FROM orders WHERE status = 'COMPLETED'")
            total_completed = int((await c2.fetchone())[0] or 0)
    except Exception:
        pass

    enriched = [enrich_store_product(p, sold_map=sold_map) for p in raw_products]
    in_stock_list = [p for p in enriched if p["in_stock"] > 0]

    support_raw = (await get_setting("support_link", "@foxzen_Digital") or "@foxzen_Digital").strip()
    if support_raw.lower() in ("", "@admin"):
        support_raw = "@foxzen_Digital"
    support_url = support_raw if support_raw.startswith("http") else f"https://t.me/{support_raw.lstrip('@')}"
    support_handle = support_raw if support_raw.startswith("@") else f"@{support_raw.split('/')[-1]}"

    # Build ticker items from top in-stock items
    ticker_source = in_stock_list[:8] if in_stock_list else enriched[:6]
    ticker_items = [
        {
            "id": p["id"],
            "name": p["name"],
            "mono": p["mono"],
            "brand_icon_url": p["brand_icon_url"],
            "tile_bg": p["tile_bg"],
            "tile_fg": p["tile_fg"],
        }
        for p in ticker_source
    ]

    current_user = await _get_web_user_profile(request) if request else None

    return {
        "products": enriched,
        "in_stock_products": in_stock_list,
        "total_completed": total_completed,
        "support_handle": support_handle,
        "support_url": support_url,
        "ticker_items": ticker_items,
        "current_user": current_user,
    }

@web_app.get("/", response_class=HTMLResponse)
async def public_storefront_home(request: Request, cat: str = "all", tg_auth: str = None):
    # Zero-click auto-login when redirected from @foxzen_bot ('BUY ON WEBSITE' / 'Open Foxzen Store')
    if tg_auth:
        uid = verify_tg_magic_link_token(tg_auth.strip())
        if uid:
            resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
            resp.set_cookie(
                key=USER_COOKIE_NAME,
                value=create_user_session_token(uid),
                max_age=30 * 24 * 3600,
                httponly=True,
                samesite="lax"
            )
            return resp

    ctx = await _load_store_context(request)
    products = ctx["products"]
    in_stock = ctx["in_stock_products"]

    cat_counts = {}
    for p in products:
        cat_counts[p["category_slug"]] = cat_counts.get(p["category_slug"], 0) + 1

    categories = [{**c, "count": cat_counts.get(c["slug"], 0)} for c in STORE_CATEGORIES]
    total_orders = ctx["total_completed"]
    orders_display = f"{total_orders:,}" if total_orders > 0 else "24/7"

    return templates.TemplateResponse(request=request, name="store_home.html", context={
        "store_page": "home",
        "products": products,
        "categories": categories,
        "selected_cat": cat if cat in cat_counts else "all",
        "hero_brands": HERO_SHOWCASE_BRANDS,
        "store_stats": {
            "total_products": len(products),
            "in_stock_products": len(in_stock),
            "total_orders_display": orders_display,
        },
        "current_user": ctx["current_user"],
        "support_handle": ctx["support_handle"],
        "support_url": ctx["support_url"],
        "ticker_items": ctx["ticker_items"],
    })

@web_app.get("/auth/telegram", response_class=HTMLResponse)
async def telegram_login_page(request: Request, next: str = "/"):
    ctx = await _load_store_context(request)
    safe_next = next if (next and next.startswith("/")) else "/"
    if ctx["current_user"]:
        return RedirectResponse(url=safe_next, status_code=status.HTTP_303_SEE_OTHER)
    login_code = uuid.uuid4().hex[:16]
    await create_web_login_code(login_code)
    return templates.TemplateResponse(request=request, name="store_login.html", context={
        "store_page": "login",
        "login_code": login_code,
        "next_url": safe_next,
        "current_user": None,
        "support_handle": ctx["support_handle"],
        "support_url": ctx["support_url"],
        "ticker_items": ctx["ticker_items"],
    })

@web_app.get("/auth/telegram/poll/{code}")
async def telegram_login_poll(code: str):
    st = await get_web_login_status(code.strip())
    return JSONResponse(content={"status": st.get("status", "INVALID")})

@web_app.get("/auth/telegram/complete/{code}")
async def telegram_login_complete(code: str, next: str = "/"):
    uid = await consume_web_login_code(code.strip())
    safe_next = next if (next and next.startswith("/")) else "/"
    if not uid:
        return RedirectResponse(url="/auth/telegram", status_code=status.HTTP_303_SEE_OTHER)
    resp = RedirectResponse(url=safe_next, status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        key=USER_COOKIE_NAME,
        value=create_user_session_token(uid),
        max_age=30 * 24 * 3600,
        httponly=True,
        samesite="lax"
    )
    return resp

@web_app.get("/auth/logout")
async def customer_logout():
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(USER_COOKIE_NAME)
    return resp

@web_app.get("/my-orders", response_class=HTMLResponse)
async def customer_my_orders_page(request: Request):
    ctx = await _load_store_context(request)
    user = ctx["current_user"]
    if not user:
        return RedirectResponse(url="/auth/telegram?next=/my-orders", status_code=status.HTTP_303_SEE_OTHER)

    from bot.keyboards import clean_product_instructions
    raw_orders = await get_user_orders(user["telegram_id"], limit=50, status=None)
    orders = []
    for o in raw_orders:
        if o.get("status") == "CANCELLED":
            continue
        o["clean_instructions"] = clean_product_instructions(o.get("delivery_instructions"))
        orders.append(o)

    return templates.TemplateResponse(request=request, name="store_orders.html", context={
        "store_page": "orders",
        "profile": user,
        "orders": orders,
        "current_user": user,
        "support_handle": ctx["support_handle"],
        "support_url": ctx["support_url"],
        "ticker_items": ctx["ticker_items"],
    })

@web_app.get("/product/{product_id}", response_class=HTMLResponse)
async def public_storefront_product(request: Request, product_id: int):
    ctx = await _load_store_context(request)
    match = next((p for p in ctx["products"] if p["id"] == product_id), None)
    if not match:
        return RedirectResponse(url="/#products", status_code=status.HTTP_303_SEE_OTHER)

    related = [
        p for p in ctx["in_stock_products"]
        if p["id"] != product_id and p["category_slug"] == match["category_slug"]
    ][:4]
    if len(related) < 4:
        extra = [
            p for p in ctx["in_stock_products"]
            if p["id"] != product_id and p["id"] not in {r["id"] for r in related}
        ][: 4 - len(related)]
        related.extend(extra)

    return templates.TemplateResponse(request=request, name="store_product.html", context={
        "store_page": "product",
        "product": match,
        "related_products": related,
        "current_user": ctx["current_user"],
        "support_handle": ctx["support_handle"],
        "support_url": ctx["support_url"],
        "ticker_items": ctx["ticker_items"],
    })

@web_app.get("/checkout/{product_id}", response_class=HTMLResponse)
async def public_storefront_checkout_page(request: Request, product_id: int, qty: int = 1, error: str = None):
    ctx = await _load_store_context(request)
    match = next((p for p in ctx["products"] if p["id"] == product_id), None)
    if not match or match["in_stock"] <= 0:
        return RedirectResponse(url=f"/product/{product_id}" if match else "/#products", status_code=status.HTTP_303_SEE_OTHER)

    max_q = 100 if match["unlimited"] else match["in_stock"]
    safe_qty = max(1, min(max_q, int(qty or 1)))
    total_amount = round(match["price"] * safe_qty, 2)
    binance_pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    binance_qr_url = (await get_setting("qr_code_url", "") or "").strip() or "/static/binance_qr.png"

    return templates.TemplateResponse(request=request, name="store_checkout.html", context={
        "store_page": "checkout",
        "product": match,
        "qty": safe_qty,
        "total_amount": total_amount,
        "binance_pay_id": binance_pay_id,
        "binance_qr_url": binance_qr_url,
        "error_msg": error,
        "delivered": None,
        "pending_order": None,
        "current_user": ctx["current_user"],
        "support_handle": ctx["support_handle"],
        "support_url": ctx["support_url"],
        "ticker_items": ctx["ticker_items"],
    })

@web_app.post("/checkout/{product_id}/wallet", response_class=HTMLResponse)
async def public_storefront_wallet_checkout(request: Request, product_id: int, qty: int = Form(1)):
    """1-Click Instant Purchase on Website using the customer's Unified Foxzen Telegram Wallet!"""
    ctx = await _load_store_context(request)
    user = ctx["current_user"]
    if not user:
        return RedirectResponse(url=f"/auth/telegram?next=/checkout/{product_id}?qty={qty}", status_code=status.HTTP_303_SEE_OTHER)

    match = next((p for p in ctx["products"] if p["id"] == product_id), None)
    if not match or match["in_stock"] <= 0:
        return RedirectResponse(url="/#products", status_code=status.HTTP_303_SEE_OTHER)

    max_q = 100 if match["unlimited"] else match["in_stock"]
    safe_qty = max(1, min(max_q, int(qty or 1)))
    total_amount = round(match["price"] * safe_qty, 2)
    binance_pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    binance_qr_url = (await get_setting("qr_code_url", "") or "").strip() or "/static/binance_qr.png"

    res = await create_and_pay_wallet_order(user["telegram_id"], product_id, quantity=safe_qty)
    if not res.get("success"):
        err = res.get("error", "Purchase failed")
        if err == "insufficient_balance":
            err = f"Insufficient wallet balance (${user['balance']:.2f} available, ${total_amount:.2f} required)."
        elif err == "out_of_stock":
            err = "Sorry, this product just went out of stock!"
        return templates.TemplateResponse(request=request, name="store_checkout.html", context={
            "store_page": "checkout",
            "product": match,
            "qty": safe_qty,
            "total_amount": total_amount,
            "binance_pay_id": binance_pay_id,
            "binance_qr_url": binance_qr_url,
            "error_msg": err,
            "delivered": None,
            "pending_order": None,
            "current_user": user,
            "support_handle": ctx["support_handle"],
            "support_url": ctx["support_url"],
            "ticker_items": ctx["ticker_items"],
        })

    order_id = res["order_id"]
    creds = res["delivered_data"]
    updated_user = await get_user_profile(user["telegram_id"])

    # Also deliver a synced copy straight into the buyer's @foxzen_bot chat!
    try:
        import html as _html
        from bot.keyboards import delivery_success_keyboard
        instr_block = (
            f"\n\n📋 <b>Instructions:</b>\n<blockquote>{_html.escape(match['instructions'])}</blockquote>"
            if match["instructions"] else ""
        )
        await send_user_notification(
            user["telegram_id"],
            f"🎉 <b>Website Purchase Delivered (Wallet)!</b>\n\n"
            f"📦 <b>Order ID:</b> <code>#{order_id}</code>\n"
            f"🛍️ <b>Product:</b> {_html.escape(str(res['product_name']))}\n"
            f"💵 <b>Paid:</b> <code>${res['amount']:.2f} USDT</code>\n"
            f"💰 <b>Remaining Wallet:</b> <code>${res['remaining_balance']:.2f} USDT</code>\n\n"
            f"🔑 <b>Your Login Details / Credentials:</b>\n"
            f"<code>{_html.escape(str(creds))}</code>{instr_block}",
            reply_markup=delivery_success_keyboard(order_id, credentials=creds, instructions=match["instructions"])
        )
    except Exception:
        pass

    # Alert Admin via @foxzenadmin_bot
    try:
        await notify_admin(
            f"🌐⚡ <b>Website Wallet Purchase Delivered!</b>\n\n"
            f"📦 Order: <code>#{order_id}</code>\n"
            f"👤 Buyer: @{user.get('username') or 'N/A'} (ID: <code>{user['telegram_id']}</code>)\n"
            f"🛍️ Product: <b>{res['product_name']}</b> ({safe_qty}x)\n"
            f"💵 Paid: <b>${res['amount']:.2f} USDT</b> (Unified Wallet)\n"
            f"💳 Buyer Wallet Left: <code>${res['remaining_balance']:.2f} USDT</code>"
        )
    except Exception:
        pass

    return templates.TemplateResponse(request=request, name="store_checkout.html", context={
        "store_page": "checkout",
        "product": match,
        "qty": safe_qty,
        "total_amount": total_amount,
        "binance_pay_id": binance_pay_id,
        "error_msg": None,
        "delivered": {"order_id": order_id, "credentials": creds},
        "pending_order": None,
        "current_user": updated_user,
        "support_handle": ctx["support_handle"],
        "support_url": ctx["support_url"],
        "ticker_items": ctx["ticker_items"],
    })

@web_app.post("/checkout/{product_id}", response_class=HTMLResponse)
async def public_storefront_checkout_submit(
    request: Request,
    product_id: int,
    qty: int = Form(1),
    binance_tx_id: str = Form(...),
    telegram_id: str = Form("")
):
    ctx = await _load_store_context(request)
    match = next((p for p in ctx["products"] if p["id"] == product_id), None)
    if not match or match["in_stock"] <= 0:
        return RedirectResponse(url="/#products", status_code=status.HTTP_303_SEE_OTHER)

    max_q = 100 if match["unlimited"] else match["in_stock"]
    safe_qty = max(1, min(max_q, int(qty or 1)))
    total_amount = round(match["price"] * safe_qty, 2)
    binance_pay_id = (await get_setting("binance_pay_id", "717053382") or "717053382").strip()
    binance_qr_url = (await get_setting("qr_code_url", "") or "").strip() or "/static/binance_qr.png"
    clean_tx = binance_tx_id.strip()

    def _render(error_msg=None, delivered=None, pending_order=None):
        return templates.TemplateResponse(request=request, name="store_checkout.html", context={
            "store_page": "checkout",
            "product": match,
            "qty": safe_qty,
            "total_amount": total_amount,
            "binance_pay_id": binance_pay_id,
            "binance_qr_url": binance_qr_url,
            "error_msg": error_msg,
            "delivered": delivered,
            "pending_order": pending_order,
            "current_user": ctx["current_user"],
            "support_handle": ctx["support_handle"],
            "support_url": ctx["support_url"],
            "ticker_items": ctx["ticker_items"],
        })

    from binance import validate_tx_id_format
    ok_fmt, fmt_err = validate_tx_id_format(clean_tx)
    if not ok_fmt:
        return _render(error_msg=fmt_err)

    if await is_txid_used(clean_tx):
        return _render(error_msg="⛔ This Binance Transaction ID has already been redeemed! Reusing a Transaction ID is strictly blocked.")

    logged_uid = ctx["current_user"]["telegram_id"] if ctx["current_user"] else 0
    buyer_tg_id = int(telegram_id.strip()) if telegram_id.strip().isdigit() else logged_uid
    order_id = f"WEB-{uuid.uuid4().hex[:6].upper()}"
    prod_display = f"{match['name']} (x{safe_qty})" if safe_qty > 1 else match["name"]

    await create_order(
        order_id=order_id,
        telegram_id=buyer_tg_id,
        product_id=product_id,
        product_name=prod_display,
        amount=total_amount,
        quantity=safe_qty
    )

    res = await process_binance_order_payment(
        order_id=order_id,
        submitted_tx=clean_tx,
        telegram_id=buyer_tg_id,
        username=(ctx["current_user"].get("username") if ctx["current_user"] else None),
        is_background=False,
    )
    outcome = res.get("outcome")

    if outcome == "ALREADY_USED":
        await cancel_order(order_id, reason="Duplicate / already-used Binance TxID")
        return _render(error_msg="⛔ This Binance Transaction ID has already been redeemed! Reusing a Transaction ID is strictly blocked.")

    if outcome in ("INVALID_FORMAT", "REJECTED", "NOT_FOUND"):
        await cancel_order(order_id, reason=f"Binance check failed ({res.get('reason') or outcome})")
        return _render(error_msg=res.get("error") or "Invalid or unconfirmed Binance Transaction ID.")

    if outcome == "UNDERPAID":
        recv = float(res.get("received_amount") or 0.0)
        short = float(res.get("shortfall") or max(0.0, total_amount - recv))
        new_bal = res.get("new_wallet_balance")
        canon_tx = res.get("canonical_tx_id") or clean_tx
        if buyer_tg_id > 0:
            try:
                await send_user_notification(
                    buyer_tg_id,
                    f"⚠️ <b>Website Order Underpaid — Credited to Wallet!</b>\n\n"
                    f"Order: <b>#{order_id}</b> ({prod_display})\n"
                    f"Required: <b>${total_amount:.2f} USDT</b> | Received: <b>${recv:.2f} USDT</b> (Short by <b>${short:.2f}</b>)\n\n"
                    f"👛 Your received <b>+${recv:.2f} USDT</b> has been added to your Foxzen Wallet (New Balance: <b>${float(new_bal or recv):.2f} USDT</b>).\n"
                    f"Top up ${short:.2f} more to buy with 1-click from Wallet!"
                )
            except Exception:
                pass
        try:
            await notify_admin(
                f"🌐⚠️ <b>Website Underpayment Credited to Wallet</b>\n\n"
                f"📦 Order: <code>#{order_id}</code> (NOT delivered)\n"
                f"🛍️ Product: <b>{prod_display}</b>\n"
                f"💵 Expected: <code>${total_amount:.2f}</code> | Received: <code>${recv:.2f}</code> (Short: <code>${short:.2f}</code>)\n"
                f"👤 Telegram ID: <code>{buyer_tg_id or 'Web Guest'}</code>\n"
                f"🧾 Locked TxID: <code>{canon_tx}</code>"
            )
        except Exception:
            pass
        wallet_note = (
            f" Your received ${recv:.2f} USDT has been safely added to your Foxzen Wallet (Balance: ${float(new_bal or recv):.2f} USDT). Top up ${short:.2f} more and pay with Wallet!"
            if buyer_tg_id > 0
            else f" Contact {ctx['support_handle']} with Order #{order_id} & TxID {canon_tx} to claim your ${recv:.2f} USDT credit."
        )
        return _render(error_msg=f"⚠️ Payment Short! Required ${total_amount:.2f} USDT, received ${recv:.2f} USDT (short by ${short:.2f}).{wallet_note}")

    if outcome == "DELIVERED":
        creds = res["delivered_data"]
        recv = float(res.get("received_amount") or total_amount)
        extra = float(res.get("extra_amount") or 0.0)
        new_bal = res.get("new_wallet_balance")
        canon_tx = res.get("canonical_tx_id") or clean_tx
        if buyer_tg_id > 0:
            import html as _html
            from bot.keyboards import delivery_success_keyboard
            instr_block = (
                f"\n\n📋 <b>Instructions:</b>\n<blockquote>{_html.escape(match['instructions'])}</blockquote>"
                if match["instructions"] else ""
            )
            extra_tg_line = (
                f"\n\n💎 <b>Overpayment Bonus:</b> Extra <b>+${extra:.2f} USDT</b> was automatically added to your Foxzen Wallet"
                + (f" (Balance: <b>${float(new_bal):.2f} USDT</b>)!" if new_bal is not None else "!")
                if extra > 0 else ""
            )
            try:
                await send_user_notification(
                    buyer_tg_id,
                    f"🎉 <b>Website Order Delivered!</b>\n\n"
                    f"Order ID: <b>#{order_id}</b>\n"
                    f"Product: <b>{_html.escape(prod_display)}</b>\n\n"
                    f"🔑 <b>Your Login Details / Credentials:</b>\n"
                    f"<code>{_html.escape(str(creds))}</code>{instr_block}{extra_tg_line}",
                    reply_markup=delivery_success_keyboard(order_id, credentials=creds, instructions=match["instructions"])
                )
            except Exception:
                pass
        try:
            extra_adm = f"\n💎 Extra Credited to Wallet: <b>+${extra:.2f} USDT</b>" if extra > 0 else ""
            await notify_admin(
                f"🌐⚡ <b>Website Order Auto-Delivered!</b>\n\n"
                f"📦 Order: <code>#{order_id}</code>\n"
                f"🛍️ Product: <b>{prod_display}</b>\n"
                f"💵 Paid: <b>${recv:.2f} USDT</b> (Expected ${total_amount:.2f}){extra_adm}\n"
                f"🧾 Locked TxID: <code>{canon_tx}</code>"
            )
        except Exception:
            pass
        if ctx["current_user"] and buyer_tg_id == ctx["current_user"]["telegram_id"] and new_bal is not None:
            ctx["current_user"]["balance"] = float(new_bal)
        return _render(delivered={
            "order_id": order_id,
            "credentials": creds,
            "extra_amount": extra,
            "new_wallet_balance": new_bal,
        })

    if outcome == "PAID_DELIVERY_ISSUE":
        try:
            await notify_admin(
                f"🚨🌐 <b>URGENT: Website Paid Order Delivery Issue #{order_id}!</b>\n"
                f"Product: <b>{prod_display}</b>\n"
                f"Reason: {res.get('error')}\n"
                f"Locked TxID: <code>{res.get('canonical_tx_id') or clean_tx}</code>"
            )
        except Exception:
            pass
        return _render(pending_order={
            "order_id": order_id,
            "tx_id": clean_tx,
            "note": "Payment verified! Our admin has been alerted to complete your delivery right away."
        })

    # Fallback: PENDING_API_ISSUE
    try:
        await notify_admin(
            f"🌐🔔 <b>Website Order Pending Auto-Verification ({res.get('reason') or 'API_ISSUE'})</b>\n\n"
            f"📦 Order: <code>#{order_id}</code>\n"
            f"🛍️ Product: <b>{prod_display}</b> (${total_amount:.2f} USDT)\n"
            f"🧾 Binance TxID: <code>{clean_tx}</code>\n"
            f"👤 Telegram ID: <code>{buyer_tg_id or 'Web Guest'}</code>\n"
            f"⚙️ API Diagnostic: <i>{res.get('error') or 'API unavailable'}</i>\n"
            f"👉 Auto-retries every 30s or approve in Web Dashboard ➔ /orders"
        )
    except Exception:
        pass
    note = "Binance verification is queued — our system automatically re-checks every 30 seconds and delivers once confirmed."
    return _render(pending_order={"order_id": order_id, "tx_id": clean_tx, "note": note})

@web_app.get("/api/store/products")
async def public_store_products_json():
    ctx = await _load_store_context()
    return JSONResponse(content={
        "ok": True,
        "count": len(ctx["in_stock_products"]),
        "products": ctx["in_stock_products"]
    })

# --- Protected Admin Routes ---
@web_app.get("/admin", response_class=HTMLResponse)
async def admin_shortcut(admin: str = Depends(get_current_admin)):
    return RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)

@web_app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request, alert: str = None, admin: str = Depends(get_current_admin)):
    stats = await get_dashboard_stats()
    recent_orders = await get_all_orders(limit=8)
    bot_token = await get_setting("telegram_bot_token")
    
    return templates.TemplateResponse(request=request, name="dashboard.html", context={
        "active_page": "dashboard",
        "stats": stats,
        "recent_orders": recent_orders,
        "bot_configured": bool(bot_token and bot_token.strip()),
        "alert_msg": alert,
        "alert_type": "success" if alert else None
    })

@web_app.get("/products", response_class=HTMLResponse)
async def products_page(request: Request, category_id: int = None, alert: str = None, admin: str = Depends(get_current_admin)):
    categories = await get_categories()
    products = await get_products(category_id=category_id)
    providers = await get_providers(active_only=True)
    
    return templates.TemplateResponse(request=request, name="products.html", context={
        "active_page": "products",
        "categories": categories,
        "products": products,
        "providers": providers,
        "selected_cat": category_id,
        "alert_msg": alert,
        "alert_type": "success" if alert else None
    })

@web_app.post("/products/create")
async def create_product_action(
    name: str = Form(...),
    price: float = Form(...),
    category_id: str = Form(None),
    image_url: str = Form(""),
    image_file: UploadFile = File(None),
    description: str = Form(""),
    delivery_instructions: str = Form(""),
    fulfillment_type: str = Form("LOCAL"),
    provider_id: str = Form(None),
    provider_product_id: str = Form(""),
    provider_price: float = Form(0.0),
    admin: str = Depends(get_current_admin)
):
    cat_id = int(category_id) if category_id and category_id.isdigit() else None
    prov_id = int(provider_id) if provider_id and provider_id.isdigit() else None
    uploaded_path = await _save_uploaded_image(image_file)
    final_img = uploaded_path or image_url.strip()
    await add_product(
        category_id=cat_id,
        name=name.strip(),
        description=description.strip(),
        price=price,
        delivery_instructions=delivery_instructions.strip(),
        image_url=final_img,
        fulfillment_type=fulfillment_type,
        provider_id=prov_id,
        provider_product_id=provider_product_id.strip() if provider_product_id else None,
        provider_price=provider_price
    )
    return RedirectResponse(url="/products?alert=Product+added+successfully", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/products/{product_id}/edit")
async def edit_product_action(
    product_id: int,
    name: str = Form(...),
    price: float = Form(...),
    category_id: str = Form(None),
    image_url: str = Form(""),
    image_file: UploadFile = File(None),
    description: str = Form(""),
    delivery_instructions: str = Form(""),
    is_active: str = Form("0"),
    fulfillment_type: str = Form("LOCAL"),
    provider_id: str = Form(None),
    provider_product_id: str = Form(""),
    provider_price: float = Form(0.0),
    admin: str = Depends(get_current_admin)
):
    cat_id = int(category_id) if category_id and category_id.isdigit() else None
    prov_id = int(provider_id) if provider_id and provider_id.isdigit() else None
    active_val = 1 if is_active == "1" else 0
    uploaded_path = await _save_uploaded_image(image_file)
    final_img = uploaded_path or image_url.strip()
    await update_product(
        product_id=product_id,
        category_id=cat_id,
        name=name.strip(),
        description=description.strip(),
        price=price,
        delivery_instructions=delivery_instructions.strip(),
        is_active=active_val,
        image_url=final_img,
        fulfillment_type=fulfillment_type,
        provider_id=prov_id,
        provider_product_id=provider_product_id.strip() if provider_product_id else None,
        provider_price=provider_price
    )
    return RedirectResponse(url="/products?alert=Product+updated+successfully", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/products/{product_id}/delete")
async def delete_product_action(product_id: int, admin: str = Depends(get_current_admin)):
    await delete_product(product_id)
    return RedirectResponse(url="/products?alert=Product+deleted", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/categories/create")
async def create_category_action(
    name: str = Form(...),
    icon: str = Form("📁"),
    description: str = Form(""),
    admin: str = Depends(get_current_admin)
):
    await add_category(name.strip(), description.strip(), icon.strip() or "📁")
    return RedirectResponse(url="/products?alert=Category+created", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/categories/{category_id}/delete")
async def delete_category_action(category_id: int, admin: str = Depends(get_current_admin)):
    await delete_category(category_id)
    return RedirectResponse(url="/products?alert=Category+deleted", status_code=status.HTTP_303_SEE_OTHER)

@web_app.get("/stock", response_class=HTMLResponse)
async def stock_page(request: Request, product_id: int = None, alert: str = None, error: str = None, admin: str = Depends(get_current_admin)):
    products = await get_products()
    selected_p_id = product_id or (products[0]["id"] if products else None)
    
    current_product = None
    stock_items = []
    if selected_p_id:
        current_product = await get_product(selected_p_id)
        stock_items = await get_stock_items(selected_p_id)
        
    return templates.TemplateResponse(request=request, name="stock.html", context={
        "active_page": "stock",
        "products": products,
        "selected_product_id": selected_p_id,
        "current_product": current_product,
        "stock_items": stock_items,
        "alert_msg": alert or error,
        "alert_type": "error" if error else ("success" if alert else None)
    })

@web_app.post("/stock/add")
async def add_stock_action(
    product_id: int = Form(...),
    bulk_items: str = Form(...),
    admin: str = Depends(get_current_admin)
):
    lines = [line.strip() for line in bulk_items.splitlines() if line.strip()]
    count = await add_stock_items(product_id, lines)
    return RedirectResponse(url=f"/stock?product_id={product_id}&alert=Successfully+added+{count}+items+to+stock", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/stock/{stock_id}/delete")
async def delete_stock_action(
    stock_id: int,
    product_id: str = Form(None),
    admin: str = Depends(get_current_admin)
):
    await delete_stock_item(stock_id)
    redirect_url = f"/stock?product_id={product_id}&alert=Stock+item+deleted" if product_id else "/stock?alert=Stock+item+deleted"
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_303_SEE_OTHER)

@web_app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request, status: str = None, alert: str = None, error: str = None, admin: str = Depends(get_current_admin)):
    orders = await get_all_orders(status=status)
    return templates.TemplateResponse(request=request, name="orders.html", context={
        "active_page": "orders",
        "orders": orders,
        "current_status": status,
        "alert_msg": alert or error,
        "alert_type": "error" if error else ("success" if alert else None)
    })

@web_app.post("/orders/{order_id}/approve")
async def approve_order_action(order_id: str, admin: str = Depends(get_current_admin)):
    order = await get_order(order_id)
    if not order:
        return RedirectResponse(url="/orders?error=Order+not+found", status_code=status.HTTP_303_SEE_OTHER)
        
    if order["status"] == "COMPLETED":
        return RedirectResponse(url="/orders?alert=Order+is+already+completed", status_code=status.HTTP_303_SEE_OTHER)

    # Deliver via Stock or Reseller Provider API
    fulfil_res = await fulfill_order_and_get_stock(order_id)
    if not fulfil_res.get("success"):
        err = fulfil_res.get("error", "Failed to retrieve stock/credentials")
        return RedirectResponse(
            url=f"/orders?error=Cannot+approve:+{err}",
            status_code=status.HTTP_303_SEE_OTHER
        )

    stock_item = fulfil_res["delivered_data"]

    # Mark completed in DB
    await complete_order(order_id, delivered_data=stock_item)

    # Dispatch to Telegram Bot with separate Copy Login Details + Copy Instructions buttons
    import html as _html
    from bot.keyboards import delivery_success_keyboard, clean_product_instructions
    prod_instr = clean_product_instructions(order.get("delivery_instructions"))
    instr_block = (
        f"📋 <b>Instructions:</b>\n<blockquote>{_html.escape(prod_instr)}</blockquote>\n\n"
        if prod_instr else ""
    )
    delivery_text = (
        f"🎉 <b>Payment Approved by Admin!</b>\n\n"
        f"Order ID: <b>#{order['order_id']}</b>\n"
        f"Product: <b>{_html.escape(str(order['product_name']))}</b>\n\n"
        f"🔑 <b>Your Login Details / Credentials:</b>\n"
        f"<code>{_html.escape(str(stock_item))}</code>\n\n"
        f"{instr_block}"
        f"Thank you for shopping with Foxzen Store!"
    )
    await send_user_notification(
        order["telegram_id"],
        delivery_text,
        reply_markup=delivery_success_keyboard(order_id, credentials=stock_item, instructions=prod_instr)
    )

    msg = f"Order #{order_id} approved"
    if fulfil_res.get("is_api"):
        msg += f" (Auto-purchased via {fulfil_res.get('provider_name')})"
    return RedirectResponse(url=f"/orders?alert={msg}", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/orders/{order_id}/reject")
async def reject_order_action(order_id: str, admin: str = Depends(get_current_admin)):
    order = await get_order(order_id)
    if order:
        await cancel_order(order_id, reason="Rejected by Admin")
        # Notify user
        reject_text = f"❌ Your payment for Order <b>#{order_id}</b> ({order['product_name']}) could not be verified and has been cancelled. If you believe this is a mistake, please contact support."
        await send_user_notification(order["telegram_id"], reject_text)
        
    return RedirectResponse(url=f"/orders?alert=Order+%23{order_id}+marked+as+rejected", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/orders/{order_id}/verify-binance")
async def verify_binance_action(order_id: str, admin: str = Depends(get_current_admin)):
    order = await get_order(order_id)
    if not order:
        return RedirectResponse(url="/orders?error=Order+not+found", status_code=status.HTTP_303_SEE_OTHER)

    if not order.get("binance_tx_id"):
        return RedirectResponse(url="/orders?error=Customer+has+not+submitted+a+Binance+TxID+yet", status_code=status.HTTP_303_SEE_OTHER)

    res = await process_binance_order_payment(
        order_id=order_id,
        submitted_tx=order["binance_tx_id"],
        telegram_id=order.get("telegram_id"),
        is_background=False,
        retry_delay_seconds=0.0,
    )
    outcome = res.get("outcome")

    if outcome == "DELIVERED":
        stock_item = res["delivered_data"]
        extra = float(res.get("extra_amount") or 0.0)
        import html as _html
        from bot.keyboards import delivery_success_keyboard, clean_product_instructions
        prod_instr = clean_product_instructions(order.get("delivery_instructions"))
        instr_block = (
            f"\n\n📋 <b>Instructions:</b>\n<blockquote>{_html.escape(prod_instr)}</blockquote>"
            if prod_instr else ""
        )
        extra_block = (
            f"\n\n💎 <b>Extra Payment Credited to Wallet:</b> +${extra:.2f} USDT"
            if extra > 0 else ""
        )
        delivery_text = (
            f"🎉 <b>Binance Payment Verified!</b>\n\n"
            f"Order ID: <b>#{order['order_id']}</b>\n"
            f"Product: <b>{_html.escape(str(order['product_name']))}</b>\n\n"
            f"🔑 <b>Your Login Details / Credentials:</b>\n"
            f"<code>{_html.escape(str(stock_item))}</code>"
            f"{instr_block}{extra_block}"
        )
        if int(order.get("telegram_id") or 0) > 0:
            await send_user_notification(
                order["telegram_id"],
                delivery_text,
                reply_markup=delivery_success_keyboard(order_id, credentials=stock_item, instructions=prod_instr)
            )
        extra_q = f"+(extra+%2B%24{extra:.2f}+to+wallet)" if extra > 0 else ""
        return RedirectResponse(url=f"/orders?alert=Verified+on+Binance!+Order+%23{order_id}+delivered{extra_q}", status_code=status.HTTP_303_SEE_OTHER)

    if outcome == "UNDERPAID":
        recv = float(res.get("received_amount") or 0.0)
        short = float(res.get("shortfall") or 0.0)
        if int(order.get("telegram_id") or 0) > 0:
            await send_user_notification(
                order["telegram_id"],
                f"⚠️ <b>Payment Short for Order #{order_id}</b>\n\n"
                f"Expected: <b>${float(order['amount']):.2f} USDT</b> | Received: <b>${recv:.2f} USDT</b> (Short by <b>${short:.2f}</b>)\n"
                f"👛 Your received <b>+${recv:.2f} USDT</b> has been automatically credited to your Foxzen Wallet!"
            )
        return RedirectResponse(
            url=f"/orders?alert=Underpaid+order+%23{order_id}+closed:+%24{recv:.2f}+credited+to+buyer+wallet+(short+%24{short:.2f})",
            status_code=status.HTTP_303_SEE_OTHER
        )

    import urllib.parse as _up
    err = _up.quote_plus(str(res.get("error") or "Transaction could not be verified on Binance."))
    return RedirectResponse(url=f"/orders?error=Binance+Check:+{err}", status_code=status.HTTP_303_SEE_OTHER)

@web_app.get("/users", response_class=HTMLResponse)
async def users_page(
    request: Request,
    alert: str = None,
    error: str = None,
    user_id: int = None,
    admin: str = Depends(get_current_admin)
):
    users = await get_all_users()
    total_balance = sum((u.get("balance") or 0.0) for u in users)
    active_wallets = sum(1 for u in users if (u.get("balance") or 0.0) > 0)
    
    return templates.TemplateResponse(request=request, name="users.html", context={
        "active_page": "users",
        "users": users,
        "total_balance": round(total_balance, 2),
        "active_wallets": active_wallets,
        "preselected_user_id": user_id,
        "alert_msg": alert or error,
        "alert_type": "error" if error else ("success" if alert else None)
    })

@web_app.post("/users/add-fund")
async def add_fund_to_user_action(
    telegram_id: int = Form(...),
    amount: float = Form(...),
    action: str = Form("add"),
    note: str = Form(""),
    notify_user: str = Form(""),
    admin: str = Depends(get_current_admin)
):
    # Ensure user exists in database
    user_prof = await get_user_profile(telegram_id)
    if not user_prof or not user_prof.get("telegram_id"):
        await save_or_update_user(telegram_id, username="", first_name=f"User {telegram_id}")

    if action == "set":
        if amount < 0:
            return RedirectResponse(url="/users?error=Balance+cannot+be+negative", status_code=status.HTTP_303_SEE_OTHER)
        new_bal = await set_user_balance(telegram_id, amount)
    elif action == "deduct":
        if amount <= 0:
            return RedirectResponse(url="/users?error=Amount+to+deduct+must+be+greater+than+0", status_code=status.HTTP_303_SEE_OTHER)
        new_bal = await update_user_balance(telegram_id, -amount)
    else:  # add
        if amount <= 0:
            return RedirectResponse(url="/users?error=Amount+must+be+greater+than+0", status_code=status.HTTP_303_SEE_OTHER)
        new_bal = await update_user_balance(telegram_id, amount)

    # Send receipt/notification to user on Telegram
    if notify_user:
        note_str = f"\n📝 <b>Remark:</b> {note.strip()}" if note and note.strip() else ""
        
        if action == "add":
            msg = (
                f"🎉 <b>Wallet Balance Credited!</b>\n\n"
                f"💵 <b>Amount Added:</b> <code>+{amount:.2f} USDT</code>\n"
                f"💰 <b>Updated Available Balance:</b> <code>${new_bal:.2f} USDT</code>"
                f"{note_str}\n\n"
                f"🛍️ <i>Your funds are ready! Tap below to shop with 1-click instant delivery:</i>"
            )
        elif action == "deduct":
            msg = (
                f"ℹ️ <b>Wallet Balance Updated</b>\n\n"
                f"💵 <b>Amount Deducted:</b> <code>-{amount:.2f} USDT</code>\n"
                f"💰 <b>Updated Available Balance:</b> <code>${new_bal:.2f} USDT</code>"
                f"{note_str}"
            )
        else:  # set
            msg = (
                f"ℹ️ <b>Wallet Balance Adjusted</b>\n\n"
                f"💰 <b>Updated Available Balance:</b> <code>${new_bal:.2f} USDT</code>"
                f"{note_str}"
            )

        buttons = [
            [
                InlineKeyboardButton(text="🛍️ Go to Shop", callback_data="nav_products", style="success"),
                InlineKeyboardButton(text="👛 View Wallet", callback_data="nav_wallet", style="primary")
            ]
        ]
        markup = InlineKeyboardMarkup(inline_keyboard=buttons)
        try:
            await send_user_notification(telegram_id, msg, reply_markup=markup)
        except Exception as e:
            print(f"Error sending balance notification: {e}")

    if action == "set":
        verb = f"set to ${new_bal:.2f} USDT for"
    elif action == "deduct":
        verb = "deducted from"
    else:
        verb = "credited to"

    return RedirectResponse(
        url=f"/users?alert=Successfully+{verb}+user+{telegram_id}!+New+Balance:+${new_bal:.2f}+USDT",
        status_code=status.HTTP_303_SEE_OTHER
    )

@web_app.post("/users/{telegram_id}/balance")
async def update_user_balance_route(
    telegram_id: int,
    amount: float = Form(...),
    action: str = Form("add"),
    note: str = Form(""),
    notify_user: str = Form("on"),
    admin: str = Depends(get_current_admin)
):
    if action == "set":
        if amount < 0:
            return RedirectResponse(url="/users?error=Balance+cannot+be+negative", status_code=status.HTTP_303_SEE_OTHER)
        new_bal = await set_user_balance(telegram_id, amount)
    elif action == "deduct":
        if amount <= 0:
            return RedirectResponse(url="/users?error=Amount+to+deduct+must+be+greater+than+0", status_code=status.HTTP_303_SEE_OTHER)
        new_bal = await update_user_balance(telegram_id, -amount)
    else:
        if amount <= 0:
            return RedirectResponse(url="/users?error=Amount+must+be+greater+than+0", status_code=status.HTTP_303_SEE_OTHER)
        new_bal = await update_user_balance(telegram_id, amount)
    
    if notify_user:
        note_str = f"\n📝 <b>Remark:</b> {note.strip()}" if note and note.strip() else ""
        
        if action == "add":
            msg = (
                f"🎉 <b>Wallet Balance Credited!</b>\n\n"
                f"💵 <b>Amount Added:</b> <code>+{amount:.2f} USDT</code>\n"
                f"💰 <b>Updated Available Balance:</b> <code>${new_bal:.2f} USDT</code>"
                f"{note_str}\n\n"
                f"🛍️ <i>You can now purchase products in the shop with instant 1-click delivery!</i>"
            )
        elif action == "deduct":
            msg = (
                f"ℹ️ <b>Wallet Balance Updated</b>\n\n"
                f"💵 <b>Amount Deducted:</b> <code>-{amount:.2f} USDT</code>\n"
                f"💰 <b>Updated Available Balance:</b> <code>${new_bal:.2f} USDT</code>"
                f"{note_str}"
            )
        else:
            msg = (
                f"ℹ️ <b>Wallet Balance Adjusted</b>\n\n"
                f"💰 <b>Updated Available Balance:</b> <code>${new_bal:.2f} USDT</code>"
                f"{note_str}"
            )

        buttons = [
            [
                InlineKeyboardButton(text="🛍️ Go to Shop", callback_data="nav_products", style="success"),
                InlineKeyboardButton(text="👛 View Wallet", callback_data="nav_wallet", style="primary")
            ]
        ]
        markup = InlineKeyboardMarkup(inline_keyboard=buttons)
        try:
            await send_user_notification(telegram_id, msg, reply_markup=markup)
        except Exception:
            pass

    return RedirectResponse(
        url=f"/users?alert=Balance+updated+for+user+{telegram_id}!+New+balance:+${new_bal:.2f}+USDT",
        status_code=status.HTTP_303_SEE_OTHER
    )

@web_app.get("/broadcast", response_class=HTMLResponse)
async def broadcast_page(request: Request, alert: str = None, error: str = None, admin: str = Depends(get_current_admin)):
    users = await get_all_user_ids()
    return templates.TemplateResponse(request=request, name="broadcast.html", context={
        "active_page": "broadcast",
        "total_users": len(users),
        "alert_msg": alert or error,
        "alert_type": "error" if error else ("success" if alert else None)
    })

@web_app.post("/broadcast")
async def broadcast_action(broadcast_text: str = Form(...), admin: str = Depends(get_current_admin)):
    users = await get_all_user_ids()
    sent_count = 0
    bot = get_bot()
    
    if not bot:
        return RedirectResponse(url="/broadcast?error=Telegram+Bot+is+not+running.+Configure+Bot+Token+first.", status_code=status.HTTP_303_SEE_OTHER)
        
    for user_id in users:
        success = await send_user_notification(user_id, broadcast_text)
        if success:
            sent_count += 1
        await asyncio.sleep(0.05) # Rate limiting
        
    return RedirectResponse(url=f"/broadcast?alert=Broadcast+successfully+sent+to+{sent_count}+users!", status_code=status.HTTP_303_SEE_OTHER)

@web_app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, alert: str = None, error: str = None, admin: str = Depends(get_current_admin)):
    settings_dict = await get_all_settings()
    return templates.TemplateResponse(request=request, name="settings.html", context={
        "active_page": "settings",
        "settings": settings_dict,
        "backup_status": get_backup_status(),
        "alert_msg": alert or error,
        "alert_type": "error" if error else ("success" if alert else None)
    })

@web_app.post("/settings/backup-now")
async def trigger_cloud_backup_now(admin: str = Depends(get_current_admin)):
    res = await sync_backup_to_cloud(force=True, reason="web_manual")
    if res.get("success"):
        meta = res.get("meta") or {}
        if res.get("skipped") and res.get("reason") == "empty_db_protected":
            msg = "Database is currently empty — skipped upload to protect existing Cloud Vault."
        else:
            msg = (
                f"Cloud Vault synced! Saved {meta.get('users', 0)} users "
                f"(${meta.get('total_wallet', 0.0):.2f} wallets), "
                f"{meta.get('providers', 0)} Reseller APIs, "
                f"{meta.get('products', 0)} products & {meta.get('orders', 0)} orders."
            )
        return JSONResponse(content={"success": True, "message": msg, "status": get_backup_status()})
    return JSONResponse(content={
        "success": False,
        "message": res.get("error", "Cloud backup failed"),
        "status": get_backup_status()
    })

@web_app.get("/settings/backup-download")
async def download_full_backup(admin: str = Depends(get_current_admin)):
    archive_bytes, _, _ = await create_backup_archive()
    return Response(
        content=archive_bytes,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{VAULT_FILENAME}"'}
    )

@web_app.post("/settings/backup-restore")
async def restore_backup_upload(
    backup_file: UploadFile = File(...),
    admin: str = Depends(get_current_admin)
):
    from urllib.parse import quote_plus
    raw = await backup_file.read()
    if not raw:
        return RedirectResponse(url="/settings?error=Please+select+a+valid+backup+file.", status_code=status.HTTP_303_SEE_OTHER)
    res = await restore_from_bytes(raw, backup_file.filename or VAULT_FILENAME)
    if not res.get("success"):
        return RedirectResponse(
            url=f"/settings?error={quote_plus('Restore failed: ' + str(res.get('error', 'Unknown error')))}",
            status_code=status.HTTP_303_SEE_OTHER
        )
    c = res.get("counts") or {}
    msg = (
        f"Backup restored! Loaded {c.get('users', 0)} users (${c.get('total_wallet', 0.0):.2f} wallets), "
        f"{c.get('providers', 0)} Reseller APIs, {c.get('products', 0)} products & {c.get('orders', 0)} orders."
    )
    return RedirectResponse(url=f"/settings?alert={quote_plus(msg)}", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/settings")
async def update_settings_action(
    binance_pay_id: str = Form(...),
    binance_api_key: str = Form(""),
    binance_api_secret: str = Form(""),
    telegram_bot_token: str = Form(""),
    admin_telegram_id: str = Form(""),
    support_link: str = Form(""),
    welcome_message: str = Form(""),
    welcome_banner_url: str = Form(""),
    admin_username: str = Form("admin"),
    new_password: str = Form(""),
    admin: str = Depends(get_current_admin)
):
    updates = {
        "binance_pay_id": binance_pay_id.strip(),
        "binance_api_key": binance_api_key.strip(),
        "binance_api_secret": binance_api_secret.strip(),
        "telegram_bot_token": telegram_bot_token.strip(),
        "admin_telegram_id": admin_telegram_id.strip(),
        "support_link": support_link.strip(),
        "welcome_message": welcome_message.strip(),
        "welcome_banner_url": welcome_banner_url.strip(),
        "admin_username": admin_username.strip()
    }
    
    if new_password and new_password.strip():
        updates["admin_password_hash"] = hash_password(new_password.strip())
        
    await update_settings(updates)
    
    # Reload bot service in background if token was set
    try:
        from main import start_bot_service
        asyncio.create_task(start_bot_service())
    except Exception as e:
        print(f"Error triggering bot reload: {e}")
        
    return RedirectResponse(url="/settings?alert=Settings+updated+successfully!", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/settings/test-binance")
async def test_binance_api_route(api_key: str = Form(""), api_secret: str = Form(""), admin: str = Depends(get_current_admin)):
    success, msg = await test_binance_api_credentials(api_key.strip(), api_secret.strip())
    return JSONResponse(content={"success": success, "message": msg})

# --- Reseller & Supplier APIs Routes ---
@web_app.get("/providers", response_class=HTMLResponse)
async def providers_page(request: Request, alert: str = None, error: str = None, admin: str = Depends(get_current_admin)):
    providers = await get_providers()
    categories = await get_categories()
    qamify_provider = await get_qamify_provider()
    excluded_counts = {}
    for prv in providers:
        ex_list = await get_excluded_provider_products(prv["id"])
        excluded_counts[prv["id"]] = len(ex_list)
    return templates.TemplateResponse(request=request, name="providers.html", context={
        "active_page": "providers",
        "providers": providers,
        "categories": categories,
        "qamify_provider": qamify_provider,
        "excluded_counts": excluded_counts,
        "alert_msg": alert or error,
        "alert_type": "error" if error else ("success" if alert else None)
    })

@web_app.post("/providers/qamify-setup")
async def qamify_one_click_setup(
    api_key: str = Form(...),
    api_url: str = Form("https://api.qamify.co"),
    markup_percent: float = Form(25.0),
    markup_fixed: float = Form(0.0),
    auto_sync: str = Form("1"),
    import_now: str = Form("1"),
    admin: str = Depends(get_current_admin)
):
    from urllib.parse import quote_plus
    auto_val = 1 if auto_sync == "1" else 0
    pid = await upsert_qamify_provider(
        api_key=api_key.strip(),
        api_url=api_url.strip() or "https://api.qamify.co",
        markup_percent=markup_percent,
        markup_fixed=markup_fixed,
        auto_sync=auto_val
    )
    if import_now == "1":
        res = await sync_provider_catalog(
            pid,
            import_new=True,
            markup_percent=markup_percent,
            markup_fixed=markup_fixed
        )
        if not res.get("success"):
            return RedirectResponse(
                url=f"/providers?error={quote_plus('Qamify saved, but sync failed: ' + str(res.get('error', 'Unknown error')))}",
                status_code=status.HTTP_303_SEE_OTHER
            )
        bal_part = f" | Wallet: ${res['balance']:.2f} USD" if res.get("balance") is not None else ""
        msg = f"Qamify 1-Click Sync Complete! Imported: {res['imported']} new, Updated: {res['updated']} live stock{bal_part}"
        return RedirectResponse(url=f"/providers?alert={quote_plus(msg)}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url="/providers?alert=Qamify+API+saved+successfully!", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/providers/{provider_id}/sync-all")
async def sync_all_provider_products_action(
    provider_id: int,
    markup_percent: str = Form(""),
    markup_fixed: str = Form(""),
    reprice_existing: str = Form("0"),
    admin: str = Depends(get_current_admin)
):
    pct = float(markup_percent) if markup_percent.strip() != "" else None
    fix = float(markup_fixed) if markup_fixed.strip() != "" else None
    if pct is not None or fix is not None:
        prv = await get_provider(provider_id)
        if prv:
            await update_provider_sync_settings(
                provider_id,
                markup_percent=pct if pct is not None else (prv.get("markup_percent") or 25.0),
                markup_fixed=fix if fix is not None else (prv.get("markup_fixed") or 0.0),
                auto_sync=int(prv.get("auto_sync") if prv.get("auto_sync") is not None else 1)
            )
    res = await sync_provider_catalog(
        provider_id,
        import_new=True,
        markup_percent=pct,
        markup_fixed=fix,
        reprice_existing=(reprice_existing == "1")
    )
    return JSONResponse(content=res)

@web_app.post("/providers/{provider_id}/sync-stock")
async def sync_stock_only_action(provider_id: int, admin: str = Depends(get_current_admin)):
    res = await sync_provider_catalog(provider_id, import_new=False)
    return JSONResponse(content=res)

@web_app.post("/providers/{provider_id}/toggle-auto-import")
async def toggle_provider_auto_import_action(
    provider_id: int,
    redirect_to: str = Form("/providers"),
    admin: str = Depends(get_current_admin)
):
    from urllib.parse import quote_plus
    prv = await get_provider(provider_id)
    if not prv:
        return RedirectResponse(url="/providers?error=Provider+not+found", status_code=status.HTTP_303_SEE_OTHER)
    cur_val = int(prv.get("auto_import_new") if prv.get("auto_import_new") is not None else 1)
    new_val = await set_provider_auto_import_new(provider_id, enabled=(cur_val == 0))
    state_label = "ON (New supplier products will auto-add every minute!)" if new_val == 1 else "OFF (Only existing products will sync stock — no new products will auto-add)"
    target = redirect_to if redirect_to in ("/providers", "/products") else "/providers"
    prv_name = prv["name"]
    alert_text = f"{prv_name}: Auto-Add New Products turned {state_label}"
    return RedirectResponse(
        url=f"{target}?alert={quote_plus(alert_text)}",
        status_code=status.HTTP_303_SEE_OTHER
    )

@web_app.post("/providers/{provider_id}/restore-excluded")
async def restore_excluded_products_action(provider_id: int, admin: str = Depends(get_current_admin)):
    count = await clear_excluded_provider_products(provider_id)
    return RedirectResponse(
        url=f"/providers?alert=Restored+{count}+excluded+products.+Click+Sync+All+to+re-import+them.",
        status_code=status.HTTP_303_SEE_OTHER
    )

@web_app.post("/products/sync-live-stock")
async def sync_all_live_stock_web(admin: str = Depends(get_current_admin)):
    from urllib.parse import quote_plus
    results = await sync_all_active_providers_stock()
    if not results:
        return RedirectResponse(url="/products?alert=No+active+API+suppliers+to+sync.", status_code=status.HTTP_303_SEE_OTHER)
    total_upd = sum(r.get("updated", 0) for r in results if r.get("success"))
    total_oos = sum(r.get("out_of_stock", 0) for r in results if r.get("success"))
    msg = f"Live stock synchronized! Updated {total_upd} products ({total_oos} marked out of stock)."
    return RedirectResponse(url=f"/products?alert={quote_plus(msg)}", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/providers/create")
async def create_provider_action(
    name: str = Form(...),
    api_url: str = Form(...),
    api_key: str = Form(...),
    api_secret: str = Form(""),
    admin: str = Depends(get_current_admin)
):
    new_pid = await add_provider(
        name=name.strip(),
        api_url=api_url.strip(),
        api_key=api_key.strip(),
        api_secret=api_secret.strip()
    )
    if "qamify.co" in api_url.lower():
        await sync_provider_catalog(new_pid, import_new=True)
    return RedirectResponse(url="/providers?alert=Supplier+API+connected+successfully!", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/providers/{provider_id}/edit")
async def edit_provider_action(
    provider_id: int,
    name: str = Form(...),
    api_url: str = Form(...),
    api_key: str = Form(...),
    api_secret: str = Form(""),
    is_active: str = Form("0"),
    admin: str = Depends(get_current_admin)
):
    active_val = 1 if is_active == "1" else 0
    await update_provider(
        provider_id=provider_id,
        name=name.strip(),
        api_url=api_url.strip(),
        api_key=api_key.strip(),
        api_secret=api_secret.strip(),
        is_active=active_val
    )
    return RedirectResponse(url="/providers?alert=Supplier+API+updated+successfully!", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/providers/{provider_id}/delete")
async def delete_provider_action(provider_id: int, admin: str = Depends(get_current_admin)):
    await delete_provider(provider_id)
    return RedirectResponse(url="/providers?alert=Supplier+removed+successfully", status_code=status.HTTP_303_SEE_OTHER)

@web_app.post("/providers/{provider_id}/test")
async def test_provider_action(provider_id: int, admin: str = Depends(get_current_admin)):
    provider = await get_provider(provider_id)
    if not provider:
        return JSONResponse(status_code=404, content={"success": False, "message": "Provider not found"})

    res = await test_provider_connection(
        api_url=provider["api_url"],
        api_key=provider["api_key"],
        api_secret=provider.get("api_secret", "")
    )

    if res.get("success") and res.get("balance") is not None:
        await update_provider_balance(provider_id, res["balance"])

    return JSONResponse(content={
        "success": res.get("success", False),
        "message": res.get("message", "Test completed"),
        "balance": res.get("balance")
    })

@web_app.get("/api/providers/{provider_id}/products")
async def api_get_provider_products(provider_id: int, sample: bool = False, admin: str = Depends(get_current_admin)):
    provider = await get_provider(provider_id)
    if not provider:
        return JSONResponse(status_code=404, content={"success": False, "error": "Provider not found", "products": []})

    if sample:
        products = get_sample_provider_products()
        return JSONResponse(content={
            "success": True,
            "provider_name": provider["name"],
            "products": products,
            "count": len(products),
            "is_sample": True,
            "message": f"Loaded {len(products)} sample products for preview/testing."
        })

    res = await fetch_provider_products(provider)
    res["provider_name"] = provider["name"]
    return JSONResponse(content=res)

@web_app.post("/api/products/quick-import")
async def api_quick_import_product(
    provider_id: int = Form(...),
    provider_product_id: str = Form(...),
    name: str = Form(...),
    price: float = Form(...),
    category_id: str = Form(""),
    provider_price: float = Form(0.0),
    description: str = Form(""),
    delivery_instructions: str = Form(""),
    admin: str = Depends(get_current_admin)
):
    cat_id = int(category_id) if category_id and category_id.isdigit() else None
    
    new_prod_id = await add_product(
        name=name.strip(),
        price=price,
        category_id=cat_id,
        description=description.strip() if description else f"Automated digital product delivered instantly via provider.",
        delivery_instructions=delivery_instructions.strip() if delivery_instructions else "Delivery format: Account Credentials / License Key. Do not change login details.",
        fulfillment_type="API",
        provider_id=provider_id,
        provider_product_id=provider_product_id.strip(),
        provider_price=provider_price
    )
    
    return JSONResponse(content={
        "success": True,
        "message": f"Successfully imported '{name}' to your bot store!",
        "product_id": new_prod_id
    })

# --- Qamify-Style SPA Catch-All Fallback Route ---
# Any unknown path (e.g. /tytt, /promo, /vip) renders the Storefront Homepage cleanly
# with the next rotating Hero Animation (1..9 -> repeats) instead of showing a 404!
@web_app.get("/{full_path:path}", response_class=HTMLResponse)
async def storefront_catchall(request: Request, full_path: str):
    if full_path.startswith("api/") or full_path.startswith("static/") or full_path.startswith("uploads/"):
        raise HTTPException(status_code=404, detail="Not Found")
    return await public_storefront_home(request=request, cat="all", tg_auth=request.query_params.get("tg_auth"))
