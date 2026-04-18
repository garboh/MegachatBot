import logging
import asyncio
import html
import time
from datetime import date
from telegram import (
    Update, ReplyKeyboardMarkup, ReplyKeyboardRemove,
    InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
)
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler,
    ConversationHandler, CallbackQueryHandler, PreCheckoutQueryHandler, filters
)

from config import TOKEN, SUBSCRIPTION_LIMITS, SPOTLIGHT_CHANNEL_ID, SPOTLIGHT_COST, PRICES, XP_PRICES
from db import execute_query, get_user, add_xp, upgrade_tier, add_report, get_leaderboard
from texts import t

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

(LANG, AGE, GENDER, LOOKING_FOR, INTERESTS, BIO, SPOTLIGHT_TEXT, EDIT_BIO) = range(8)

# --- Rate Limiting ---
_rate_limits: dict = {}

def _is_rate_limited(user_id: int, cmd: str, seconds: int = 5) -> bool:
    key = (user_id, cmd)
    now = time.monotonic()
    if key in _rate_limits and now - _rate_limits[key] < seconds:
        return True
    _rate_limits[key] = now
    return False

# --- Matchmaking Helpers ---

def _looking_for_compatible(u1: dict, u2: dict) -> bool:
    """Returns True if both users' gender preferences are mutually compatible."""
    def wants(seeker, target):
        pref = (seeker.get('looking_for') or '').lower()
        gender = (target.get('gender') or '').lower()
        return pref in ('tutti', 'everyone', '') or pref == gender
    return wants(u1, u2) and wants(u2, u1)

def _interest_score(u1: dict, u2: dict) -> int:
    """Returns the number of shared interests between two users."""
    s1 = {x.strip().lower() for x in (u1.get('interests') or '').split(',') if x.strip()}
    s2 = {x.strip().lower() for x in (u2.get('interests') or '').split(',') if x.strip()}
    return len(s1 & s2)

# --- 1. UI & DASHBOARD ---

