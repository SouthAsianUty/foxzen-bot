import aiosqlite
import hashlib
import os
import json
from datetime import datetime
from contextlib import asynccontextmanager
from config import (
    DB_PATH,
    ADMIN_USERNAME,
    ADMIN_PASSWORD,
    BINANCE_PAY_ID,
    BINANCE_API_KEY,
    BINANCE_API_SECRET,
    BOT_TOKEN,
    ADMIN_TELEGRAM_ID
)

def hash_password(password: str, salt: str = None) -> str:
    """Hashes password with SHA256 and salt (format: salt$hash)"""
    if not salt:
        salt = os.urandom(16).hex()
    hashed = hashlib.sha256((salt + password).encode('utf-8')).hexdigest()
    return f"{salt}${hashed}"

def verify_password(password: str, stored_hash: str) -> bool:
    """Verifies a plain password against stored salt$hash"""
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, actual_hash = stored_hash.split("$", 1)
    return hashlib.sha256((salt + password).encode('utf-8')).hexdigest() == actual_hash

@asynccontextmanager
async def get_db():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        yield db
        try:
            if db.total_changes > 0:
                from cloud_backup import schedule_cloud_backup
                schedule_cloud_backup(reason="db_write", urgent=False)
        except Exception:
            pass

async def init_db():
    """Initializes tables and default settings"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        
        # Users Table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                balance REAL DEFAULT 0.0,
                referral_earnings REAL DEFAULT 0.0,
                referred_by INTEGER,
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        # Ensure columns exist if table was previously created
        cursor = await db.execute("PRAGMA table_info(users)")
        columns = [row[1] for row in await cursor.fetchall()]
        if "balance" not in columns:
            await db.execute("ALTER TABLE users ADD COLUMN balance REAL DEFAULT 0.0")
        if "referral_earnings" not in columns:
            await db.execute("ALTER TABLE users ADD COLUMN referral_earnings REAL DEFAULT 0.0")
        if "referred_by" not in columns:
            await db.execute("ALTER TABLE users ADD COLUMN referred_by INTEGER")
        
        # Categories Table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT,
                icon TEXT DEFAULT '📁',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        # Products Table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER,
                name TEXT NOT NULL,
                description TEXT,
                price REAL NOT NULL,
                image_url TEXT,
                delivery_instructions TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE SET NULL
            );
        """)
        
        # Stock Items Table (Accounts / Credentials / Keys)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS stock_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                data TEXT NOT NULL,
                is_sold INTEGER DEFAULT 0,
                sold_to_order_id TEXT,
                sold_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
            );
        """)
        
        # Orders Table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                telegram_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                amount REAL NOT NULL,
                quantity INTEGER DEFAULT 1,
                status TEXT DEFAULT 'PENDING_PAYMENT',
                binance_tx_id TEXT,
                delivered_data TEXT,
                admin_notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
            );
        """)
        
        # Ensure quantity and provider columns exist for orders
        cursor = await db.execute("PRAGMA table_info(orders)")
        cols = [r[1] for r in await cursor.fetchall()]
        if "quantity" not in cols:
            await db.execute("ALTER TABLE orders ADD COLUMN quantity INTEGER DEFAULT 1")
        if "provider_order_id" not in cols:
            await db.execute("ALTER TABLE orders ADD COLUMN provider_order_id TEXT DEFAULT NULL")
        if "provider_response" not in cols:
            await db.execute("ALTER TABLE orders ADD COLUMN provider_response TEXT DEFAULT NULL")

        # Providers Table (Reseller / Supplier APIs)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS providers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                api_url TEXT NOT NULL,
                api_key TEXT NOT NULL,
                api_secret TEXT DEFAULT '',
                balance REAL DEFAULT 0.0,
                is_active INTEGER DEFAULT 1,
                markup_percent REAL DEFAULT 25.0,
                markup_fixed REAL DEFAULT 0.0,
                auto_sync INTEGER DEFAULT 1,
                auto_import_new INTEGER DEFAULT 1,
                last_sync_at TEXT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Ensure provider sync/margin columns exist
        cursor = await db.execute("PRAGMA table_info(providers)")
        prv_cols = [r[1] for r in await cursor.fetchall()]
        if "markup_percent" not in prv_cols:
            await db.execute("ALTER TABLE providers ADD COLUMN markup_percent REAL DEFAULT 25.0")
        if "markup_fixed" not in prv_cols:
            await db.execute("ALTER TABLE providers ADD COLUMN markup_fixed REAL DEFAULT 0.0")
        if "auto_sync" not in prv_cols:
            await db.execute("ALTER TABLE providers ADD COLUMN auto_sync INTEGER DEFAULT 1")
        if "auto_import_new" not in prv_cols:
            await db.execute("ALTER TABLE providers ADD COLUMN auto_import_new INTEGER DEFAULT 1")
        if "last_sync_at" not in prv_cols:
            await db.execute("ALTER TABLE providers ADD COLUMN last_sync_at TEXT DEFAULT NULL")

        # Excluded Provider Products (products removed by admin won't be re-added by auto-sync)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS excluded_provider_products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider_id INTEGER NOT NULL,
                provider_product_id TEXT NOT NULL,
                product_name TEXT DEFAULT '',
                excluded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(provider_id, provider_product_id)
            );
        """)

        # Ensure provider and fulfillment columns exist for products
        cursor = await db.execute("PRAGMA table_info(products)")
        p_cols = [r[1] for r in await cursor.fetchall()]
        if "fulfillment_type" not in p_cols:
            await db.execute("ALTER TABLE products ADD COLUMN fulfillment_type TEXT DEFAULT 'LOCAL'")
        if "provider_id" not in p_cols:
            await db.execute("ALTER TABLE products ADD COLUMN provider_id INTEGER DEFAULT NULL")
        if "provider_product_id" not in p_cols:
            await db.execute("ALTER TABLE products ADD COLUMN provider_product_id TEXT DEFAULT NULL")
        if "provider_price" not in p_cols:
            await db.execute("ALTER TABLE products ADD COLUMN provider_price REAL DEFAULT 0.0")
        if "api_stock" not in p_cols:
            await db.execute("ALTER TABLE products ADD COLUMN api_stock INTEGER DEFAULT 999")
        if "delivery_type" not in p_cols:
            await db.execute("ALTER TABLE products ADD COLUMN delivery_type TEXT DEFAULT 'auto'")
        
        # Settings Table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );
        """)

        # Web Login Handshake Tokens (for 1-click Sign in with Telegram on website)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS web_login_tokens (
                code TEXT PRIMARY KEY,
                telegram_id INTEGER DEFAULT NULL,
                status TEXT DEFAULT 'PENDING',
                created_at INTEGER NOT NULL
            );
        """)

        # Bank-Grade Anti-Replay Ledger for ALL verified Binance transactions
        # Locks canonical transactionId, binance orderId, and submitted TxID atomically via PRIMARY KEY
        await db.execute("""
            CREATE TABLE IF NOT EXISTS used_binance_transactions (
                tx_key TEXT PRIMARY KEY,
                canonical_tx_id TEXT NOT NULL,
                binance_order_id TEXT DEFAULT '',
                submitted_tx TEXT DEFAULT '',
                telegram_id INTEGER DEFAULT 0,
                order_id TEXT DEFAULT '',
                purpose TEXT DEFAULT 'ORDER',
                received_amount REAL DEFAULT 0.0,
                expected_amount REAL DEFAULT 0.0,
                wallet_credited REAL DEFAULT 0.0,
                outcome TEXT DEFAULT 'COMPLETED',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        await db.commit()

        # Backfill any previously completed Binance orders into the anti-replay ledger
        try:
            cur_used = await db.execute("""
                SELECT order_id, telegram_id, binance_tx_id, amount
                FROM orders
                WHERE status IN ('COMPLETED', 'PROCESSING', 'UNDERPAID_CREDITED', 'PAID_PENDING_DELIVERY')
                  AND binance_tx_id IS NOT NULL
                  AND TRIM(binance_tx_id) != ''
                  AND UPPER(TRIM(binance_tx_id)) NOT IN ('WALLET', 'WALLET_BALANCE')
            """)
            for row in await cur_used.fetchall():
                raw_tx = str(row[2] or "").strip()
                tx_key = raw_tx.lower()
                if tx_key:
                    await db.execute("""
                        INSERT OR IGNORE INTO used_binance_transactions
                            (tx_key, canonical_tx_id, binance_order_id, submitted_tx, telegram_id, order_id, purpose, received_amount, expected_amount, wallet_credited, outcome)
                        VALUES (?, ?, '', ?, ?, ?, 'ORDER', ?, ?, 0.0, 'LEGACY_COMPLETED')
                    """, (tx_key, raw_tx, raw_tx, int(row[1] or 0), str(row[0] or ""), float(row[3] or 0.0), float(row[3] or 0.0)))
            await db.commit()
        except Exception:
            pass

        # Insert initial settings if missing
        default_settings = {
            "admin_username": ADMIN_USERNAME,
            "admin_password_hash": hash_password(ADMIN_PASSWORD),
            "binance_pay_id": BINANCE_PAY_ID,
            "binance_api_key": BINANCE_API_KEY,
            "binance_api_secret": BINANCE_API_SECRET,
            "telegram_bot_token": BOT_TOKEN,
            "admin_telegram_id": ADMIN_TELEGRAM_ID,
            "welcome_message": "👋 Welcome to Foxzen Digital Store!\n\nChoose a product below to purchase. All payments are verified instantly via Binance Pay.",
            "support_link": "@admin",
            "qr_code_url": ""
        }
        
        for k, v in default_settings.items():
            await db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, str(v or "")))
        await db.commit()

        # White-label sweep + auto-remove supplier test products ('API Orders Test' / 'API TEST')
        # Note: commit() above ensures PRAGMA foreign_keys = OFF takes effect outside any open transaction!
        try:
            await db.execute("PRAGMA foreign_keys = OFF;")
            from text_sanitizer import sanitize_public_text
            cur = await db.execute("SELECT id, name, description, delivery_instructions, fulfillment_type, provider_id, provider_product_id FROM products")
            rows = await cur.fetchall()
            scrubbed_any = False
            for r in rows:
                pid, nm, ds, ins, ftype, prov_id, prov_pid = r[0], r[1] or "", r[2] or "", r[3] or "", r[4] or "", r[5], r[6]
                low_nm = nm.strip().lower()
                if low_nm in ("api orders test", "api test", "test api order", "test product") or "api orders test" in low_nm:
                    if ftype == "API" and prov_id and prov_pid:
                        await db.execute(
                            "INSERT OR IGNORE INTO excluded_provider_products (provider_id, provider_product_id, product_name) VALUES (?, ?, ?)",
                            (prov_id, str(prov_pid), nm)
                        )
                    await db.execute("DELETE FROM stock_items WHERE product_id = ?", (pid,))
                    await db.execute("DELETE FROM products WHERE id = ?", (pid,))
                    scrubbed_any = True
                    continue
                c_nm = sanitize_public_text(nm)
                c_ds = sanitize_public_text(ds)
                c_ins = sanitize_public_text(ins)
                if c_nm != nm or c_ds != ds or c_ins != ins:
                    await db.execute(
                        "UPDATE products SET name = ?, description = ?, delivery_instructions = ? WHERE id = ?",
                        (c_nm, c_ds, c_ins, pid)
                    )
                    scrubbed_any = True
            if scrubbed_any:
                await db.commit()
                from cloud_backup import schedule_cloud_backup
                schedule_cloud_backup(reason="white_label_scrub", urgent=True)
        except Exception as e:
            logger.warning(f"Startup product sweep warning: {e}")
        
        await db.commit()

