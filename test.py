
import MetaTrader5 as mt5
import pandas as pd
import time
import csv
import os
from datetime import datetime

# ==========================================
# BOT CONFIGURATION
# ==========================================

SYMBOL = "EURUSD"
TIMEFRAME = mt5.TIMEFRAME_M1

EMA_PERIOD = 6
TRADE_DURATION_SEC = 60
LOT_SIZE = 0.01

STARTING_BALANCE = 1000.00

# CSV results file
CSV_FILE = "ema6_trade_results.csv"


# ==========================================
# CSV SETUP
# ==========================================

CSV_COLUMNS = [
    "Trade_Number",
    "Entry_Time",
    "Exit_Time",
    "Symbol",
    "Direction",
    "Entry_Price",
    "Exit_Price",
    "EMA_6",
    "Lot_Size",
    "Duration_Seconds",
    "Profit_Loss",
    "Result",
    "Balance"
]


def initialize_csv():

    file_exists = os.path.isfile(CSV_FILE)

    file_empty = (
        not file_exists or os.path.getsize(CSV_FILE) == 0
    )

    if file_empty:

        with open(
            CSV_FILE,
            "w",
            newline="",
            encoding="utf-8"
        ) as file:

            writer = csv.DictWriter(
                file,
                fieldnames=CSV_COLUMNS
            )

            writer.writeheader()

    print(f"CSV results file: {os.path.abspath(CSV_FILE)}")


def save_trade_to_csv(trade_data):

    with open(
        CSV_FILE,
        "a",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=CSV_COLUMNS
        )

        writer.writerow(trade_data)

        file.flush()


# ==========================================
# INITIALIZE MT5
# ==========================================

def initialize_mt5():

    if not mt5.initialize():

        print(f"MT5 failed: {mt5.last_error()}")
        quit()

    if not mt5.symbol_select(SYMBOL, True):

        print(f"Failed to select {SYMBOL}")
        mt5.shutdown()
        quit()

    print("MT5 connected successfully.")


# ==========================================
# CALCULATE EMA 6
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
# CALCULATE PAPER PROFIT / LOSS
# ==========================================

def calculate_pnl(
    side,
    entry_price,
    exit_price,
    lot_size
):

    units = lot_size * 100000

    if side == "BUY":

        return (exit_price - entry_price) * units

    elif side == "SELL":

        return (entry_price - exit_price) * units

    return 0.0


# ==========================================
# MAIN PAPER TRADING BOT
# ==========================================