async def show_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        user_id = update.callback_query.from_user.id
        await update.callback_query.answer()
        message_func = update.callback_query.message.edit_text
    else:
        user_id = update.effective_user.id
        message_func = update.message.reply_text

    user = get_user(user_id)
    if not user:
        return

    lang = user['lang']
    flash_status = "ON 💣" if context.user_data.get('flash_mode', False) else "OFF"

    txt = t("dashboard", lang,
            name=update.effective_user.first_name,
            tier=user['tier'].upper(),
            lvl=user['level'],
            title=user['title'],
            xp=user['xp'])

    keyboard = [
        [InlineKeyboardButton(t("btn_search", lang), callback_data="cmd_search")],
        [InlineKeyboardButton(t("btn_spotlight", lang), callback_data="cmd_spotlight")],
        [InlineKeyboardButton(t("btn_shop", lang), callback_data="cmd_shop"),
         InlineKeyboardButton(t("btn_leaderboard", lang), callback_data="cmd_leaderboard")],
        [InlineKeyboardButton(t("btn_flash", lang, status=flash_status), callback_data="cmd_toggle_flash")],
        [InlineKeyboardButton(t("btn_profile", lang), callback_data="cmd_profile"),
         InlineKeyboardButton(t("btn_settings", lang), callback_data="cmd_settings")],
        [InlineKeyboardButton(t("btn_help", lang), callback_data="cmd_help")]
    ]

    await message_func(txt, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def show_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        user_id = update.callback_query.from_user.id
        await update.callback_query.answer()
        message_func = update.callback_query.message.edit_text
    else:
        user_id = update.effective_user.id
        message_func = update.message.reply_text

    user = get_user(user_id)
    lang = user['lang']

    keyboard = [
        [InlineKeyboardButton(t("btn_edit_bio", lang), callback_data="set_bio")],
        [InlineKeyboardButton("🌍 Switch Lang 🇮🇹/🇺🇸", callback_data="set_switch_lang")],
        [InlineKeyboardButton("🗑 Delete Account", callback_data="set_delete_ask")],
        [InlineKeyboardButton("🔙 Back", callback_data="menu_main")]
    ]
    await message_func("⚙️ <b>Settings</b>", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

# --- 2. SHOP & PAYMENTS ---

async def show_shop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        user_id = update.callback_query.from_user.id
        await update.callback_query.answer()
        message_func = update.callback_query.message.edit_text
    else:
        user_id = update.effective_user.id
        message_func = update.message.reply_text

    user = get_user(user_id)
    lang = user['lang']

    keyboard = [
        [InlineKeyboardButton(f"🚀 Premium ({PRICES['premium']} ⭐/mo)", callback_data="buy_premium")],
        [InlineKeyboardButton(f"🥇 Gold ({PRICES['gold']} ⭐/mo)", callback_data="buy_gold")],
        [InlineKeyboardButton(f"💎 Ultra ({PRICES['ultra']} ⭐/mo)", callback_data="buy_ultra")],
        [InlineKeyboardButton(f"✨ 500 XP ({XP_PRICES['small']['price']} ⭐)", callback_data="buyxp_small")],
        [InlineKeyboardButton(f"✨ 1500 XP ({XP_PRICES['medium']['price']} ⭐)", callback_data="buyxp_medium")],
        [InlineKeyboardButton(f"✨ 5000 XP ({XP_PRICES['large']['price']} ⭐)", callback_data="buyxp_large")],
        [InlineKeyboardButton("🔙 Back", callback_data="menu_main")]
    ]

    await message_func(t("shop_title", lang), reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def initiate_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = get_user(query.from_user.id)
    lang = user['lang']
    data = query.data

    if data.startswith("buyxp_"):
        size = data.split("_")[1]
        pack = XP_PRICES.get(size)
        if not pack:
            return
        price = pack['price']
        title = f"{pack['amount']} XP Pack"
        description = "Boost your level instantly!"
        payload = f"xp_{size}"
    elif data.startswith("buy_"):
        tier = data.split("_")[1]
        price = PRICES.get(tier, 100)
        title = t(f"pay_{tier}_title", lang)
        description = t(f"pay_{tier}_desc", lang) + " (30 Days)"
        payload = f"sub_{tier}"
    else:
        return

    await context.bot.send_invoice(
        chat_id=query.message.chat_id,
        title=title,
        description=description,
        payload=payload,
        provider_token="",  # Telegram Stars
        currency="XTR",
        prices=[LabeledPrice(title, price)],
        start_parameter="pay"
    )

async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.pre_checkout_query.answer(ok=True)

async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payment = update.message.successful_payment
    user_id = update.effective_user.id
    payload = payment.invoice_payload

    if payload.startswith("sub_"):
        new_tier = payload.split("_")[1]
        from datetime import timedelta
        end_date = date.today() + timedelta(days=30)
        upgrade_tier(user_id, new_tier, end_date)
        user = get_user(user_id)
        await update.message.reply_text(
            t("pay_success", user['lang'], tier=new_tier.upper()), parse_mode=ParseMode.HTML
        )
    elif payload.startswith("xp_"):
        size = payload.split("_")[1]
        amount = XP_PRICES[size]['amount']
        leveled_up, new_lvl, title = add_xp(user_id, amount)
        msg = f"✅ <b>+{amount} XP Added!</b>"
        if leveled_up:
            user = get_user(user_id)
            msg += "\n" + t("lvl_up", user['lang'], level=new_lvl, title=title)
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML)

# --- 3. REGISTRATION ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    args = context.args

    if args and args[0].startswith("connect_"):
        try:
            target_id = int(args[0].split("_")[1])
        except (ValueError, IndexError):
            await update.message.reply_text("❌ Invalid link.")
            return ConversationHandler.END

        if target_id == user_id:
            await update.message.reply_text("❌")
            return ConversationHandler.END

        target = get_user(target_id)
        if target and target['status'] == 'idle':
            execute_query(
                "UPDATE users SET status='chatting', partner_id=%s WHERE user_id=%s",
                (target_id, user_id), commit=True
            )
            execute_query(
                "UPDATE users SET status='chatting', partner_id=%s WHERE user_id=%s",
                (user_id, target_id), commit=True
            )
            await context.bot.send_message(user_id, "🔗 <b>Connected!</b>", parse_mode=ParseMode.HTML)
            await context.bot.send_message(target_id, "🔗 <b>Spotlight Match!</b>", parse_mode=ParseMode.HTML)
        else:
            await update.message.reply_text("⚠️ User is busy or unavailable.")
        return ConversationHandler.END

    user = get_user(user_id)
    if user and user['lang']:
        await show_dashboard(update, context)
        return ConversationHandler.END

    keyboard = [['🇮🇹 Italiano', '🇺🇸 English']]
    await update.message.reply_text(
        "👋 Choose language:", reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    )
    return LANG

async def reg_lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = "en" if "English" in update.message.text else "it"
    context.user_data['lang'] = lang
    await update.message.reply_text(t("ask_age", lang), reply_markup=ReplyKeyboardRemove())
    return AGE

async def reg_age(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        age = int(update.message.text.strip())
        if not (18 <= age <= 99):
            raise ValueError
        context.user_data['age'] = age
        lang = context.user_data['lang']
        btns = [[t("btn_m", lang), t("btn_f", lang)]]
        await update.message.reply_text(
            t("ask_gender", lang), reply_markup=ReplyKeyboardMarkup(btns, one_time_keyboard=True, resize_keyboard=True)
        )
        return GENDER
    except ValueError:
        await update.message.reply_text("⛔ Enter a valid age (18–99).")
        return AGE

async def reg_gender(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['gender'] = update.message.text
    lang = context.user_data['lang']
    btns = [[t("btn_m", lang), t("btn_f", lang), t("btn_all", lang)]]
    await update.message.reply_text(
        t("ask_looking", lang), reply_markup=ReplyKeyboardMarkup(btns, one_time_keyboard=True, resize_keyboard=True)
    )
    return LOOKING_FOR

async def reg_looking(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['looking'] = update.message.text
    lang = context.user_data['lang']
    await update.message.reply_text(t("ask_interests", lang), reply_markup=ReplyKeyboardRemove())
    return INTERESTS

async def reg_interests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['interests'] = update.message.text[:200]
    lang = context.user_data['lang']
    await update.message.reply_text(t("ask_bio", lang))
    return BIO

async def reg_bio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bio = update.message.text[:255]
    ud = context.user_data
    uid = update.effective_user.id
    username = update.effective_user.username

    sql = """
    INSERT INTO users (user_id, username, age, gender, looking_for, interests, bio, lang, status)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'idle')
    ON DUPLICATE KEY UPDATE
    age=%s, gender=%s, looking_for=%s, interests=%s, bio=%s, lang=%s
    """
    vals = (uid, username, ud['age'], ud['gender'], ud['looking'], ud['interests'], bio, ud['lang'],
            ud['age'], ud['gender'], ud['looking'], ud['interests'], bio, ud['lang'])
    execute_query(sql, vals, commit=True)

    await update.message.reply_text(t("reg_done", ud['lang']))
    await show_dashboard(update, context)
    return ConversationHandler.END

async def cancel_reg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ Cancelled.")
    return ConversationHandler.END

# --- 4. MATCHMAKING ---

async def enter_queue(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        user_id = update.callback_query.from_user.id
        message_func = update.callback_query.message.edit_text
    else:
        user_id = update.effective_user.id
        message_func = update.message.reply_text

    if _is_rate_limited(user_id, 'search', 3):
        if update.callback_query:
            await update.callback_query.answer()
        return

    user = get_user(user_id)
    if user['status'] == 'chatting':
        if update.callback_query:
            await update.callback_query.answer()
        return

    today = date.today()
    if user['last_match_date'] != today:
        execute_query(
            "UPDATE users SET daily_matches=0, last_match_date=%s WHERE user_id=%s",
            (today, user_id), commit=True
        )
        daily_matches = 0
    else:
        daily_matches = user['daily_matches']

    limit = SUBSCRIPTION_LIMITS.get(user['tier'], 5)
    if daily_matches >= limit:
        txt = t("limit", user['lang'])
        if update.callback_query:
            await update.callback_query.answer(txt, show_alert=True)
        else:
            await message_func(txt, parse_mode=ParseMode.HTML)
        return

    if update.callback_query:
        await update.callback_query.answer()

    execute_query(
        "UPDATE users SET status='waiting', last_active=NOW() WHERE user_id=%s",
        (user_id,), commit=True
    )
    await message_func(t("queue", user['lang']), parse_mode=ParseMode.HTML)

async def check_subscriptions_job(context: ContextTypes.DEFAULT_TYPE):
    from db import downgrade_expired_users
    downgrade_expired_users()

async def matchmaking_job(context: ContextTypes.DEFAULT_TYPE):
    waiters = execute_query(
        "SELECT * FROM users WHERE status='waiting' AND is_banned=FALSE ORDER BY last_active ASC",
        fetch=True
    )
    if not waiters or len(waiters) < 2:
        return

    processed_ids = set()
    for u1 in waiters:
        if u1['user_id'] in processed_ids:
            continue

        best_match = None
        best_score = -1

        for u2 in waiters:
            if u2['user_id'] == u1['user_id'] or u2['user_id'] in processed_ids:
                continue
            if u1['lang'] != u2['lang']:
                continue
            if not _looking_for_compatible(u1, u2):
                continue

            score = _interest_score(u1, u2)
            if score > best_score:
                best_score = score
                best_match = u2

        if best_match:
            u2 = best_match
            processed_ids.add(u1['user_id'])
            processed_ids.add(u2['user_id'])

            # Atomic update: only proceed if both users are still waiting
            r1 = execute_query(
                "UPDATE users SET status='chatting', partner_id=%s, daily_matches=daily_matches+1 "
                "WHERE user_id=%s AND status='waiting'",
                (u2['user_id'], u1['user_id']), commit=True, return_rowcount=True
            )
            r2 = execute_query(
                "UPDATE users SET status='chatting', partner_id=%s, daily_matches=daily_matches+1 "
                "WHERE user_id=%s AND status='waiting'",
                (u1['user_id'], u2['user_id']), commit=True, return_rowcount=True
            )

            if not r1 or not r2:
                # One user left the queue between read and update — roll back
                execute_query(
                    "UPDATE users SET status='waiting', partner_id=NULL WHERE user_id IN (%s, %s) AND status='chatting'",
                    (u1['user_id'], u2['user_id']), commit=True
                )
                continue

            common = list({x.strip().lower() for x in (u1.get('interests') or '').split(',') if x.strip()} &
                          {x.strip().lower() for x in (u2.get('interests') or '').split(',') if x.strip()})
            topic = f"Talk about: {common[0].title()}" if common else t("topic_def", u1['lang'])

            try:
                await context.bot.send_message(
                    u1['user_id'],
                    t("found", u1['lang'], gender=u2['gender'], age=u2['age'], title=u2['title'], topic=topic),
                    parse_mode=ParseMode.HTML
                )
                await context.bot.send_message(
                    u2['user_id'],
                    t("found", u2['lang'], gender=u1['gender'], age=u1['age'], title=u1['title'], topic=topic),
                    parse_mode=ParseMode.HTML
                )
            except Exception as e:
                logger.error(f"Matchmaking notify error: {e}")

# --- 5. CHAT RELAY ---

async def relay_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    user_id = update.effective_user.id
    user = get_user(user_id)

    if not user or user['status'] != 'chatting' or not user['partner_id']:
        return

    partner_id = user['partner_id']
    is_flash = context.user_data.get('flash_mode', False)

    try:
        action = ChatAction.TYPING
        if update.message.photo:
            action = ChatAction.UPLOAD_PHOTO
        elif update.message.voice:
            action = ChatAction.UPLOAD_VOICE
        elif update.message.video:
            action = ChatAction.UPLOAD_VIDEO
        elif update.message.video_note:
            action = ChatAction.UPLOAD_VIDEO_NOTE
        await context.bot.send_chat_action(chat_id=partner_id, action=action)
    except Exception:
        pass

    try:
        if is_flash and (update.message.photo or update.message.video):
            msg = None
            caption_text = t("flash_caption", user['lang'])

            if update.message.photo:
                msg = await context.bot.send_photo(
                    chat_id=partner_id,
                    photo=update.message.photo[-1].file_id,
                    caption=caption_text,
                    has_spoiler=True,
                    parse_mode=ParseMode.HTML
                )
            elif update.message.video:
                msg = await context.bot.send_video(
                    chat_id=partner_id,
                    video=update.message.video.file_id,
                    caption=caption_text,
                    has_spoiler=True,
                    parse_mode=ParseMode.HTML
                )

            if msg:
                context.job_queue.run_once(
                    delete_flash_msg, 15,
                    data={'chat_id': partner_id, 'msg_id': msg.message_id}
                )
                await update.message.reply_text(t("flash_sent", user['lang']), parse_mode=ParseMode.HTML)
                context.user_data['flash_mode'] = False
        else:
            await context.bot.copy_message(
                chat_id=partner_id,
                from_chat_id=user_id,
                message_id=update.message.message_id
            )
            leveled_up, new_lvl, new_title = add_xp(user_id, 2)
            if leveled_up:
                await update.message.reply_text(
                    t("lvl_up", user['lang'], level=new_lvl, title=new_title),
                    parse_mode=ParseMode.HTML
                )

    except Exception as e:
        error_msg = str(e)
        logger.error(f"Relay error: {error_msg}")

        if "Forbidden" in error_msg:
            await update.message.reply_text(t("chat_blocked", user['lang']))
            await stop_chat_logic(user_id, partner_id, context)
        elif "Bad Request" in error_msg:
            await update.message.reply_text("⚠️ Media not supported or too old.")

async def delete_flash_msg(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    try:
        await context.bot.delete_message(chat_id=job.data['chat_id'], message_id=job.data['msg_id'])
    except Exception:
        pass

async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)
    if not user:
        return

    if user['status'] == 'waiting':
        execute_query("UPDATE users SET status='idle' WHERE user_id=%s", (user_id,), commit=True)
        await show_dashboard(update, context)
        return

    if user['status'] == 'chatting' and user['partner_id']:
        await stop_chat_logic(user_id, user['partner_id'], context)
    else:
        await show_dashboard(update, context)

async def stop_chat_logic(user_id, partner_id, context):
    execute_query(
        "UPDATE users SET status='idle', partner_id=NULL WHERE user_id IN (%s, %s)",
        (user_id, partner_id), commit=True
    )

    user = get_user(user_id)
    partner = get_user(partner_id)
    user_lang = user['lang'] if user else 'en'
    partner_lang = partner['lang'] if partner else 'en'

    kb_for_user = InlineKeyboardMarkup([[
        InlineKeyboardButton("👍 (+XP)", callback_data=f"vote_up_{partner_id}"),
        InlineKeyboardButton("👎", callback_data=f"vote_dn_{partner_id}")
    ]])
    kb_for_partner = InlineKeyboardMarkup([[
        InlineKeyboardButton("👍 (+XP)", callback_data=f"vote_up_{user_id}"),
        InlineKeyboardButton("👎", callback_data=f"vote_dn_{user_id}")
    ]])

    try:
        await context.bot.send_message(user_id, t("chat_end", user_lang), reply_markup=kb_for_user)
    except Exception:
        pass
    try:
        await context.bot.send_message(partner_id, t("chat_end", partner_lang), reply_markup=kb_for_partner)
    except Exception:
        pass

# --- 6. SPOTLIGHT ---

async def start_spotlight(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = get_user(query.from_user.id)

    if user['xp'] < SPOTLIGHT_COST:
        await query.answer(t("spot_poor", user['lang'], cost=SPOTLIGHT_COST), show_alert=True)
        return ConversationHandler.END

    await query.answer()
    await query.message.reply_text(t("spot_intro", user['lang'], cost=SPOTLIGHT_COST), parse_mode=ParseMode.HTML)
    await query.message.reply_text(t("spot_ask", user['lang']), parse_mode=ParseMode.HTML)
    return SPOTLIGHT_TEXT

async def post_spotlight(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Sanitize and limit user-submitted text before embedding in HTML
    text = html.escape(update.message.text[:200])
    user = get_user(update.effective_user.id)

    # Double-check XP (race condition guard)
    if user['xp'] < SPOTLIGHT_COST:
        await update.message.reply_text(t("spot_poor", user['lang'], cost=SPOTLIGHT_COST), parse_mode=ParseMode.HTML)
        await show_dashboard(update, context)
        return ConversationHandler.END

    deep_link = f"https://t.me/{context.bot.username}?start=connect_{user['user_id']}"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("💬 Chat Now", url=deep_link)]])
    gender_safe = html.escape(str(user['gender'] or ''))
    title_safe = html.escape(str(user['title'] or ''))

    try:
        await context.bot.send_message(
            chat_id=SPOTLIGHT_CHANNEL_ID,
            text=f"📢 <b>SPOTLIGHT</b>\n\n👤 {gender_safe}, {user['age']} — {title_safe}\n💬 \"{text}\"",
            reply_markup=kb,
            parse_mode=ParseMode.HTML
        )
        # Deduct XP only after successful post
        execute_query(
            "UPDATE users SET xp = xp - %s WHERE user_id=%s AND xp >= %s",
            (SPOTLIGHT_COST, user['user_id'], SPOTLIGHT_COST), commit=True
        )
        await update.message.reply_text(t("spot_ok", user['lang']), parse_mode=ParseMode.HTML)
    except Exception as e:
        logger.error(f"Spotlight post error: {e}")
        await update.message.reply_text(t("spot_error", user['lang']), parse_mode=ParseMode.HTML)

    await show_dashboard(update, context)
    return ConversationHandler.END

# --- 7. NEW COMMANDS ---

async def profile_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        user_id = update.callback_query.from_user.id
        await update.callback_query.answer()
        send = update.callback_query.message.edit_text
    else:
        user_id = update.effective_user.id
        send = update.message.reply_text

    user = get_user(user_id)
    if not user:
        return

    lang = user['lang']
    text = t("profile", lang,
             age=user['age'], gender=user['gender'],
             tier=user['tier'].upper(), level=user['level'],
             title=user['title'], xp=user['xp'],
             karma=user['karma'], likes=user['likes_received'],
             dislikes=user['dislikes_received'],
             daily=user['daily_matches'])

    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="menu_main")]])
    await send(text, reply_markup=kb, parse_mode=ParseMode.HTML)

async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)
    if not user:
        return

    lang = user['lang']
    if user['status'] != 'chatting' or not user['partner_id']:
        await update.message.reply_text(t("report_no_chat", lang))
        return

    reason = html.escape((' '.join(context.args) if context.args else 'No reason')[:200])
    add_report(user_id, int(user['partner_id']), reason)
    await update.message.reply_text(t("report_ok", lang))