# --- User Functions ---
async def save_or_update_user(telegram_id: int, username: str, first_name: str, referred_by: int = None):
    async with get_db() as db:
        # Check if user already exists
        cursor = await db.execute("SELECT telegram_id, referred_by FROM users WHERE telegram_id = ?", (telegram_id,))
        existing = await cursor.fetchone()
        
        if existing:
            await db.execute("""
                UPDATE users SET
                    username = ?,
                    first_name = ?
                WHERE telegram_id = ?
            """, (username or "", first_name or "", telegram_id))
        else:
            # Valid referral if not referring themselves
            valid_ref = referred_by if (referred_by and referred_by != telegram_id) else None
            await db.execute("""
                INSERT INTO users (telegram_id, username, first_name, referred_by)
                VALUES (?, ?, ?, ?)
            """, (telegram_id, username or "", first_name or "", valid_ref))
        await db.commit()

async def get_user_profile(telegram_id: int):
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,))
        user = await cursor.fetchone()
        
        # Calculate total completed spent
        cursor = await db.execute("SELECT COALESCE(SUM(amount), 0) FROM orders WHERE telegram_id = ? AND status = 'COMPLETED'", (telegram_id,))
        total_spent = float((await cursor.fetchone())[0])
        
        # Count referrals
        cursor = await db.execute("SELECT COUNT(*) FROM users WHERE referred_by = ?", (telegram_id,))
        referrals_count = int((await cursor.fetchone())[0])
        
        # Determine membership tier
        if total_spent >= 100:
            membership = "🥇 Gold"
        elif total_spent >= 25:
            membership = "🥈 Silver"
        else:
            membership = "🥉 Bronze"
            
        balance = float(user["balance"]) if user and "balance" in user.keys() and user["balance"] is not None else 0.0
        ref_earnings = float(user["referral_earnings"]) if user and "referral_earnings" in user.keys() and user["referral_earnings"] is not None else 0.0
        
        return {
            "telegram_id": telegram_id,
            "username": user["username"] if user else "",
            "first_name": user["first_name"] if user else "User",
            "balance": balance,
            "total_spent": total_spent,
            "membership": membership,
            "referrals_count": referrals_count,
            "referral_earnings": ref_earnings,
            "joined_at": user["joined_at"] if user else ""
        }

async def get_all_user_ids():
    async with get_db() as db:
        cursor = await db.execute("SELECT telegram_id FROM users")
        rows = await cursor.fetchall()
        return [row[0] for row in rows]

async def get_all_users():
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM users ORDER BY joined_at DESC")
        return [dict(row) for row in await cursor.fetchall()]

async def get_user_balance(telegram_id: int) -> float:
    async with get_db() as db:
        cursor = await db.execute("SELECT balance FROM users WHERE telegram_id = ?", (telegram_id,))
        row = await cursor.fetchone()
        return float(row[0]) if row and row[0] is not None else 0.0

async def update_user_balance(telegram_id: int, delta: float) -> float:
    async with get_db() as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE telegram_id = ?", (delta, telegram_id))
        await db.commit()
        cursor = await db.execute("SELECT balance FROM users WHERE telegram_id = ?", (telegram_id,))
        row = await cursor.fetchone()
        new_bal = float(row[0]) if row and row[0] is not None else 0.0
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="wallet_update", urgent=True)
    return new_bal

async def set_user_balance(telegram_id: int, new_balance: float) -> float:
    async with get_db() as db:
        await db.execute("UPDATE users SET balance = ? WHERE telegram_id = ?", (max(0.0, new_balance), telegram_id))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="wallet_set", urgent=True)
    return new_balance

# --- Category Functions ---
async def get_categories():
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM categories ORDER BY id ASC")
        return [dict(row) for row in await cursor.fetchall()]

async def get_category(category_id: int):
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM categories WHERE id = ?", (category_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

async def add_category(name: str, description: str = "", icon: str = "📁"):
    async with get_db() as db:
        cursor = await db.execute("INSERT INTO categories (name, description, icon) VALUES (?, ?, ?)", (name, description, icon))
        await db.commit()
        return cursor.lastrowid

async def delete_category(category_id: int):
    async with get_db() as db:
        await db.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        await db.commit()

# --- Reseller / Provider API Functions ---
async def get_providers(active_only: bool = False):
    async with get_db() as db:
        query = "SELECT * FROM providers"
        if active_only:
            query += " WHERE is_active = 1"
        query += " ORDER BY id DESC"
        cursor = await db.execute(query)
        return [dict(row) for row in await cursor.fetchall()]

async def get_provider(provider_id: int):
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM providers WHERE id = ?", (provider_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

async def add_provider(name: str, api_url: str, api_key: str, api_secret: str = "") -> int:
    async with get_db() as db:
        cursor = await db.execute("""
            INSERT INTO providers (name, api_url, api_key, api_secret, balance, is_active)
            VALUES (?, ?, ?, ?, 0.0, 1)
        """, (name.strip(), api_url.strip(), api_key.strip(), api_secret.strip()))
        await db.commit()
        new_id = cursor.lastrowid
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="provider_add", urgent=True)
    return new_id

async def update_provider(provider_id: int, name: str, api_url: str, api_key: str, api_secret: str = "", is_active: int = 1):
    async with get_db() as db:
        now = datetime.now().isoformat()
        await db.execute("""
            UPDATE providers SET
                name = ?,
                api_url = ?,
                api_key = ?,
                api_secret = ?,
                is_active = ?,
                updated_at = ?
            WHERE id = ?
        """, (name.strip(), api_url.strip(), api_key.strip(), api_secret.strip(), is_active, now, provider_id))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="provider_update", urgent=True)

async def delete_provider(provider_id: int):
    async with get_db() as db:
        await db.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
        await db.execute("UPDATE products SET fulfillment_type = 'LOCAL', provider_id = NULL WHERE provider_id = ?", (provider_id,))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="provider_delete", urgent=True)

async def update_provider_balance(provider_id: int, balance: float):
    async with get_db() as db:
        await db.execute("UPDATE providers SET balance = ?, updated_at = ? WHERE id = ?", (balance, datetime.now().isoformat(), provider_id))
        await db.commit()

