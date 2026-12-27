import re
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, CopyTextButton

# Official Foxzen Digital Telegram Custom Emoji IDs (Pack: t.me/addemoji/foxzen_brands_by_foxzen_bot)
# Uses ANIMATED .tgs brand emojis for all supported apps + crisp Foxzen 100x100 brand badges for remaining brands!
BRAND_CUSTOM_EMOJI_IDS = {
    "foxzen": "6161268218339009346",
    "wallet_usdt": "6161485006813274048",    # Animated USDT
    "telegram": "6159023007005156328",       # Animated Telegram
    "chatgpt": "6160972600034994351",        # Animated ChatGPT
    "codex": "6161119921708213822",          # Animated Copilot / Codex
    "claude": "6161455053711352317",
    "muse": "6161477804153119439",
    "gemini": "6161451020737062866",         # Animated Google
    "grok": "6158719876803344012",           # Animated X / Grok
    "lovable": "6159077991176479956",
    "cursor": "6159211620493960231",         # Animated VS / Cursor Code
    "perplexity": "6161320445141330975",
    "midjourney": "6161080785966212467",     # Animated Midjourney
    "heygen": "6159189862189638769",
    "kling": "6160986696117660320",
    "capcut": "6161012083669348161",         # Animated CapCut
    "canva": "6160955196827508648",
    "adobe": "6161410794073367866",          # Animated Adobe Photoshop / Creative
    "figma": "6160998030536352442",          # Animated Figma
    "photoroom": "6161225792652058999",
    "prime": "6161083977126914054",          # Animated Amazon Prime
    "netflix": "6161173625979282779",        # Animated Netflix
    "spotify": "6161038854200499870",        # Animated Spotify
    "youtube": "6161099258620551470",        # Animated YouTube
    "crunchyroll": "6158942957404693557",
    "apple_music": "6161393962096535233",    # Animated Apple Music
    "pocketfm": "6158728775975576531",       # Animated Podcasts / Audio
    "nordvpn": "6160976371016278188",
    "expressvpn": "6161149312169419699",
    "surfshark": "6161113861509358597",
    "proton": "6161400718080091444",
    "vpn": "6161213594944939324",
    "autodesk": "6161226608695846283",       # Animated Maya / Autodesk 3D
    "notion": "6161282331601544225",         # Animated Notion
    "office": "6161330057278137911",         # Animated Microsoft 365
    "windows": "6161330057278137911",        # Animated Microsoft Windows
    "linkedin": "6158977639265608691",       # Animated LinkedIn
    "jetbrains": "6158704603899634325",
    "github": "6161205696500082402",         # Animated GitHub
    "coursera": "6161476807720707053",
    "udemy": "6161230250828113285",
    "duolingo": "6159045121791763677",
    "vidiq": "6161099258620551470",          # Animated YouTube / VidIQ
    "ilovepdf": "6161410330216898868",
    "outlook": "6161330057278137911",        # Animated Microsoft Outlook
    "elevenlabs": "6161275472538774645",
    "discord": "6160998052011188359",        # Animated Discord
    "disney": "6161448336382502233",         # Animated Disney+
    "hulu": "6161005589678793830",           # Animated Hulu
    "hbomax": "6161465782539657849",         # Animated Max
    "steam": "6161139906191043591",          # Animated Steam
    "playstation": "6159016903856629599",    # Animated PlayStation
    "xbox": "6160973974424528450",           # Animated Xbox
    "zoom": "6161482292393945459",           # Animated Zoom
    "slack": "6161462793242420909",          # Animated Slack
    "dropbox": "6161218675891249836",        # Animated Dropbox
    "gdrive": "6161181554488910299",         # Animated Google Drive
    "instagram": "6161021030086223360",      # Animated Instagram
    "tiktok": "6161348186335093882",         # Animated TikTok
}

def _strip_button_prefix_emoji(text: str) -> str:
    """Strips leading emoji/symbol prefixes so custom brand logo icons don't double up."""
    cleaned = re.sub(r"^(?:[\d]\uFE0F?\u20E3|[^\w$€£₹A-Za-z])+", "", (text or "").strip())
    return cleaned.strip() or (text or "").strip()

def get_brand_custom_emoji_id(product_name: str = None, slug: str = None) -> str:
    """Returns the Telegram custom_emoji_id for a brand slug or product name (defaults to Foxzen logo)."""
    s = slug
    if not s and product_name:
        s, _ = detect_product_brand(product_name)
    if s and s in BRAND_CUSTOM_EMOJI_IDS:
        return BRAND_CUSTOM_EMOJI_IDS[s]
    return BRAND_CUSTOM_EMOJI_IDS["foxzen"]

