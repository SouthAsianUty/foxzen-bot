import asyncio
import logging
from contextlib import asynccontextmanager
import uvicorn
from fastapi import FastAPI

from config import WEB_HOST, WEB_PORT, BOT_TOKEN, ADMIN_BOT_TOKEN, QAMIFY_API_KEY, QAMIFY_API_URL, QAMIFY_MARKUP_PERCENT
from cloud_backup import (
    restore_from_cloud_if_needed,
    schedule_cloud_backup,
    flush_cloud_backup_on_shutdown
)
from database import init_db, get_setting
from bot.bot_instance import init_bot, get_bot, get_dp
from bot.handlers import router as bot_router
from bot.admin_bot import init_admin_bot, get_admin_bot
from web.app import web_app

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("FoxzenBot")

bot_task: asyncio.Task = None
admin_bot_task: asyncio.Task = None
stock_sync_task: asyncio.Task = None
payment_verify_task: asyncio.Task = None

async def start_bot_service():
    """Initializes and runs Telegram Bot polling in the background"""
    global bot_task
    # Stop existing task if running
    if bot_task and not bot_task.done():
        bot_task.cancel()
        try:
            await bot_task
        except asyncio.CancelledError:
            pass
        bot = get_bot()
        if bot:
            await bot.session.close()

    token = await get_setting("telegram_bot_token", BOT_TOKEN)
    if not token or not token.strip():
        logger.warning("Telegram Bot Token is not set. Bot is waiting for configuration in Web Admin Dashboard.")
        return

    bot, dp = init_bot(token.strip())
    if bot and dp:
        # Avoid duplicate router registration
        if bot_router not in dp.sub_routers:
            dp.include_router(bot_router)
        
        async def poll_runner():
            try:
                logger.info("Starting Telegram Bot polling...")
                # Delete webhook in case one was active previously
                await bot.delete_webhook(drop_pending_updates=True)
                
                # Set native menu shortcuts
                from aiogram.types import BotCommand, BotCommandScopeDefault
                await bot.set_my_commands([
                    BotCommand(command="start", description="Open the home menu"),
                    BotCommand(command="shop", description="Browse live in-stock products"),
                    BotCommand(command="search", description="Search products by name or brand"),
                    BotCommand(command="wallet", description="View your wallet & balance"),
                    BotCommand(command="orders", description="View your orders"),
                    BotCommand(command="channel", description="Join our reseller channel"),
                    BotCommand(command="freebies", description="Free rewards & referrals"),
                    BotCommand(command="referral", description="Referral store & rewards"),
                    BotCommand(command="profile", description="View your profile"),
                    BotCommand(command="support", description="Contact support"),
                    BotCommand(command="help", description="Help & FAQ")
                ], scope=BotCommandScopeDefault())
                logger.info("Bot commands menu shortcuts registered successfully.")
                
                await dp.start_polling(bot)
            except asyncio.CancelledError:
                logger.info("Telegram Bot polling stopped.")
            except Exception as e:
                logger.error(f"Telegram Bot polling error: {e}")

        bot_task = asyncio.create_task(poll_runner())

async def start_admin_bot_service():
    """Initializes and runs dedicated Private Admin Bot (@foxzenadmin_bot)"""
    global admin_bot_task
    if admin_bot_task and not admin_bot_task.done():
        admin_bot_task.cancel()
        try:
            await admin_bot_task
        except asyncio.CancelledError:
            pass
        adm_bot = get_admin_bot()
        if adm_bot:
            await adm_bot.session.close()

    token = (await get_setting("admin_bot_token", "")).strip() or ADMIN_BOT_TOKEN or "9088050558:AAEpzubiyrQWFUMOGiHGc1iJD1JqdV21G5A"
    if not token or not token.strip():
        logger.info("Admin Bot Token is not set. Dedicated Admin Bot is disabled.")
        return

    adm_bot, adm_dp = init_admin_bot(token.strip())
    if adm_bot and adm_dp:
        async def admin_poll_runner():
            try:
                logger.info("Starting Dedicated Admin Bot (@foxzenadmin_bot) polling...")
                await adm_bot.delete_webhook(drop_pending_updates=True)
                
                from aiogram.types import BotCommand, BotCommandScopeDefault
                await adm_bot.set_my_commands([
                    BotCommand(command="start", description="Open Master Admin Dashboard"),
                    BotCommand(command="menu", description="Open Master Admin Dashboard"),
                    BotCommand(command="qamify", description="Qamify 1-Click Sync & Live Stock"),
                    BotCommand(command="stats", description="View live store analytics"),
                    BotCommand(command="orders", description="View recent customer orders"),
                    BotCommand(command="supplier", description="Check supplier wallet balance"),
                    BotCommand(command="products", description="View active products & stock"),
                    BotCommand(command="users", description="Customer wallet management"),
                    BotCommand(command="backup", description="Cloud Auto-Backup Vault status & sync"),
                    BotCommand(command="broadcast", description="Broadcast message to all customers")
                ], scope=BotCommandScopeDefault())
                logger.info("Admin Bot commands shortcuts registered successfully.")
                
                await adm_dp.start_polling(adm_bot)
            except asyncio.CancelledError:
                logger.info("Admin Bot polling stopped.")
            except Exception as e:
                logger.error(f"Admin Bot polling error: {e}")

        admin_bot_task = asyncio.create_task(admin_poll_runner())