async def update_provider_sync_settings(provider_id: int, markup_percent: float = 25.0, markup_fixed: float = 0.0, auto_sync: int = 1, auto_import_new: int = None):
    async with get_db() as db:
        if auto_import_new is not None:
            await db.execute("""
                UPDATE providers SET markup_percent = ?, markup_fixed = ?, auto_sync = ?, auto_import_new = ?, updated_at = ?
                WHERE id = ?
            """, (float(markup_percent), float(markup_fixed), int(auto_sync), int(auto_import_new), datetime.now().isoformat(), provider_id))
        else:
            await db.execute("""
                UPDATE providers SET markup_percent = ?, markup_fixed = ?, auto_sync = ?, updated_at = ?
                WHERE id = ?
            """, (float(markup_percent), float(markup_fixed), int(auto_sync), datetime.now().isoformat(), provider_id))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="provider_sync_settings", urgent=True)

async def set_provider_auto_import_new(provider_id: int, enabled: bool) -> int:
    val = 1 if enabled else 0
    async with get_db() as db:
        await db.execute(
            "UPDATE providers SET auto_import_new = ?, updated_at = ? WHERE id = ?",
            (val, datetime.now().isoformat(), provider_id)
        )
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="toggle_auto_import", urgent=True)
    return val

async def get_qamify_provider():
    """Returns the connected Qamify provider row if configured, else None."""
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT * FROM providers
            WHERE LOWER(api_url) LIKE '%qamify.co%' OR LOWER(name) LIKE '%qamify%'
            ORDER BY id DESC LIMIT 1
        """)
        row = await cursor.fetchone()
        return dict(row) if row else None

async def upsert_qamify_provider(
    api_key: str,
    api_url: str = "https://api.qamify.co",
    markup_percent: float = 25.0,
    markup_fixed: float = 0.0,
    auto_sync: int = 1
) -> int:
    """Creates or updates the Qamify Reseller API provider in 1 click."""
    existing = await get_qamify_provider()
    clean_url = (api_url or "https://api.qamify.co").strip().rstrip("/")
    clean_key = api_key.strip()
    now = datetime.now().isoformat()
    async with get_db() as db:
        if existing:
            await db.execute("""
                UPDATE providers SET
                    name = 'Qamify Reseller',
                    api_url = ?,
                    api_key = ?,
                    markup_percent = ?,
                    markup_fixed = ?,
                    auto_sync = ?,
                    is_active = 1,
                    updated_at = ?
                WHERE id = ?
            """, (clean_url, clean_key, float(markup_percent), float(markup_fixed), int(auto_sync), now, existing["id"]))
            await db.commit()
            res_id = existing["id"]
        else:
            cursor = await db.execute("""
                INSERT INTO providers (name, api_url, api_key, api_secret, balance, is_active, markup_percent, markup_fixed, auto_sync, updated_at)
                VALUES ('Qamify Reseller', ?, ?, '', 0.0, 1, ?, ?, ?, ?)
            """, (clean_url, clean_key, float(markup_percent), float(markup_fixed), int(auto_sync), now))
            await db.commit()
            res_id = cursor.lastrowid
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="qamify_save", urgent=True)
    return res_id

async def get_excluded_provider_products(provider_id: int) -> list:
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT * FROM excluded_provider_products WHERE provider_id = ? ORDER BY excluded_at DESC",
            (provider_id,)
        )
        return [dict(r) for r in await cursor.fetchall()]

async def exclude_provider_product(provider_id: int, provider_product_id: str, product_name: str = ""):
    async with get_db() as db:
        await db.execute("""
            INSERT OR IGNORE INTO excluded_provider_products (provider_id, provider_product_id, product_name)
            VALUES (?, ?, ?)
        """, (provider_id, str(provider_product_id), product_name or ""))
        await db.commit()

async def unexclude_provider_product(provider_id: int, provider_product_id: str):
    async with get_db() as db:
        await db.execute(
            "DELETE FROM excluded_provider_products WHERE provider_id = ? AND provider_product_id = ?",
            (provider_id, str(provider_product_id))
        )
        await db.commit()

async def clear_excluded_provider_products(provider_id: int) -> int:
    async with get_db() as db:
        cursor = await db.execute("DELETE FROM excluded_provider_products WHERE provider_id = ?", (provider_id,))
        await db.commit()
        return cursor.rowcount

_CATEGORY_ICON_MAP = {
    "AI Tools": "🤖",
    "Design & Software": "🎨",
    "Streaming & Music": "🎬",
    "VPN & Security": "🔒",
    "Productivity & Accounts": "💼",
    "Digital Goods": "📦",
}

async def _get_or_create_category_id(db, category_name: str) -> int:
    clean_name = (category_name or "Digital Goods").strip()
    cursor = await db.execute("SELECT id FROM categories WHERE LOWER(name) = LOWER(?) LIMIT 1", (clean_name,))
    row = await cursor.fetchone()
    if row:
        return int(row[0])
    icon = _CATEGORY_ICON_MAP.get(clean_name, "📁")
    cursor = await db.execute(
        "INSERT INTO categories (name, description, icon) VALUES (?, ?, ?)",
        (clean_name, f"{clean_name} (Auto-synced)", icon)
    )
    return cursor.lastrowid

async def sync_provider_catalog(
    provider_id: int,
    import_new: bool = True,
    markup_percent: float = None,
    markup_fixed: float = None,
    reprice_existing: bool = False,
    skip_input_required: bool = True
) -> dict:
    """
    1-Click Sync & Live Stock Synchronizer for Qamify (and any reseller provider).
    - Imports all non-excluded products when import_new=True
    - Always syncs REAL live stock (api_stock) & wholesale cost for existing synced products
    - Never re-adds products the admin removed (tracked in excluded_provider_products)
    - Marks discontinued/unlisted supplier products as 0 stock so users can't buy them
    """
    provider = await get_provider(provider_id)
    if not provider:
        return {"success": False, "error": "Provider not found."}

    from reseller_api import fetch_provider_products, check_provider_balance

    cat_res = await fetch_provider_products(provider)
    if not cat_res.get("success"):
        return {
            "success": False,
            "error": cat_res.get("error", "Could not fetch catalog from supplier."),
            "provider_name": provider.get("name")
        }

    live_products = cat_res.get("products") or []
    live_balance = await check_provider_balance(provider)

    eff_markup_pct = float(markup_percent if markup_percent is not None else (provider.get("markup_percent") if provider.get("markup_percent") is not None else 25.0))
    eff_markup_fix = float(markup_fixed if markup_fixed is not None else (provider.get("markup_fixed") if provider.get("markup_fixed") is not None else 0.0))

    imported = 0
    updated = 0
    skipped_excluded = 0
    skipped_input_req = 0
    marked_oos = 0
    now = datetime.now().isoformat()

    async with get_db() as db:
        # Ensure foreign keys are off before any writes in sync loop so excluded cleanup never blocks
        await db.execute("PRAGMA foreign_keys = OFF;")
        if live_balance is not None:
            await db.execute(
                "UPDATE providers SET balance = ?, last_sync_at = ?, updated_at = ? WHERE id = ?",
                (live_balance, now, now, provider_id)
            )
        else:
            await db.execute(
                "UPDATE providers SET last_sync_at = ?, updated_at = ? WHERE id = ?",
                (now, now, provider_id)
            )

        # Load excluded product IDs AND excluded names (so deleted items NEVER return on sync!)
        c_ex = await db.execute(
            "SELECT provider_product_id, product_name FROM excluded_provider_products WHERE provider_id = ?",
            (provider_id,)
        )
        ex_rows = await c_ex.fetchall()
        excluded_ids = {str(r[0]) for r in ex_rows if r[0]}
        excluded_names = {str(r[1]).strip().lower() for r in ex_rows if r[1]}
        # Always ignore supplier dummy/test items
        excluded_names.update({"api orders test", "api test", "test api order"})

        # Load existing products linked to this provider
        c_cur = await db.execute(
            "SELECT id, provider_product_id, price, api_stock FROM products WHERE fulfillment_type = 'API' AND provider_id = ?",
            (provider_id,)
        )
        existing_map = {str(r[1]): {"id": r[0], "price": float(r[2]), "api_stock": int(r[3] or 0)} for r in await c_cur.fetchall()}

        seen_live_ids = set()

        for item in live_products:
            pid_str = str(item.get("id") or "").strip()
            if not pid_str:
                continue
            seen_live_ids.add(pid_str)

            item_name_low = str(item.get("name") or "").strip().lower()
            if pid_str in excluded_ids or item_name_low in excluded_names or "api orders test" in item_name_low:
                skipped_excluded += 1
                # If an excluded item still lingers in products table, clean it up automatically
                if pid_str in existing_map:
                    await db.execute("PRAGMA foreign_keys = OFF;")
                    await db.execute("DELETE FROM products WHERE id = ?", (existing_map[pid_str]["id"],))
                continue

            wholesale = float(item.get("price") or 0.0)
            live_stock = int(item.get("stock") if item.get("stock") is not None else 0)
            delivery_type = str(item.get("delivery_type") or "auto")
            req_fields = [f for f in (item.get("customer_input_fields") or []) if isinstance(f, dict) and f.get("required")]

            if pid_str in existing_map:
                ex = existing_map[pid_str]
                new_price = ex["price"]
                # Auto-protect margin if wholesale price increased above current retail price, or if explicit reprice requested
                if reprice_existing or (wholesale > 0 and new_price < wholesale):
                    new_price = max(0.05, round(wholesale * (1.0 + eff_markup_pct / 100.0) + eff_markup_fix, 2))
                from text_sanitizer import sanitize_public_text
                clean_name = sanitize_public_text(item["name"])
                raw_desc = (item.get("description") or "").strip()
                raw_instr = (item.get("instructions") or "").strip()
                if raw_desc or raw_instr:
                    await db.execute("""
                        UPDATE products SET
                            name = ?,
                            description = CASE WHEN ? != '' THEN ? ELSE description END,
                            delivery_instructions = CASE WHEN ? != '' THEN ? ELSE delivery_instructions END,
                            is_active = 1,
                            api_stock = ?,
                            provider_price = ?,
                            price = ?,
                            delivery_type = ?
                        WHERE id = ?
                    """, (
                        clean_name,
                        raw_desc, sanitize_public_text(raw_desc),
                        raw_instr, sanitize_public_text(raw_instr),
                        live_stock, wholesale, new_price, delivery_type, ex["id"]
                    ))
                else:
                    await db.execute("""
                        UPDATE products SET
                            name = ?,
                            is_active = 1,
                            api_stock = ?,
                            provider_price = ?,
                            price = ?,
                            delivery_type = ?
                        WHERE id = ?
                    """, (clean_name, live_stock, wholesale, new_price, delivery_type, ex["id"]))
                updated += 1
            elif import_new:
                if skip_input_required and req_fields:
                    skipped_input_req += 1
                    continue

                cat_id = await _get_or_create_category_id(db, item.get("category") or "Digital Goods")
                sell_price = max(0.05, round(wholesale * (1.0 + eff_markup_pct / 100.0) + eff_markup_fix, 2))
                from text_sanitizer import sanitize_public_text
                clean_name = sanitize_public_text(item["name"])
                raw_desc = (item.get("description") or "").strip() or "Instant digital delivery powered by Foxzen Digital."
                desc = sanitize_public_text(raw_desc)
                raw_instr = (item.get("instructions") or "").strip() or "Instant Auto-Delivery. Keep your credentials safe."
                instr = sanitize_public_text(raw_instr)
                img_url = (item.get("image_url") or "").strip()

                await db.execute("""
                    INSERT INTO products (
                        category_id, name, description, price, delivery_instructions, image_url,
                        is_active, fulfillment_type, provider_id, provider_product_id, provider_price,
                        api_stock, delivery_type
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 1, 'API', ?, ?, ?, ?, ?)
                """, (
                    cat_id, clean_name, desc, sell_price, instr, img_url,
                    provider_id, pid_str, wholesale, live_stock, delivery_type
                ))
                imported += 1

        # Any previously synced product no longer listed by supplier -> deactivate & set live stock to 0
        for old_pid, ex in existing_map.items():
            if old_pid not in seen_live_ids:
                await db.execute("UPDATE products SET api_stock = 0, is_active = 0 WHERE id = ?", (ex["id"],))
                if ex["api_stock"] != 0:
                    marked_oos += 1

        await db.commit()

    return {
        "success": True,
        "provider_id": provider_id,
        "provider_name": provider.get("name"),
        "balance": live_balance,
        "total_live": len(live_products),
        "imported": imported,
        "updated": updated,
        "out_of_stock": marked_oos,
        "skipped_excluded": skipped_excluded,
        "skipped_input_required": skipped_input_req,
        "markup_percent": eff_markup_pct,
        "markup_fixed": eff_markup_fix
    }

async def provider_needs_initial_import(provider_id: int) -> bool:
    """Returns True if provider has 0 linked products AND 0 excluded products (never imported yet)."""
    async with get_db() as db:
        c1 = await db.execute(
            "SELECT COUNT(*) FROM products WHERE fulfillment_type = 'API' AND provider_id = ?",
            (provider_id,)
        )
        prod_count = int((await c1.fetchone())[0])
        if prod_count > 0:
            return False
        c2 = await db.execute(
            "SELECT COUNT(*) FROM excluded_provider_products WHERE provider_id = ?",
            (provider_id,)
        )
        ex_count = int((await c2.fetchone())[0])
        return ex_count == 0

async def sync_all_active_providers_stock():
    """Background worker helper: syncs live stock & balances for all active auto-sync providers.
    When provider.auto_import_new == 1 (ON), automatically imports any newly launched supplier products
    (always skipping admin-deleted excluded items and dummy test products).
    When provider.auto_import_new == 0 (OFF), only updates live stock/prices for existing products.
    """
    providers = await get_providers(active_only=True)
    results = []
    for prv in providers:
        if int(prv.get("auto_sync") if prv.get("auto_sync") is not None else 1) == 1:
            auto_add_on = int(prv.get("auto_import_new") if prv.get("auto_import_new") is not None else 1) == 1
            needs_import = auto_add_on or await provider_needs_initial_import(prv["id"])
            res = await sync_provider_catalog(prv["id"], import_new=needs_import)
            results.append(res)
    return results

async def get_processing_api_orders() -> list:
    """Returns Qamify/API orders awaiting asynchronous supplier delivery (status = 'PROCESSING')."""
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT o.*, p.provider_id, p.delivery_instructions
            FROM orders o
            JOIN products p ON o.product_id = p.id
            WHERE o.status = 'PROCESSING' AND o.provider_order_id IS NOT NULL AND o.provider_order_id != ''
        """)
        return [dict(r) for r in await cursor.fetchall()]

