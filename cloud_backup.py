"""
Foxzen Cloud Auto-Backup Vault & Zero-Data-Loss Persistence Engine.

Protects User Wallets, Reseller APIs, Products, Orders, Settings & Uploaded Banners
across every Railway redeploy, container restart, or server migration — even when
no persistent disk volume is attached.

How it works:
1. On startup (before init_db / bot start):
   - If local SQLite DB already has data (e.g. persistent /data volume or VPS), keeps it untouched.
   - If local DB is missing or empty (fresh Railway container), automatically fetches the
     latest encrypted-by-Telegram snapshot from the single pinned Vault message in
     @foxzenadmin_bot, validates SQLite integrity, and restores DB + uploads/ atomically.
2. Whenever important data changes (wallet balance, reseller API, orders, products, settings):
   - Takes an atomic hot SQLite backup via sqlite3.backup() + uploads/ -> tar.gz.
   - Silently updates the single pinned Vault document IN-PLACE via editMessageMedia
     (zero new messages, zero notifications, zero chat clutter).
   - Safety guard: refuses to overwrite a populated Cloud Vault with an empty DB.
3. On graceful shutdown (SIGTERM):
   - Flushes any pending dirty backup immediately before exit.
"""

import asyncio
import hashlib
import io
import json
import logging
import os
import shutil
import sqlite3
import tarfile
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from config import (
    ADMIN_BOT_TOKEN,
    ADMIN_TELEGRAM_ID,
    BACKUP_CHAT_ID,
    DB_PATH,
    PERSISTENT_VOLUME_ACTIVE,
    UPLOADS_DIR,
)

logger = logging.getLogger("CloudBackup")

VAULT_FILENAME = "foxzen_cloud_backup.tar.gz"
VAULT_MARKER = "Foxzen Cloud Auto-Backup Vault"
MAX_UPLOADS_BYTES = 14 * 1024 * 1024  # Keep safely under Telegram's 20MB getFile limit

_sync_lock = asyncio.Lock()
_scheduled_task: Optional[asyncio.Task] = None
_dirty: bool = False
_last_uploaded_hash: Optional[str] = None
_last_upload_ts: float = 0.0
_cached_vault_chat_id: Optional[int] = None
_cached_vault_msg_id: Optional[int] = None

_status = {
    "enabled": True,
    "persistent_volume": PERSISTENT_VOLUME_ACTIVE,
    "db_path": str(DB_PATH),
    "last_sync_at": None,
    "last_restore_at": None,
    "last_status": "Initializing",
    "last_error": None,
    "vault_chat_id": None,
    "vault_message_id": None,
    "snapshot": {},
}


def get_backup_status() -> dict:
    """Returns live persistence & Cloud Vault status for Web Dashboard & Admin Bot."""
    return {
        **_status,
        "persistent_volume": PERSISTENT_VOLUME_ACTIVE,
        "db_path": str(DB_PATH),
        "db_exists": DB_PATH.exists(),
        "db_size_kb": round(DB_PATH.stat().st_size / 1024, 1) if DB_PATH.exists() else 0.0,
        "dirty": _dirty,
    }


def _get_bot_token() -> str:
    return (ADMIN_BOT_TOKEN or "9088050558:AAEpzubiyrQWFUMOGiHGc1iJD1JqdV21G5A").strip()


def _get_candidate_chat_ids() -> list:
    ids = []
    for raw in (BACKUP_CHAT_ID, ADMIN_TELEGRAM_ID, "6443134339", "8835040690"):
        if not raw:
            continue
        for part in str(raw).split(","):
            part = part.strip()
            if not part:
                continue
            try:
                cid = int(part)
                if cid not in ids:
                    ids.append(cid)
            except ValueError:
                pass
    return ids


