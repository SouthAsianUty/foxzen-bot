import logging
import asyncio
import re
import uuid
from typing import Dict, Any, Optional, List
import aiohttp

logger = logging.getLogger(__name__)

def is_qamify_api(api_url: str) -> bool:
    """Detects whether the configured supplier API URL is Qamify Reseller API."""
    return "qamify.co" in (api_url or "").lower()

def get_qamify_v1_base(api_url: str) -> str:
    """Normalizes https://api.qamify.co or https://api.qamify.co/v1 -> https://api.qamify.co/v1"""
    base = (api_url or "https://api.qamify.co").strip().rstrip("/")
    if base.endswith("/v1"):
        return base
    return f"{base}/v1"

def _infer_smart_category(name: str, product_type: str = "", subscription_type: str = "") -> str:
    """Maps Qamify product names/types into clean store categories."""
    low = f"{name} {product_type} {subscription_type}".lower()
    if any(k in low for k in ["chatgpt", "gpt", "claude", "gemini", "perplexity", "cursor", "copilot", "midjourney", "grok", "openai", "anthropic", "ai", "poe", "elevenlabs", "runway", "kling", "suno", "muse", "bolt", "lovable"]):
        return "AI Tools"
    if any(k in low for k in ["canva", "adobe", "figma", "capcut", "envato", "freepik", "grammarly", "quillbot", "notion", "linear", "jetbrains", "github"]):
        return "Design & Software"
    if any(k in low for k in ["netflix", "spotify", "youtube", "prime", "disney", "crunchyroll", "hbo", "apple tv", "hulu", "iptv", "tidal", "deezer"]):
        return "Streaming & Music"
    if any(k in low for k in ["vpn", "nord", "surfshark", "express", "mullvad", "proton", "cyberghost", "hma", "pia"]):
        return "VPN & Security"
    if any(k in low for k in ["linkedin", "office", "365", "microsoft", "windows", "hotmail", "outlook", "gmail", "google one", "drive", "icloud", "duolingo", "coursera", "udemy", "tradingview", "telegram", "discord", "nitro"]):
        return "Productivity & Accounts"
    if product_type and product_type.strip():
        return product_type.strip().replace("_", " ").title()
    return "Digital Goods"

def _extract_qamify_items(order_obj: dict) -> Optional[str]:
    """Extracts delivered items[].content and instructions from a Qamify order object."""
    items = order_obj.get("items") or []
    lines = []
    for idx, it in enumerate(items, 1):
        if isinstance(it, dict):
            content = it.get("content") or it.get("value") or it.get("key") or it.get("code")
            if content:
                lines.append(str(content).strip())
        elif it:
            lines.append(str(it).strip())

    if not lines:
        return None
    if len(lines) == 1:
        delivered = lines[0]
    else:
        delivered = "\n\n".join([f"📦 [Item #{i}]:\n{val}" for i, val in enumerate(lines, 1)])

    instructions = (order_obj.get("instructions") or "").strip()
    if instructions:
        delivered += f"\n\n📋 Instructions:\n{instructions}"
    return delivered