# --- Product Functions ---
async def get_products(category_id: int = None, active_only: bool = False, in_stock_only: bool = False):
    async with get_db() as db:
        inner_query = """
            SELECT p.*, c.name as category_name, prv.name as provider_name,
                   CASE 
                       WHEN p.fulfillment_type = 'API' THEN COALESCE(p.api_stock, 0)
                       ELSE (SELECT COUNT(*) FROM stock_items s WHERE s.product_id = p.id AND s.is_sold = 0)
                   END as in_stock
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            LEFT JOIN providers prv ON p.provider_id = prv.id
        """
        conditions = []
        params = []
        if category_id == 0:
            conditions.append("p.category_id IS NULL")
        elif category_id is not None:
            conditions.append("p.category_id = ?")
            params.append(category_id)
        if active_only:
            conditions.append("p.is_active = 1")
            
        if conditions:
            inner_query += " WHERE " + " AND ".join(conditions)

        outer_where = " WHERE sub.in_stock > 0" if in_stock_only else ""
        query = f"""
            SELECT * FROM ({inner_query}) sub
            {outer_where}
            ORDER BY CASE WHEN sub.in_stock > 0 THEN 0 ELSE 1 END ASC, sub.id DESC
        """
        
        cursor = await db.execute(query, params)
        return [dict(row) for row in await cursor.fetchall()]

async def get_product(product_id: int):
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT p.*, c.name as category_name, prv.name as provider_name,
                   CASE 
                       WHEN p.fulfillment_type = 'API' THEN COALESCE(p.api_stock, 0)
                       ELSE (SELECT COUNT(*) FROM stock_items s WHERE s.product_id = p.id AND s.is_sold = 0)
                   END as in_stock,
                   COALESCE((SELECT SUM(COALESCE(o.quantity, 1)) FROM orders o WHERE o.product_id = p.id AND o.status = 'COMPLETED'), 0) as sold_count
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            LEFT JOIN providers prv ON p.provider_id = prv.id
            WHERE p.id = ?
        """, (product_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

async def add_product(
    category_id: int, 
    name: str, 
    description: str, 
    price: float, 
    delivery_instructions: str, 
    image_url: str = "",
    fulfillment_type: str = "LOCAL",
    provider_id: int = None,
    provider_product_id: str = None,
    provider_price: float = 0.0
):
    async with get_db() as db:
        cursor = await db.execute("""
            INSERT INTO products (
                category_id, name, description, price, delivery_instructions, image_url,
                fulfillment_type, provider_id, provider_product_id, provider_price
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            category_id, name, description, price, delivery_instructions, image_url,
            fulfillment_type, provider_id, provider_product_id, provider_price
        ))
        await db.commit()
        new_pid = cursor.lastrowid
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="product_add", urgent=True)
    return new_pid

async def update_product(
    product_id: int, 
    category_id: int, 
    name: str, 
    description: str, 
    price: float, 
    delivery_instructions: str, 
    is_active: int,
    image_url: str = None,
    fulfillment_type: str = "LOCAL",
    provider_id: int = None,
    provider_product_id: str = None,
    provider_price: float = 0.0
):
    async with get_db() as db:
        if image_url is not None:
            await db.execute("""
                UPDATE products SET
                    category_id = ?,
                    name = ?,
                    description = ?,
                    price = ?,
                    delivery_instructions = ?,
                    is_active = ?,
                    image_url = ?,
                    fulfillment_type = ?,
                    provider_id = ?,
                    provider_product_id = ?,
                    provider_price = ?
                WHERE id = ?
            """, (
                category_id, name, description, price, delivery_instructions, is_active,
                image_url, fulfillment_type, provider_id, provider_product_id, provider_price, product_id
            ))
        else:
            await db.execute("""
                UPDATE products SET
                    category_id = ?,
                    name = ?,
                    description = ?,
                    price = ?,
                    delivery_instructions = ?,
                    is_active = ?,
                    fulfillment_type = ?,
                    provider_id = ?,
                    provider_product_id = ?,
                    provider_price = ?
                WHERE id = ?
            """, (
                category_id, name, description, price, delivery_instructions, is_active,
                fulfillment_type, provider_id, provider_product_id, provider_price, product_id
            ))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="product_update", urgent=True)