def _inspect_sqlite_counts(db_file: Path) -> dict:
    """Safely inspects a SQLite database file and returns table row counts & wallet totals."""
    counts = {
        "valid": False,
        "users": 0,
        "total_wallet": 0.0,
        "providers": 0,
        "products": 0,
        "orders": 0,
        "settings": 0,
    }
    if not db_file.exists() or db_file.stat().st_size == 0:
        return counts
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=5.0)
        cur = conn.cursor()
        chk = cur.execute("PRAGMA integrity_check").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            return counts
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        counts["valid"] = True
        if "users" in tables:
            row = cur.execute("SELECT COUNT(*), COALESCE(SUM(balance), 0) FROM users").fetchone()
            counts["users"] = int(row[0] or 0)
            counts["total_wallet"] = round(float(row[1] or 0.0), 2)
        if "providers" in tables:
            counts["providers"] = int(cur.execute("SELECT COUNT(*) FROM providers").fetchone()[0] or 0)
        if "products" in tables:
            counts["products"] = int(cur.execute("SELECT COUNT(*) FROM products").fetchone()[0] or 0)
        if "orders" in tables:
            counts["orders"] = int(cur.execute("SELECT COUNT(*) FROM orders").fetchone()[0] or 0)
        if "settings" in tables:
            counts["settings"] = int(cur.execute("SELECT COUNT(*) FROM settings").fetchone()[0] or 0)
    except Exception as e:
        logger.debug(f"SQLite inspect warning for {db_file}: {e}")
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
    return counts


def _has_real_business_data(counts: dict) -> bool:
    if not counts.get("valid"):
        return False
    return (
        counts.get("users", 0) > 0
        or counts.get("providers", 0) > 0
        or counts.get("products", 0) > 0
        or counts.get("orders", 0) > 0
    )


def _create_backup_archive_sync() -> tuple:
    """
    Synchronously creates an atomic tar.gz snapshot of bot_database.db + uploads/.
    Returns (archive_bytes, meta_dict, content_hash).
    """
    with tempfile.TemporaryDirectory(prefix="foxzen_bak_") as tmp_dir:
        tmp_db = Path(tmp_dir) / "bot_database.db"

        # Hot atomic SQLite backup
        src_conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        counts = _inspect_sqlite_counts(tmp_db)
        db_bytes = tmp_db.read_bytes()
        hasher = hashlib.sha256()
        hasher.update(db_bytes)

        # Collect uploads (newest first, capped to stay safely under Telegram 20MB limit)
        upload_files = []
        if UPLOADS_DIR.exists():
            all_files = [p for p in UPLOADS_DIR.rglob("*") if p.is_file()]
            all_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            total_up_bytes = 0
            for fp in all_files:
                sz = fp.stat().st_size
                if total_up_bytes + sz > MAX_UPLOADS_BYTES:
                    continue
                rel = fp.relative_to(UPLOADS_DIR).as_posix()
                upload_files.append((fp, rel))
                total_up_bytes += sz
                hasher.update(rel.encode("utf-8"))
                hasher.update(str(sz).encode("utf-8"))
                hasher.update(str(int(fp.stat().st_mtime)).encode("utf-8"))

        content_hash = hasher.hexdigest()
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        meta = {
            "version": 1,
            "created_at": now_utc,
            "users": counts["users"],
            "total_wallet": counts["total_wallet"],
            "providers": counts["providers"],
            "products": counts["products"],
            "orders": counts["orders"],
            "uploads_count": len(upload_files),
            "sha256": content_hash,
        }

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tar:
            tar.add(str(tmp_db), arcname="bot_database.db")

            meta_bytes = json.dumps(meta, indent=2).encode("utf-8")
            mi = tarfile.TarInfo(name="meta.json")
            mi.size = len(meta_bytes)
            mi.mtime = int(time.time())
            tar.addfile(mi, io.BytesIO(meta_bytes))

            for fp, rel in upload_files:
                tar.add(str(fp), arcname=f"uploads/{rel}")

        return buf.getvalue(), meta, content_hash


async def create_backup_archive() -> tuple:
    return await asyncio.to_thread(_create_backup_archive_sync)


