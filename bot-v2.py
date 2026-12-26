import os
import time
import urllib.parse
import urllib.request
import json
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "9137961437:AAHzI81MxGBs0M-tL_gQe9XxdoYL-Hmof4g")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "8941720769")
TD_API_KEY = os.getenv("TWELVEDATA_API_KEY", "f6402cdd9ebf4499abff5525aac020fe")

SYMBOL = os.getenv("SYMBOL", "XAU/USD")
INTERVAL = os.getenv("INTERVAL", "5min")
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "180"))
ENFORCE_SESSION = os.getenv("ENFORCE_SESSION", "0") == "1"  # 0 = 24/7 scan

PKT = timezone(timedelta(hours=5))
last_signal_key = ""
last_signal_ts = 0.0
MIN_GAP_SECONDS = 3600  # کم از کم 1 گھنٹے کا وقفہ


def http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "ShehrozForexBot/2.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_telegram(text: str) -> None:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "disable_notification": "false",
    }).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def fetch_candles() -> list:
    q = urllib.parse.urlencode({
        "symbol": SYMBOL,
        "interval": INTERVAL,
        "outputsize": "60",
        "apikey": TD_API_KEY,
    })
    data = http_get_json(f"https://api.twelvedata.com/time_series?{q}")
    if data.get("status") == "error":
        raise RuntimeError(data.get("message", "Twelve Data error"))
    vals = list(reversed(data.get("values", [])))
    return [
        {
            "open": float(v["open"]),
            "high": float(v["high"]),
            "low": float(v["low"]),
            "close": float(v["close"]),
            "vol": float(v.get("volume") or 100.0),
        }
        for v in vals
    ]


def evaluate_strict_setup(candles: list):
    if len(candles) < 30:
        return None
    n = len(candles)
    last, prev, c0 = candles[-1], candles[-2], candles[-3]
    win = candles[-25:-1]
    sh = max(x["high"] for x in win)
    slw = min(x["low"] for x in win)
    mid = (sh + slw) / 2.0

    sweep_dn = last["low"] < slw and last["close"] > slw
    sweep_up = last["high"] > sh and last["close"] < sh
    brk_up = last["close"] > sh and prev["close"] <= sh
    brk_dn = last["close"] < slw and prev["close"] >= slw

    bull_ob = bear_ob = None
    for i in range(n - 2, max(1, n - 15), -1):
        if not bull_ob and candles[i]["close"] < candles[i]["open"] and candles[i + 1]["close"] > candles[i + 1]["open"]:
            bull_ob = {"low": candles[i]["low"], "high": candles[i]["high"], "failed": last["close"] < candles[i]["low"]}
        if not bear_ob and candles[i]["close"] > candles[i]["open"] and candles[i + 1]["close"] < candles[i + 1]["open"]:
            bear_ob = {"low": candles[i]["low"], "high": candles[i]["high"], "failed": last["close"] > candles[i]["high"]}

    fvg_bull = last["low"] > c0["high"]
    fvg_bear = last["high"] < c0["low"]
    delta = sum(((x["close"] - x["open"]) / max(0.01, x["high"] - x["low"])) * x["vol"] for x in candles[-6:])

    bull_pts = (
        int(brk_up)
        + int(sweep_dn)
        + int(bool(bull_ob and not bull_ob["failed"]))
        + int(fvg_bull)
        + int(last["close"] < mid)
        + int(delta > 40)
    )
    bear_pts = (
        int(brk_dn)
        + int(sweep_up)
        + int(bool(bear_ob and not bear_ob["failed"]))
        + int(fvg_bear)
        + int(last["close"] > mid)
        + int(delta < -40)
    )

    entry = last["close"]
    if bull_pts >= 5 and bull_ob and not bull_ob["failed"]:
        sl = bull_ob["low"]
        dist = abs(entry - sl)
        if dist > 0:
            return {"side": "BUY", "entry": entry, "sl": sl, "tp": entry + dist * 2.0, "rr": 2.0, "pts": bull_pts}
    if bear_pts >= 5 and bear_ob and not bear_ob["failed"]:
        sl = bear_ob["high"]
        dist = abs(sl - entry)
        if dist > 0:
            return {"side": "SELL", "entry": entry, "sl": sl, "tp": entry - dist * 2.0, "rr": 2.0, "pts": bear_pts}
    return None


def main():
    global last_signal_key, last_signal_ts
    print(f"24/7 Bot started for {SYMBOL} ({INTERVAL})")
    try:
        send_telegram(f"✅ ShehrozForexBot 24/7 آن ہو گیا ہے ({SYMBOL} {INTERVAL}، سخت فلٹر 5/6)۔")
    except Exception as e:
        print("Startup msg error:", e)

    while True:
        try:
            candles = fetch_candles()
            sig = evaluate_strict_setup(candles)
            now_ts = time.time()
            if sig and (now_ts - last_signal_ts) >= MIN_GAP_SECONDS:
                key = f"{sig['side']}|{sig['entry']:.2f}|{sig['sl']:.2f}|{sig['tp']:.2f}"
                if key != last_signal_key:
                    last_signal_key = key
                    last_signal_ts = now_ts
                    msg = (
                        f"🔥 Mughal Brand Trader (24/7) — {sig['side']} ({sig['pts']}/6)\n"
                        f"Pair: {SYMBOL} ({INTERVAL})\n"
                        f"Entry: {sig['entry']:.2f}\n"
                        f"SL: {sig['sl']:.2f}\n"
                        f"TP: {sig['tp']:.2f} (1:{sig['rr']:.1f})\n"
                        f"Time PKT: {datetime.now(PKT).strftime('%Y-%m-%d %H:%M')}"
                    )
                    send_telegram(msg)
                    print("Sent:", key)
        except Exception as e:
            print("Loop error:", e)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