async def set_product_image(product_id: int, image_url: str):
    async with get_db() as db:
        await db.execute("UPDATE products SET image_url = ? WHERE id = ?", (image_url, product_id))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="product_image", urgent=True)

async def delete_product(product_id: int):
    async with get_db() as db:
        await db.execute("PRAGMA foreign_keys = OFF;")
        cursor = await db.execute(
            "SELECT name, fulfillment_type, provider_id, provider_product_id FROM products WHERE id = ?",
            (product_id,)
        )
        row = await cursor.fetchone()
        if row:
            nm, ftype, prov_id, prov_pid = row[0] or "", row[1] or "", row[2], row[3]
            if ftype == "API" and prov_id and prov_pid:
                await db.execute("""
                    INSERT OR IGNORE INTO excluded_provider_products (provider_id, provider_product_id, product_name)
                    VALUES (?, ?, ?)
                """, (prov_id, str(prov_pid), nm))
                # Also remove any duplicate synced rows for the exact same provider_product_id
                await db.execute(
                    "DELETE FROM products WHERE provider_id = ? AND provider_product_id = ?",
                    (prov_id, str(prov_pid))
                )
        await db.execute("DELETE FROM stock_items WHERE product_id = ?", (product_id,))
        await db.execute("DELETE FROM products WHERE id = ?", (product_id,))
        await db.commit()
    try:
        from cloud_backup import sync_backup_to_cloud, schedule_cloud_backup
        import asyncio as _asyncio
        schedule_cloud_backup(reason="product_delete", urgent=True)
        _asyncio.create_task(sync_backup_to_cloud(force=True, reason="product_delete"))
    except Exception:
        pass

# --- Stock Functions ---
async def add_stock_items(product_id: int, items_list: list[str]):
    async with get_db() as db:
        cleaned = [item.strip() for item in items_list if item.strip()]
        for item in cleaned:
            await db.execute("INSERT INTO stock_items (product_id, data) VALUES (?, ?)", (product_id, item))
        await db.commit()
        return len(cleaned)

async def get_stock_items(product_id: int):
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT * FROM stock_items WHERE product_id = ? ORDER BY is_sold ASC, id DESC
        """, (product_id,))
        return [dict(row) for row in await cursor.fetchall()]

async def pop_available_stock(product_id: int, order_id: str, count: int = 1):
    """Picks `count` unsold items, marks them sold, and returns their formatted data"""
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT id, data FROM stock_items 
            WHERE product_id = ? AND is_sold = 0 
            ORDER BY id ASC LIMIT ?
        """, (product_id, count))
        rows = await cursor.fetchall()
        if len(rows) < count:
            return None
        
        stock_ids = [r[0] for r in rows]
        datas = [r[1] for r in rows]
        now = datetime.now().isoformat()
        
        placeholders = ",".join("?" * len(stock_ids))
        await db.execute(f"""
            UPDATE stock_items 
            SET is_sold = 1, sold_to_order_id = ?, sold_at = ?
            WHERE id IN ({placeholders})
        """, (order_id, now, *stock_ids))
        await db.commit()
        
        if count > 1:
            formatted = [f"📦 [Item #{i}]:\n{d}" for i, d in enumerate(datas, 1)]
            return "\n\n".join(formatted)
        return datas[0]

async def delete_stock_item(stock_id: int):
    async with get_db() as db:
        await db.execute("DELETE FROM stock_items WHERE id = ? AND is_sold = 0", (stock_id,))
        await db.commit()

# --- Order Functions ---
async def create_order(order_id: str, telegram_id: int, product_id: int, product_name: str, amount: float, quantity: int = 1):
    async with get_db() as db:
        await db.execute("""
            INSERT INTO orders (order_id, telegram_id, product_id, product_name, amount, quantity, status)
            VALUES (?, ?, ?, ?, ?, ?, 'PENDING_PAYMENT')
        """, (order_id, telegram_id, product_id, product_name, amount, quantity))
        await db.commit()

