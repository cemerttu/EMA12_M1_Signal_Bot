#!/usr/bin/env python3
"""
EMA 6 BINARY-STYLE PAPER BOT
Three comparison modes: NORMAL, REVERSED, BROKEN.

PAPER TRADING ONLY:
- Does not connect to EO Broker.
- Does not place real orders.
- Uses public EUR/USD market data.
- Records simulated results to CSV.

Install:
    pip install requests

Run:
    python ema6_three_mode_paper_bot.py
    python ema6_three_mode_paper_bot.py --mode all
    python ema6_three_mode_paper_bot.py --mode normal --max-trades 20
    python ema6_three_mode_paper_bot.py --mode reversed
    python ema6_three_mode_paper_bot.py --mode broken

Press Ctrl+C to stop.
"""

import argparse
import calendar
import csv
import os
import time
from datetime import datetime

import requests


# ============================================================
# CONFIGURATION
# ============================================================

SYMBOL = "EURUSD"
EMA_PERIOD = 6
TRADE_DURATION_SEC = 15

STAKE = 10.00
PAYOUT_PERCENT = 70.0
STARTING_BALANCE = 1000.00

POLL_SECONDS = 1.0
MAX_BARS = 240
WARMUP_CANDLES = 30

# Public data sources. Twelve Data's "demo" key may have limits or
# may not return EUR/USD for every request. If unavailable, the bot
# builds its candle history from the live Swissquote quote feed.
TWELVEDATA_URL = "https://api.twelvedata.com/time_series"
TWELVEDATA_SYMBOL = "EUR/USD"
TWELVEDATA_APIKEY = "demo"

SWISSQUOTE_URL = (
    "https://forex-data-feed.swissquote.com/"
    "public-quotes/bboquotes/instrument/EUR/USD"
)
SPREAD_PROFILE = "standard"

DEFAULT_CSV_FILE = "ema6_three_mode_results2027.csv"

# Deliberately broken-mode settings
BROKEN_EMA_ALPHA = 1.0 / EMA_PERIOD
BROKEN_SKIP_BARS = 2
BROKEN_LAG_BARS = 6

# Anti-momentum spike-fader threshold for broken mode (price units)
BROKEN_SPIKE_MIN_MOVE = 0.00015

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 EMA6-Paper-Testing-Bot/1.0"
}

CSV_COLUMNS = [
    "Mode",
    "Trade_Number",
    "Entry_Time",
    "Expiry_Time",
    "Symbol",
    "Direction",
    "Entry_Price",
    "Expiry_Price",
    "Duration_Seconds",
    "EMA_Value",
    "Stake",
    "Payout_Percent",
    "Result",
    "Profit_Loss",
    "Balance",
]


# ============================================================
# CSV
# ============================================================