async def next_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)
    if not user:
        return

    if user['status'] == 'chatting' and user['partner_id']:
        await stop_chat_logic(user_id, user['partner_id'], context)

    await enter_queue(update, context)

async def leaderboard_command(update: Update, _context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        user_id = update.callback_query.from_user.id
        await update.callback_query.answer()
        send = update.callback_query.message.edit_text
    else:
        user_id = update.effective_user.id
        send = update.message.reply_text

    user = get_user(user_id)
    lang = user['lang'] if user else 'en'

    top = get_leaderboard(5)
    if not top:
        await send("🏆 No data yet.")
        return

    entries = []
    for i, u in enumerate(top, 1):
        name = f"@{u['username']}" if u['username'] else f"User#{u['user_id'] % 10000}"
        entries.append(f"{i}. {html.escape(name)} — Lv.{u['level']} <b>{html.escape(str(u['title']))}</b> ({u['xp']} XP)")

    text = t("leaderboard", lang, entries="\n".join(entries))
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="menu_main")]])
    await send(text, reply_markup=kb, parse_mode=ParseMode.HTML)

# --- 8. MISC HANDLERS ---

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
        user = get_user(update.callback_query.from_user.id)
        lang = user['lang'] if user else 'en'
        await update.callback_query.message.edit_text(
            t("help_message", lang), parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="menu_main")]])
        )
    else:
        user = get_user(update.effective_user.id)
        lang = user['lang'] if user else 'en'
        await update.message.reply_text(t("help_message", lang), parse_mode=ParseMode.HTML)