def _parse_qamify_products(data: Any) -> List[Dict[str, Any]]:
    """Parses Qamify GET /v1/products response with exact live stock and cent-accurate prices."""
    raw_list = []
    if isinstance(data, dict) and isinstance(data.get("products"), list):
        raw_list = data["products"]
    elif isinstance(data, list):
        raw_list = data

    normalized = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        pid = item.get("id")
        name = str(item.get("name") or "").strip()
        if pid is None or not name:
            continue
        emoji_str = str(item.get("emoji") or "").strip()
        if emoji_str and not name.startswith(emoji_str):
            name = f"{emoji_str} {name}"

        # Exact cent price calculation
        price_val = 0.0
        if item.get("unit_price_cents") is not None:
            try:
                price_val = round(int(item["unit_price_cents"]) / 100.0, 4)
            except (ValueError, TypeError):
                price_val = 0.0
        elif item.get("unit_price") is not None:
            try:
                price_val = float(item["unit_price"])
            except (ValueError, TypeError):
                price_val = 0.0

        # Live stock calculation per Qamify v1 docs
        stock_known = item.get("stock_known", True)
        stock_unlimited = bool(item.get("stock_unlimited", False))
        if stock_known is False:
            live_stock = 0
        elif stock_unlimited:
            live_stock = 999
        else:
            try:
                live_stock = max(0, int(item.get("stock") or 0))
            except (ValueError, TypeError):
                live_stock = 0

        delivery_type = str(item.get("delivery_type") or "auto").lower()
        description = str(item.get("description") or "").strip()
        instructions = str(item.get("instructions") or "").strip()
        warranty_period = str(item.get("warranty_period") or "").strip()
        if item.get("has_warranty") and warranty_period and warranty_period.lower() not in instructions.lower():
            instructions = f"Warranty: {warranty_period}" + (f" | {instructions}" if instructions else "")

        category = _infer_smart_category(
            name,
            str(item.get("product_type") or ""),
            str(item.get("subscription_type") or "")
        )

        normalized.append({
            "id": str(pid),
            "name": name,
            "price": price_val,
            "stock": live_stock,
            "stock_unlimited": stock_unlimited,
            "stock_known": bool(stock_known),
            "delivery_type": delivery_type,
            "category": category,
            "description": description,
            "instructions": instructions,
            "image_url": str(item.get("image_url") or item.get("image") or "").strip(),
            "customer_input_fields": item.get("customer_input_fields") or [],
            "min": int(item.get("min_qty") or 1),
            "max": int(item.get("max_qty") or 0),
        })
    return normalized

async def test_provider_connection(api_url: str, api_key: str, api_secret: str = "") -> Dict[str, Any]:
    """
    Tests connection to a reseller/supplier API (native Qamify v1 + generic digital store APIs).
    Checks connectivity and attempts to retrieve account balance or status.
    """
    base_url = api_url.strip().rstrip("/")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-API-Key": api_key,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "FoxzenStore/2.0"
    }

    # Native Qamify Reseller API v1 fast-path
    if is_qamify_api(base_url):
        v1 = get_qamify_v1_base(base_url)
        timeout = aiohttp.ClientTimeout(total=12)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{v1}/balance", headers=headers) as resp:
                    data = await resp.json(content_type=None)
                    if resp.status == 200 and isinstance(data, dict) and data.get("ok"):
                        bal = round(int(data["balance_cents"]) / 100.0, 2) if data.get("balance_cents") is not None else _extract_balance(data)
                        return {
                            "success": True,
                            "status_code": 200,
                            "balance": bal,
                            "message": f"Qamify API Connected! Wallet Balance: ${bal:.2f} USD" if bal is not None else "Qamify API Connected!",
                            "data": data
                        }
                    elif resp.status in (401, 403):
                        err_msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else "Invalid API Key"
                        return {
                            "success": False,
                            "status_code": resp.status,
                            "message": f"Qamify Auth Error ({resp.status}): {err_msg}"
                        }
                    else:
                        err_msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else f"HTTP {resp.status}"
                        return {
                            "success": False,
                            "status_code": resp.status,
                            "message": f"Qamify API Error: {err_msg}"
                        }
        except Exception as e:
            return {
                "success": False,
                "status_code": 0,
                "message": f"Cannot reach Qamify API ({v1}): {e}"
            }

    # Try common balance/status endpoints
    test_endpoints = [
        f"{base_url}/v1/balance",
        f"{base_url}/balance",
        f"{base_url}/wallet",
        f"{base_url}/ping",
        f"{base_url}/user/balance",
        f"{base_url}/account",
        f"{base_url}/status",
        base_url
    ]

    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for endpoint in test_endpoints:
            try:
                # First try GET
                async with session.get(endpoint, headers=headers) as resp:
                    if resp.status in (200, 201):
                        try:
                            data = await resp.json()
                            balance = _extract_balance(data)
                            return {
                                "success": True,
                                "status_code": resp.status,
                                "balance": balance,
                                "message": f"Connection successful! {f'Balance: ${balance:.2f} USDT' if balance is not None else 'API is reachable.'}",
                                "data": data
                            }
                        except Exception:
                            text = await resp.text()
                            return {
                                "success": True,
                                "status_code": resp.status,
                                "balance": None,
                                "message": "Connection successful (Server responded with HTTP 200).",
                                "raw": text[:200]
                            }
                    elif resp.status == 401 or resp.status == 403:
                        return {
                            "success": False,
                            "status_code": resp.status,
                            "message": "Authentication failed! Invalid API Key or Unauthorized."
                        }
            except aiohttp.ClientConnectorError as e:
                return {
                    "success": False,
                    "status_code": 0,
                    "message": f"Cannot connect to host: {e}"
                }
            except asyncio.TimeoutError:
                continue
            except Exception as e:
                logger.debug(f"Error testing endpoint {endpoint}: {e}")
                continue

            # Try POST with payload if GET returned 404/405
            try:
                payload = {"api_key": api_key, "action": "balance"}
                async with session.post(endpoint, json=payload, headers=headers) as resp:
                    if resp.status in (200, 201):
                        data = await resp.json()
                        balance = _extract_balance(data)
                        return {
                            "success": True,
                            "status_code": resp.status,
                            "balance": balance,
                            "message": f"Connection successful! {f'Balance: ${balance:.2f} USDT' if balance is not None else 'API responded.'}",
                            "data": data
                        }
            except Exception:
                pass

    return {
        "success": False,
        "status_code": 0,
        "message": "Could not establish connection to the provider API. Please check the API URL and Key."
    }