def main_reply_keyboard():
    """Persistent bottom keyboard for easy navigation"""
    keyboard = [
        [KeyboardButton(text="🛍️ SHOP"), KeyboardButton(text="👛 Wallet")],
        [KeyboardButton(text="😃 Profile"), KeyboardButton(text="📦 Purchase History")],
        [KeyboardButton(text="🎧 Support"), KeyboardButton(text="❓ Help")]
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

def main_inline_menu(user_id: int = None, bot_username: str = "foxzen_bot", channel_url: str = None, website_url: str = None, trials_url: str = None, include_top_links: bool = True):
    """Sleek colourful Qamify-style start menu matching user uploaded screenshot"""
    target_channel = channel_url or trials_url or "https://t.me/Foxzenreseller"
    site_url = (website_url or "https://foxzen.up.railway.app").strip()
    if site_url in ("", "https://foxzen.co", "http://foxzen.co"):
        site_url = "https://foxzen.up.railway.app"
    ref_link = f"https://t.me/{bot_username}?start=ref_{user_id}" if user_id else f"https://t.me/{bot_username}"
    
    keyboard = []
    if include_top_links:
        # Fallback top row when inline RichBlockButtons aren't embedded inside the message
        keyboard.append([
            InlineKeyboardButton(text="📋 Copy invite link", copy_text=CopyTextButton(text=ref_link)),
            InlineKeyboardButton(text="🌐 Open Foxzen Store", url=site_url)
        ])
    keyboard.extend([
        # Full width Green button: [ Foxzen Icon | BUY ON WEBSITE ↗ ]
        [
            InlineKeyboardButton(
                text="BUY ON WEBSITE ↗",
                url=site_url,
                style="success",
                icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["foxzen"]
            )
        ],
        # Row 2: [ 🛍️ SHOP ] [ 🔍 Search ]
        [
            InlineKeyboardButton(text="🛍️ SHOP", callback_data="nav_products", style="primary"),
            InlineKeyboardButton(text="🔍 Search", callback_data="nav_search", style="primary")
        ],
        # Row 3: [ Wallet ] [ Freebies ] [ Profile ]
        [
            InlineKeyboardButton(text="Wallet", callback_data="nav_wallet", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["wallet_usdt"]),
            InlineKeyboardButton(text="🎉 Freebies", callback_data="nav_freebies", style="primary"),
            InlineKeyboardButton(text="😃 Profile", callback_data="nav_profile", style="primary")
        ],
        # Row 4: [ 🎧 Support ] [ 🗂️ Reseller API ] [ 🗑️ Clear Chat ]
        [
            InlineKeyboardButton(text="🎧 Support", callback_data="nav_support", style="primary"),
            InlineKeyboardButton(text="🗂️ Reseller API", callback_data="nav_reseller", style="primary"),
            InlineKeyboardButton(text="🗑️ Clear Chat", callback_data="nav_clearchat", style="danger")
        ],
        # Row 5: [ 💎 Become Our Vendor ]
        [
            InlineKeyboardButton(text="💎 Become Our Vendor", callback_data="nav_vendor", style="primary")
        ]
    ])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def wallet_keyboard():
    """Wallet options with colourful buttons"""
    keyboard = [
        [
            InlineKeyboardButton(text="💳 Deposit Balance (Binance Pay)", callback_data="wallet_deposit", style="success")
        ],
        [
            InlineKeyboardButton(text="📦 My Orders", callback_data="nav_my_orders", style="primary"),
            InlineKeyboardButton(text="🛍️ Go to Shop", callback_data="nav_products", style="primary")
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def profile_keyboard():
    """Profile options"""
    keyboard = [
        [
            InlineKeyboardButton(text="📦 My Order History", callback_data="nav_my_orders", style="primary"),
            InlineKeyboardButton(text="👛 My Wallet", callback_data="nav_wallet", style="success")
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def referral_keyboard(telegram_id: int, bot_username: str = "foxzen_bot", support_link: str = "@admin"):
    """Referral store buttons with copy link, claim reward, and share"""
    ref_link = f"https://t.me/{bot_username}?start=ref_{telegram_id}"
    share_text = f"https://t.me/share/url?url={ref_link}&text=🔥%20Get%20premium%20accounts%20at%20cheapest%20rates%20on%20Foxzen%20Store!"
    support_url = f"https://t.me/{support_link.replace('@', '')}" if support_link.startswith('@') else support_link
    
    keyboard = [
        [
            InlineKeyboardButton(text="📋 Copy Referral Link", copy_text=CopyTextButton(text=ref_link))
        ],
        [
            InlineKeyboardButton(text="🎁 Claim Free Surfshark VPN", callback_data="claim_surfshark", style="success")
        ],
        [
            InlineKeyboardButton(text="📤 Share with Friends", url=share_text, style="primary"),
            InlineKeyboardButton(text="🎧 Support", url=support_url, style="primary")
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def back_to_home_keyboard():
    keyboard = [
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def support_keyboard(support_link: str = "@foxzen_Digital"):
    """Keyboard with 1-click button to open support chat"""
    username = support_link.replace("@", "").strip()
    url = f"https://t.me/{username}" if not support_link.startswith("http") else support_link
    keyboard = [
        [
            InlineKeyboardButton(
                text=f"💬 Chat with Support ({support_link})",
                url=url,
                style="success"
            )
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def reseller_keyboard():
    """Keyboard for reseller & channel join option"""
    keyboard = [
        [
            InlineKeyboardButton(
                text="📢 Join @Foxzenreseller Channel",
                url="https://t.me/Foxzenreseller",
                style="success"
            )
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def shop_menu_keyboard():
    """Main shop screen keyboard: 1. View All Products (top), 2. Categories Wise, 3. Main Menu"""
    buttons = [
        [
            InlineKeyboardButton(
                text="🛒 View All Products",
                callback_data="cat_all",
                style="success"
            )
        ],
        [
            InlineKeyboardButton(
                text="📂 Categories Wise",
                callback_data="nav_categories",
                style="primary"
            )
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def categories_keyboard(categories: list, has_uncategorized: bool = False):
    """List of product categories when user clicks Categories Wise"""
    buttons = []
    row = []
    for cat in categories:
        row.append(InlineKeyboardButton(
            text=f"{cat.get('icon', '📁')} {cat.get('name')}",
            callback_data=f"cat_{cat['id']}",
            style="primary"
        ))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    
    if has_uncategorized:
        buttons.append([
            InlineKeyboardButton(
                text="📦 Direct Products (No Category)",
                callback_data="cat_0",
                style="primary"
            )
        ])
    
    # Bottom controls
    buttons.append([
        InlineKeyboardButton(text="🛒 View All Products", callback_data="cat_all", style="success")
    ])
    buttons.append([
        InlineKeyboardButton(text="⬅️ Back", callback_data="nav_products"),
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

BRAND_GROUP_RULES = [
    ("chatgpt", "🤖 ChatGPT", ["chat gpt", "chatgpt", "openai"]),
    ("claude", "🧠 Claude API", ["claude"]),
    ("codex", "⚡ Codex API", ["codex"]),
    ("muse", "⭐ Muse AI", ["muse ai", "muse"]),
    ("capcut", "🖤 CapCut", ["capcut"]),
    ("canva", "🎨 Canva", ["canva"]),
    ("gemini", "✨ Gemini", ["gemini"]),
    ("grok", "🚀 Grok", ["grok"]),
    ("lovable", "💜 Lovable", ["lovable"]),
    ("cursor", "💻 Cursor", ["cursor"]),
    ("prime", "🍓 Amazon Prime Video", ["prime video", "amazon prime"]),
    ("autodesk", "📐 Autodesk", ["autodesk"]),
    ("notion", "📝 Notion", ["notion"]),
    ("netflix", "🎬 Netflix", ["netflix"]),
    ("spotify", "🎵 Spotify", ["spotify"]),
    ("youtube", "▶️ YouTube", ["youtube"]),
    ("nordvpn", "🔒 NordVPN", ["nord vpn", "nordvpn"]),
    ("expressvpn", "🛡️ ExpressVPN", ["express vpn", "expressvpn"]),
    ("surfshark", "🦈 Surfshark VPN", ["surfshark"]),
    ("proton", "🔐 Proton VPN", ["proton vpn", "protonvpn"]),
    ("adobe", "🌄 Adobe", ["adobe"]),
    ("office", "✴️ Microsoft Office", ["microsoft office", "office 365"]),
    ("linkedin", "💼 LinkedIn", ["linkedin"]),
    ("figma", "🔷 Figma", ["figma"]),
    ("jetbrains", "🔥 JetBrains", ["jetbrains"]),
    ("github", "🐙 GitHub", ["github"]),
    ("coursera", "🎓 Coursera", ["coursera"]),
    ("udemy", "📚 Udemy", ["udemy"]),
    ("heygen", "🎥 HeyGen", ["heygen"]),
    ("kling", "✨ Kling AI", ["kling"]),
    ("perplexity", "🔎 Perplexity", ["perplexity"]),
    ("midjourney", "🖼️ Midjourney", ["midjourney"]),
    ("duolingo", "🦉 Duolingo", ["duolingo"]),
    ("crunchyroll", "🟠 Crunchyroll", ["crunchyroll", "ᴄʀᴜɴᴄʜʏʀᴏʟʟ"]),
    ("apple_music", "🎵 Apple Music", ["apple music"]),
    ("vidiq", "📱 VidIQ", ["vidiq"]),
    ("ilovepdf", "📄 iLovePDF", ["ilovepdf"]),
    ("pocketfm", "🎧 PocketFM", ["pocketfm"]),
    ("outlook", "📧 Outlook / Mail", ["outlook", "hotmail"]),
    ("photoroom", "📸 PhotoRoom", ["photoroom"]),
    ("elevenlabs", "🎙️ ElevenLabs", ["elevenlabs", "eleven labs"]),
    ("windows", "🪟 Windows", ["windows 10", "windows 11", "windows pro"]),
    ("discord", "💬 Discord", ["discord", "nitro"]),
    ("disney", "🏰 Disney+", ["disney"]),
    ("hulu", "📺 Hulu", ["hulu"]),
    ("hbomax", "🎬 HBO Max", ["hbo", "max "]),
    ("steam", "🎮 Steam", ["steam"]),
    ("playstation", "🎮 PlayStation", ["playstation", "psn", "ps plus"]),
    ("xbox", "🎮 Xbox", ["xbox", "game pass"]),
    ("zoom", "📹 Zoom", ["zoom"]),
    ("slack", "💬 Slack", ["slack"]),
    ("dropbox", "☁️ Dropbox", ["dropbox"]),
    ("gdrive", "☁️ Google Drive", ["google drive", "google one"]),
    ("instagram", "📸 Instagram", ["instagram"]),
    ("tiktok", "🎵 TikTok", ["tiktok"]),
]

def detect_product_brand(product_name: str):
    """Returns (brand_slug, brand_title) if matched, else (None, None)."""
    low = (product_name or "").lower()
    for slug, title, keywords in BRAND_GROUP_RULES:
        if any(kw in low for kw in keywords):
            return slug, title
    return None, None

VPN_SUB_SLUGS = {"nordvpn", "expressvpn", "surfshark", "proton"}

def group_products_by_brand(products: list):
    """
    Groups products cleanly into multi-plan brand folders + single-plan products:
    - VPN brands (NordVPN, ExpressVPN, Surfshark, Proton) group under 'VPNs' when 2+ VPN plans exist
    - Brands with 2+ plans -> single brand folder button (e.g. 'ChatGPT ▸ 6 Plans · $1.49–$6.99 · 8 left')
    - Products with 1 plan -> direct product button on the same 1-page shop
    - Excludes any supplier dummy test items ('API Orders Test')
    Returns (brand_groups_list, single_products_list, brand_map)
    """
    buckets = {}
    singles = []
    vpn_items = []
    for p in products:
        low_nm = str(p.get("name") or "").strip().lower()
        if low_nm in ("api orders test", "api test", "test api order") or "api orders test" in low_nm:
            continue
        slug, title = detect_product_brand(p.get("name", ""))
        if slug in VPN_SUB_SLUGS:
            vpn_items.append(p)
        elif slug:
            if slug not in buckets:
                buckets[slug] = {"slug": slug, "title": title, "items": []}
            buckets[slug]["items"].append(p)
        else:
            singles.append(p)

    if len(vpn_items) >= 2:
        buckets["vpn"] = {"slug": "vpn", "title": "VPNs", "items": vpn_items}
    elif vpn_items:
        singles.extend(vpn_items)

    multi_groups = []
    brand_map = {}
    for slug, info in buckets.items():
        items = sorted(info["items"], key=lambda x: (0 if int(x.get("in_stock", 0)) > 0 else 1, float(x.get("price", 0.0))))
        if len(items) >= 2:
            info["items"] = items
            info["min_price"] = min(float(x.get("price", 0.0)) for x in items)
            info["total_stock"] = sum(int(x.get("in_stock", 0)) for x in items)
            multi_groups.append(info)
            brand_map[slug] = info
        else:
            singles.extend(items)

    # Sort so in-stock groups & products appear cleanly first, sold-out cleanly after
    multi_groups.sort(key=lambda g: (0 if g["total_stock"] > 0 else 1, -len(g["items"]), g["title"]))
    singles.sort(key=lambda x: (0 if int(x.get("in_stock", 0)) > 0 else 1, float(x.get("price", 0.0))))
    return multi_groups, singles, brand_map

def _fmt_price_compact(val: float) -> str:
    """Formats $1.50 -> '$1.50' or '$4' cleanly for compact price ranges."""
    s = f"{float(val):.2f}"
    if s.endswith(".00"):
        return f"${s[:-3]}"
    return f"${s}"

def grouped_shop_keyboard(products: list):
    """1-Page Live In-Stock Shop with quick Search button & real animated custom_emoji_id logos."""
    multi_groups, singles, _ = group_products_by_brand(products)
    buttons = [
        [
            InlineKeyboardButton(text="🔍 Search Products", callback_data="nav_search", style="primary")
        ]
    ]

    # 1. Multi-plan brand folders (ChatGPT, Claude API, Codex API, CapCut, Prime Video, VPNs, etc.)
    for grp in multi_groups:
        count = len(grp["items"])
        min_p = grp["min_price"]
        max_p = max(float(x.get("price", 0.0)) for x in grp["items"])
        price_range = _fmt_price_compact(min_p) if abs(max_p - min_p) < 0.005 else f"{_fmt_price_compact(min_p)}–{_fmt_price_compact(max_p)}"
        total_stock = grp["total_stock"]
        if total_stock <= 0:
            stock_str = "Sold out"
            btn_style = "danger"
        elif total_stock >= 999:
            stock_str = "In stock"
            btn_style = "primary"
        else:
            stock_str = f"{total_stock} left"
            btn_style = "primary"
        clean_brand = _strip_button_prefix_emoji(grp["title"])
        label = f"{clean_brand} ▸ {count} Plans · {price_range} · {stock_str}"
        icon_id = get_brand_custom_emoji_id(slug=grp["slug"])
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"brand_{grp['slug']}",
                style=btn_style,
                icon_custom_emoji_id=icon_id
            )
        ])

    # 2. Single-plan products directly clickable on the same 1 page
    max_singles = max(0, 95 - len(buttons))
    for p in singles[:max_singles]:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        raw_name = str(p.get("name") or "").strip()
        name_clean = _strip_button_prefix_emoji(raw_name)
        icon_id = get_brand_custom_emoji_id(product_name=raw_name)
        if in_stock <= 0:
            stock_str = "Sold out"
            btn_style = "danger"
        elif is_api and in_stock >= 999:
            stock_str = "In stock"
            btn_style = "success"
        else:
            stock_str = f"{in_stock} left"
            btn_style = "success"
        label = f"{name_clean} · ${price:.2f} · {stock_str}"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style=btn_style,
                icon_custom_emoji_id=icon_id
            )
        ])

    buttons.append([
        InlineKeyboardButton(text="⬅️ Back to Menu", callback_data="nav_home", style="danger")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def search_prompt_keyboard():
    """Quick 1-tap search chips + Back to Shop / Main Menu."""
    buttons = [
        [
            InlineKeyboardButton(text="ChatGPT", callback_data="qsearch_chatgpt", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["chatgpt"]),
            InlineKeyboardButton(text="CapCut", callback_data="qsearch_capcut", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["capcut"]),
            InlineKeyboardButton(text="VPN", callback_data="qsearch_vpn", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["vpn"]),
        ],
        [
            InlineKeyboardButton(text="Claude", callback_data="qsearch_claude", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["claude"]),
            InlineKeyboardButton(text="Spotify", callback_data="qsearch_spotify", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["spotify"]),
            InlineKeyboardButton(text="Canva", callback_data="qsearch_canva", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["canva"]),
        ],
        [
            InlineKeyboardButton(text="🛍️ Browse All Shop", callback_data="nav_products", style="success"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def search_results_keyboard(matches: list):
    """Displays matching live in-stock products with real brand logos + Search Again / Shop buttons."""
    buttons = []
    for p in matches[:40]:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        raw_name = str(p.get("name") or "").strip()
        name_clean = _strip_button_prefix_emoji(raw_name)
        icon_id = get_brand_custom_emoji_id(product_name=raw_name)
        stock_str = "In stock" if (is_api and in_stock >= 999) else f"{in_stock} left"
        label = f"{name_clean} · ${price:.2f} · {stock_str}"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style="success",
                icon_custom_emoji_id=icon_id,
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="🔍 Search Again", callback_data="nav_search", style="primary"),
        InlineKeyboardButton(text="🛍️ Full Shop", callback_data="nav_products", style="primary"),
    ])
    buttons.append([
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home", style="danger"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def brand_plans_keyboard(plans: list, slug: str = None):
    """All live plans inside a selected brand with real brand icons + Refresh & Back buttons."""
    buttons = []
    for p in plans[:95]:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        raw_name = str(p.get("name") or "").strip()
        name_clean = _strip_button_prefix_emoji(raw_name)
        icon_id = get_brand_custom_emoji_id(product_name=raw_name, slug=slug)
        if in_stock > 0:
            stock_str = "In stock" if (is_api and in_stock >= 999) else f"{in_stock} left"
            label = f"{name_clean} · ${price:.2f} · {stock_str}"
            btn_style = "success"
        else:
            label = f"{name_clean} · ${price:.2f} · Sold out"
            btn_style = "danger"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style=btn_style,
                icon_custom_emoji_id=icon_id
            )
        ])

    if slug:
        buttons.append([
            InlineKeyboardButton(text="🔄 Refresh", callback_data=f"brand_{slug}", style="primary")
        ])
    buttons.append([
        InlineKeyboardButton(text="« Back to Shop", callback_data="nav_products", style="danger")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def products_keyboard(products: list, category_name: str = None, page: int = 0, per_page: int = 95, page_prefix: str = "shop_page_"):
    """Direct in-stock product catalog with real brand custom_emoji_id logos on every button."""
    buttons = []
    total = len(products)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    page_items = products[page * per_page : (page + 1) * per_page]

    for p in page_items:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        raw_name = str(p.get("name") or "").strip()
        name_clean = _strip_button_prefix_emoji(raw_name)
        icon_id = get_brand_custom_emoji_id(product_name=raw_name)
        if in_stock > 0:
            stock_str = "In stock" if (is_api and in_stock >= 999) else f"{in_stock} left"
            label = f"{name_clean} · ${price:.2f} · {stock_str}"
            btn_style = "success"
        else:
            label = f"{name_clean} · ${price:.2f} · Sold out"
            btn_style = "danger"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style=btn_style,
                icon_custom_emoji_id=icon_id
            )
        ])

    # Pagination row when more than one page
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"{page_prefix}{page - 1}", style="primary"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop_page"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"{page_prefix}{page + 1}", style="primary"))
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="⬅️ Back to Menu", callback_data="nav_home", style="danger")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def search_prompt_keyboard():
    """Quick 1-tap search chips + Back to Shop / Main Menu."""
    buttons = [
        [
            InlineKeyboardButton(text="ChatGPT", callback_data="qsearch_chatgpt", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["chatgpt"]),
            InlineKeyboardButton(text="CapCut", callback_data="qsearch_capcut", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["capcut"]),
            InlineKeyboardButton(text="VPN", callback_data="qsearch_vpn", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["vpn"]),
        ],
        [
            InlineKeyboardButton(text="Claude", callback_data="qsearch_claude", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["claude"]),
            InlineKeyboardButton(text="Spotify", callback_data="qsearch_spotify", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["spotify"]),
            InlineKeyboardButton(text="Canva", callback_data="qsearch_canva", style="primary", icon_custom_emoji_id=BRAND_CUSTOM_EMOJI_IDS["canva"]),
        ],
        [
            InlineKeyboardButton(text="🛍️ Browse All Shop", callback_data="nav_products", style="success"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def search_results_keyboard(matches: list):
    """Displays matching live in-stock products with real brand logos + Search Again / Shop buttons."""
    buttons = []
    for p in matches[:40]:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        raw_name = str(p.get("name") or "").strip()
        name_clean = _strip_button_prefix_emoji(raw_name)
        icon_id = get_brand_custom_emoji_id(product_name=raw_name)
        stock_str = "In stock" if (is_api and in_stock >= 999) else f"{in_stock} left"
        label = f"{name_clean} · ${price:.2f} · {stock_str}"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style="success",
                icon_custom_emoji_id=icon_id,
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="🔍 Search Again", callback_data="nav_search", style="primary"),
        InlineKeyboardButton(text="🛍️ Full Shop", callback_data="nav_products", style="primary"),
    ])
    buttons.append([
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home", style="danger"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def product_detail_keyboard(product: dict, back_callback: str = None):
    """Qamify-style quantity selector keyboard directly beneath the Rich Product Card."""
    buttons = []
    p_id = product["id"]
    in_stock = int(product.get("in_stock", 0))
    unit_price = float(product.get("price", 0.0))
    back_target = back_callback or "nav_products"
    back_label = "⬅️ Back to Plans" if (back_callback and back_callback.startswith("brand_")) else "⬅️ Back to Shop"

    if in_stock > 0:
        # Row 1: Fast 1-tap quantity buttons (1x, 2x, 5x depending on available stock)
        qty_choices = [1]
        for q in (2, 5):
            if in_stock >= q:
                qty_choices.append(q)
        qty_row = [
            InlineKeyboardButton(
                text=f"🛒 {q}x · ${unit_price * q:.2f}",
                callback_data=f"pickqty_{p_id}_{q}",
                style="success" if q == 1 else "primary"
            )
            for q in qty_choices
        ]
        buttons.append(qty_row)

        # Row 2: Custom Quantity (and Buy All if stock > 1 and reasonable)
        if in_stock > 1:
            row2 = [
                InlineKeyboardButton(
                    text="✏️ Custom Quantity",
                    callback_data=f"customqty_{p_id}",
                    style="primary"
                )
            ]
            if in_stock <= 100:
                row2.append(
                    InlineKeyboardButton(
                        text=f"📦 All ({in_stock})",
                        callback_data=f"pickqty_{p_id}_{in_stock}",
                        style="primary"
                    )
                )
            buttons.append(row2)
    else:
        buttons.append([
            InlineKeyboardButton(
                text="❌ Out of Stock (Check back later)",
                callback_data=f"out_of_stock_{p_id}",
                style="danger"
            )
        ])

    buttons.append([
        InlineKeyboardButton(text=back_label, callback_data=back_target, style="danger"),
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def quantity_selection_keyboard(product: dict):
    """Quantity selection keyboard with Red, Blue, and Yellow styling:
    [ 🟡 Buy Quantity: ]
    [ 🔵 1 ] [ 🟡 All ({in_stock}) ]
    [ 🔵 Custom Quantity ] (blue primary)
    (No Set Price Alert as requested)
    [ 🔴 « Back to Shop ] (red danger)
    [ 🟡 ❓ Help ]
    """
    p_id = product["id"]
    in_stock = max(1, int(product.get("in_stock", 1)))
    
    buttons = [
        # Row 1: Header / Label button (Yellow)
        [
            InlineKeyboardButton(text="🟡 Buy Quantity:", callback_data="noop_qty", style="primary")
        ],
        # Row 2: 1 (Blue) | All (Yellow)
        [
            InlineKeyboardButton(text="🔵 1", callback_data=f"pickqty_{p_id}_1", style="primary"),
            InlineKeyboardButton(text=f"🟡 All ({in_stock})", callback_data=f"pickqty_{p_id}_{in_stock}", style="primary")
        ],
        # Row 3: Custom Quantity (Blue button)
        [
            InlineKeyboardButton(text="🔵 Custom Quantity", callback_data=f"customqty_{p_id}", style="primary")
        ],
        # Row 4: « Back to Shop (Red button)
        [
            InlineKeyboardButton(text="🔴 « Back to Shop", callback_data=f"prod_{p_id}", style="danger")
        ],
        # Row 5: ❓ Help (Yellow)
        [
            InlineKeyboardButton(text="🟡 ❓ Help", callback_data="nav_support")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def payment_selection_keyboard(product: dict, quantity: int = 1):
    """Payment methods keyboard shown after selecting quantity with Red, Blue, and Yellow styling"""
    p_id = product["id"]
    price = float(product["price"])
    total_amount = round(price * quantity, 2)
    
    buttons = [
        [
            InlineKeyboardButton(
                text=f"🔵 👛 Pay with Wallet (${total_amount:.2f} USDT)",
                callback_data=f"buywallet_{p_id}_{quantity}",
                style="primary"
            )
        ],
        [
            InlineKeyboardButton(
                text=f"🟡 💳 Pay with Binance Pay (${total_amount:.2f} USDT)",
                callback_data=f"buy_{p_id}_{quantity}",
                style="primary"
            )
        ],
        [
            InlineKeyboardButton(
                text="🔄 Change Quantity",
                callback_data=f"selectqty_{p_id}_1"
            )
        ],
        [
            InlineKeyboardButton(
                text="🔴 « Back to Shop",
                callback_data=f"prod_{p_id}",
                style="danger"
            ),
            InlineKeyboardButton(
                text="🏠 Main Menu",
                callback_data="nav_home"
            )
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def custom_quantity_keyboard(product_id: int):
    """Back button when typing custom quantity"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔴 « Back", callback_data=f"selectqty_{product_id}_1", style="danger")]
    ])

def order_actions_keyboard(order_id: str, pay_id: str = "717053382"):
    """Keyboard matching user screenshot with 1-tap Copy Binance ID button and Wallet Pay option"""
    safe_pay_id = str(pay_id or "").strip() or "717053382"
    buttons = [
        [
            InlineKeyboardButton(
                text="👛 Pay via Wallet Balance",
                callback_data=f"paywallet_{order_id}",
                style="primary"
            )
        ],
        [
            InlineKeyboardButton(
                text="📋 Copy Binance ID",
                copy_text=CopyTextButton(text=safe_pay_id)
            )
        ],
        [
            InlineKeyboardButton(
                text="✅ Submit Binance TxID / Order ID",
                callback_data=f"submittx_{order_id}",
                style="success"
            )
        ],
        [
            InlineKeyboardButton(
                text="❌ Cancel Order",
                callback_data=f"cancelorder_{order_id}",
                style="danger"
            )
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_products"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def confirm_wallet_buy_keyboard(product_id: int, total_price: float, quantity: int = 1):
    """Confirmation buttons for direct wallet purchase with quantity"""
    buttons = [
        [
            InlineKeyboardButton(
                text=f"✅ Confirm Purchase (${total_price:.2f} USDT)",
                callback_data=f"dobuywallet_{product_id}_{quantity}",
                style="success"
            )
        ],
        [
            InlineKeyboardButton(
                text="🔄 Change Quantity",
                callback_data=f"selectqty_{product_id}_1"
            ),
            InlineKeyboardButton(
                text="🔴 « Back to Shop",
                callback_data=f"prod_{product_id}",
                style="danger"
            )
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def confirm_wallet_payorder_keyboard(order_id: str, amount: float):
    """Confirmation buttons for paying an existing order via wallet"""
    buttons = [
        [
            InlineKeyboardButton(
                text=f"✅ Confirm & Pay (${amount} USDT)",
                callback_data=f"confirm_payorder_{order_id}",
                style="success"
            )
        ],
        [
            InlineKeyboardButton(
                text="⬅️ Back to Invoice",
                callback_data=f"backtoinvoice_{order_id}",
                style="danger"
            )
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def insufficient_wallet_keyboard(product_id: int = None, order_id: str = None, quantity: int = 1):
    """Keyboard when user does not have enough wallet balance"""
    buttons = [
        [
            InlineKeyboardButton(
                text="💳 Deposit Balance (Binance Pay)",
                callback_data="wallet_deposit",
                style="success"
            )
        ]
    ]
    if product_id:
        buttons.append([
            InlineKeyboardButton(
                text="💳 Pay with Binance Pay",
                callback_data=f"buy_{product_id}_{quantity}",
                style="success"
            )
        ])
        back_dest = f"selectqty_{product_id}_1"
    elif order_id:
        buttons.append([
            InlineKeyboardButton(
                text="⬅️ Back to Invoice",
                callback_data=f"backtoinvoice_{order_id}",
                style="primary"
            )
        ])
        back_dest = f"backtoinvoice_{order_id}"
    else:
        back_dest = "nav_wallet"
    
    buttons.append([
        InlineKeyboardButton(text="⬅️ Back", callback_data=back_dest),
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

_GENERIC_INSTRUCTIONS = {
    "instant auto-delivery. keep your credentials safe.",
    "delivery format: account credentials / license key. do not change login details.",
    "full warranty coverage & instant replacement",
}

def clean_product_instructions(raw: str) -> str:
    """Returns white-labeled product instructions text, or '' if empty / generic boilerplate."""
    from text_sanitizer import sanitize_public_text
    text = sanitize_public_text((raw or "").strip())
    if not text:
        return ""
    if text.lower() in _GENERIC_INSTRUCTIONS:
        return ""
    return text

def _build_copy_rows(order_id: str, credentials: str = None, instructions: str = None) -> list:
    """
    Builds up to 2 separate copy buttons for the buyer:
      1. '📋 Copy Login Details' (always shown when delivered credentials exist)
      2. '📋 Copy Instructions' (shown ONLY if the product has real instructions)
    Uses Telegram's native 1-tap CopyTextButton for <= 256 chars, and seamless
    callback copy-card fallback for longer (> 256 chars) multi-account/long texts.
    """
    rows = []
    if credentials:
        clean_cred = str(credentials).replace("\r\n", "\n").replace("\r", "\n").strip()
        if clean_cred and not clean_cred.startswith("⏳"):
            if len(clean_cred) <= 256:
                try:
                    rows.append([
                        InlineKeyboardButton(
                            text="📋 Copy Login Details",
                            copy_text=CopyTextButton(text=clean_cred)
                        )
                    ])
                except Exception:
                    rows.append([
                        InlineKeyboardButton(
                            text="📋 Copy Login Details",
                            callback_data=f"copylogin_{order_id}",
                            style="success"
                        )
                    ])
            else:
                rows.append([
                    InlineKeyboardButton(
                        text="📋 Copy Login Details",
                        callback_data=f"copylogin_{order_id}",
                        style="success"
                    )
                ])

    clean_instr = clean_product_instructions(instructions)
    if clean_instr:
        clean_instr_norm = clean_instr.replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(clean_instr_norm) <= 256:
            try:
                rows.append([
                    InlineKeyboardButton(
                        text="📋 Copy Instructions",
                        copy_text=CopyTextButton(text=clean_instr_norm)
                    )
                ])
            except Exception:
                rows.append([
                    InlineKeyboardButton(
                        text="📋 Copy Instructions",
                        callback_data=f"copyinstr_{order_id}",
                        style="primary"
                    )
                ])
        else:
            rows.append([
                InlineKeyboardButton(
                    text="📋 Copy Instructions",
                    callback_data=f"copyinstr_{order_id}",
                    style="primary"
                )
            ])
    return rows

def delivery_success_keyboard(order_id: str, credentials: str = None, instructions: str = None):
    """Buttons shown after order delivery: Copy Login Details + Copy Instructions (if available)."""
    buttons = _build_copy_rows(order_id, credentials=credentials, instructions=instructions)
    buttons.append([
        InlineKeyboardButton(
            text="📦 View in Purchase History",
            callback_data="nav_my_orders",
            style="primary"
        )
    ])
    buttons.append([
        InlineKeyboardButton(
            text="🛍️ Shop More",
            callback_data="nav_products",
            style="success"
        ),
        InlineKeyboardButton(
            text="🏠 Home",
            callback_data="nav_home",
            style="primary"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def wallet_deposit_keyboard(pay_id: str = "717053382"):
    """Keyboard for wallet deposit screen with Copy Binance ID + Instant TxID Auto-Credit"""
    safe_pay_id = str(pay_id or "").strip() or "717053382"
    buttons = [
        [
            InlineKeyboardButton(
                text="📋 Copy Binance ID",
                copy_text=CopyTextButton(text=safe_pay_id)
            )
        ],
        [
            InlineKeyboardButton(
                text="✅ Submit Deposit TxID (Instant Credit)",
                callback_data="submit_deposit_tx",
                style="success"
            )
        ],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_wallet"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def empty_orders_keyboard():
    """Keyboard shown when user has no completed orders"""
    buttons = [
        [InlineKeyboardButton(text="🛍️ Go to Shop", callback_data="nav_products", style="success")],
        [
            InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
            InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def my_orders_keyboard(orders: list):
    """List of user's past successful purchases"""
    buttons = []
    for o in orders:
        buttons.append([
            InlineKeyboardButton(
                text=f"✅ #{o['order_id']} - {o['product_name']} (${o['amount']})",
                callback_data=f"vieworder_{o['order_id']}",
                style="success"
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="🛍️ Shop More", callback_data="nav_products", style="success")
    ])
    buttons.append([
        InlineKeyboardButton(text="⬅️ Back", callback_data="nav_home"),
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def single_order_view_keyboard(
    order_id: str,
    status: str,
    pay_id: str = "717053382",
    credentials: str = None,
    instructions: str = None
):
    """Action for a specific order view"""
    buttons = []
    if status == "COMPLETED" and credentials:
        buttons.extend(_build_copy_rows(order_id, credentials=credentials, instructions=instructions))
    elif status == "PENDING_PAYMENT":
        safe_pay_id = str(pay_id or "").strip() or "717053382"
        buttons.append([
            InlineKeyboardButton(text="📋 Copy Binance ID", copy_text=CopyTextButton(text=safe_pay_id))
        ])
        buttons.append([
            InlineKeyboardButton(text="✅ Submit Binance TxID", callback_data=f"submittx_{order_id}", style="success"),
            InlineKeyboardButton(text="❌ Cancel", callback_data=f"cancelorder_{order_id}", style="danger")
        ])
    elif status == "PENDING_VERIFICATION":
        buttons.append([
            InlineKeyboardButton(text="🔄 Check Status", callback_data=f"vieworder_{order_id}", style="primary")
        ])
    buttons.append([
        InlineKeyboardButton(text="⬅️ Back", callback_data="nav_my_orders"),
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
