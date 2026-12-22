
import MetaTrader5 as mt5
import pandas as pd
import time
import csv
import os
from datetime import datetime

# ==========================================
# CONFIGURATION
# ==========================================

SYMBOL = "EURUSD"
TIMEFRAME = mt5.TIMEFRAME_M1

EMA_PERIOD = 6

# Binary-style expiry
TRADE_DURATION_SEC = 60

# Virtual stake and payout
STAKE = 10.00
PAYOUT_PERCENT = 80

STARTING_BALANCE = 1000.00

CSV_FILE = "ema6_binary_results.csv"


# ==========================================
# CSV SETUP
# ==========================================

CSV_COLUMNS = [
    "Trade_Number",
    "Entry_Time",
    "Expiry_Time",
    "Symbol",
    "Direction",
    "Entry_Price",
    "Expiry_Price",
    "Duration_Seconds",
    "Stake",
    "Payout_Percent",
    "Result",
    "Profit_Loss",
    "Balance"
]


def initialize_csv():

    if not os.path.exists(CSV_FILE) or os.path.getsize(CSV_FILE) == 0:

        with open(CSV_FILE, "w", newline="", encoding="utf-8") as file:

            writer = csv.DictWriter(
                file,
                fieldnames=CSV_COLUMNS
            )

            writer.writeheader()

    print(f"CSV file: {os.path.abspath(CSV_FILE)}")


def save_trade(record):

    with open(CSV_FILE, "a", newline="", encoding="utf-8") as file:

        writer = csv.DictWriter(
            file,
            fieldnames=CSV_COLUMNS
        )

        writer.writerow(record)
        file.flush()


# ==========================================
# MT5 INITIALIZATION
# ==========================================

def initialize_mt5():

    if not mt5.initialize():

        print("MT5 initialization failed:", mt5.last_error())
        raise SystemExit

    if not mt5.symbol_select(SYMBOL, True):

        print("Symbol unavailable:", SYMBOL)
        mt5.shutdown()
        raise SystemExit

    print("MT5 connected successfully.")


# ==========================================
# EMA 6 CALCULATION
# ==========================================

def get_ema6():

    rates = mt5.copy_rates_from_pos(
        SYMBOL,
        TIMEFRAME,
        0,
        30
    )

    if rates is None or len(rates) < EMA_PERIOD:

        return None

    df = pd.DataFrame(rates)

    ema = df["close"].ewm(
        span=EMA_PERIOD,
        adjust=False
    ).mean()

    return float(ema.iloc[-1])


# ==========================================
# BINARY-STYLE RESULT CALCULATION
# ==========================================

def calculate_result(side, entry_price, expiry_price):

    if side == "BUY":

        if expiry_price > entry_price:
            return "WIN"

        elif expiry_price < entry_price:
            return "LOSS"

        else:
            return "BREAKEVEN"

    elif side == "SELL":

        if expiry_price < entry_price:
            return "WIN"

        elif expiry_price > entry_price:
            return "LOSS"

        else:
            return "BREAKEVEN"


# ==========================================
# PAPER TRADING BOT
# ==========================================