async def check_provider_balance(provider: dict) -> Optional[float]:
    """Queries provider to fetch remaining balance"""
    api_url = provider.get("api_url", "").strip().rstrip("/")
    api_key = provider.get("api_key", "").strip()
    if not api_url or not api_key:
        return None

    res = await test_provider_connection(api_url, api_key, provider.get("api_secret", ""))
    if res.get("success") and res.get("balance") is not None:
        return res["balance"]
    return None

async def fetch_provider_products(provider: dict) -> Dict[str, Any]:
    """
    Fetches the catalog of products / services offered by the provider.
    Tries common digital goods / SMM provider endpoints:
      1. POST {base_url} with {"action": "services", "key": api_key} (Standard SMM / Account Panel)
      2. POST {base_url} with {"action": "products", "api_key": api_key}
      3. GET {base_url}/products
      4. GET {base_url}/services
      5. GET {base_url}/catalog
      6. GET {base_url}/items
      7. GET {base_url}?action=services&key={api_key}
    Returns standardized list of products.
    """
    api_url = provider.get("api_url", "").strip().rstrip("/")
    api_key = provider.get("api_key", "").strip()

    if not api_url or not api_key:
        return {
            "success": False,
            "error": "Provider API URL or API Key is missing.",
            "products": []
        }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-API-Key": api_key,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "FoxzenStore/2.0"
    }

    # Native Qamify Reseller API v1 fast-path
    if is_qamify_api(api_url):
        v1 = get_qamify_v1_base(api_url)
        timeout = aiohttp.ClientTimeout(total=20)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"{v1}/products", headers=headers) as resp:
                    data = await resp.json(content_type=None)
                    if resp.status == 200 and isinstance(data, dict) and data.get("ok"):
                        products = _parse_qamify_products(data)
                        return {
                            "success": True,
                            "products": products,
                            "count": len(products),
                            "endpoint": f"{v1}/products",
                            "message": f"Loaded {len(products)} live products from Qamify!"
                        }
                    err_obj = data.get("error") if isinstance(data, dict) else {}
                    err_msg = (err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)) or f"HTTP {resp.status}"
                    return {
                        "success": False,
                        "error": f"Qamify API Error: {err_msg}",
                        "products": []
                    }
        except Exception as e:
            return {
                "success": False,
                "error": f"Failed to fetch Qamify catalog: {e}",
                "products": []
            }

    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        # Strategy 1: Standard POST actions (services, products)
        post_variants = [
            {"action": "services", "key": api_key},
            {"action": "services", "api_key": api_key},
            {"action": "products", "key": api_key},
            {"action": "products", "api_key": api_key},
            {"action": "catalog", "key": api_key}
        ]

        # Targets to try POST
        post_endpoints = [api_url]
        if not api_url.endswith("/services") and not api_url.endswith("/products"):
            post_endpoints.append(f"{api_url}/services")
            post_endpoints.append(f"{api_url}/products")

        for endpoint in post_endpoints:
            for payload in post_variants:
                try:
                    async with session.post(endpoint, json=payload, headers=headers) as resp:
                        if resp.status in (200, 201):
                            data = await resp.json()
                            products = _parse_product_list(data)
                            if products:
                                return {
                                    "success": True,
                                    "products": products,
                                    "count": len(products),
                                    "endpoint": endpoint,
                                    "message": f"Successfully retrieved {len(products)} products from supplier!"
                                }
                except Exception as e:
                    logger.debug(f"POST {endpoint} attempt failed: {e}")
                    continue

        # Strategy 2: GET endpoints
        get_endpoints = [
            f"{api_url}/products?inStock=true&all=true",
            f"{api_url}/products?inStock=true",
            f"{api_url}/products",
            f"{api_url}/services",
            f"{api_url}/catalog",
            f"{api_url}/items",
            f"{api_url}/api/v1/products",
            f"{api_url}?action=services&key={api_key}",
            f"{api_url}?action=services&api_key={api_key}",
            f"{api_url}?action=products&key={api_key}",
            api_url
        ]

        for endpoint in get_endpoints:
            try:
                async with session.get(endpoint, headers=headers) as resp:
                    if resp.status in (200, 201):
                        data = await resp.json()
                        products = _parse_product_list(data)
                        if products:
                            return {
                                "success": True,
                                "products": products,
                                "count": len(products),
                                "endpoint": endpoint,
                                "message": f"Successfully retrieved {len(products)} products from supplier!"
                            }
            except Exception as e:
                logger.debug(f"GET {endpoint} attempt failed: {e}")
                continue

    return {
        "success": False,
        "error": "Could not automatically fetch products catalog from this supplier URL. The supplier may not support a public services endpoint, or requires a custom route.",
        "products": []
    }