def run_paper():

    initialize_mt5()
    initialize_csv()

    balance = STARTING_BALANCE

    active_trade = None

    trade_count = 0

    print("\n======================================")
    print("       EMA 6 PAPER TRADING BOT")
    print("======================================")
    print(f"Symbol: {SYMBOL}")
    print("Timeframe: M1")
    print(f"EMA Period: {EMA_PERIOD}")
    print(f"Duration: {TRADE_DURATION_SEC} seconds")
    print(f"Lot Size: {LOT_SIZE}")
    print(f"Starting Balance: ${balance:.2f}")
    print("Take Profit: DISABLED")
    print("Stop Loss: DISABLED")
    print("Exit: DURATION EXPIRY ONLY")
    print(f"CSV: {CSV_FILE}")
    print("======================================\n")

    try:

        while True:

            tick = mt5.symbol_info_tick(SYMBOL)

            if tick is None:

                time.sleep(0.5)
                continue

            # ==================================
            # CHECK ACTIVE TRADE
            # ==================================

            if active_trade is not None:

                elapsed_time = (
                    time.time() -
                    active_trade["open_time"]
                )

                remaining_time = max(
                    0,
                    TRADE_DURATION_SEC - elapsed_time
                )

                # Close ONLY when duration expires
                if elapsed_time >= TRADE_DURATION_SEC:

                    if active_trade["side"] == "BUY":

                        exit_price = tick.bid

                    else:

                        exit_price = tick.ask

                    exit_time = datetime.now()

                    actual_duration = elapsed_time

                    pnl = calculate_pnl(
                        active_trade["side"],
                        active_trade["entry_price"],
                        exit_price,
                        LOT_SIZE
                    )

                    balance += pnl

                    trade_count += 1

                    if pnl > 0:
                        result = "WIN"

                    elif pnl < 0:
                        result = "LOSS"

                    else:
                        result = "BREAKEVEN"

                    # ==================================
                    # PREPARE CSV RECORD
                    # ==================================

                    trade_record = {

                        "Trade_Number": trade_count,

                        "Entry_Time": active_trade[
                            "entry_datetime"
                        ].strftime("%Y-%m-%d %H:%M:%S"),

                        "Exit_Time": exit_time.strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),

                        "Symbol": SYMBOL,

                        "Direction": active_trade["side"],

                        "Entry_Price": round(
                            active_trade["entry_price"], 5
                        ),

                        "Exit_Price": round(
                            exit_price, 5
                        ),

                        "EMA_6": round(
                            active_trade["ema6"], 5
                        ),

                        "Lot_Size": LOT_SIZE,

                        "Duration_Seconds": round(
                            actual_duration, 2
                        ),

                        "Profit_Loss": round(pnl, 2),

                        "Result": result,

                        "Balance": round(balance, 2)
                    }

                    # ==================================
                    # SAVE RESULT TO CSV
                    # ==================================

                    try:

                        save_trade_to_csv(trade_record)

                        csv_status = "SAVED"

                    except Exception as error:

                        csv_status = "SAVE FAILED"

                        print(
                            f"CSV ERROR: {error}"
                        )

                    # ==================================
                    # DISPLAY CLOSED TRADE
                    # ==================================

                    print("\n--------------------------------------")
                    print(
                        f"PAPER CLOSE #{trade_count}"
                    )

                    print(
                        f"Direction: {active_trade['side']}"
                    )

                    print(
                        f"Entry: {active_trade['entry_price']:.5f}"
                    )

                    print(
                        f"Exit: {exit_price:.5f}"
                    )

                    print(
                        f"Duration: {actual_duration:.2f} seconds"
                    )

                    print(f"Result: {result}")

                    print(f"PnL: ${pnl:+.2f}")

                    print(f"Balance: ${balance:.2f}")

                    print(f"CSV: {csv_status}")

                    print("--------------------------------------\n")

                    active_trade = None

                else:

                    print(
                        f"\rACTIVE {active_trade['side']} | "
                        f"Remaining: {remaining_time:.1f}s",
                        end="",
                        flush=True
                    )

                time.sleep(0.5)

                continue

            # ==================================
            # CALCULATE EMA 6
            # ==================================

            ema6 = get_ema6()

            if ema6 is None:

                time.sleep(0.5)
                continue

            # ==================================
            # OPEN BUY TRADE
            # ==================================

            if tick.bid > ema6:

                active_trade = {

                    "side": "BUY",

                    "entry_price": tick.ask,

                    "open_time": time.time(),

                    "entry_datetime": datetime.now(),

                    "ema6": ema6
                }

                print(
                    f"\n[{datetime.now().strftime('%H:%M:%S')}] "
                    f"PAPER BUY | "
                    f"Entry: {tick.ask:.5f} | "
                    f"EMA 6: {ema6:.5f}"
                )

            # ==================================
            # OPEN SELL TRADE
            # ==================================

            elif tick.bid < ema6:

                active_trade = {

                    "side": "SELL",

                    "entry_price": tick.bid,

                    "open_time": time.time(),

                    "entry_datetime": datetime.now(),

                    "ema6": ema6
                }

                print(
                    f"\n[{datetime.now().strftime('%H:%M:%S')}] "
                    f"PAPER SELL | "
                    f"Entry: {tick.bid:.5f} | "
                    f"EMA 6: {ema6:.5f}"
                )

            time.sleep(0.5)

    except KeyboardInterrupt:

        print("\n\n======================================")
        print("BOT STOPPED")
        print("======================================")

        print(f"Completed Trades: {trade_count}")

        print(
            f"Final Paper Balance: ${balance:.2f}"
        )

        print(f"Results saved in: {CSV_FILE}")

    finally:

        mt5.shutdown()

        print("MT5 disconnected.")


# ==========================================
# START BOT
# ==========================================

if __name__ == "__main__":

    run_paper()