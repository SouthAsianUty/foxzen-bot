import os
import re
import time
import hmac
import hashlib
import urllib.parse
import httpx
from typing import Optional, Dict, Any, Tuple, List

# Primary + official Binance API mirror endpoints (helps avoid transient edge issues)
DEFAULT_BINANCE_ENDPOINTS = [
    "https://api.binance.com",
    "https://api1.binance.com",
    "https://api2.binance.com",
    "https://api3.binance.com",
    "https://api4.binance.com",
]

# Strict TxID format: 8-128 chars, alphanumeric plus dash/underscore only (no spaces or junk)
_TX_ID_REGEX = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

# Floating-point tolerance for exact USDT comparisons ($0.01)
AMOUNT_TOLERANCE = 0.01


def _get_binance_endpoints() -> List[str]:
    custom = (os.getenv("BINANCE_API_URL") or "").strip().rstrip("/")
    endpoints = []
    if custom:
        endpoints.append(custom)
    for ep in DEFAULT_BINANCE_ENDPOINTS:
        if ep not in endpoints:
            endpoints.append(ep)
    return endpoints


def _get_httpx_client_kwargs(timeout: float = 15.0) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {"timeout": timeout}
    proxy_url = (os.getenv("BINANCE_PROXY_URL") or "").strip()
    if proxy_url:
        kwargs["proxy"] = proxy_url
    return kwargs


def normalize_tx_key(raw: str) -> str:
    """Canonical normalized key for anti-replay lookup and storage."""
    return (raw or "").strip().lower()


def validate_tx_id_format(submitted_tx_id: str) -> Tuple[bool, str]:
    """
    Validates that a submitted Binance Transaction / Order ID has a plausible,
    safe format before hitting the Binance API.
    """
    clean = (submitted_tx_id or "").strip()
    if not clean:
        return False, "Please enter a valid Binance Pay Order / Transaction ID."
    if len(clean) < 8:
        return False, "Transaction ID is too short. Please paste the full Binance Pay Order ID / Transaction ID."
    if len(clean) > 128:
        return False, "Transaction ID is too long. Please paste only the Binance Order ID / TxID."
    if not _TX_ID_REGEX.match(clean):
        return False, "Invalid Transaction ID format. Only letters and numbers (no spaces) are allowed."
    # Reject obvious dummy/repeated character strings like 00000000 or 1111111111
    if len(set(clean.lower())) <= 2:
        return False, "Invalid Transaction ID. Please paste your real Binance Pay Transaction / Order ID."
    return True, ""