def _parse_product_list(data: Any) -> list:
    """Extracts and normalizes product items from different JSON structures"""
    raw_list = []
    if isinstance(data, list):
        raw_list = data
    elif isinstance(data, dict):
        for key in ["products", "services", "data", "items", "result", "payload", "catalog"]:
            if key in data and isinstance(data[key], list):
                raw_list = data[key]
                break
        if not raw_list and "data" in data and isinstance(data["data"], dict):
            for key in ["products", "services", "items"]:
                if key in data["data"] and isinstance(data["data"][key], list):
                    raw_list = data["data"][key]
                    break

    normalized = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue

        item_id = str(item.get("service") or item.get("id") or item.get("product_id") or item.get("sku") or item.get("package_id") or "")
        item_name = str(item.get("name") or item.get("title") or item.get("product_name") or item.get("service_name") or item.get("name_en") or "")
        category = str(item.get("category") or item.get("category_name") or item.get("group") or item.get("type") or "Digital Goods")

        # If item has variants (e.g. Crazy Store / GetItSasta API format)
        variants = item.get("variants")
        if variants and isinstance(variants, list) and len(variants) > 0:
            for v in variants:
                if not isinstance(v, dict):
                    continue
                v_id = str(v.get("id") or item_id)
                v_name = str(v.get("name") or "Standard")
                display_title = f"{item_name} ({v_name})" if v_name.lower() != "standard" else item_name
                
                # Extract variant price
                v_price = 0.0
                for p_key in ["priceUsdt", "costPriceUsdt", "price", "rate", "cost", "wholesale_price"]:
                    if p_key in v and v[p_key] is not None:
                        try:
                            v_price = float(v[p_key])
                            break
                        except (ValueError, TypeError):
                            pass
                if v_price <= 0.0:
                    for p_key in ["costFromPriceUsdt", "fromPriceUsdt", "fromPrice", "price"]:
                        if p_key in item and item[p_key] is not None:
                            try:
                                v_price = float(item[p_key])
                                break
                            except (ValueError, TypeError):
                                pass

                raw_stock = v.get("stock")
                try:
                    v_stock = max(0, int(raw_stock)) if raw_stock is not None else 999
                except (ValueError, TypeError):
                    v_stock = 999

                normalized.append({
                    "id": v_id,
                    "name": display_title,
                    "price": v_price,
                    "stock": v_stock,
                    "delivery_type": str(item.get("delivery_type") or "auto").lower(),
                    "category": category,
                    "description": str(item.get("description") or "").strip(),
                    "instructions": str(item.get("instructions") or "").strip(),
                    "image_url": str(item.get("image_url") or item.get("image") or "").strip(),
                    "min": 1,
                    "max": v_stock
                })
            continue

        if not item_id or not item_name:
            continue

        # Extract wholesale price / rate
        price_val = 0.0
        if item.get("unit_price_cents") is not None:
            try:
                price_val = round(int(item["unit_price_cents"]) / 100.0, 4)
            except (ValueError, TypeError):
                pass
        if price_val <= 0.0:
            for p_key in ["unit_price", "rate", "price", "cost", "wholesale_price", "unit_price", "amount", "costFromPriceUsdt", "fromPriceUsdt", "fromPrice"]:
                if p_key in item and item[p_key] is not None:
                    try:
                        price_val = float(item[p_key])
                        break
                    except (ValueError, TypeError):
                        pass

        # Extract live stock
        if item.get("stock_unlimited"):
            item_stock = 999
        elif item.get("stock_known") is False:
            item_stock = 0
        elif item.get("stock") is not None:
            try:
                item_stock = max(0, int(item["stock"]))
            except (ValueError, TypeError):
                item_stock = 0
        else:
            item_stock = 999

        normalized.append({
            "id": item_id,
            "name": item_name,
            "price": price_val,
            "stock": item_stock,
            "delivery_type": str(item.get("delivery_type") or "auto").lower(),
            "category": category,
            "description": str(item.get("description") or "").strip(),
            "instructions": str(item.get("instructions") or "").strip(),
            "image_url": str(item.get("image_url") or item.get("image") or "").strip(),
            "min": item.get("min_qty") or item.get("min", 1),
            "max": item.get("max_qty") or item.get("max", 100)
        })

    return normalized