async def get_order(order_id: str):
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT o.*, u.username, u.first_name, p.delivery_instructions
            FROM orders o
            LEFT JOIN users u ON o.telegram_id = u.telegram_id
            LEFT JOIN products p ON o.product_id = p.id
            WHERE o.order_id = ?
        """, (order_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

async def get_active_order_for_user(telegram_id: int):
    async with get_db() as db:
        cursor = await db.execute("""
            SELECT * FROM orders 
            WHERE telegram_id = ? AND status IN ('PENDING_PAYMENT', 'PENDING_VERIFICATION')
            ORDER BY created_at DESC LIMIT 1
        """, (telegram_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

async def cancel_unpaid_orders_for_user(telegram_id: int):
    """Silently cancels any uncompleted PENDING_PAYMENT order so user is never blocked"""
    async with get_db() as db:
        await db.execute("""
            UPDATE orders SET status = 'CANCELLED', admin_notes = 'Superseded by new checkout attempt'
            WHERE telegram_id = ? AND status = 'PENDING_PAYMENT'
        """, (telegram_id,))
        await db.commit()

async def get_user_orders(telegram_id: int, limit: int = 20, status: str = "COMPLETED"):
    """Returns user orders (including product instructions), defaulting to ONLY completed successful purchases"""
    async with get_db() as db:
        if status:
            cursor = await db.execute("""
                SELECT o.*, p.delivery_instructions
                FROM orders o
                LEFT JOIN products p ON o.product_id = p.id
                WHERE o.telegram_id = ? AND o.status = ? 
                ORDER BY o.created_at DESC LIMIT ?
            """, (telegram_id, status, limit))
        else:
            cursor = await db.execute("""
                SELECT o.*, p.delivery_instructions
                FROM orders o
                LEFT JOIN products p ON o.product_id = p.id
                WHERE o.telegram_id = ? 
                ORDER BY o.created_at DESC LIMIT ?
            """, (telegram_id, limit))
        return [dict(row) for row in await cursor.fetchall()]

# --- Unified Website <-> Telegram Login Handshake ---
async def create_web_login_code(code: str):
    import time as _time
    now = int(_time.time())
    async with get_db() as db:
        # Clean up expired codes older than 20 minutes
        await db.execute("DELETE FROM web_login_tokens WHERE created_at < ?", (now - 1200,))
        await db.execute(
            "INSERT OR REPLACE INTO web_login_tokens (code, telegram_id, status, created_at) VALUES (?, NULL, 'PENDING', ?)",
            (code, now)
        )
        await db.commit()

async def approve_web_login_code(code: str, telegram_id: int) -> bool:
    import time as _time
    now = int(_time.time())
    async with get_db() as db:
        cur = await db.execute(
            "SELECT code, created_at FROM web_login_tokens WHERE code = ? AND status = 'PENDING'",
            (code,)
        )
        row = await cur.fetchone()
        if not row or (now - int(row[1])) > 900:
            return False
        await db.execute(
            "UPDATE web_login_tokens SET telegram_id = ?, status = 'APPROVED' WHERE code = ?",
            (int(telegram_id), code)
        )
        await db.commit()
        return True

async def get_web_login_status(code: str) -> dict:
    import time as _time
    now = int(_time.time())
    async with get_db() as db:
        cur = await db.execute(
            "SELECT code, telegram_id, status, created_at FROM web_login_tokens WHERE code = ?",
            (code,)
        )
        row = await cur.fetchone()
        if not row:
            return {"status": "INVALID"}
        if (now - int(row[3])) > 900:
            return {"status": "EXPIRED"}
        return {"status": row[2], "telegram_id": row[1]}

async def consume_web_login_code(code: str):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT telegram_id FROM web_login_tokens WHERE code = ? AND status = 'APPROVED'",
            (code,)
        )
        row = await cur.fetchone()
        if not row or not row[0]:
            return None
        uid = int(row[0])
        await db.execute("DELETE FROM web_login_tokens WHERE code = ?", (code,))
        await db.commit()
        return uid

async def get_all_orders(status: str = None, limit: int = 100):
    async with get_db() as db:
        query = """
            SELECT o.*, u.username, u.first_name 
            FROM orders o
            LEFT JOIN users u ON o.telegram_id = u.telegram_id
        """
        params = []
        if status:
            query += " WHERE o.status = ?"
            params.append(status)
        query += " ORDER BY o.created_at DESC LIMIT ?"
        params.append(limit)
        cursor = await db.execute(query, params)
        return [dict(row) for row in await cursor.fetchall()]

async def submit_order_tx_id(order_id: str, binance_tx_id: str):
    async with get_db() as db:
        now = datetime.now().isoformat()
        await db.execute("""
            UPDATE orders SET 
                binance_tx_id = ?, 
                status = 'PENDING_VERIFICATION',
                updated_at = ?
            WHERE order_id = ?
        """, (binance_tx_id.strip(), now, order_id))
        await db.commit()

async def is_txid_used(tx_id: str, current_order_id: str = None, extra_keys: list = None) -> bool:
    """
    Strictly checks whether a Binance TxID (or any of its canonical aliases like orderId)
    has EVER been redeemed in used_binance_transactions OR in any settled order.
    """
    keys = []
    for raw in [tx_id] + list(extra_keys or []):
        nk = (str(raw or "")).strip().lower()
        if nk and nk not in ("wallet", "wallet_balance") and nk not in keys:
            keys.append(nk)
    if not keys:
        return False

    async with get_db() as db:
        placeholders = ",".join("?" for _ in keys)
        cur = await db.execute(
            f"SELECT COUNT(*) FROM used_binance_transactions WHERE tx_key IN ({placeholders})",
            keys,
        )
        if (await cur.fetchone())[0] > 0:
            return True

        query = (
            f"SELECT COUNT(*) FROM orders "
            f"WHERE LOWER(TRIM(COALESCE(binance_tx_id, ''))) IN ({placeholders}) "
            f"AND status IN ('COMPLETED', 'PROCESSING', 'UNDERPAID_CREDITED', 'PAID_PENDING_DELIVERY')"
        )
        params = list(keys)
        if current_order_id:
            query += " AND order_id != ?"
            params.append(current_order_id)
        cursor = await db.execute(query, params)
        return (await cursor.fetchone())[0] > 0


async def claim_binance_transaction(
    tx_keys: list,
    canonical_tx_id: str,
    binance_order_id: str = "",
    submitted_tx: str = "",
    telegram_id: int = 0,
    order_id: str = "",
    purpose: str = "ORDER",
    received_amount: float = 0.0,
    expected_amount: float = 0.0,
    wallet_credit_amount: float = 0.0,
    outcome: str = "COMPLETED",
    order_new_status: str = None,
    order_admin_notes: str = None,
    order_binance_tx_id: str = None,
) -> dict:
    """
    Atomically claims ALL canonical identifiers of a verified Binance transaction using
    BEGIN IMMEDIATE + PRIMARY KEY enforcement.

    Guarantees:
    - 100% immune to double-spending and concurrent race conditions.
    - Blocks alias replay (submitting orderId after transactionId or vice-versa).
    - Optionally credits Foxzen Wallet and updates order status in the EXACT SAME transaction!
    """
    clean_keys = []
    for k in list(tx_keys or []) + [canonical_tx_id, binance_order_id, submitted_tx]:
        nk = (str(k or "")).strip().lower()
        if nk and nk not in ("wallet", "wallet_balance") and nk not in clean_keys:
            clean_keys.append(nk)
    if not clean_keys:
        return {"claimed": False, "already_used": False, "error": "No valid transaction key to claim."}

    now = datetime.now().isoformat()
    uid = int(telegram_id or 0)
    credit = round(max(0.0, float(wallet_credit_amount or 0.0)), 2)

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA busy_timeout = 5000;")
        try:
            await db.execute("BEGIN IMMEDIATE;")

            placeholders = ",".join("?" for _ in clean_keys)
            cur = await db.execute(
                f"SELECT tx_key, order_id, telegram_id, outcome FROM used_binance_transactions WHERE tx_key IN ({placeholders}) LIMIT 1",
                clean_keys,
            )
            existing = await cur.fetchone()
            if existing:
                await db.execute("ROLLBACK;")
                return {
                    "claimed": False,
                    "already_used": True,
                    "existing_order_id": existing["order_id"],
                    "existing_outcome": existing["outcome"],
                }

            for k in clean_keys:
                await db.execute(
                    """
                    INSERT INTO used_binance_transactions
                        (tx_key, canonical_tx_id, binance_order_id, submitted_tx, telegram_id, order_id, purpose, received_amount, expected_amount, wallet_credited, outcome, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        k,
                        str(canonical_tx_id or submitted_tx).strip(),
                        str(binance_order_id or "").strip(),
                        str(submitted_tx or canonical_tx_id).strip(),
                        uid,
                        str(order_id or "").strip(),
                        str(purpose or "ORDER").strip(),
                        round(float(received_amount or 0.0), 2),
                        round(float(expected_amount or 0.0), 2),
                        credit,
                        str(outcome or "COMPLETED").strip(),
                        now,
                    ),
                )

            new_balance = None
            if credit > 0 and uid > 0:
                await db.execute(
                    "INSERT OR IGNORE INTO users (telegram_id, username, first_name, balance) VALUES (?, '', 'User', 0.0)",
                    (uid,),
                )
                await db.execute(
                    "UPDATE users SET balance = ROUND(COALESCE(balance, 0.0) + ?, 2) WHERE telegram_id = ?",
                    (credit, uid),
                )
                bal_cur = await db.execute("SELECT balance FROM users WHERE telegram_id = ?", (uid,))
                bal_row = await bal_cur.fetchone()
                new_balance = round(float(bal_row[0] or 0.0), 2) if bal_row else credit
            elif uid > 0:
                bal_cur = await db.execute("SELECT balance FROM users WHERE telegram_id = ?", (uid,))
                bal_row = await bal_cur.fetchone()
                new_balance = round(float(bal_row[0] or 0.0), 2) if bal_row else 0.0

            if order_id:
                set_parts = ["updated_at = ?"]
                set_vals = [now]
                if order_new_status:
                    set_parts.append("status = ?")
                    set_vals.append(order_new_status)
                if order_admin_notes is not None:
                    set_parts.append("admin_notes = ?")
                    set_vals.append(order_admin_notes)
                if order_binance_tx_id:
                    set_parts.append("binance_tx_id = ?")
                    set_vals.append(str(order_binance_tx_id).strip())
                set_vals.append(order_id)
                await db.execute(
                    f"UPDATE orders SET {', '.join(set_parts)} WHERE order_id = ?",
                    set_vals,
                )

            await db.commit()
        except aiosqlite.IntegrityError:
            try:
                await db.execute("ROLLBACK;")
            except Exception:
                pass
            return {"claimed": False, "already_used": True}
        except Exception as e:
            try:
                await db.execute("ROLLBACK;")
            except Exception:
                pass
            return {"claimed": False, "already_used": False, "error": str(e)}

    try:
        from cloud_backup import schedule_cloud_backup
        schedule_cloud_backup(reason="binance_tx_claim", urgent=True)
    except Exception:
        pass

    return {
        "claimed": True,
        "already_used": False,
        "wallet_credited": credit,
        "new_balance": new_balance,
    }


async def mark_order_status(
    order_id: str,
    status: str,
    admin_notes: str = None,
    binance_tx_id: str = None,
):
    """Updates an order's status, optional notes, and optional Binance TxID."""
    async with get_db() as db:
        now = datetime.now().isoformat()
        parts = ["status = ?", "updated_at = ?"]
        vals = [status, now]
        if admin_notes is not None:
            parts.append("admin_notes = ?")
            vals.append(admin_notes)
        if binance_tx_id is not None:
            parts.append("binance_tx_id = ?")
            vals.append(binance_tx_id.strip())
        vals.append(order_id)
        await db.execute(f"UPDATE orders SET {', '.join(parts)} WHERE order_id = ?", vals)
        await db.commit()


async def get_pending_verification_orders(max_age_minutes: int = 180) -> list:
    """
    Returns recent PENDING_VERIFICATION orders that have a submitted Binance TxID
    so the background auto-verifier can settle them automatically.
    """
    async with get_db() as db:
        cursor = await db.execute(
            """
            SELECT o.*, p.delivery_instructions, u.username, u.first_name
            FROM orders o
            LEFT JOIN products p ON o.product_id = p.id
            LEFT JOIN users u ON o.telegram_id = u.telegram_id
            WHERE o.status = 'PENDING_VERIFICATION'
              AND o.binance_tx_id IS NOT NULL
              AND TRIM(o.binance_tx_id) != ''
              AND UPPER(TRIM(o.binance_tx_id)) NOT IN ('WALLET', 'WALLET_BALANCE')
              AND datetime(o.updated_at) >= datetime('now', ?)
            ORDER BY o.updated_at ASC
            LIMIT 25
            """,
            (f"-{max(5, int(max_age_minutes))} minutes",),
        )
        return [dict(r) for r in await cursor.fetchall()]

async def complete_order(order_id: str, delivered_data: str):
    async with get_db() as db:
        now = datetime.now().isoformat()
        await db.execute("""
            UPDATE orders SET 
                status = 'COMPLETED',
                delivered_data = ?,
                updated_at = ?
            WHERE order_id = ?
        """, (delivered_data, now, order_id))
        await db.commit()

async def cancel_order(order_id: str, reason: str = ""):
    async with get_db() as db:
        now = datetime.now().isoformat()
        await db.execute("""
            UPDATE orders SET 
                status = 'CANCELLED',
                admin_notes = ?,
                updated_at = ?
            WHERE order_id = ?
        """, (reason, now, order_id))
        await db.commit()

