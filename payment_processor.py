"""
Unified, Bank-Grade Binance Pay Payment & Wallet Deposit Processor.

Used consistently by:
  - Telegram Store Bot (@foxzen_bot) Order Checkout
  - Telegram Store Bot (@foxzen_bot) Wallet Deposit
  - Public Storefront Website (https://foxzen.up.railway.app/checkout/...)
  - Admin Dashboard Verify Button (/orders/{id}/verify-binance)
  - Background Auto-Verification Worker (main.py, every 30s)

Security & Accounting Rules:
  1. Invalid / malformed TxID -> Rejected immediately (never enters pending queue).
  2. Already-used TxID (or alias orderId/transactionId) -> Rejected immediately via atomic PRIMARY KEY lock.
  3. Outgoing transfer / wrong currency / too old -> Rejected immediately.
  4. Not found on Binance (when API is healthy & reachable) -> Retry once after 3s; if still not found -> Rejected immediately!
  5. Underpayment (received < expected - $0.01) -> Atomically locks TxID + credits exact received USDT to user's Wallet + marks order UNDERPAID_CREDITED (NOT delivered) + returns error with shortfall details.
  6. Overpayment (received > expected + $0.01) -> Atomically locks TxID + credits extra USDT to user's Wallet + fulfills & delivers order immediately.
  7. Exact payment (within $0.01) -> Atomically locks TxID + fulfills & delivers order immediately.
"""

import asyncio
import logging
from typing import Dict, Any, Optional

from binance import (
    validate_tx_id_format,
    verify_binance_pay_transaction,
)
from database import (
    get_order,
    get_setting,
    is_txid_used,
    claim_binance_transaction,
    submit_order_tx_id,
    fulfill_order_and_get_stock,
    complete_order,
    mark_order_status,
)

logger = logging.getLogger("FoxzenPayment")