def initialize_csv(filename):
    if not os.path.exists(filename) or os.path.getsize(filename) == 0:
        with open(filename, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writeheader()
    print("CSV file:", os.path.abspath(filename))


def save_trade(filename, record):
    with open(filename, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writerow(record)
        f.flush()


# ============================================================
# CANDLE SERIES
# ============================================================

class CandleSeries:
    """Build M1 candles from timestamped live bid quotes."""

    def __init__(self):
        self.closed = []
        self.current = None

    @staticmethod
    def minute_start(epoch_seconds):
        return int(epoch_seconds // 60) * 60

    def add_closed_bar(self, t, o, h, low, c):
        self.closed.append({
            "t": int(t),
            "o": float(o),
            "h": float(h),
            "l": float(low),
            "c": float(c),
        })
        if len(self.closed) > MAX_BARS:
            self.closed.pop(0)

    def update_with_price(self, price, quote_epoch):
        minute = self.minute_start(quote_epoch)
        price = float(price)

        if self.current is None:
            self.current = {
                "t": minute, "o": price, "h": price,
                "l": price, "c": price
            }
            return

        if minute > self.current["t"]:
            old = self.current
            self.add_closed_bar(
                old["t"], old["o"], old["h"], old["l"], old["c"]
            )
            self.current = {
                "t": minute, "o": price, "h": price,
                "l": price, "c": price
            }
        elif minute == self.current["t"]:
            self.current["h"] = max(self.current["h"], price)
            self.current["l"] = min(self.current["l"], price)
            self.current["c"] = price

    def load_historical_bars(self, bars):
        for bar in bars:
            self.add_closed_bar(
                bar["t"], bar["o"], bar["h"], bar["l"], bar["c"]
            )

    def closes(self):
        values = [bar["c"] for bar in self.closed]
        if self.current is not None:
            values.append(self.current["c"])
        return values


# ============================================================
# EMA CALCULATIONS
# ============================================================

def ema_last(closes, period):
    """Standard EMA, equivalent to pandas ewm(span=period, adjust=False)."""
    if not closes:
        return None

    alpha = 2.0 / (period + 1.0)
    value = float(closes[0])

    for price in closes[1:]:
        value = alpha * float(price) + (1.0 - alpha) * value

    return value


def broken_ema(closes):
    """
    Deliberately flawed EMA for a controlled test:
    1. Uses alpha=1/period instead of 2/(period+1).
    2. Samples only every second close.
    3. Returns an EMA value lagged by six sampled values when possible.
    """
    sampled = closes[::BROKEN_SKIP_BARS]

    if len(sampled) < 3:
        return None

    value = float(sampled[0])
    ema_values = []

    for price in sampled[1:]:
        value = (
            BROKEN_EMA_ALPHA * float(price)
            + (1.0 - BROKEN_EMA_ALPHA) * value
        )
        ema_values.append(value)

    if not ema_values:
        return None

    if len(ema_values) > BROKEN_LAG_BARS:
        return ema_values[-1 - BROKEN_LAG_BARS]

    return ema_values[-1]


def get_signal(mode, bid, closes):
    """
    Return (side, ema_value).

    NORMAL:   BUY above EMA; SELL below EMA.
    REVERSED: SELL above EMA; BUY below EMA.
    BROKEN:   Anti-momentum spike-fader: fades a strong 1-minute move
              only when price is also on the expected side of the EMA.
    """
    if mode == "broken":
        ema_value = broken_ema(closes[-30:])
    else:
        ema_value = ema_last(closes[-30:], EMA_PERIOD)

    if ema_value is None:
        return None, None

    above = bid > ema_value
    below = bid < ema_value

    if mode == "normal":
        if above:
            return "BUY", ema_value
        if below:
            return "SELL", ema_value

    elif mode == "reversed":
        if above:
            return "SELL", ema_value
        if below:
            return "BUY", ema_value

    elif mode == "broken":
        if len(closes) < 2:
            return None, ema_value
        last_move = closes[-1] - closes[-2]
        if above and last_move > BROKEN_SPIKE_MIN_MOVE:
            return "SELL", ema_value
        if below and last_move < -BROKEN_SPIKE_MIN_MOVE:
            return "BUY", ema_value

    return None, ema_value


# ============================================================
# PUBLIC MARKET DATA
# ============================================================

class PublicFeed:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(HTTP_HEADERS)

    def get_recent_candles(self, outputsize=WARMUP_CANDLES):
        params = {
            "symbol": TWELVEDATA_SYMBOL,
            "interval": "1min",
            "outputsize": outputsize,
            "apikey": TWELVEDATA_APIKEY,
            "timezone": "UTC",
            "order": "ASC",
        }

        try:
            response = self.session.get(
                TWELVEDATA_URL, params=params, timeout=15
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as error:
            print("Historical candle request failed:", error)
            return []

        if not isinstance(payload, dict) or payload.get("status") != "ok":
            message = (
                payload.get("message", payload)
                if isinstance(payload, dict) else payload
            )
            print("Historical candles unavailable:", message)
            return []

        bars = []
        for row in payload.get("values", []):
            try:
                stamp = datetime.strptime(
                    row["datetime"], "%Y-%m-%d %H:%M:%S"
                )
                epoch = calendar.timegm(stamp.timetuple())
                bars.append({
                    "t": epoch,
                    "o": float(row["open"]),
                    "h": float(row["high"]),
                    "l": float(row["low"]),
                    "c": float(row["close"]),
                })
            except (KeyError, TypeError, ValueError):
                continue

        return bars

    def get_tick(self):
        """Return bid, ask, timestamp in seconds, or None."""
        try:
            response = self.session.get(SWISSQUOTE_URL, timeout=8)
            response.raise_for_status()
            payload = response.json()
        except Exception:
            return None

        if not isinstance(payload, list):
            return None

        for entry in payload:
            for quote in entry.get("spreadProfilePrices", []):
                if quote.get("spreadProfile") == SPREAD_PROFILE:
                    try:
                        quote_ms = entry.get("ts") or (time.time() * 1000)
                        return (
                            float(quote["bid"]),
                            float(quote["ask"]),
                            float(quote_ms) / 1000.0,
                        )
                    except (KeyError, TypeError, ValueError):
                        continue

        return None


# ============================================================
# PAPER TRADE RESULT
# ============================================================

def calculate_result(side, entry_price, expiry_price):
    if side == "BUY":
        if expiry_price > entry_price:
            return "WIN"
        if expiry_price < entry_price:
            return "LOSS"
        return "BREAKEVEN"

    if side == "SELL":
        if expiry_price < entry_price:
            return "WIN"
        if expiry_price > entry_price:
            return "LOSS"
        return "BREAKEVEN"

    raise ValueError("Unknown trade side: " + str(side))


def open_paper_trade(side, bid, ask, ema_value):
    # Simulate buying at ask and selling at bid.
    entry_price = ask if side == "BUY" else bid
    return {
        "side": side,
        "entry_price": entry_price,
        "ema_value": ema_value,
        "open_monotonic": time.monotonic(),
        "entry_datetime": datetime.now(),
    }


# ============================================================
# ONE MODE RUNNER
# ============================================================

def run_mode(mode, csv_file, max_trades=0):
    feed = PublicFeed()
    series = CandleSeries()

    print("\n" + "=" * 58)
    print("STARTING", mode.upper(), "MODE")
    print("=" * 58)
    print("Symbol:", SYMBOL)
    print("Timeframe: M1")
    print("EMA period:", EMA_PERIOD)
    print("Duration:", TRADE_DURATION_SEC, "seconds")
    print("Virtual stake: $", f"{STAKE:.2f}")
    print("Payout:", f"{PAYOUT_PERCENT:.1f}%")
    print("Starting virtual balance: $", f"{STARTING_BALANCE:.2f}")
    print("Real orders: DISABLED")
    print("Take profit / stop loss: DISABLED")
    print("Exit: EXPIRY ONLY")

    warmup = feed.get_recent_candles(WARMUP_CANDLES)

    # Keep the latest historical candle out because it may still be forming.
    if len(warmup) > 1:
        series.load_historical_bars(warmup[:-1])

    print("Loaded closed historical candles:", len(series.closed))
    if not series.closed:
        print(
            "No historical warm-up available. Building M1 candles from "
            "live quotes; signals will wait until enough candles exist."
        )

    balance = STARTING_BALANCE
    active_trade = None
    trade_count = wins = losses = breakevens = 0
    failed_quotes = 0
    last_wait_print = 0.0
    last_progress_print = 0.0

    try:
        while True:
            if max_trades and trade_count >= max_trades:
                print(f"\nReached {max_trades} closed trades.")
                break

            tick = feed.get_tick()
            if tick is None:
                failed_quotes += 1
                if failed_quotes in (1, 5, 20) or failed_quotes % 50 == 0:
                    print("Live quote unavailable; retrying...")
                time.sleep(POLL_SECONDS)
                continue

            failed_quotes = 0
            bid, ask, quote_epoch = tick
            now_mono = time.monotonic()

            # Build the live M1 candle using bid quotes.
            series.update_with_price(bid, quote_epoch)

            # Check whether the open paper trade has reached expiry.
            if active_trade is not None:
                elapsed = now_mono - active_trade["open_monotonic"]
                remaining = max(0.0, TRADE_DURATION_SEC - elapsed)

                if elapsed >= TRADE_DURATION_SEC:
                    # A BUY closes at bid; a SELL closes at ask.
                    expiry_price = bid if active_trade["side"] == "BUY" else ask
                    expiry_time = datetime.now()

                    result = calculate_result(
                        active_trade["side"],
                        active_trade["entry_price"],
                        expiry_price,
                    )

                    if result == "WIN":
                        profit_loss = STAKE * (PAYOUT_PERCENT / 100.0)
                        balance += profit_loss
                        wins += 1
                    elif result == "LOSS":
                        profit_loss = -STAKE
                        balance += profit_loss
                        losses += 1
                    else:
                        profit_loss = 0.0
                        breakevens += 1

                    trade_count += 1

                    record = {
                        "Mode": mode.upper(),
                        "Trade_Number": trade_count,
                        "Entry_Time": active_trade["entry_datetime"].strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        "Expiry_Time": expiry_time.strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        "Symbol": SYMBOL,
                        "Direction": active_trade["side"],
                        "Entry_Price": f"{active_trade['entry_price']:.5f}",
                        "Expiry_Price": f"{expiry_price:.5f}",
                        "Duration_Seconds": f"{elapsed:.2f}",
                        "EMA_Value": f"{active_trade['ema_value']:.5f}",
                        "Stake": f"{STAKE:.2f}",
                        "Payout_Percent": f"{PAYOUT_PERCENT:.1f}",
                        "Result": result,
                        "Profit_Loss": f"{profit_loss:.2f}",
                        "Balance": f"{balance:.2f}",
                    }
                    save_trade(csv_file, record)

                    print("\n" + "-" * 45)
                    print(f"{mode.upper()} TRADE CLOSED #{trade_count}")
                    print("Direction:", active_trade["side"])
                    print("Entry:", f"{active_trade['entry_price']:.5f}")
                    print("Expiry:", f"{expiry_price:.5f}")
                    print("EMA:", f"{active_trade['ema_value']:.5f}")
                    print("Duration:", f"{elapsed:.2f}s")
                    print("Result:", result)
                    print(f"Profit/Loss: ${profit_loss:+.2f}")
                    print(f"Virtual balance: ${balance:.2f}")
                    print("-" * 45)

                    active_trade = None
                    last_wait_print = 0.0
                else:
                    if now_mono - last_progress_print >= 5:
                        print(
                            f"\r{mode.upper()} ACTIVE {active_trade['side']} "
                            f"| expiry in {remaining:.1f}s",
                            end="",
                            flush=True,
                        )
                        last_progress_print = now_mono

                time.sleep(POLL_SECONDS)
                continue

            # Do not create a signal until enough prices are collected.
            closes = series.closes()
            minimum_bars = EMA_PERIOD + 1

            if len(closes) < minimum_bars:
                if now_mono - last_wait_print >= 10:
                    print(
                        f"Collecting M1 candles/prices: "
                        f"{len(closes)}/{minimum_bars}"
                    )
                    last_wait_print = now_mono
                time.sleep(POLL_SECONDS)
                continue

            side, ema_value = get_signal(mode, bid, closes)
            if side is None:
                time.sleep(POLL_SECONDS)
                continue

            active_trade = open_paper_trade(side, bid, ask, ema_value)

            print(
                f"\n[{datetime.now().strftime('%H:%M:%S')}] "
                f"{mode.upper()} {side} OPEN | "
                f"Entry: {active_trade['entry_price']:.5f} | "
                f"Bid: {bid:.5f} | Ask: {ask:.5f} | "
                f"EMA: {ema_value:.5f}"
            )

            time.sleep(POLL_SECONDS)

    except KeyboardInterrupt:
        print(f"\n{mode.upper()} mode stopped by user.")

    finally:
        print("\n" + "=" * 48)
        print(mode.upper(), "MODE SUMMARY")
        print("=" * 48)
        print("Completed trades:", trade_count)
        print("Wins:", wins)
        print("Losses:", losses)
        print("Breakevens:", breakevens)
        if trade_count:
            print("Win rate:", f"{(wins / trade_count) * 100:.2f}%")
        else:
            print("Win rate: N/A (no completed trades)")
        print(f"Final virtual balance: ${balance:.2f}")
        print("CSV:", os.path.abspath(csv_file))
        feed.session.close()


# ============================================================
# PROGRAM ENTRY
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="EMA 6 three-mode binary-style paper trading tester"
    )
    parser.add_argument(
        "--mode",
        choices=["normal", "reversed", "broken", "all"],
        default="all",
        help="Which strategy to test (default: all)",
    )
    parser.add_argument(
        "--csv",
        default=DEFAULT_CSV_FILE,
        help="CSV output filename",
    )
    parser.add_argument(
        "--max-trades",
        type=int,
        default=0,
        help="Stop each selected mode after N completed trades; 0 runs until stopped",
    )
    args = parser.parse_args()

    if args.max_trades < 0:
        parser.error("--max-trades cannot be negative")

    initialize_csv(args.csv)

    modes = (
        ["normal", "reversed", "broken"]
        if args.mode == "all"
        else [args.mode]
    )

    for mode in modes:
        run_mode(mode, args.csv, args.max_trades)

    print("\nAll selected tests finished.")
    print("Combined CSV:", os.path.abspath(args.csv))
    print("Reminder: results are simulated paper results, not broker results.")


if __name__ == "__main__":
    main()