def get_sample_provider_products() -> list:
    """Sample catalog for testing or previewing before live provider setup"""
    return [
        {"id": "101", "name": "Netflix Premium 4K UHD (1 Month)", "price": 2.50, "category": "Streaming", "min": 1, "max": 10},
        {"id": "102", "name": "Spotify Premium Individual (3 Months)", "price": 3.00, "category": "Music & Audio", "min": 1, "max": 10},
        {"id": "103", "name": "NordVPN Premium (1 Year)", "price": 3.50, "category": "VPN & Security", "min": 1, "max": 5},
        {"id": "104", "name": "YouTube Premium (1 Month)", "price": 1.80, "category": "Streaming", "min": 1, "max": 10},
        {"id": "105", "name": "Discord Nitro (1 Month Boost)", "price": 2.20, "category": "Gaming", "min": 1, "max": 10},
        {"id": "106", "name": "Prime Video (6 Months)", "price": 4.00, "category": "Streaming", "min": 1, "max": 5},
        {"id": "107", "name": "Canva Pro Lifetime Invite", "price": 1.50, "category": "Design & Tools", "min": 1, "max": 10},
    ]

async def order_from_provider(
    provider: dict,
    provider_product_id: str,
    quantity: int = 1,
    order_id: str = "",
    customer_inputs: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    """
    Places an order on the provider / seller API and returns delivered account credentials.
    Supports native Qamify Reseller API v1 (POST /v1/orders with product_id, qty, Idempotency-Key)
    as well as generic digital goods / SMM reseller APIs.
    """
    api_url = provider.get("api_url", "").strip().rstrip("/")
    api_key = provider.get("api_key", "").strip()

    if not api_url or not api_key:
        return {"success": False, "error": "Provider API URL or API Key is missing."}

    # Native Qamify Reseller API v1 Order Flow
    if is_qamify_api(api_url):
        v1 = get_qamify_v1_base(api_url)
        clean_oid = re.sub(r"[^A-Za-z0-9_-]", "", str(order_id or uuid.uuid4().hex))
        idem_key = f"foxzen-{clean_oid}" if len(f"foxzen-{clean_oid}") >= 8 else f"foxzen-{clean_oid}-{uuid.uuid4().hex[:8]}"
        idem_key = idem_key[:120]

        try:
            pid_int = int(str(provider_product_id).strip())
        except ValueError:
            return {"success": False, "error": f"Invalid Qamify product_id: {provider_product_id}"}

        body: Dict[str, Any] = {
            "product_id": pid_int,
            "qty": max(1, int(quantity))
        }
        if customer_inputs:
            body["customer_inputs"] = customer_inputs

        headers = {
            "Authorization": f"Bearer {api_key}",
            "X-API-Key": api_key,
            "Idempotency-Key": idem_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "FoxzenStore/2.0"
        }

        logger.info(f"Dispatching Qamify v1 order for product_id={pid_int}, qty={body['qty']}, idem={idem_key}")
        timeout = aiohttp.ClientTimeout(total=30)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(f"{v1}/orders", json=body, headers=headers) as resp:
                    text_response = await resp.text()
                    try:
                        data = await resp.json(content_type=None)
                    except Exception:
                        data = {}

                    if resp.status in (200, 201, 202) and isinstance(data, dict) and data.get("ok"):
                        order_obj = data.get("order") or {}
                        order_status = str(order_obj.get("status") or "completed").lower()
                        provider_order_id = str(order_obj.get("code") or f"QAM-{order_id}")
                        new_bal = round(int(data["balance_cents"]) / 100.0, 2) if data.get("balance_cents") is not None else _extract_balance(data)
                        delivered_data = _extract_qamify_items(order_obj)

                        if order_status == "completed" and delivered_data:
                            return {
                                "success": True,
                                "status": "completed",
                                "delivered_data": delivered_data,
                                "provider_order_id": provider_order_id,
                                "new_balance": new_bal,
                                "raw_response": data
                            }
                        elif order_status in ("pending", "preorder"):
                            return {
                                "success": True,
                                "status": "pending",
                                "delivered_data": delivered_data or "",
                                "provider_order_id": provider_order_id,
                                "new_balance": new_bal,
                                "raw_response": data
                            }
                        else:
                            return {
                                "success": True,
                                "status": order_status,
                                "delivered_data": delivered_data or f"Qamify Order Code: {provider_order_id}",
                                "provider_order_id": provider_order_id,
                                "new_balance": new_bal,
                                "raw_response": data
                            }

                    # Error response from Qamify
                    err_obj = data.get("error") if isinstance(data, dict) else {}
                    err_code = err_obj.get("code", "") if isinstance(err_obj, dict) else ""
                    err_msg = (err_obj.get("message") if isinstance(err_obj, dict) else None) or f"HTTP {resp.status}: {text_response[:140]}"
                    logger.error(f"Qamify order failed ({resp.status}, {err_code}): {err_msg}")
                    return {
                        "success": False,
                        "error_code": err_code,
                        "error": str(err_msg),
                        "status_code": resp.status,
                        "raw": text_response[:300]
                    }
        except aiohttp.ClientConnectorError as e:
            return {"success": False, "error": f"Cannot connect to Qamify API: {e}"}
        except asyncio.TimeoutError:
            return {"success": False, "error": "Qamify API timed out (30s)."}
        except Exception as e:
            logger.error(f"Unexpected Qamify API error: {e}", exc_info=True)
            return {"success": False, "error": f"Qamify API error: {e}"}

    # Determine order endpoint for generic providers
    if api_url.endswith("/orders") or api_url.endswith("/order"):
        order_endpoints = [api_url]
    else:
        order_endpoints = [f"{api_url}/orders", f"{api_url}/order", api_url]

    idempotency_key = str(uuid.uuid4())

    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-API-Key": api_key,
        "Idempotency-Key": idempotency_key,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "FoxzenStore/2.0"
    }

    # Universal payload supporting SMM, Kinguin, GetItSasta / CrazyStore
    payload = {
        "variantId": provider_product_id,
        "productId": provider_product_id,
        "product_id": provider_product_id,
        "service": provider_product_id,
        "package_id": provider_product_id,
        "quantity": quantity,
        "order_id": order_id,
        "custom_id": order_id,
        "api_key": api_key,
        "key": api_key
    }

    logger.info(f"Dispatching Reseller API order for product {provider_product_id} (qty={quantity})")

    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for endpoint in order_endpoints:
                try:
                    async with session.post(endpoint, json=payload, headers=headers) as resp:
                        text_response = await resp.text()
                        try:
                            data = await resp.json()
                        except Exception:
                            data = {}

                        # If 404 on endpoint, try next endpoint variant
                        if resp.status == 404 and len(order_endpoints) > 1 and endpoint != order_endpoints[-1]:
                            continue

                        if resp.status not in (200, 201):
                            error_msg = data.get("error") or data.get("message") or f"HTTP {resp.status}: {text_response[:120]}"
                            logger.error(f"Provider API order failed: {error_msg}")
                            return {
                                "success": False,
                                "error": str(error_msg),
                                "status_code": resp.status,
                                "raw": text_response[:300]
                            }

                        # Check if API returned an internal error inside 200 response
                        if data.get("success") is False or data.get("status") in ["error", "failed", 0, "0"]:
                            error_msg = data.get("error") or data.get("message") or "Provider rejected the order."
                            return {
                                "success": False,
                                "error": str(error_msg),
                                "data": data
                            }

                        # Extract credentials from provider response
                        delivered_data = _extract_delivered_data(data, quantity)
                        provider_order_id = str(
                            data.get("orderNumber") or data.get("order_id") or data.get("id") or data.get("order", {}).get("id") or f"API-{order_id}"
                        )

                        if not delivered_data:
                            # If provider didn't return text credentials directly, check if it returned a code or key
                            delivered_data = f"Provider Order Reference: #{provider_order_id}\n(Order placed successfully on supplier system)"

                        return {
                            "success": True,
                            "delivered_data": delivered_data,
                            "provider_order_id": provider_order_id,
                            "raw_response": data
                        }
                except Exception as e:
                    logger.debug(f"Error trying endpoint {endpoint}: {e}")
                    if endpoint == order_endpoints[-1]:
                        raise e

    except aiohttp.ClientConnectorError as e:
        logger.error(f"Connection error to provider {api_url}: {e}")
        return {"success": False, "error": f"Cannot connect to provider API server: {e}"}
    except asyncio.TimeoutError:
        logger.error(f"Timeout connecting to provider {api_url}")
        return {"success": False, "error": "Provider API timed out (took longer than 30s)."}
    except Exception as e:
        logger.error(f"Unexpected error calling provider API: {e}", exc_info=True)
        return {"success": False, "error": f"API error: {str(e)}"}