async def process_binance_order_payment(
    order_id: str,
    submitted_tx: str,
    telegram_id: Optional[int] = None,
    username: Optional[str] = None,
    is_background: bool = False,
    retry_delay_seconds: float = 3.0,
) -> Dict[str, Any]:
    """
    Processes a Binance Pay TxID submission for an order with atomic anti-replay
    protection and automatic underpayment/overpayment wallet accounting.
    """
    order = await get_order(order_id)
    if not order:
        return {"outcome": "ORDER_NOT_FOUND", "error": "Order not found."}

    if order.get("status") in ("COMPLETED", "PROCESSING"):
        return {
            "outcome": "ALREADY_COMPLETED",
            "order": order,
            "error": "This order is already completed!",
        }
    if order.get("status") == "UNDERPAID_CREDITED":
        return {
            "outcome": "ALREADY_SETTLED_UNDERPAID",
            "order": order,
            "error": "This order was already closed as underpaid and the received amount was credited to your Wallet.",
        }

    clean_tx = (submitted_tx or "").strip()
    ok_fmt, fmt_err = validate_tx_id_format(clean_tx)
    if not ok_fmt:
        return {"outcome": "INVALID_FORMAT", "order": order, "error": fmt_err}

    # Fast pre-check against anti-replay ledger (atomic check also runs inside claim_binance_transaction)
    if await is_txid_used(clean_tx, current_order_id=order_id):
        return {
            "outcome": "ALREADY_USED",
            "order": order,
            "error": (
                "This Binance Transaction ID has already been redeemed! "
                "Reusing a Transaction ID is strictly blocked for security."
            ),
        }

    api_key = (await get_setting("binance_api_key") or "").strip()
    api_secret = (await get_setting("binance_api_secret") or "").strip()
    expected_amount = round(float(order.get("amount") or 0.0), 2)
    buyer_tg_id = int(telegram_id if telegram_id is not None else (order.get("telegram_id") or 0))

    if not api_key or not api_secret:
        if not is_background:
            await submit_order_tx_id(order_id, clean_tx)
        return {
            "outcome": "PENDING_API_ISSUE",
            "reason": "CONFIG_MISSING",
            "order": order,
            "error": "Binance API Key/Secret not configured in Admin Settings.",
        }

    # Call Binance Pay API (with 1 fast retry on NOT_FOUND for interactive submissions)
    verification = await verify_binance_pay_transaction(
        api_key=api_key,
        api_secret=api_secret,
        submitted_tx_id=clean_tx,
        expected_amount=expected_amount,
        expected_currency="USDT",
    )
    if verification.get("status") == "NOT_FOUND" and not is_background and retry_delay_seconds > 0:
        await asyncio.sleep(retry_delay_seconds)
        verification = await verify_binance_pay_transaction(
            api_key=api_key,
            api_secret=api_secret,
            submitted_tx_id=clean_tx,
            expected_amount=expected_amount,
            expected_currency="USDT",
        )

    v_status = verification.get("status")

    # ------------------------------------------------------------------
    # CASE 1: EXACT PAYMENT or OVERPAYMENT -> Lock TxID, credit extra, deliver!
    # ------------------------------------------------------------------
    if v_status in ("MATCHED_EXACT", "MATCHED_OVERPAID"):
        received = round(float(verification.get("received_amount") or expected_amount), 2)
        extra_amount = round(float(verification.get("extra_amount") or 0.0), 2)
        canonical_tx = verification.get("canonical_tx_id") or clean_tx
        binance_order_id = verification.get("binance_order_id") or ""
        claim_keys = verification.get("claim_keys") or [canonical_tx, binance_order_id, clean_tx]

        wallet_credit = extra_amount if (extra_amount > 0 and buyer_tg_id > 0) else 0.0
        admin_note = (
            f"Auto-verified via Binance ({v_status}): received ${received:.2f} USDT"
            + (f", +${extra_amount:.2f} extra credited to wallet" if wallet_credit > 0 else "")
            + (f", +${extra_amount:.2f} extra (guest web checkout, no TG ID)" if (extra_amount > 0 and buyer_tg_id <= 0) else "")
        )

        claim = await claim_binance_transaction(
            tx_keys=claim_keys,
            canonical_tx_id=canonical_tx,
            binance_order_id=binance_order_id,
            submitted_tx=clean_tx,
            telegram_id=buyer_tg_id,
            order_id=order_id,
            purpose="ORDER",
            received_amount=received,
            expected_amount=expected_amount,
            wallet_credit_amount=wallet_credit,
            outcome=v_status,
            order_admin_notes=admin_note,
            order_binance_tx_id=canonical_tx,
        )
        if not claim.get("claimed"):
            if claim.get("already_used"):
                return {
                    "outcome": "ALREADY_USED",
                    "order": order,
                    "error": (
                        "This Binance Transaction ID has already been redeemed! "
                        "Reusing a Transaction ID is strictly blocked for security."
                    ),
                }
            return {
                "outcome": "PENDING_API_ISSUE",
                "reason": "DB_CLAIM_ERROR",
                "order": order,
                "error": claim.get("error") or "Temporary database lock error. Please try again.",
            }

        # Payment is atomically locked and extra overpayment (if any) is already safely in Wallet!
        fulfil_res = await fulfill_order_and_get_stock(order_id)
        if fulfil_res.get("success"):
            delivered_data = fulfil_res["delivered_data"]
            is_pending_delivery = bool(fulfil_res.get("pending_delivery"))
            if not is_pending_delivery:
                await complete_order(order_id, delivered_data=delivered_data)
            refreshed_order = await get_order(order_id) or order
            return {
                "outcome": "DELIVERED",
                "order": refreshed_order,
                "delivered_data": delivered_data,
                "pending_delivery": is_pending_delivery,
                "is_api": bool(fulfil_res.get("is_api")),
                "provider_name": fulfil_res.get("provider_name"),
                "is_overpaid": extra_amount > 0,
                "received_amount": received,
                "expected_amount": expected_amount,
                "extra_amount": extra_amount,
                "wallet_credited": wallet_credit,
                "new_wallet_balance": claim.get("new_balance"),
                "canonical_tx_id": canonical_tx,
            }

        # Payment confirmed & locked, but stock/supplier failed -> mark clearly and alert admin
        err_msg = fulfil_res.get("error", "Stock unavailable")
        await mark_order_status(
            order_id,
            status="PAID_PENDING_DELIVERY",
            admin_notes=f"{admin_note} | Delivery issue: {err_msg}",
            binance_tx_id=canonical_tx,
        )
        return {
            "outcome": "PAID_DELIVERY_ISSUE",
            "order": order,
            "error": err_msg,
            "received_amount": received,
            "expected_amount": expected_amount,
            "extra_amount": extra_amount,
            "wallet_credited": wallet_credit,
            "new_wallet_balance": claim.get("new_balance"),
            "canonical_tx_id": canonical_tx,
        }

    # ------------------------------------------------------------------
    # CASE 2: UNDERPAYMENT -> Lock TxID, credit received amount to Wallet, DO NOT deliver!
    # ------------------------------------------------------------------
    if v_status == "MATCHED_UNDERPAID":
        received = round(float(verification.get("received_amount") or 0.0), 2)
        shortfall = round(float(verification.get("shortfall") or max(0.0, expected_amount - received)), 2)
        canonical_tx = verification.get("canonical_tx_id") or clean_tx
        binance_order_id = verification.get("binance_order_id") or ""
        claim_keys = verification.get("claim_keys") or [canonical_tx, binance_order_id, clean_tx]

        wallet_credit = received if (received > 0 and buyer_tg_id > 0) else 0.0
        admin_note = (
            f"Underpaid: expected ${expected_amount:.2f} USDT, received ${received:.2f} USDT "
            f"(short by ${shortfall:.2f}). "
            + (f"Credited +${wallet_credit:.2f} to user wallet." if wallet_credit > 0 else "Guest web checkout (no TG ID) — manual credit needed.")
        )

        claim = await claim_binance_transaction(
            tx_keys=claim_keys,
            canonical_tx_id=canonical_tx,
            binance_order_id=binance_order_id,
            submitted_tx=clean_tx,
            telegram_id=buyer_tg_id,
            order_id=order_id,
            purpose="ORDER_UNDERPAID",
            received_amount=received,
            expected_amount=expected_amount,
            wallet_credit_amount=wallet_credit,
            outcome="UNDERPAID_CREDITED",
            order_new_status="UNDERPAID_CREDITED",
            order_admin_notes=admin_note,
            order_binance_tx_id=canonical_tx,
        )
        if not claim.get("claimed"):
            if claim.get("already_used"):
                return {
                    "outcome": "ALREADY_USED",
                    "order": order,
                    "error": (
                        "This Binance Transaction ID has already been redeemed! "
                        "Reusing a Transaction ID is strictly blocked for security."
                    ),
                }
            return {
                "outcome": "PENDING_API_ISSUE",
                "reason": "DB_CLAIM_ERROR",
                "order": order,
                "error": claim.get("error") or "Temporary database lock error. Please try again.",
            }

        return {
            "outcome": "UNDERPAID",
            "order": order,
            "received_amount": received,
            "expected_amount": expected_amount,
            "shortfall": shortfall,
            "wallet_credited": wallet_credit,
            "new_wallet_balance": claim.get("new_balance"),
            "canonical_tx_id": canonical_tx,
            "error": (
                f"Payment short! Expected ${expected_amount:.2f} USDT, received ${received:.2f} USDT "
                f"(short by ${shortfall:.2f})."
            ),
        }

    # ------------------------------------------------------------------
    # CASE 3: HARD REJECTIONS (Outgoing Tx, Wrong Currency, Too Old, Bad Format)
    # ------------------------------------------------------------------
    if v_status in ("OUTGOING_TX", "CURRENCY_MISMATCH", "TOO_OLD", "INVALID_INPUT"):
        if order.get("status") == "PENDING_VERIFICATION":
            await mark_order_status(order_id, status="PENDING_PAYMENT", admin_notes=f"Rejected ({v_status}): {verification.get('error')}")
        return {
            "outcome": "REJECTED",
            "reason": v_status,
            "order": order,
            "error": verification.get("error") or "Invalid Binance transaction.",
        }

    # ------------------------------------------------------------------
    # CASE 4: NOT FOUND ON BINANCE
    #   - Interactive submit: Reject fake/wrong TxID immediately (leave order PENDING_PAYMENT
    #     so real buyers who pasted too fast can retry 15-30s later!).
    #   - Background worker: Keep PENDING_VERIFICATION until window expires.
    # ------------------------------------------------------------------
    if v_status == "NOT_FOUND":
        if is_background:
            return {
                "outcome": "STILL_PENDING",
                "reason": "NOT_FOUND",
                "order": order,
                "error": verification.get("error"),
            }
        # Do NOT accept fake/unconfirmed TxID into PENDING_VERIFICATION!
        return {
            "outcome": "NOT_FOUND",
            "reason": "NOT_FOUND",
            "order": order,
            "error": (
                "Transaction ID not found in Binance incoming payments! "
                "Please double-check your Binance Pay Order ID. If you JUST sent the payment, "
                "wait 15–30 seconds and submit the exact same TxID again."
            ),
        }

    # ------------------------------------------------------------------
    # CASE 5: BINANCE API INFRA ISSUE (GEO_BLOCKED, AUTH_ERROR, NETWORK_ERROR, API_ERROR)
    #   Log as PENDING_VERIFICATION so background verifier / admin can handle it safely.
    # ------------------------------------------------------------------
    if not is_background:
        await submit_order_tx_id(order_id, clean_tx)
    return {
        "outcome": "PENDING_API_ISSUE",
        "reason": v_status or "API_ERROR",
        "order": order,
        "error": verification.get("error") or "Binance API temporarily unreachable.",
    }