async def fulfill_order_and_get_stock(order_id: str) -> dict:
    """
    Retrieves credentials for an order:
    - If product is 'API': automatically purchases from reseller provider API.
    - If product is 'LOCAL': pops from local stock_items.
    """
    order = await get_order(order_id)
    if not order:
        return {"success": False, "error": "Order not found"}
        
    p = await get_product(order["product_id"])
    if not p:
        return {"success": False, "error": "Product not found"}
        
    qty = int(order.get("quantity") or 1)
    
    if p.get("fulfillment_type") == "API":
        provider_id = p.get("provider_id")
        provider = await get_provider(provider_id)
        if not provider:
            return {"success": False, "error": "Configured Reseller Provider not found"}
            
        from reseller_api import order_from_provider
        api_res = await order_from_provider(
            provider=provider,
            provider_product_id=p.get("provider_product_id") or str(p["id"]),
            quantity=qty,
            order_id=order_id
        )
        if not api_res.get("success"):
            if api_res.get("error_code") == "insufficient_balance":
                return {"success": False, "error": "Product is temporarily unavailable. Please try again shortly or contact @foxzen_digital on Telegram."}
            return {"success": False, "error": api_res.get("error", "Supplier purchase failed")}
            
        delivered_data = api_res["delivered_data"]
        prov_order_id = api_res.get("provider_order_id", "")
        is_pending_delivery = api_res.get("status") == "pending"
        new_prov_balance = api_res.get("new_balance")
        
        async with get_db() as db:
            now = datetime.now().isoformat()
            new_status = "PROCESSING" if is_pending_delivery else "COMPLETED"
            note = "Paid - awaiting instant supplier delivery" if is_pending_delivery else "Auto-fulfilled via Reseller API"
            if is_pending_delivery and not delivered_data:
                delivered_data = f"⏳ Order #{prov_order_id} is being processed by our supplier and will be delivered automatically shortly!"
            await db.execute("""
                UPDATE orders SET 
                    status = ?,
                    delivered_data = ?, 
                    provider_order_id = ?,
                    admin_notes = ?,
                    updated_at = ?
                WHERE order_id = ?
            """, (new_status, delivered_data, prov_order_id, note, now, order_id))
            await db.execute("""
                UPDATE products SET api_stock = CASE WHEN api_stock >= 999 THEN 999 ELSE MAX(0, api_stock - ?) END
                WHERE id = ?
            """, (qty, order["product_id"]))
            if new_prov_balance is not None:
                await db.execute("UPDATE providers SET balance = ?, updated_at = ? WHERE id = ?", (new_prov_balance, now, provider_id))
            await db.commit()
            
        return {
            "success": True, 
            "delivered_data": delivered_data, 
            "provider_order_id": prov_order_id, 
            "is_api": True,
            "is_pending": is_pending_delivery,
            "provider_name": provider.get("name")
        }
    else:
        stock_data = await pop_available_stock(order["product_id"], order_id, count=qty)
        if not stock_data:
            return {"success": False, "error": "out_of_stock"}
        return {"success": True, "delivered_data": stock_data, "is_api": False}

async def execute_wallet_purchase(order_id: str, telegram_id: int) -> dict:
    """Executes instant wallet payment: checks balance, pops stock or buys from API, deducts balance, marks completed"""
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,))
        order_row = await cursor.fetchone()
        if not order_row:
            return {"success": False, "error": "Order not found."}
        order = dict(order_row)
        if order["status"] == "COMPLETED":
            return {"success": False, "error": "Order is already completed!"}
        if order["status"] == "CANCELLED":
            return {"success": False, "error": "This order was cancelled."}

        cursor = await db.execute("SELECT balance FROM users WHERE telegram_id = ?", (telegram_id,))
        user_row = await cursor.fetchone()
        balance = float(user_row[0]) if user_row and user_row[0] is not None else 0.0

        if balance < order["amount"]:
            return {
                "success": False, 
                "error": "insufficient_balance", 
                "balance": balance, 
                "required": order["amount"],
                "order": order
            }

        qty = int(order.get("quantity") or 1)
        now = datetime.now().isoformat()

        cursor = await db.execute("SELECT * FROM products WHERE id = ?", (order["product_id"],))
        p_row = await cursor.fetchone()
        product = dict(p_row) if p_row else None

        if product and product.get("fulfillment_type") == "API":
            provider_id = product.get("provider_id")
            cursor = await db.execute("SELECT * FROM providers WHERE id = ?", (provider_id,))
            prov_row = await cursor.fetchone()
            if not prov_row:
                return {"success": False, "error": "Supplier provider not found."}
            provider = dict(prov_row)

            from reseller_api import order_from_provider
            api_res = await order_from_provider(
                provider=provider,
                provider_product_id=product.get("provider_product_id") or str(product["id"]),
                quantity=qty,
                order_id=order_id
            )
            if not api_res.get("success"):
                return {"success": False, "error": f"Supplier Error: {api_res.get('error', 'Purchase failed')}"}

            delivered_data = api_res["delivered_data"]
            prov_order_id = api_res.get("provider_order_id", "")
            is_pending_delivery = api_res.get("status") == "pending"
            new_prov_balance = api_res.get("new_balance")
            new_status = "PROCESSING" if is_pending_delivery else "COMPLETED"
            note = "Paid - awaiting instant supplier delivery" if is_pending_delivery else "Auto-fulfilled via Reseller API"
            if is_pending_delivery and not delivered_data:
                delivered_data = f"⏳ Order #{prov_order_id} is being processed and will be delivered to your chat automatically!"

            # Deduct balance
            await db.execute("""
                UPDATE users 
                SET balance = MAX(0.0, balance - ?) 
                WHERE telegram_id = ?
            """, (order["amount"], telegram_id))

            # Mark completed or processing
            await db.execute("""
                UPDATE orders SET 
                    status = ?,
                    binance_tx_id = 'WALLET_BALANCE',
                    delivered_data = ?,
                    provider_order_id = ?,
                    admin_notes = ?,
                    updated_at = ?
                WHERE order_id = ?
            """, (new_status, delivered_data, prov_order_id, note, now, order_id))

            await db.execute("""
                UPDATE products SET api_stock = CASE WHEN api_stock >= 999 THEN 999 ELSE MAX(0, api_stock - ?) END
                WHERE id = ?
            """, (qty, order["product_id"]))
            if new_prov_balance is not None:
                await db.execute("UPDATE providers SET balance = ?, updated_at = ? WHERE id = ?", (new_prov_balance, now, provider_id))

            await db.commit()

            new_balance = round(balance - order["amount"], 2)
            return {
                "success": True,
                "order": order,
                "delivered_data": delivered_data,
                "delivery_instructions": (product.get("delivery_instructions") or "") if product else "",
                "amount": order["amount"],
                "remaining_balance": new_balance,
                "is_pending": is_pending_delivery,
                "provider_name": provider.get("name"),
                "provider_order_id": prov_order_id,
                "provider_cost": round(float(product.get("provider_price") or 0.0) * qty, 2),
                "provider_balance": new_prov_balance
            }

        # Local stock branch
        cursor = await db.execute("""
            SELECT id, data FROM stock_items 
            WHERE product_id = ? AND is_sold = 0 
            ORDER BY id ASC LIMIT ?
        """, (order["product_id"], qty))
        stock_rows = await cursor.fetchall()
        if len(stock_rows) < qty:
            return {"success": False, "error": "out_of_stock", "order": order}

        stock_ids = [r[0] for r in stock_rows]
        datas = [r[1] for r in stock_rows]
        delivered_data = "\n\n".join([f"📦 [Item #{i}]:\n{d}" for i, d in enumerate(datas, 1)]) if qty > 1 else datas[0]

        # Mark stock sold
        placeholders = ",".join("?" * len(stock_ids))
        await db.execute(f"""
            UPDATE stock_items 
            SET is_sold = 1, sold_to_order_id = ?, sold_at = ?
            WHERE id IN ({placeholders})
        """, (order_id, now, *stock_ids))

        # Deduct balance
        await db.execute("""
            UPDATE users 
            SET balance = MAX(0.0, balance - ?) 
            WHERE telegram_id = ?
        """, (order["amount"], telegram_id))

        # Mark completed
        await db.execute("""
            UPDATE orders SET 
                status = 'COMPLETED',
                binance_tx_id = 'WALLET_BALANCE',
                delivered_data = ?,
                admin_notes = 'Paid via Wallet Balance',
                updated_at = ?
            WHERE order_id = ?
        """, (delivered_data, now, order_id))

        await db.commit()

        from cloud_backup import schedule_cloud_backup
        schedule_cloud_backup(reason="wallet_order", urgent=True)

        new_balance = round(balance - order["amount"], 2)
        return {
            "success": True,
            "order": order,
            "delivered_data": delivered_data,
            "delivery_instructions": (product.get("delivery_instructions") or "") if product else "",
            "amount": order["amount"],
            "remaining_balance": new_balance
        }