def run_paper():

    initialize_mt5()
    initialize_csv()

    balance = STARTING_BALANCE

    active_trade = None

    trade_count = 0

    wins = 0
    losses = 0
    breakevens = 0

    print("\n======================================")
    print("       EMA 6 BINARY-STYLE BOT")
    print("======================================")
    print("Symbol:", SYMBOL)
    print("Timeframe: M1")
    print("EMA:", EMA_PERIOD)
    print("Duration:", TRADE_DURATION_SEC, "seconds")
    print("Virtual Stake: $", STAKE)
    print("Payout:", PAYOUT_PERCENT, "%")
    print("Take Profit: DISABLED")
    print("Stop Loss: DISABLED")
    print("Exit: EXPIRY ONLY")
    print("======================================\n")

    try:

        while True:

            tick = mt5.symbol_info_tick(SYMBOL)

            if tick is None:

                time.sleep(0.5)
                continue

            # ==================================
            # CHECK EXPIRY
            # ==================================

            if active_trade is not None:

                elapsed = (
                    time.time() - active_trade["open_time"]
                )

                remaining = max(
                    0,
                    TRADE_DURATION_SEC - elapsed
                )

                if elapsed >= TRADE_DURATION_SEC:

                    # Use executable closing-side quote
                    if active_trade["side"] == "BUY":
                        expiry_price = tick.bid
                    else:
                        expiry_price = tick.ask

                    expiry_time = datetime.now()

                    result = calculate_result(
                        active_trade["side"],
                        active_trade["entry_price"],
                        expiry_price
                    )

                    # ==================================
                    # CALCULATE FIXED PAYOUT
                    # ==================================

                    if result == "WIN":

                        profit_loss = STAKE * (
                            PAYOUT_PERCENT / 100
                        )

                        balance += profit_loss
                        wins += 1

                    elif result == "LOSS":

                        profit_loss = -STAKE

                        balance += profit_loss
                        losses += 1

                    else:

                        profit_loss = 0.00
                        breakevens += 1

                    trade_count += 1

                    actual_duration = elapsed

                    # ==================================
                    # CSV RECORD
                    # ==================================

                    record = {

                        "Trade_Number": trade_count,

                        "Entry_Time": active_trade[
                            "entry_datetime"
                        ].strftime("%Y-%m-%d %H:%M:%S"),

                        "Expiry_Time": expiry_time.strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),

                        "Symbol": SYMBOL,

                        "Direction": active_trade["side"],

                        "Entry_Price": round(
                            active_trade["entry_price"], 5
                        ),

                        "Expiry_Price": round(
                            expiry_price, 5
                        ),

                        "Duration_Seconds": round(
                            actual_duration, 2
                        ),

                        "Stake": STAKE,

                        "Payout_Percent": PAYOUT_PERCENT,

                        "Result": result,

                        "Profit_Loss": round(
                            profit_loss, 2
                        ),

                        "Balance": round(balance, 2)
                    }

                    save_trade(record)

                    # ==================================
                    # DISPLAY RESULT
                    # ==================================

                    print("\n--------------------------------------")
                    print("TRADE CLOSED:", trade_count)
                    print("Direction:", active_trade["side"])
                    print(
                        "Entry Price:",
                        f"{active_trade['entry_price']:.5f}"
                    )
                    print(
                        "Expiry Price:",
                        f"{expiry_price:.5f}"
                    )
                    print(
                        "Duration:",
                        f"{actual_duration:.2f} seconds"
                    )
                    print("Result:", result)
                    print(f"Profit/Loss: ${profit_loss:+.2f}")
                    print(f"Balance: ${balance:.2f}")
                    print("--------------------------------------\n")

                    active_trade = None

                else:

                    print(
                        f"\rACTIVE {active_trade['side']} | "
                        f"Expiry in {remaining:.1f}s",
                        end="",
                        flush=True
                    )

                time.sleep(0.5)
                continue

            # ==================================
            # GET EMA
            # ==================================

            ema6 = get_ema6()

            if ema6 is None:

                time.sleep(0.5)
                continue

            # ==================================
            # OPEN BUY
            # ==================================

            if tick.bid > ema6:

                active_trade = {

                    "side": "BUY",

                    "entry_price": tick.ask,

                    "open_time": time.time(),

                    "entry_datetime": datetime.now()
                }

                print(
                    f"\n[{datetime.now().strftime('%H:%M:%S')}] "
                    f"BUY OPEN | Entry: {tick.ask:.5f}"
                )

            # ==================================
            # OPEN SELL
            # ==================================

            elif tick.bid < ema6:

                active_trade = {

                    "side": "SELL",

                    "entry_price": tick.bid,

                    "open_time": time.time(),

                    "entry_datetime": datetime.now()
                }

                print(
                    f"\n[{datetime.now().strftime('%H:%M:%S')}] "
                    f"SELL OPEN | Entry: {tick.bid:.5f}"
                )

            time.sleep(0.5)

    except KeyboardInterrupt:

        print("\nBOT STOPPED")

        print("Completed Trades:", trade_count)
        print("Wins:", wins)
        print("Losses:", losses)
        print("Breakevens:", breakevens)
        print(f"Final Balance: ${balance:.2f}")

        print("CSV:", os.path.abspath(CSV_FILE))

    finally:

        mt5.shutdown()

        print("MT5 disconnected.")


# ==========================================
# START BOT
# ==========================================

if __name__ == "__main__":

    run_paper()