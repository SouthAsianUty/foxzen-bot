from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, CopyTextButton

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
        # Full width Green button: [ 🛍️ BUY ON WEBSITE ↗ ]
        [
            InlineKeyboardButton(text="🛍️ BUY ON WEBSITE ↗", url=site_url, style="success")
        ],
        # Full width Gold/Yellow button: [ 🛍️ SHOP ]
        [
            InlineKeyboardButton(text="🛍️ SHOP", callback_data="nav_products", style="primary")
        ],
        # Row 3: [ 💱 Wallet ] [ 🎉 Freebies ] [ 😃 Profile ]
        [
            InlineKeyboardButton(text="💱 Wallet", callback_data="nav_wallet", style="primary"),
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
]

def detect_product_brand(product_name: str):
    """Returns (brand_slug, brand_title) if matched, else (None, None)."""
    low = (product_name or "").lower()
    for slug, title, keywords in BRAND_GROUP_RULES:
        if any(kw in low for kw in keywords):
            return slug, title
    return None, None

def group_products_by_brand(products: list):
    """
    Groups products like @Qamify_bot:
    - Brands with 2+ live plans -> single brand folder button (e.g. '🤖 ChatGPT (3 plans • from $2.00)')
    - Products with 1 live plan -> direct product button on the same 1-page shop
    Returns (brand_groups_list, single_products_list, brand_map)
    """
    buckets = {}
    singles = []
    for p in products:
        slug, title = detect_product_brand(p.get("name", ""))
        if slug:
            if slug not in buckets:
                buckets[slug] = {"slug": slug, "title": title, "items": []}
            buckets[slug]["items"].append(p)
        else:
            singles.append(p)

    multi_groups = []
    brand_map = {}
    for slug, info in buckets.items():
        items = sorted(info["items"], key=lambda x: float(x.get("price", 0.0)))
        if len(items) >= 2:
            info["items"] = items
            info["min_price"] = float(items[0].get("price", 0.0))
            info["total_stock"] = sum(int(x.get("in_stock", 0)) for x in items)
            multi_groups.append(info)
            brand_map[slug] = info
        else:
            singles.extend(items)

    return multi_groups, singles, brand_map

def grouped_shop_keyboard(products: list):
    """1-Page Qamify-style Shop: multi-plan brands grouped + single items direct."""
    multi_groups, singles, _ = group_products_by_brand(products)
    buttons = []

    # 1. Multi-plan brand folders first (ChatGPT, Claude API, Codex API, Muse AI, Prime Video, etc.)
    for grp in multi_groups:
        count = len(grp["items"])
        min_p = grp["min_price"]
        label = f"{grp['title']} ({count} plans • from ${min_p:.2f})"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"brand_{grp['slug']}",
                style="primary"
            )
        ])

    # 2. Single-plan products directly clickable on the same 1 page
    max_singles = max(0, 95 - len(buttons))
    for p in singles[:max_singles]:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        name_clean = str(p.get("name") or "").strip()
        stock_badge = "⚡ Unlimited" if (is_api and in_stock >= 999) else f"📦 {in_stock}"
        prefix = "" if (name_clean and ord(name_clean[0]) > 127) else "🛍️ "
        label = f"{prefix}{name_clean} • ${price:.2f} ({stock_badge})"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style="success"
            )
        ])

    buttons.append([
        InlineKeyboardButton(text="⬅️ Back to Menu", callback_data="nav_home", style="danger")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def brand_plans_keyboard(plans: list):
    """All live plans inside a selected brand (e.g. ChatGPT or Claude API) on 1 page."""
    buttons = []
    for p in plans[:95]:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        name_clean = str(p.get("name") or "").strip()
        stock_badge = "⚡ Unlimited" if (is_api and in_stock >= 999) else f"📦 {in_stock}"
        prefix = "" if (name_clean and ord(name_clean[0]) > 127) else "🛍️ "
        label = f"{prefix}{name_clean} • ${price:.2f} ({stock_badge})"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style="success"
            )
        ])

    buttons.append([
        InlineKeyboardButton(text="⬅️ Back to Shop", callback_data="nav_products", style="danger"),
        InlineKeyboardButton(text="🏠 Main Menu", callback_data="nav_home")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def products_keyboard(products: list, category_name: str = None, page: int = 0, per_page: int = 95, page_prefix: str = "shop_page_"):
    """Qamify-style direct in-stock product catalog (all products on 1 single page, real live stock)"""
    buttons = []
    total = len(products)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    page_items = products[page * per_page : (page + 1) * per_page]

    for p in page_items:
        in_stock = int(p.get("in_stock", 0))
        price = float(p.get("price", 0.0))
        is_api = p.get("fulfillment_type") == "API"
        name_clean = str(p.get("name") or "").strip()
        if in_stock > 0:
            stock_badge = "⚡ Unlimited" if (is_api and in_stock >= 999) else f"📦 {in_stock}"
            # Avoid double emoji if Qamify product already starts with an icon
            prefix = "" if (name_clean and ord(name_clean[0]) > 127) else "🛍️ "
            label = f"{prefix}{name_clean} • ${price:.2f} ({stock_badge})"
            btn_style = "success"
        else:
            label = f"❌ {name_clean} • ${price:.2f} (Out of Stock)"
            btn_style = "danger"
        buttons.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"prod_{p['id']}",
                style=btn_style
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
                copy_text=CopyTextButton(text=str(pay_id))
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
    """Keyboard for wallet deposit screen with Copy Binance ID button"""
    buttons = [
        [
            InlineKeyboardButton(
                text="📋 Copy Binance ID",
                copy_text=CopyTextButton(text=str(pay_id))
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
        buttons.append([
            InlineKeyboardButton(text="📋 Copy Binance ID", copy_text=CopyTextButton(text=str(pay_id)))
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