async def live_stock_sync_loop():
    """Background worker: syncs live stock from Qamify/suppliers every 2 minutes & delivers pending API orders."""
    from database import (
        sync_all_active_providers_stock,
        get_processing_api_orders,
        get_provider,
        complete_order,
        cancel_order,
        update_user_balance
    )
    from reseller_api import check_provider_order_status
    from bot.bot_instance import send_user_notification, notify_admin

    await asyncio.sleep(15)
    while True:
        try:
            # 1. Sync live stock, wallet balance & auto-import new products (when Auto-Add is ON)
            results = await sync_all_active_providers_stock()
            for r in results:
                if r.get("success"):
                    logger.info(
                        f"Live Stock Sync [{r.get('provider_name')}]: "
                        f"imported={r.get('imported', 0)}, updated={r.get('updated')}, oos={r.get('out_of_stock')}, balance={r.get('balance')}"
                    )
                    if int(r.get("imported") or 0) > 0:
                        try:
                            await notify_admin(
                                f"🆕 <b>Auto-Added {r['imported']} New Product(s)!</b>\n\n"
                                f"🔌 Supplier: <b>{r.get('provider_name')}</b>\n"
                                f"🔄 Live Stock Updated: <code>{r.get('updated', 0)}</code>\n\n"
                                f"<i>Auto-Add New Products is ON. You can turn it OFF anytime in Web Admin ➔ Providers or /qamify.</i>"
                            )
                        except Exception:
                            pass

            # 2. Poll any pending/processing Qamify orders for deferred delivery
            pending_orders = await get_processing_api_orders()
            for ord_row in pending_orders:
                provider = await get_provider(ord_row["provider_id"])
                if not provider:
                    continue
                st = await check_provider_order_status(provider, ord_row["provider_order_id"])
                if not st.get("success"):
                    continue
                if st.get("status") == "completed" and st.get("delivered_data"):
                    await complete_order(ord_row["order_id"], st["delivered_data"])
                    import html as _html
                    from bot.keyboards import delivery_success_keyboard, clean_product_instructions
                    prod_instr = clean_product_instructions(ord_row.get("delivery_instructions"))
                    instr_block = (
                        f"\n\n📋 <b>Instructions:</b>\n<blockquote>{_html.escape(prod_instr)}</blockquote>"
                        if prod_instr else ""
                    )
                    deliv_kb = delivery_success_keyboard(
                        ord_row["order_id"],
                        credentials=st["delivered_data"],
                        instructions=prod_instr
                    )
                    await send_user_notification(
                        ord_row["telegram_id"],
                        f"🎉 <b>Order Delivered!</b>\n\n"
                        f"Order ID: <b>#{ord_row['order_id']}</b>\n"
                        f"Product: <b>{_html.escape(str(ord_row['product_name']))}</b>\n\n"
                        f"🔑 <b>Your Login Details / Credentials:</b>\n"
                        f"<code>{_html.escape(str(st['delivered_data']))}</code>"
                        f"{instr_block}",
                        reply_markup=deliv_kb
                    )
                    await notify_admin(
                        f"✅ <b>Deferred Supplier Order Delivered</b>\n"
                        f"Order: <b>#{ord_row['order_id']}</b> ({ord_row['provider_order_id']})\n"
                        f"Product: {ord_row['product_name']}"
                    )
                elif st.get("status") == "refunded":
                    await cancel_order(ord_row["order_id"], reason=f"Supplier refunded: {st.get('delivery_error', '')}")
                    await update_user_balance(ord_row["telegram_id"], float(ord_row["amount"]))
                    await send_user_notification(
                        ord_row["telegram_id"],
                        f"♻️ <b>Order Refunded to Wallet</b>\n\n"
                        f"Order <b>#{ord_row['order_id']}</b> ({ord_row['product_name']}) could not be fulfilled by supplier.\n"
                        f"💰 <b>${float(ord_row['amount']):.2f} USDT</b> has been refunded to your Foxzen Wallet automatically."
                    )
                    await notify_admin(
                        f"♻️ <b>Supplier Order Refunded</b>\n"
                        f"Order: <b>#{ord_row['order_id']}</b> ({ord_row['provider_order_id']})\n"
                        f"Buyer wallet refunded ${float(ord_row['amount']):.2f} USDT."
                    )
        except asyncio.CancelledError:
            logger.info("Live stock sync worker stopped.")
            break
        except Exception as e:
            logger.error(f"Live stock sync loop error: {e}")

        await asyncio.sleep(60)