def _format_vault_caption(meta: dict, reason: str = "auto") -> str:
    return (
        f"🔐 <b>{VAULT_MARKER}</b>\n"
        f"⚠️ <i>Do NOT delete or unpin — automatically preserves User Wallets, Reseller APIs, Products, Orders & Banners across every redeploy.</i>\n\n"
        f"👥 <b>Users:</b> <code>{meta.get('users', 0)}</code>  |  💰 <b>Wallets:</b> <code>${meta.get('total_wallet', 0.0):.2f}</code>\n"
        f"🔌 <b>Reseller APIs:</b> <code>{meta.get('providers', 0)}</code>  |  📦 <b>Products:</b> <code>{meta.get('products', 0)}</code>\n"
        f"🛒 <b>Orders:</b> <code>{meta.get('orders', 0)}</code>  |  🖼️ <b>Uploads:</b> <code>{meta.get('uploads_count', 0)}</code>\n"
        f"🕒 <b>Synced:</b> <code>{meta.get('created_at', '')}</code> ({reason})"
    )


async def _find_existing_vault(client: httpx.AsyncClient, token: str) -> tuple:
    """
    Searches candidate owner chats for an existing pinned Foxzen Cloud Vault message.
    Returns (chat_id, message_id, file_id) or (None, None, None).
    """
    global _cached_vault_chat_id, _cached_vault_msg_id
    for chat_id in _get_candidate_chat_ids():
        try:
            r = await client.get(
                f"https://api.telegram.org/bot{token}/getChat",
                params={"chat_id": chat_id},
            )
            data = r.json()
            if not data.get("ok"):
                continue
            pinned = data.get("result", {}).get("pinned_message")
            if not pinned:
                continue
            doc = pinned.get("document") or {}
            fname = str(doc.get("file_name") or "")
            caption = str(pinned.get("caption") or "")
            if doc.get("file_id") and (fname.startswith("foxzen_cloud_backup") or VAULT_MARKER in caption):
                _cached_vault_chat_id = chat_id
                _cached_vault_msg_id = int(pinned["message_id"])
                return chat_id, int(pinned["message_id"]), doc["file_id"]
        except Exception as e:
            logger.debug(f"getChat check failed for {chat_id}: {e}")
    return None, None, None


def _extract_and_install_backup_sync(raw_bytes: bytes, filename: str = VAULT_FILENAME) -> dict:
    """
    Validates and atomically installs a .tar.gz or raw .db backup into DB_PATH & UPLOADS_DIR.
    """
    with tempfile.TemporaryDirectory(prefix="foxzen_restore_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        extracted_db = None
        extracted_uploads = None

        is_sqlite_raw = raw_bytes[:16] == b"SQLite format 3\x00"
        if is_sqlite_raw or filename.lower().endswith(".db"):
            extracted_db = tmp_path / "bot_database.db"
            extracted_db.write_bytes(raw_bytes)
        else:
            try:
                with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:*") as tar:
                    for member in tar.getmembers():
                        # Prevent path traversal
                        if member.name.startswith("/") or ".." in Path(member.name).parts:
                            continue
                        if member.name == "bot_database.db" and member.isfile():
                            f = tar.extractfile(member)
                            if f:
                                extracted_db = tmp_path / "bot_database.db"
                                extracted_db.write_bytes(f.read())
                        elif member.name.startswith("uploads/") and member.isfile():
                            f = tar.extractfile(member)
                            if f:
                                rel = Path(member.name).relative_to("uploads")
                                target = tmp_path / "uploads" / rel
                                target.parent.mkdir(parents=True, exist_ok=True)
                                target.write_bytes(f.read())
                                extracted_uploads = tmp_path / "uploads"
            except Exception as e:
                return {"success": False, "error": f"Invalid backup archive: {e}"}

        if not extracted_db or not extracted_db.exists():
            return {"success": False, "error": "Backup file does not contain bot_database.db"}

        counts = _inspect_sqlite_counts(extracted_db)
        if not counts.get("valid"):
            return {"success": False, "error": "SQLite integrity check failed — backup file is corrupted."}

        # Safety backup of existing DB if present
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        if DB_PATH.exists() and DB_PATH.stat().st_size > 0:
            try:
                shutil.copy2(str(DB_PATH), str(DB_PATH) + ".pre_restore.bak")
            except Exception:
                pass

        # Remove stale WAL/SHM journal files before replacing DB
        for suffix in ("-wal", "-shm"):
            stale = Path(str(DB_PATH) + suffix)
            if stale.exists():
                try:
                    stale.unlink()
                except Exception:
                    pass

        # Atomic copy into DB_PATH
        stage_db = Path(str(DB_PATH) + ".restoring")
        shutil.copy2(str(extracted_db), str(stage_db))
        os.replace(str(stage_db), str(DB_PATH))

        # Restore uploads/ files without deleting unrelated files
        restored_uploads = 0
        if extracted_uploads and extracted_uploads.exists():
            UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            for fp in extracted_uploads.rglob("*"):
                if fp.is_file():
                    rel = fp.relative_to(extracted_uploads)
                    dest = UPLOADS_DIR / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(fp), str(dest))
                    restored_uploads += 1

        return {
            "success": True,
            "counts": counts,
            "restored_uploads": restored_uploads,
        }