async def check_provider_order_status(provider: dict, provider_order_id: str) -> Dict[str, Any]:
    """Polls Qamify GET /v1/orders/:code to check delivery status of pending orders."""
    api_url = provider.get("api_url", "").strip().rstrip("/")
    api_key = provider.get("api_key", "").strip()
    if not api_url or not api_key or not provider_order_id:
        return {"success": False, "error": "Missing provider credentials or order code."}

    if not is_qamify_api(api_url):
        return {"success": False, "error": "Status polling only needed for Qamify orders."}

    v1 = get_qamify_v1_base(api_url)
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-API-Key": api_key,
        "Accept": "application/json",
        "User-Agent": "FoxzenStore/2.0"
    }
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{v1}/orders/{provider_order_id}", headers=headers) as resp:
                data = await resp.json(content_type=None)
                if resp.status == 200 and isinstance(data, dict) and data.get("ok"):
                    order_obj = data.get("order") or {}
                    status = str(order_obj.get("status") or "").lower()
                    delivered = _extract_qamify_items(order_obj)
                    return {
                        "success": True,
                        "status": status,
                        "delivered_data": delivered,
                        "delivery_error": order_obj.get("delivery_error") or "",
                        "raw": data
                    }
                return {"success": False, "error": f"HTTP {resp.status}"}
    except Exception as e:
        return {"success": False, "error": str(e)}

