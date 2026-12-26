# بوت إشارات: يرسل الإشارة فقط، وأنت تنفذ الصفقة بيدك.
# التثبيت:  pip install "python-telegram-bot[job-queue]" httpx
import os
from datetime import datetime, timezone

import httpx
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "ضع_توكن_البوت_هنا")
API_KEY = os.getenv("TWELVE_KEY", "ضع_مفتاح_twelvedata_هنا")
PAIRS = ["EUR/USD", "GBP/USD", "USD/JPY"]
EXPIRY_MIN = 5
stats = {"win": 0, "loss": 0, "draw": 0}  # تتصفر عند إعادة التشغيل


async def api(path, **params):
    params["apikey"] = API_KEY
    async with httpx.AsyncClient(timeout=15) as client:
        data = (await client.get(f"https://api.twelvedata.com/{path}", params=params)).json()
    if data.get("status") == "error":
        raise RuntimeError(data.get("message", "خطأ من مزود البيانات"))
    return data


def ema(values, n):
    k, out = 2 / (n + 1), [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(values, n=14):
    diffs = [b - a for a, b in zip(values, values[1:])]
    gain = sum(max(d, 0) for d in diffs[:n]) / n
    loss = sum(max(-d, 0) for d in diffs[:n]) / n
    for d in diffs[n:]:
        gain = (gain * (n - 1) + max(d, 0)) / n
        loss = (loss * (n - 1) + max(-d, 0)) / n
    return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)


async def analyze(pair):
    data = await api("time_series", symbol=pair, interval="5min", outputsize=100, timezone="UTC")
    candles = data["values"][::-1]  # من الأقدم للأحدث
    last = datetime.fromisoformat(candles[-1]["datetime"]).replace(tzinfo=timezone.utc)
    if (datetime.now(timezone.utc) - last).total_seconds() > 900:
        return "CLOSED", None
    closes = [float(c["close"]) for c in candles[:-1]]  # الشموع المغلقة فقط
    fast, slow, r = ema(closes, 9)[-1], ema(closes, 21)[-1], rsi(closes)
    if fast > slow and 50 < r < 70:
        return "CALL", r
    if fast < slow and 30 < r < 50:
        return "PUT", r
    return "WAIT", r


async def price(pair):
    return float((await api("price", symbol=pair))["price"])


async def check_result(context: ContextTypes.DEFAULT_TYPE):
    pair, side, entry = context.job.data
    try:
        end = await price(pair)
    except Exception as e:
        await context.bot.send_message(context.job.chat_id, f"تعذر فحص النتيجة: {type(e).__name__}")
        return
    if end == entry:
        key, text = "draw", "تعادل ➖"
    elif (end > entry) == (side == "CALL"):
        key, text = "win", "رابحة ✅"
    else:
        key, text = "loss", "خاسرة ❌"
    stats[key] += 1
    await context.bot.send_message(context.job.chat_id, f"{pair}: {text}\nدخول {entry} | خروج {end}")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً!\n/signal EUR/USD  لطلب إشارة\n/stats  لعرض النتائج\nالأزواج: " + "، ".join(PAIRS)
    )


async def signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pair = context.args[0].upper() if context.args else PAIRS[0]
    if pair not in PAIRS:
        await update.message.reply_text("الأزواج المتاحة: " + "، ".join(PAIRS))
        return
    try:
        side, r = await analyze(pair)
        if side == "CLOSED":
            await update.message.reply_text("السوق مغلق أو البيانات قديمة.")
            return
        if side == "WAIT":
            await update.message.reply_text(f"{pair}: لا توجد إشارة، انتظر. (RSI={r:.0f})")
            return
        entry = await price(pair)
    except Exception as e:
        # لا نعرض نص الخطأ كاملاً حتى لا يظهر المفتاح
        await update.message.reply_text(f"تعذر جلب البيانات: {type(e).__name__}")
        return
    arrow = "شراء ⬆️" if side == "CALL" else "بيع ⬇️"
    await update.message.reply_text(
        f"{pair}: {arrow}\nالمدة: {EXPIRY_MIN} دقائق\nالسعر: {entry}\nRSI: {r:.0f}"
    )
    context.job_queue.run_once(
        check_result, EXPIRY_MIN * 60, data=(pair, side, entry), chat_id=update.effective_chat.id
    )


async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    total = stats["win"] + stats["loss"]
    rate = f"{stats['win'] / total:.1%}" if total else "لا يوجد بعد"
    await update.message.reply_text(
        f"رابحة: {stats['win']}\nخاسرة: {stats['loss']}\nتعادل: {stats['draw']}\nنسبة الربح: {rate}"
    )


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("signal", signal))
    app.add_handler(CommandHandler("stats", show_stats))
    app.run_polling()


if __name__ == "__main__":
    main()