async def pending_payment_auto_verify_loop():
    """
    Background worker: every 30 seconds automatically checks any PENDING_VERIFICATION
    orders against Binance Pay API and settles them (exact delivery, overpayment credit,
    or underpayment credit to wallet) without manual admin intervention.
    """
    import html as _html
    from database import get_pending_verification_orders
    from payment_processor import process_binance_order_payment
    from bot.bot_instance import send_user_notification, notify_admin
    from bot.keyboards import delivery_success_keyboard, clean_product_instructions, wallet_deposit_keyboard

    await asyncio.sleep(20)
    while True:
        try:
            api_key = (await get_setting("binance_api_key") or "").strip()
            api_secret = (await get_setting("binance_api_secret") or "").strip()
            if api_key and api_secret:
                pending_orders = await get_pending_verification_orders(max_age_minutes=180)
                for ord_row in pending_orders:
                    order_id = ord_row["order_id"]
                    tx_id = (ord_row.get("binance_tx_id") or "").strip()
                    if not tx_id:
                        continue
                    res = await process_binance_order_payment(
                        order_id=order_id,
                        submitted_tx=tx_id,
                        telegram_id=ord_row.get("telegram_id"),
                        username=ord_row.get("username"),
                        is_background=True,
                        retry_delay_seconds=0.0,
                    )
                    outcome = res.get("outcome")
                    uid = int(ord_row.get("telegram_id") or 0)

                    if outcome == "DELIVERED":
                        creds = res["delivered_data"]
                        extra = float(res.get("extra_amount") or 0.0)
                        recv = float(res.get("received_amount") or ord_row["amount"])
                        new_bal = res.get("new_wallet_balance")
                        prod_instr = clean_product_instructions(ord_row.get("delivery_instructions"))
                        instr_block = (
                            f"\n\n📋 <b>Instructions:</b>\n<blockquote>{_html.escape(prod_instr)}</blockquote>"
                            if prod_instr else ""
                        )
                        extra_block = (
                            f"\n\n💎 <b>Extra Payment Added to Wallet:</b> +${extra:.2f} USDT"
                            + (f" (New Balance: <b>${float(new_bal):.2f} USDT</b>)" if new_bal is not None else "")
                            if extra > 0 else ""
                        )
                        if uid > 0:
                            await send_user_notification(
                                uid,
                                f"🎉 <b>Payment Auto-Verified &amp; Order Delivered!</b>\n\n"
                                f"Order ID: <b>#{order_id}</b>\n"
                                f"Product: <b>{_html.escape(str(ord_row['product_name']))}</b>\n\n"
                                f"🔑 <b>Your Login Details / Credentials:</b>\n"
                                f"<code>{_html.escape(str(creds))}</code>"
                                f"{instr_block}{extra_block}",
                                reply_markup=delivery_success_keyboard(order_id, credentials=creds, instructions=prod_instr),
                            )
                        await notify_admin(
                            f"✅⚡ <b>Pending Order Auto-Verified &amp; Delivered!</b>\n\n"
                            f"📦 Order: <b>#{order_id}</b>\n"
                            f"🛍️ Product: {_html.escape(str(ord_row['product_name']))}\n"
                            f"💵 Received: <b>${recv:.2f} USDT</b>"
                            + (f" (+${extra:.2f} extra to wallet)" if extra > 0 else "")
                            + f"\n🧾 Locked TxID: <code>{_html.escape(str(res.get('canonical_tx_id') or tx_id))}</code>"
                        )
                    elif outcome == "UNDERPAID":
                        recv = float(res.get("received_amount") or 0.0)
                        exp = float(res.get("expected_amount") or ord_row["amount"])
                        short = float(res.get("shortfall") or max(0.0, exp - recv))
                        new_bal = float(res.get("new_wallet_balance") or recv)
                        pay_id = await get_setting("binance_pay_id", "717053382")
                        if uid > 0:
                            await send_user_notification(
                                uid,
                                f"⚠️ <b>Payment Short — Order #{order_id} Not Delivered</b>\n\n"
                                f"Required: <b>${exp:.2f} USDT</b> | Received: <b>${recv:.2f} USDT</b> (Short by <b>${short:.2f}</b>)\n\n"
                                f"👛 Your received <b>+${recv:.2f} USDT</b> has been safely added to your Foxzen Wallet (Balance: <b>${new_bal:.2f} USDT</b>).\n"
                                f"Top up ${short:.2f} more and purchase with 1-click from Wallet!",
                                reply_markup=wallet_deposit_keyboard(pay_id),
                            )
                        await notify_admin(
                            f"⚠️💰 <b>Pending Order Settled as Underpaid</b>\n\n"
                            f"📦 Order: <b>#{order_id}</b> (NOT delivered)\n"
                            f"💵 Expected: <code>${exp:.2f}</code> | Received: <code>${recv:.2f}</code>\n"
                            f"👛 Credited <b>+${recv:.2f} USDT</b> to buyer wallet."
                        )
                    elif outcome == "PAID_DELIVERY_ISSUE":
                        await notify_admin(
                            f"🚨 <b>URGENT: Auto-Verified Order #{order_id} Delivery Issue!</b>\n"
                            f"Reason: {_html.escape(str(res.get('error')))}\n"
                            f"Payment locked on Binance. Please deliver via Dashboard!"
                        )
        except asyncio.CancelledError:
            logger.info("Pending payment auto-verify worker stopped.")
            break
        except Exception as e:
            logger.error(f"Pending payment auto-verify loop error: {e}")

        await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Auto-restore from Cloud Vault FIRST if this is a fresh wiped container (never overwrites existing local data!)
    logger.info("Checking database persistence & Cloud Auto-Backup Vault...")
    restore_res = await restore_from_cloud_if_needed()
    if restore_res.get("restored"):
        logger.info(f"Restored saved store state from Cloud Vault: {restore_res.get('counts')}")

    # 2. Initialize / migrate tables (INSERT OR IGNORE only — never overwrites saved settings/wallets/APIs)
    logger.info("Initializing database...")
    await init_db()
    logger.info("Database initialized successfully.")

    # 3. Auto-bootstrap Qamify ONLY if NO Qamify provider exists yet in the DB
    #    (Never overwrite the Reseller API key, URL, or markup saved by admin on the website!)
    try:
        from database import (
            get_qamify_provider,
            upsert_qamify_provider,
            sync_provider_catalog,
            provider_needs_initial_import
        )
        existing_q = await get_qamify_provider()
        if not existing_q and QAMIFY_API_KEY:
            q_id = await upsert_qamify_provider(
                api_key=QAMIFY_API_KEY,
                api_url=QAMIFY_API_URL,
                markup_percent=QAMIFY_MARKUP_PERCENT,
                auto_sync=1
            )
            needs_imp = await provider_needs_initial_import(q_id)
            sync_res = await sync_provider_catalog(q_id, import_new=needs_imp)
            logger.info(f"Qamify first-time bootstrap sync (import_new={needs_imp}): {sync_res}")
        elif existing_q and await provider_needs_initial_import(existing_q["id"]):
            sync_res = await sync_provider_catalog(existing_q["id"], import_new=True)
            logger.info(f"Qamify initial auto-import on startup: {sync_res}")
    except Exception as e:
        logger.error(f"Qamify startup auto-bootstrap error: {e}")

    # Ensure Cloud Vault has an initial snapshot if local DB has data
    schedule_cloud_backup(reason="startup_check", urgent=True)
    
    # Start store bot, admin bot, live stock sync loop, and pending payment auto-verify worker
    await start_bot_service()
    await start_admin_bot_service()
    global stock_sync_task, payment_verify_task
    stock_sync_task = asyncio.create_task(live_stock_sync_loop())
    payment_verify_task = asyncio.create_task(pending_payment_auto_verify_loop())
    logger.info("Background Live Stock Sync (60s) & Binance Auto-Verify (30s) workers started.")
    
    yield
    
    # Shutdown
    logger.info("Shutting down...")
    global bot_task, admin_bot_task
    for task in [bot_task, admin_bot_task, stock_sync_task, payment_verify_task]:
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    # Flush any pending DB/uploads changes to Cloud Vault right before exit
    await flush_cloud_backup_on_shutdown()

    bot = get_bot()
    if bot:
        await bot.session.close()
    adm_bot = get_admin_bot()
    if adm_bot:
        await adm_bot.session.close()
        
    logger.info("Application stopped gracefully.")

# Attach lifespan to web_app
web_app.router.lifespan_context = lifespan

if __name__ == "__main__":
    print(f"\n=======================================================")
    print(f"🚀 Foxzen Bot & Web Admin Dashboard Starting...")
    print(f"🌐 Web Admin URL: http://localhost:{WEB_PORT}")
    print(f"👤 Default Login: admin / admin123")
    print(f"=======================================================\n")
    uvicorn.run("main:web_app", host=WEB_HOST, port=WEB_PORT, reload=False)