def _extract_balance(data: Any) -> Optional[float]:
    """Helper to extract balance from various JSON responses"""
    if not isinstance(data, dict):
        return None
    if data.get("balance_cents") is not None:
        try:
            return round(int(data["balance_cents"]) / 100.0, 2)
        except (ValueError, TypeError):
            pass
    for key in ["balanceUsdt", "balance", "funds", "wallet", "current_balance", "credit", "account_balance"]:
        if key in data and data[key] is not None:
            try:
                return float(data[key])
            except (ValueError, TypeError):
                pass
    if "data" in data and isinstance(data["data"], dict):
        return _extract_balance(data["data"])
    if "user" in data and isinstance(data["user"], dict):
        return _extract_balance(data["user"])
    return None

def _extract_delivered_data(data: Any, quantity: int = 1) -> Optional[str]:
    """Helper to extract account logins/keys from various supplier JSON response shapes"""
    if not isinstance(data, dict):
        return str(data) if data else None

    # Priority 1: Direct clean delivery text or note if provided by supplier
    if data.get("deliveryText"):
        return str(data["deliveryText"]).strip()

    # Priority 2: Extract from items list (GetItSasta / CrazyStore / standard digital APIs)
    items = data.get("items")
    if items and isinstance(items, list):
        extracted_items = []
        for it in items:
            if isinstance(it, dict):
                # Check for direct content / value / secret key / code
                if it.get("content"):
                    extracted_items.append(str(it["content"]))
                elif it.get("value"):
                    extracted_items.append(str(it["value"]))
                elif it.get("secret") and isinstance(it["secret"], dict):
                    sec = it["secret"]
                    if sec.get("key"):
                        extracted_items.append(str(sec["key"]))
                    elif sec.get("email") and sec.get("password"):
                        extracted_items.append(f"Email: {sec['email']}\nPassword: {sec['password']}")
                    elif sec.get("username") and sec.get("password"):
                        extracted_items.append(f"Username: {sec['username']}\nPassword: {sec['password']}")
                    else:
                        extracted_items.append("\n".join([f"{k}: {v}" for k, v in sec.items()]))
                elif it.get("key"):
                    extracted_items.append(str(it["key"]))
                elif it.get("code"):
                    extracted_items.append(str(it["code"]))
                elif it.get("license"):
                    extracted_items.append(str(it["license"]))
                elif it.get("account"):
                    extracted_items.append(str(it["account"]))
                elif it.get("credentials"):
                    extracted_items.append(str(it["credentials"]))
                elif it.get("values") and isinstance(it["values"], list):
                    extracted_items.extend([str(v) for v in it["values"]])
                else:
                    # fallback to string of it
                    extracted_items.append(str(it))
            else:
                extracted_items.append(str(it))

        if extracted_items:
            if len(extracted_items) == 1:
                return extracted_items[0]
            return "\n\n".join([f"📦 [Item #{i}]:\n{item}" for i, item in enumerate(extracted_items, 1)])

    # Priority 3: Common single-key credentials
    for key in [
        "credentials", "account", "accounts", "code", "keys", "license", 
        "license_key", "serial", "delivered_data", "details", "key", "token"
    ]:
        val = data.get(key)
        if val:
            if isinstance(val, list):
                if len(val) > 1:
                    return "\n\n".join([f"📦 [Item #{i}]:\n{item}" for i, item in enumerate(val, 1)])
                elif len(val) == 1:
                    return str(val[0])
            elif isinstance(val, dict):
                if "email" in val and "password" in val:
                    return f"Email: {val['email']}\nPassword: {val['password']}"
                elif "username" in val and "password" in val:
                    return f"Username: {val['username']}\nPassword: {val['password']}"
                elif "key" in val:
                    return str(val["key"])
                return "\n".join([f"{k}: {v}" for k, v in val.items()])
            else:
                return str(val).strip()

    # Nested structures (e.g. data.data or data.order)
    for sub in ["data", "order", "result", "payload"]:
        if sub in data and isinstance(data[sub], dict):
            extracted = _extract_delivered_data(data[sub], quantity)
            if extracted:
                return extracted

    return None