async def process_binance_wallet_deposit(
    telegram_id: int,
    submitted_tx: str,
    username: Optional[str] = None,
    retry_delay_seconds: float = 3.0,
) -> Dict[str, Any]:
    """
    Instantly verifies an incoming Binance Pay USDT transfer and atomically credits
    the exact received amount into the user's Foxzen Wallet.
    """
    clean_tx = (submitted_tx or "").strip()
    ok_fmt, fmt_err = validate_tx_id_format(clean_tx)
    if not ok_fmt:
        return {"outcome": "INVALID_FORMAT", "error": fmt_err}

    if await is_txid_used(clean_tx):
        return {
            "outcome": "ALREADY_USED",
            "error": (
                "This Binance Transaction ID has already been redeemed! "
                "Reusing a Transaction ID is strictly blocked for security."
            ),
        }

    api_key = (await get_setting("binance_api_key") or "").strip()
    api_secret = (await get_setting("binance_api_secret") or "").strip()
    if not api_key or not api_secret:
        return {
            "outcome": "API_ISSUE",
            "reason": "CONFIG_MISSING",
            "error": "Automatic Binance verification is not configured yet. Please contact support.",
        }

    verification = await verify_binance_pay_transaction(
        api_key=api_key,
        api_secret=api_secret,
        submitted_tx_id=clean_tx,
        expected_amount=0.0,  # Wallet Deposit mode: accept any positive incoming USDT
        expected_currency="USDT",
    )
    if verification.get("status") == "NOT_FOUND" and retry_delay_seconds > 0:
        await asyncio.sleep(retry_delay_seconds)
        verification = await verify_binance_pay_transaction(
            api_key=api_key,
            api_secret=api_secret,
            submitted_tx_id=clean_tx,
            expected_amount=0.0,
            expected_currency="USDT",
        )

    v_status = verification.get("status")
    if v_status == "MATCHED_DEPOSIT":
        received = round(float(verification.get("received_amount") or 0.0), 2)
        if received <= 0:
            return {"outcome": "REJECTED", "error": "Received deposit amount must be greater than $0.00."}
        canonical_tx = verification.get("canonical_tx_id") or clean_tx
        binance_order_id = verification.get("binance_order_id") or ""
        claim_keys = verification.get("claim_keys") or [canonical_tx, binance_order_id, clean_tx]

        claim = await claim_binance_transaction(
            tx_keys=claim_keys,
            canonical_tx_id=canonical_tx,
            binance_order_id=binance_order_id,
            submitted_tx=clean_tx,
            telegram_id=int(telegram_id),
            order_id=f"DEP-{canonical_tx[:10].upper()}",
            purpose="WALLET_DEPOSIT",
            received_amount=received,
            expected_amount=received,
            wallet_credit_amount=received,
            outcome="DEPOSIT_CREDITED",
        )
        if not claim.get("claimed"):
            if claim.get("already_used"):
                return {
                    "outcome": "ALREADY_USED",
                    "error": (
                        "This Binance Transaction ID has already been redeemed! "
                        "Reusing a Transaction ID is strictly blocked for security."
                    ),
                }
            return {
                "outcome": "API_ISSUE",
                "reason": "DB_CLAIM_ERROR",
                "error": claim.get("error") or "Temporary database error. Please retry.",
            }

        return {
            "outcome": "DEPOSITED",
            "received_amount": received,
            "new_wallet_balance": claim.get("new_balance"),
            "canonical_tx_id": canonical_tx,
        }

    if v_status in ("OUTGOING_TX", "CURRENCY_MISMATCH", "TOO_OLD", "INVALID_INPUT"):
        return {
            "outcome": "REJECTED",
            "reason": v_status,
            "error": verification.get("error") or "Invalid Binance transaction.",
        }

    if v_status == "NOT_FOUND":
        return {
            "outcome": "NOT_FOUND",
            "reason": "NOT_FOUND",
            "error": (
                "Transaction ID not found in recent Binance incoming payments. "
                "Check your Binance Pay Order ID, or wait 15–30 seconds and try again."
            ),
        }

    return {
        "outcome": "API_ISSUE",
        "reason": v_status or "API_ERROR",
        "error": verification.get("error") or "Binance API temporarily unreachable.",
    }