async def info_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
        user = get_user(update.callback_query.from_user.id)
        lang = user['lang'] if user else 'en'
        await update.callback_query.message.edit_text(
            t("info_message", lang), parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="menu_main")]])
        )
    else:
        user = get_user(update.effective_user.id)
        lang = user['lang'] if user else 'en'
        await update.message.reply_text(t("info_message", lang), parse_mode=ParseMode.HTML)

async def ask_edit_bio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text("✍️ Write your new bio:")
    return EDIT_BIO

async def save_new_bio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    new_bio = update.message.text[:255]
    execute_query("UPDATE users SET bio=%s WHERE user_id=%s", (new_bio, update.effective_user.id), commit=True)
    await update.message.reply_text("✅ Bio updated!")
    await show_dashboard(update, context)
    return ConversationHandler.END

# --- 9. CALLBACK ROUTER ---

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    user_id = query.from_user.id

    if data == "cmd_search":
        await enter_queue(update, context)
    elif data == "cmd_toggle_flash":
        curr = context.user_data.get('flash_mode', False)
        context.user_data['flash_mode'] = not curr
        await show_dashboard(update, context)
    elif data == "cmd_settings":
        await show_settings(update, context)
    elif data == "cmd_help":
        await help_command(update, context)
    elif data == "cmd_profile":
        await profile_command(update, context)
    elif data == "cmd_leaderboard":
        await leaderboard_command(update, context)
    elif data == "menu_main":
        await show_dashboard(update, context)
    elif data == "cmd_shop":
        await show_shop(update, context)
    elif data.startswith("buy"):
        await initiate_payment(update, context)
    elif data == "set_switch_lang":
        user = get_user(user_id)
        new_lang = "en" if user['lang'] == "it" else "it"
        execute_query("UPDATE users SET lang=%s WHERE user_id=%s", (new_lang, user_id), commit=True)
        await show_settings(update, context)
    elif data == "set_delete_ask":
        await query.answer()
        kb = [
            [InlineKeyboardButton("✅ CONFIRM", callback_data="set_delete_confirm")],
            [InlineKeyboardButton("🔙 Cancel", callback_data="cmd_settings")]
        ]
        await query.message.edit_text(
            "⚠️ <b>Are you sure? This cannot be undone.</b>",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML
        )
    elif data == "set_delete_confirm":
        await query.answer()
        execute_query("DELETE FROM users WHERE user_id=%s", (user_id,), commit=True)
        await query.message.edit_text("🗑 Account deleted. Bye!")
    elif data.startswith("vote_"):
        await query.answer()
        parts = data.split("_")
        try:
            action = parts[1]
            target_id = int(parts[2])
        except (ValueError, IndexError):
            return

        if action == "up":
            leveled_up, new_lvl, new_title = add_xp(target_id, 50)
            execute_query(
                "UPDATE users SET likes_received = likes_received + 1 WHERE user_id=%s",
                (target_id,), commit=True
            )
            await query.edit_message_text("👍 Like sent!")
            target = get_user(target_id)
            if target:
                notif = t("upvoted_you", target['lang'])
                if leveled_up:
                    notif = t("lvl_up", target['lang'], level=new_lvl, title=new_title) + "\n" + notif
                try:
                    await context.bot.send_message(target_id, notif, parse_mode=ParseMode.HTML)
                except Exception:
                    pass
        else:
            execute_query(
                "UPDATE users SET dislikes_received = dislikes_received + 1 WHERE user_id=%s",
                (target_id,), commit=True
            )
            await query.edit_message_text("👎 Dislike recorded.")