async def restore_from_bytes(raw_bytes: bytes, filename: str = VAULT_FILENAME) -> dict:
    """Explicit manual restore from uploaded bytes (.tar.gz or .db), then syncs back to Cloud Vault."""
    res = await asyncio.to_thread(_extract_and_install_backup_sync, raw_bytes, filename)
    if res.get("success"):
        _status["last_restore_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        _status["last_status"] = "Restored manually"
        _status["snapshot"] = res.get("counts", {})
        # Immediately update Cloud Vault with the restored database
        asyncio.create_task(sync_backup_to_cloud(force=True, reason="manual_restore"))
    return res


async def restore_from_cloud_if_needed() -> dict:
    """
    Called ONCE at very early startup BEFORE init_db().
    - If local DB already has live users/providers/products/orders -> NEVER overwrites it!
    - If local DB is missing or empty (fresh Railway redeploy) -> auto-restores from Cloud Vault!
    """
    global _last_uploaded_hash
    local_counts = await asyncio.to_thread(_inspect_sqlite_counts, DB_PATH)
    if _has_real_business_data(local_counts):
        _status["last_status"] = "Active (Local DB loaded)"
        _status["snapshot"] = local_counts
        logger.info(
            f"Local DB already has live data ({local_counts['users']} users, "
            f"${local_counts['total_wallet']:.2f} wallets, {local_counts['providers']} APIs, "
            f"{local_counts['products']} products) — skipping cloud auto-restore."
        )
        return {"restored": False, "reason": "local_db_has_data", "counts": local_counts}

    token = _get_bot_token()
    if not token:
        _status["last_status"] = "Waiting (no Admin Bot token)"
        return {"restored": False, "reason": "no_token"}

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            chat_id, msg_id, file_id = await _find_existing_vault(client, token)
            if not file_id:
                _status["last_status"] = "Ready (no prior cloud snapshot yet)"
                logger.info("No prior Cloud Auto-Backup Vault found yet. Will create one automatically on first save.")
                return {"restored": False, "reason": "no_vault_found"}

            _status["vault_chat_id"] = chat_id
            _status["vault_message_id"] = msg_id

            # Fetch file_path from Telegram
            gf = await client.get(
                f"https://api.telegram.org/bot{token}/getFile",
                params={"file_id": file_id},
            )
            gf_data = gf.json()
            if not gf_data.get("ok") or not gf_data.get("result", {}).get("file_path"):
                err = gf_data.get("description", "getFile failed")
                _status["last_error"] = err
                logger.error(f"Cloud auto-restore getFile error: {err}")
                return {"restored": False, "error": err}

            file_path = gf_data["result"]["file_path"]
            dl = await client.get(f"https://api.telegram.org/file/bot{token}/{file_path}")
            if dl.status_code != 200 or not dl.content:
                err = f"Download HTTP {dl.status_code}"
                _status["last_error"] = err
                logger.error(f"Cloud auto-restore download error: {err}")
                return {"restored": False, "error": err}

            install_res = await asyncio.to_thread(_extract_and_install_backup_sync, dl.content, VAULT_FILENAME)
            if not install_res.get("success"):
                _status["last_error"] = install_res.get("error")
                logger.error(f"Cloud auto-restore extract error: {install_res.get('error')}")
                return {"restored": False, "error": install_res.get("error")}

            counts = install_res["counts"]
            _status["last_restore_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            _status["last_status"] = "Auto-Restored from Cloud Vault ✅"
            _status["last_error"] = None
            _status["snapshot"] = counts

            # Compute current hash so we don't immediately re-upload identical snapshot
            try:
                _, _, cur_hash = await create_backup_archive()
                _last_uploaded_hash = cur_hash
            except Exception:
                pass

            logger.info(
                f"✅ Cloud Auto-Restore SUCCESS: {counts['users']} users "
                f"(${counts['total_wallet']:.2f} wallets), {counts['providers']} reseller APIs, "
                f"{counts['products']} products, {counts['orders']} orders, "
                f"{install_res.get('restored_uploads', 0)} uploads restored!"
            )
            return {"restored": True, "counts": counts}
    except Exception as e:
        _status["last_error"] = str(e)
        logger.error(f"Cloud auto-restore exception: {e}")
        return {"restored": False, "error": str(e)}


async def sync_backup_to_cloud(force: bool = False, reason: str = "auto", allow_empty: bool = False) -> dict:
    """
    Creates an atomic snapshot and silently updates the pinned Cloud Vault message in-place.
    """
    global _dirty, _last_uploaded_hash, _last_upload_ts, _cached_vault_chat_id, _cached_vault_msg_id

    token = _get_bot_token()
    if not token:
        return {"success": False, "error": "Admin Bot token not configured"}

    if not DB_PATH.exists():
        return {"success": False, "error": "Database file does not exist yet"}

    async with _sync_lock:
        try:
            archive_bytes, meta, content_hash = await create_backup_archive()
        except Exception as e:
            _status["last_error"] = str(e)
            logger.error(f"Backup archive creation failed: {e}")
            return {"success": False, "error": str(e)}

        # SAFETY GUARD: Never overwrite a good Cloud Vault with an empty DB!
        if not allow_empty and not _has_real_business_data({**meta, "valid": True}):
            _dirty = False
            logger.debug("Skipping cloud backup upload: DB has no users/providers/products/orders yet.")
            return {"success": True, "skipped": True, "reason": "empty_db_protected"}

        if not force and _last_uploaded_hash == content_hash:
            _dirty = False
            return {"success": True, "skipped": True, "reason": "unchanged", "meta": meta}

        caption = _format_vault_caption(meta, reason=reason)
        size_kb = round(len(archive_bytes) / 1024, 1)

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                chat_id = _cached_vault_chat_id
                msg_id = _cached_vault_msg_id

                if not chat_id or not msg_id:
                    found_chat, found_msg, _ = await _find_existing_vault(client, token)
                    if found_chat and found_msg:
                        chat_id, msg_id = found_chat, found_msg

                # 1. Try silent IN-PLACE update via editMessageMedia (zero new messages, zero notifications!)
                if chat_id and msg_id:
                    media_payload = json.dumps({
                        "type": "document",
                        "media": "attach://backup_file",
                        "caption": caption,
                        "parse_mode": "HTML",
                    })
                    r = await client.post(
                        f"https://api.telegram.org/bot{token}/editMessageMedia",
                        data={
                            "chat_id": str(chat_id),
                            "message_id": str(msg_id),
                            "media": media_payload,
                        },
                        files={
                            "backup_file": (VAULT_FILENAME, archive_bytes, "application/gzip"),
                        },
                    )
                    res_json = r.json()
                    if res_json.get("ok") or "message is not modified" in str(res_json.get("description", "")).lower():
                        _dirty = False
                        _last_uploaded_hash = content_hash
                        _last_upload_ts = time.time()
                        _status["last_sync_at"] = meta["created_at"]
                        _status["last_status"] = f"Synced Silently ✅ ({size_kb} KB)"
                        _status["last_error"] = None
                        _status["vault_chat_id"] = chat_id
                        _status["vault_message_id"] = msg_id
                        _status["snapshot"] = meta
                        logger.info(
                            f"☁️ Cloud Vault updated silently ({size_kb} KB, {reason}): "
                            f"{meta['users']} users (${meta['total_wallet']:.2f}), "
                            f"{meta['providers']} APIs, {meta['products']} products, {meta['orders']} orders"
                        )
                        return {"success": True, "updated_in_place": True, "size_kb": size_kb, "meta": meta}
                    else:
                        logger.warning(f"editMessageMedia failed ({res_json.get('description')}); creating fresh pinned vault...")
                        _cached_vault_msg_id = None

                # 2. First time (or old pinned message deleted): send document silently + pin silently
                last_err = "No reachable admin chat ID"
                for cand_chat in _get_candidate_chat_ids():
                    r = await client.post(
                        f"https://api.telegram.org/bot{token}/sendDocument",
                        data={
                            "chat_id": str(cand_chat),
                            "caption": caption,
                            "parse_mode": "HTML",
                            "disable_notification": "true",
                        },
                        files={
                            "document": (VAULT_FILENAME, archive_bytes, "application/gzip"),
                        },
                    )
                    res_json = r.json()
                    if not res_json.get("ok"):
                        last_err = res_json.get("description", "sendDocument failed")
                        continue

                    new_msg_id = int(res_json["result"]["message_id"])
                    # Pin silently so future containers find it via getChat()
                    await client.post(
                        f"https://api.telegram.org/bot{token}/pinChatMessage",
                        data={
                            "chat_id": str(cand_chat),
                            "message_id": str(new_msg_id),
                            "disable_notification": "true",
                        },
                    )
                    _cached_vault_chat_id = cand_chat
                    _cached_vault_msg_id = new_msg_id
                    _dirty = False
                    _last_uploaded_hash = content_hash
                    _last_upload_ts = time.time()
                    _status["last_sync_at"] = meta["created_at"]
                    _status["last_status"] = f"Vault Pinned & Synced ✅ ({size_kb} KB)"
                    _status["last_error"] = None
                    _status["vault_chat_id"] = cand_chat
                    _status["vault_message_id"] = new_msg_id
                    _status["snapshot"] = meta
                    logger.info(
                        f"☁️ Cloud Vault created & pinned in chat {cand_chat} (msg {new_msg_id}, {size_kb} KB)"
                    )
                    return {"success": True, "created_new": True, "size_kb": size_kb, "meta": meta}

                _status["last_error"] = last_err
                _status["last_status"] = f"Sync Error: {last_err}"
                logger.error(f"Cloud Vault upload failed for all candidate chats: {last_err}")
                return {"success": False, "error": last_err}
        except Exception as e:
            _status["last_error"] = str(e)
            _status["last_status"] = f"Sync Error: {e}"
            logger.error(f"Cloud Vault upload exception: {e}")
            return {"success": False, "error": str(e)}


def schedule_cloud_backup(reason: str = "data_change", urgent: bool = False):
    """
    Non-blocking debounced Cloud Vault trigger.
    - urgent=True (wallets, reseller APIs, settings, orders, product edits, uploads): syncs in 4 seconds.
    - urgent=False (routine DB changes / background stock sync): throttled to once every 3 minutes.
    """
    global _dirty, _scheduled_task
    _dirty = True

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    if urgent:
        delay = 4.0
    else:
        elapsed = time.time() - _last_upload_ts
        delay = max(15.0, 180.0 - elapsed)

    if _scheduled_task and not _scheduled_task.done():
        # If an urgent backup is requested while a slower non-urgent timer is pending, reschedule sooner
        if urgent:
            _scheduled_task.cancel()
        else:
            return

    async def _runner():
        try:
            await asyncio.sleep(delay)
            await sync_backup_to_cloud(force=False, reason=reason)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"Scheduled cloud backup error: {e}")

    _scheduled_task = loop.create_task(_runner())


async def flush_cloud_backup_on_shutdown():
    """Flushes any pending changes immediately when the container receives SIGTERM."""
    global _scheduled_task
    if _scheduled_task and not _scheduled_task.done():
        _scheduled_task.cancel()
        try:
            await _scheduled_task
        except asyncio.CancelledError:
            pass

    if _dirty or _last_uploaded_hash is None:
        try:
            logger.info("Flushing final Cloud Vault snapshot before shutdown...")
            await asyncio.wait_for(
                sync_backup_to_cloud(force=False, reason="shutdown"),
                timeout=15.0,
            )
        except Exception as e:
            logger.error(f"Shutdown cloud backup flush error: {e}")