async def create_and_pay_wallet_order(telegram_id: int, product_id: int, quantity: int = 1) -> dict:
    """Creates a new order and completes it using wallet balance (handles both Reseller API and local stock)"""
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM products WHERE id = ?", (product_id,))
        p_row = await cursor.fetchone()
        if not p_row:
            return {"success": False, "error": "Product not found."}
        product = dict(p_row)
        
        total_amount = round(float(product["price"]) * quantity, 2)
        
        cursor = await db.execute("SELECT balance FROM users WHERE telegram_id = ?", (telegram_id,))
        user_row = await cursor.fetchone()
        balance = float(user_row[0]) if user_row and user_row[0] is not None else 0.0

        if balance < total_amount:
            return {
                "success": False,
                "error": "insufficient_balance",
                "balance": balance,
                "required": total_amount,
                "product": product,
                "quantity": quantity
            }

        now = datetime.now().isoformat()
        import random
        order_id = f"ORD-{random.randint(10000, 99999)}"
        prod_display_name = f"{product['name']} (x{quantity})" if quantity > 1 else product['name']

        # Branch 1: Fulfilled via Reseller Provider API
        if product.get("fulfillment_type") == "API":
            provider_id = product.get("provider_id")
            if not provider_id:
                return {"success": False, "error": "Supplier API provider is not configured for this product."}

            cursor = await db.execute("SELECT * FROM providers WHERE id = ?", (provider_id,))
            prov_row = await cursor.fetchone()
            if not prov_row:
                return {"success": False, "error": "Configured supplier was not found."}
            provider = dict(prov_row)

            from reseller_api import order_from_provider
            api_res = await order_from_provider(
                provider=provider,
                provider_product_id=product.get("provider_product_id") or str(product["id"]),
                quantity=quantity,
                order_id=order_id
            )

            if not api_res.get("success"):
                error_msg = api_res.get("error", "Supplier purchase failed.")
                logger.error(f"Supplier API purchase failed for order {order_id}: {error_msg}")
                return {"success": False, "error": f"Supplier Error: {error_msg}"}

            delivered_data = api_res["delivered_data"]
            prov_order_id = api_res.get("provider_order_id", "")
            is_pending_delivery = api_res.get("status") == "pending"
            new_prov_balance = api_res.get("new_balance")
            new_status = "PROCESSING" if is_pending_delivery else "COMPLETED"
            note = "Paid - awaiting instant supplier delivery" if is_pending_delivery else "Auto-fulfilled via Reseller API"
            if is_pending_delivery and not delivered_data:
                delivered_data = f"⏳ Order #{prov_order_id} is being processed and will be delivered to your chat automatically!"

            # Deduct wallet balance
            await db.execute("""
                UPDATE users 
                SET balance = MAX(0.0, balance - ?) 
                WHERE telegram_id = ?
            """, (total_amount, telegram_id))

            # Insert completed or processing order
            await db.execute("""
                INSERT INTO orders (order_id, telegram_id, product_id, product_name, amount, quantity, status, binance_tx_id, delivered_data, provider_order_id, admin_notes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'WALLET_BALANCE', ?, ?, ?, ?)
            """, (order_id, telegram_id, product["id"], prod_display_name, total_amount, quantity, new_status, delivered_data, prov_order_id, note, now))

            await db.execute("""
                UPDATE products SET api_stock = CASE WHEN api_stock >= 999 THEN 999 ELSE MAX(0, api_stock - ?) END
                WHERE id = ?
            """, (quantity, product["id"]))
            if new_prov_balance is not None:
                await db.execute("UPDATE providers SET balance = ?, updated_at = ? WHERE id = ?", (new_prov_balance, now, provider_id))

            await db.commit()

            from cloud_backup import schedule_cloud_backup
            schedule_cloud_backup(reason="api_wallet_order", urgent=True)

            new_balance = round(balance - total_amount, 2)
            return {
                "success": True,
                "order_id": order_id,
                "product_name": prod_display_name,
                "amount": total_amount,
                "remaining_balance": new_balance,
                "delivered_data": delivered_data,
                "delivery_instructions": product.get("delivery_instructions") or "",
                "quantity": quantity,
                "provider_name": provider.get("name"),
                "provider_order_id": prov_order_id,
                "provider_cost": round(float(product.get("provider_price") or 0.0) * quantity, 2),
                "provider_balance": new_prov_balance,
                "is_pending": is_pending_delivery,
                "is_reseller_api": True
            }

        # Branch 2: Local Stock Fulfillment
        cursor = await db.execute("""
            SELECT id, data FROM stock_items 
            WHERE product_id = ? AND is_sold = 0 
            ORDER BY id ASC LIMIT ?
        """, (product_id, quantity))
        stock_rows = await cursor.fetchall()
        if len(stock_rows) < quantity:
            return {"success": False, "error": "out_of_stock", "product": product, "available": len(stock_rows)}

        stock_ids = [r[0] for r in stock_rows]
        datas = [r[1] for r in stock_rows]
        delivered_data = "\n\n".join([f"📦 [Item #{i}]:\n{d}" for i, d in enumerate(datas, 1)]) if quantity > 1 else datas[0]

        # Mark stock sold
        placeholders = ",".join("?" * len(stock_ids))
        await db.execute(f"""
            UPDATE stock_items 
            SET is_sold = 1, sold_to_order_id = ?, sold_at = ?
            WHERE id IN ({placeholders})
        """, (order_id, now, *stock_ids))

        # Deduct balance
        await db.execute("""
            UPDATE users 
            SET balance = MAX(0.0, balance - ?) 
            WHERE telegram_id = ?
        """, (total_amount, telegram_id))

        # Insert completed order
        await db.execute("""
            INSERT INTO orders (order_id, telegram_id, product_id, product_name, amount, quantity, status, binance_tx_id, delivered_data, admin_notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'COMPLETED', 'WALLET_BALANCE', ?, 'Paid via Wallet Balance', ?)
        """, (order_id, telegram_id, product["id"], prod_display_name, total_amount, quantity, delivered_data, now))

        await db.commit()

        from cloud_backup import schedule_cloud_backup
        schedule_cloud_backup(reason="local_wallet_order", urgent=True)

        new_balance = round(balance - total_amount, 2)
        return {
            "success": True,
            "order_id": order_id,
            "product_name": prod_display_name,
            "amount": total_amount,
            "remaining_balance": new_balance,
            "delivered_data": delivered_data,
            "delivery_instructions": product.get("delivery_instructions") or "",
            "quantity": quantity,
            "is_reseller_api": False
        }

# --- Settings Functions ---
async def get_setting(key: str, default: str = "") -> str:
    async with get_db() as db:
        cursor = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cursor.fetchone()
        if row and row[0] is not None and str(row[0]).strip() != "":
            return row[0]
        return default

async def get_all_settings() -> dict:
    async with get_db() as db:
        cursor = await db.execute("SELECT key, value FROM settings")
        rows = await cursor.fetchall()
        return {row[0]: row[1] for row in rows}

async def update_settings(settings_dict: dict):
    async with get_db() as db:
        for k, v in settings_dict.items():
            await db.execute("""
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """, (k, str(v or "")))
        await db.commit()
    from cloud_backup import schedule_cloud_backup
    schedule_cloud_backup(reason="settings_save", urgent=True)

async def update_setting(key: str, value: str):
    await update_settings({key: value})

# --- Dashboard Stats ---
async def get_dashboard_stats():
    async with get_db() as db:
        # Total revenue
        c1 = await db.execute("SELECT COALESCE(SUM(amount), 0) FROM orders WHERE status = 'COMPLETED'")
        total_revenue = (await c1.fetchone())[0]
        
        # Order counts
        c2 = await db.execute("SELECT COUNT(*) FROM orders")
        total_orders = (await c2.fetchone())[0]
        
        c3 = await db.execute("SELECT COUNT(*) FROM orders WHERE status = 'PENDING_VERIFICATION'")
        pending_orders = (await c3.fetchone())[0]
        
        c4 = await db.execute("SELECT COUNT(*) FROM orders WHERE status = 'COMPLETED'")
        completed_orders = (await c4.fetchone())[0]
        
        # Total users
        c5 = await db.execute("SELECT COUNT(*) FROM users")
        total_users = (await c5.fetchone())[0]
        
        # In-stock items
        c6 = await db.execute("SELECT COUNT(*) FROM stock_items WHERE is_sold = 0")
        total_in_stock = (await c6.fetchone())[0]
        
        # Total products
        c7 = await db.execute("SELECT COUNT(*) FROM products")
        total_products = (await c7.fetchone())[0]

        # Total user wallet balances
        c8 = await db.execute("SELECT COALESCE(SUM(balance), 0) FROM users")
        total_user_balance = (await c8.fetchone())[0]

        # Unpaid / Checkout attempts (visited and clicked buy without paying)
        c9 = await db.execute("SELECT COUNT(*) FROM orders WHERE status = 'PENDING_PAYMENT'")
        unpaid_attempts = (await c9.fetchone())[0]
        
        return {
            "total_revenue": round(float(total_revenue), 2),
            "total_orders": total_orders,
            "pending_orders": pending_orders,
            "completed_orders": completed_orders,
            "total_users": total_users,
            "total_in_stock": total_in_stock,
            "total_products": total_products,
            "total_user_balance": round(float(total_user_balance), 2),
            "unpaid_attempts": unpaid_attempts
        }