# --- 10. MAIN ---

if __name__ == '__main__':
    app = ApplicationBuilder().token(TOKEN).build()

    reg_handler = ConversationHandler(
        entry_points=[CommandHandler('start', start)],
        states={
            LANG:       [MessageHandler(filters.TEXT & ~filters.COMMAND, reg_lang)],
            AGE:        [MessageHandler(filters.TEXT & ~filters.COMMAND, reg_age)],
            GENDER:     [MessageHandler(filters.TEXT & ~filters.COMMAND, reg_gender)],
            LOOKING_FOR:[MessageHandler(filters.TEXT & ~filters.COMMAND, reg_looking)],
            INTERESTS:  [MessageHandler(filters.TEXT & ~filters.COMMAND, reg_interests)],
            BIO:        [MessageHandler(filters.TEXT & ~filters.COMMAND, reg_bio)],
        },
        fallbacks=[CommandHandler('cancel', cancel_reg)],
        per_message=False
    )

    spotlight_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(start_spotlight, pattern="^cmd_spotlight$")],
        states={SPOTLIGHT_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, post_spotlight)]},
        fallbacks=[CommandHandler('cancel', start)],
        per_message=False
    )

    bio_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(ask_edit_bio, pattern="^set_bio$")],
        states={EDIT_BIO: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_new_bio)]},
        fallbacks=[CommandHandler('cancel', start)],
        per_message=False
    )

    app.add_handler(reg_handler)
    app.add_handler(spotlight_handler)
    app.add_handler(bio_handler)

    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))

    app.add_handler(CommandHandler('stop',        stop_command))
    app.add_handler(CommandHandler('next',        next_command))
    app.add_handler(CommandHandler('menu',        show_dashboard))
    app.add_handler(CommandHandler('shop',        show_shop))
    app.add_handler(CommandHandler('settings',    show_settings))
    app.add_handler(CommandHandler('search',      enter_queue))
    app.add_handler(CommandHandler('profile',     profile_command))
    app.add_handler(CommandHandler('report',      report_command))
    app.add_handler(CommandHandler('leaderboard', leaderboard_command))
    app.add_handler(CommandHandler('help',        help_command))
    app.add_handler(CommandHandler('info',        info_command))

    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, relay_message))

    if app.job_queue:
        app.job_queue.run_repeating(matchmaking_job, interval=10, first=5)
        app.job_queue.run_repeating(check_subscriptions_job, interval=86400, first=60)
    else:
        logger.error("JobQueue missing. Run: pip install python-telegram-bot[job-queue]")

    print("MegaChat v2.1 is running...")
    app.run_polling()