def generate_signature(query_string: str, secret_key: str) -> str:
    """Generates HMAC-SHA256 signature for Binance API."""
    return hmac.new(
        secret_key.encode("utf-8"),
        query_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


async def _binance_signed_get(
    client: httpx.AsyncClient,
    path: str,
    base_params: Dict[str, Any],
    api_key: str,
    api_secret: str,
) -> Tuple[Optional[httpx.Response], Optional[str], Optional[str]]:
    """
    Executes a signed GET request against Binance API endpoints with automatic mirror fallback.
    Returns: (response, error_code, error_message)
    """
    headers = {"X-MBX-APIKEY": api_key.strip()}
    last_err_code = None
    last_err_msg = None
    geo_blocked_count = 0
    endpoints = _get_binance_endpoints()

    for base_url in endpoints:
        params = dict(base_params)
        params["timestamp"] = int(time.time() * 1000)
        params.setdefault("recvWindow", 15000)
        qs = urllib.parse.urlencode(params)
        params["signature"] = generate_signature(qs, api_secret.strip())

        try:
            res = await client.get(f"{base_url}{path}", params=params, headers=headers)
            if res.status_code == 200:
                return res, None, None
            if res.status_code == 451:
                geo_blocked_count += 1
                last_err_code = "GEO_BLOCKED"
                last_err_msg = (
                    "Binance blocked this server's region (HTTP 451). "
                    "Move hosting to a Binance-supported region (e.g. India/EU/Singapore VPS) or configure BINANCE_PROXY_URL."
                )
                continue
            # Parse Binance JSON error payload when available
            try:
                data = res.json()
                code = data.get("code")
                msg = data.get("errorMessage") or data.get("msg") or f"HTTP {res.status_code}"
            except Exception:
                code = res.status_code
                msg = f"HTTP {res.status_code}"

            # Auth / permission errors will not succeed on mirror endpoints -> fail fast
            if res.status_code in (401, 403) or str(code) in ("-2015", "-2014", "-1022"):
                return res, "AUTH_ERROR", f"Binance API key/permission error: {msg}"
            last_err_code = "API_ERROR"
            last_err_msg = f"Binance API error ({code}): {msg}"
            return res, last_err_code, last_err_msg
        except Exception as e:
            last_err_code = "NETWORK_ERROR"
            last_err_msg = f"Network error contacting Binance: {str(e)}"
            continue

    if geo_blocked_count == len(endpoints):
        return None, "GEO_BLOCKED", last_err_msg
    return None, last_err_code or "NETWORK_ERROR", last_err_msg or "Failed to connect to Binance API."


async def test_binance_api_credentials(api_key: str, api_secret: str) -> Tuple[bool, str]:
    """Tests if the provided Binance API credentials are valid and reachable from this server."""
    if not api_key or not api_secret:
        return False, "API Key or Secret is empty."

    try:
        async with httpx.AsyncClient(**_get_httpx_client_kwargs(timeout=12.0)) as client:
            res, err_code, err_msg = await _binance_signed_get(
                client=client,
                path="/sapi/v1/pay/transactions",
                base_params={"limit": 5},
                api_key=api_key,
                api_secret=api_secret,
            )
            if res is None:
                return False, err_msg or "Connection failed."
            data = res.json()
            if res.status_code == 200 and (
                data.get("code") == "000000" or data.get("success") is True or "data" in data
            ):
                return True, "Binance Pay API connected successfully! Auto-verification is active."
            msg = data.get("errorMessage") or data.get("msg") or err_msg or f"HTTP {res.status_code}"
            return False, f"Binance error: {msg}"
    except Exception as e:
        return False, f"Connection failed: {str(e)}"


def _classify_amount(
    received_amount: float,
    expected_amount: float,
    canonical_tx_id: str,
    binance_order_id: str,
    submitted_tx: str,
    currency: str,
    extra_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Classifies a confirmed INCOMING Binance transaction into:
      - MATCHED_DEPOSIT   (expected_amount <= 0, wallet deposit mode)
      - MATCHED_EXACT     (within $0.01 of expected_amount)
      - MATCHED_OVERPAID  (received > expected + $0.01 -> extra credited to wallet)
      - MATCHED_UNDERPAID (0 < received < expected - $0.01 -> received credited to wallet, order NOT delivered)
    """
    recv = round(float(received_amount), 4)
    exp = round(float(expected_amount or 0.0), 4)

    # Deduplicated normalized keys that MUST all be locked atomically against replay
    claim_keys: List[str] = []
    for k in (canonical_tx_id, binance_order_id, submitted_tx):
        nk = normalize_tx_key(k)
        if nk and nk not in claim_keys:
            claim_keys.append(nk)

    base = {
        "payment_confirmed": True,
        "canonical_tx_id": str(canonical_tx_id or submitted_tx).strip(),
        "binance_order_id": str(binance_order_id or "").strip(),
        "transaction_id": str(canonical_tx_id or submitted_tx).strip(),  # backwards-compatible alias
        "claim_keys": claim_keys,
        "received_amount": round(recv, 2),
        "amount": round(recv, 2),  # backwards-compatible alias
        "expected_amount": round(exp, 2),
        "currency": currency.upper(),
        "extra_amount": 0.0,
        "shortfall": 0.0,
    }
    if extra_meta:
        base.update(extra_meta)

    if exp <= 0:
        base["verified"] = True
        base["status"] = "MATCHED_DEPOSIT"
        return base

    if recv < (exp - AMOUNT_TOLERANCE):
        base["verified"] = False
        base["status"] = "MATCHED_UNDERPAID"
        base["shortfall"] = round(exp - recv, 2)
        base["error"] = (
            f"Underpayment detected: expected ${exp:.2f} {currency}, received ${recv:.2f} {currency} "
            f"(short by ${round(exp - recv, 2):.2f})."
        )
        return base

    if recv > (exp + AMOUNT_TOLERANCE):
        base["verified"] = True
        base["status"] = "MATCHED_OVERPAID"
        base["extra_amount"] = round(recv - exp, 2)
        return base

    base["verified"] = True
    base["status"] = "MATCHED_EXACT"
    return base


async def verify_binance_pay_transaction(
    api_key: str,
    api_secret: str,
    submitted_tx_id: str,
    expected_amount: float = 0.0,
    expected_currency: str = "USDT",
    max_age_hours: int = 72,
) -> Dict[str, Any]:
    """
    Strictly verifies an INCOMING Binance Pay (or confirmed on-chain crypto deposit) transaction.

    Security guarantees:
    1. Rejects malformed/short/dummy TxIDs before calling Binance.
    2. Strict exact matching on canonical transactionId / orderId (NO loose 6-char substring matching).
    3. Strictly rejects OUTGOING transfers (top-level amount <= 0).
    4. Strictly enforces currency match (default USDT) and max transaction age window.
    5. Returns exact classification: MATCHED_EXACT, MATCHED_OVERPAID, MATCHED_UNDERPAID,
       MATCHED_DEPOSIT, OUTGOING_TX, CURRENCY_MISMATCH, TOO_OLD, NOT_FOUND,
       CONFIG_MISSING, GEO_BLOCKED, AUTH_ERROR, or NETWORK_ERROR.
    """
    if not api_key or not api_secret:
        return {
            "verified": False,
            "payment_confirmed": False,
            "status": "CONFIG_MISSING",
            "error": "Binance API Key and Secret must both be configured in Settings.",
        }

    ok_fmt, fmt_err = validate_tx_id_format(submitted_tx_id)
    if not ok_fmt:
        return {
            "verified": False,
            "payment_confirmed": False,
            "status": "INVALID_INPUT",
            "error": fmt_err,
        }

    clean_tx = submitted_tx_id.strip()
    clean_tx_lower = clean_tx.lower()
    clean_tx_no0x = clean_tx_lower[2:] if clean_tx_lower.startswith("0x") else clean_tx_lower
    exp_curr = expected_currency.upper().strip()

    now_ms = int(time.time() * 1000)
    # Query last 7 days from Binance so we can explicitly identify TOO_OLD vs NOT_FOUND
    query_start_ms = now_ms - (7 * 24 * 60 * 60 * 1000)
    max_age_ms = max(1, int(max_age_hours)) * 60 * 60 * 1000

    try:
        async with httpx.AsyncClient(**_get_httpx_client_kwargs(timeout=15.0)) as client:
            # 1. Query Binance Pay Transactions (/sapi/v1/pay/transactions)
            res, err_code, err_msg = await _binance_signed_get(
                client=client,
                path="/sapi/v1/pay/transactions",
                base_params={"startTime": query_start_ms, "limit": 100},
                api_key=api_key,
                api_secret=api_secret,
            )

            if res is None:
                return {
                    "verified": False,
                    "payment_confirmed": False,
                    "status": err_code or "NETWORK_ERROR",
                    "error": err_msg or "Unable to reach Binance API.",
                }
            if err_code in ("AUTH_ERROR", "GEO_BLOCKED"):
                return {
                    "verified": False,
                    "payment_confirmed": False,
                    "status": err_code,
                    "error": err_msg,
                }

            pay_checked_ok = False
            if res.status_code == 200:
                payload = res.json()
                if payload.get("code") == "000000" or payload.get("success") is True or "data" in payload:
                    pay_checked_ok = True
                    transactions = payload.get("data") or []
                    for tx in transactions:
                        raw_tx_id = str(tx.get("transactionId") or "").strip()
                        raw_order_id = str(tx.get("orderId") or "").strip()
                        tx_id_l = raw_tx_id.lower()
                        order_id_l = raw_order_id.lower()

                        # STRICT exact match only (either canonical transactionId OR orderId)
                        if clean_tx_lower not in (tx_id_l, order_id_l):
                            continue

                        # SECURITY: Incoming payments on Binance Pay ALWAYS have strictly positive amount.
                        # Outgoing payments (sent by merchant) have negative amount (e.g. "-5.00").
                        try:
                            top_amount = float(tx.get("amount", "0"))
                        except (ValueError, TypeError):
                            top_amount = 0.0

                        if top_amount <= 0:
                            return {
                                "verified": False,
                                "payment_confirmed": False,
                                "status": "OUTGOING_TX",
                                "error": "This Transaction ID is an outgoing transfer, not an incoming payment.",
                                "canonical_tx_id": raw_tx_id,
                                "binance_order_id": raw_order_id,
                            }

                        # Check transaction age window
                        tx_time = tx.get("transactionTime")
                        if tx_time:
                            try:
                                if (now_ms - int(tx_time)) > max_age_ms:
                                    return {
                                        "verified": False,
                                        "payment_confirmed": False,
                                        "status": "TOO_OLD",
                                        "error": f"This transaction is older than {max_age_hours} hours and cannot be redeemed automatically.",
                                        "canonical_tx_id": raw_tx_id,
                                        "binance_order_id": raw_order_id,
                                    }
                            except (ValueError, TypeError):
                                pass

                        curr = str(tx.get("currency") or "").upper().strip()
                        amount_val = top_amount

                        # Only check fundsDetail if top_amount > 0 (already guaranteed incoming!)
                        if curr != exp_curr and isinstance(tx.get("fundsDetail"), list):
                            for f in tx["fundsDetail"]:
                                if str(f.get("currency") or "").upper().strip() == exp_curr:
                                    try:
                                        f_amt = float(f.get("amount", 0))
                                    except (ValueError, TypeError):
                                        f_amt = 0.0
                                    if f_amt > 0:
                                        curr = exp_curr
                                        amount_val = f_amt
                                        break

                        if curr != exp_curr:
                            return {
                                "verified": False,
                                "payment_confirmed": False,
                                "status": "CURRENCY_MISMATCH",
                                "error": f"Currency mismatch: expected {exp_curr}, received {curr or 'UNKNOWN'}.",
                                "canonical_tx_id": raw_tx_id,
                                "binance_order_id": raw_order_id,
                                "received_amount": round(amount_val, 2),
                                "currency": curr,
                            }

                        return _classify_amount(
                            received_amount=amount_val,
                            expected_amount=expected_amount,
                            canonical_tx_id=raw_tx_id or clean_tx,
                            binance_order_id=raw_order_id,
                            submitted_tx=clean_tx,
                            currency=curr,
                            extra_meta={
                                "source": "BINANCE_PAY",
                                "payer": tx.get("payerInfo", {}),
                                "transaction_time": tx_time,
                            },
                        )

            # 2. Fallback: Confirmed on-chain crypto deposit history (/sapi/v1/capital/deposit/hisrec)
            dep_res, dep_err_code, dep_err_msg = await _binance_signed_get(
                client=client,
                path="/sapi/v1/capital/deposit/hisrec",
                base_params={
                    "coin": exp_curr,
                    "status": 1,  # 1 = Credited / Success only
                    "startTime": query_start_ms,
                    "limit": 100,
                },
                api_key=api_key,
                api_secret=api_secret,
            )

            if dep_res is not None and dep_res.status_code == 200:
                deposits = dep_res.json()
                if isinstance(deposits, list):
                    for dep in deposits:
                        raw_dep_txid = str(dep.get("txId") or "").strip()
                        raw_dep_id = str(dep.get("id") or "").strip()
                        dep_txid_l = raw_dep_txid.lower()
                        dep_txid_no0x = dep_txid_l[2:] if dep_txid_l.startswith("0x") else dep_txid_l
                        dep_id_l = raw_dep_id.lower()

                        exact_match = (
                            clean_tx_lower in (dep_txid_l, dep_id_l)
                            or (len(clean_tx_no0x) >= 32 and clean_tx_no0x == dep_txid_no0x)
                        )
                        if not exact_match:
                            continue

                        try:
                            dep_amount = float(dep.get("amount", 0.0))
                        except (ValueError, TypeError):
                            dep_amount = 0.0
                        if dep_amount <= 0:
                            continue

                        dep_time = dep.get("insertTime")
                        if dep_time:
                            try:
                                if (now_ms - int(dep_time)) > max_age_ms:
                                    return {
                                        "verified": False,
                                        "payment_confirmed": False,
                                        "status": "TOO_OLD",
                                        "error": f"This deposit is older than {max_age_hours} hours and cannot be redeemed automatically.",
                                        "canonical_tx_id": raw_dep_txid,
                                        "binance_order_id": raw_dep_id,
                                    }
                            except (ValueError, TypeError):
                                pass

                        return _classify_amount(
                            received_amount=dep_amount,
                            expected_amount=expected_amount,
                            canonical_tx_id=raw_dep_txid or clean_tx,
                            binance_order_id=raw_dep_id,
                            submitted_tx=clean_tx,
                            currency=exp_curr,
                            extra_meta={
                                "source": "BINANCE_DEPOSIT",
                                "network": dep.get("network", "CRYPTO"),
                                "transaction_time": dep_time,
                            },
                        )

            if not pay_checked_ok and err_code:
                return {
                    "verified": False,
                    "payment_confirmed": False,
                    "status": err_code,
                    "error": err_msg or "Binance API request failed.",
                }

            return {
                "verified": False,
                "payment_confirmed": False,
                "status": "NOT_FOUND",
                "error": (
                    "Transaction ID not found in recent Binance incoming payments. "
                    "Please double-check your Binance Pay Order ID or wait 15–30 seconds if you just transferred."
                ),
            }

    except Exception as e:
        return {
            "verified": False,
            "payment_confirmed": False,
            "status": "NETWORK_ERROR",
            "error": f"Network exception: {str(e)}",
        }
