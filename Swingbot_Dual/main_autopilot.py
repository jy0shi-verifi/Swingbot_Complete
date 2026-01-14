import pandas as pd
import datetime
import time
from backtester import SilentBacktester
from alpaca_manager import AlpacaExecutor
import requests
from io import StringIO
from notifier import send_msg

# --- CONFIGURATION ---
MAX_DAILY_TRADES = 6  # Increased to accommodate both Long and Short
ALLOCATION_PER_TRADE = 0.10

def get_market_universe():
    special_assets = ["BTC-USD", "ETH-USD", "GLD", "SLV", "USO", "UNG", "TLT", "VIXY"]
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get('https://en.wikipedia.org/wiki/List_of_S%26P_500_companies', headers=headers)
        table = pd.read_html(StringIO(resp.text))
        sp500 = [t.replace('.', '-') for t in table[0]['Symbol'].tolist()]
        return list(set(sp500 + special_assets))
    except Exception as e:
        print(f"⚠️ Wikipedia Scraping Failed: {e}")
        return special_assets + ["SPY", "QQQ", "NVDA", "TSLA", "AAPL", "AMD", "AMZN", "MSFT", "GOOGL"]

def run_autopilot():
    print("--- STARTING HYBRID SCANNER (LONG + SHORT) ---")
    send_msg("🔍 **HYBRID SCAN STARTED**\nSearching for Momentum, Panic Dips, and Overbought Shorts...")

    executor = AlpacaExecutor()

    # Debugging Buying Power
    bp = executor.get_buying_power()
    print(f"DEBUG: Current Buying Power: ${bp}")

    if bp < 1000:
        print("⛔ ABORT: Insufficient funds (<$1000).")
        send_msg("⛔ **Scan Aborted:** Low Buying Power.")
        return

    universe = get_market_universe()
    print(f"DEBUG: Universe loaded with {len(universe)} tickers. Starting analysis...")

    # Strategy Buckets
    long_momentum = []
    long_panic = []
    short_overbought = []

    for ticker in universe:
        try:
            # Look back 60 days
            bot = SilentBacktester(ticker,
                                 (datetime.datetime.now() - datetime.timedelta(days=60)).strftime('%Y-%m-%d'),
                                 datetime.datetime.now().strftime('%Y-%m-%d'))
            bot.fetch_data()
            bot.apply_strategy()
            if bot.data.empty: continue

            last = bot.data.iloc[-1]
            
            # Base Trade Package
            trade_package = {
                'ticker': ticker,
                'rvol': last.get('RVOL', 0),
                'rsi': last['RSI'],
                'close': last['Close'],
                'side': None, # To be filled
                'reason': None
            }

            # --- STRATEGY LOGIC ---
            
            # 1. Momentum Long (Existing Alpha Logic)
            if last['RVOL'] > 1.5 and last['Close'] > last['MA20']:
                trade_package['side'] = 'long'
                trade_package['reason'] = 'Momentum'
                long_momentum.append(trade_package)
            
            # 2. Panic Dip Long (Oversold Bounce)
            elif last['RSI'] < 30:
                trade_package['side'] = 'long'
                trade_package['reason'] = 'Panic Dip'
                long_panic.append(trade_package)

            # 3. Overbought Short (Mean Reversion)
            elif last['RSI'] > 70:
                trade_package['side'] = 'short'
                trade_package['reason'] = 'Overbought'
                short_overbought.append(trade_package)

            # Pulse Check for Debugging
            if len(long_momentum) + len(short_overbought) == 0 and universe.index(ticker) < 5:
                print(f"DEBUG {ticker}: RSI={last['RSI']:.2f}")

        except Exception as e:
            # print(f"Skipping {ticker}: {e}") 
            continue

    # Sort Candidates
    long_momentum.sort(key=lambda x: x['rvol'], reverse=True)
    long_panic.sort(key=lambda x: x['rsi'])           # Lowest RSI first
    short_overbought.sort(key=lambda x: x['rsi'], reverse=True) # Highest RSI first (Most overbought)

    # Combine Top Candidates (2 Momentum, 2 Panic, 2 Shorts)
    final_targets = []
    combined_list = long_momentum[:2] + long_panic[:2] + short_overbought[:2]
    
    seen = set()
    for trade in combined_list:
        if trade['ticker'] not in seen and len(final_targets) < MAX_DAILY_TRADES:
            final_targets.append(trade)
            seen.add(trade['ticker'])

    if not final_targets:
        print("✅ Scan Complete. No targets found.")
        send_msg("✅ **SCAN COMPLETE**\nNo setups found today.")
        return

    # Formatted List for Printing
    target_display = [f"{t['ticker']} ({t['side']})" for t in final_targets]
    print(f"🎯 Targets: {target_display}")
    
    send_msg(f"🎯 **TARGETS FOUND:** {', '.join([t['ticker'] + ' (' + t['side'].upper() + ')' for t in final_targets])}")

    # Execution Loop
    for trade in final_targets:
        ticker = trade['ticker']
        side = trade['side']

        # Skip if already holding or pending
        if ticker in executor.get_current_positions() or ticker in executor.get_pending_orders():
            print(f"Skipping {ticker} (Already Active)")
            continue

        if side == 'long':
            print(f"🚀 Signal LONG for {ticker}...")
            executor.execute_buy(ticker, allocation_pct=ALLOCATION_PER_TRADE)
        elif side == 'short':
            print(f"📉 Signal SHORT for {ticker}...")
            executor.execute_short(ticker, allocation_pct=ALLOCATION_PER_TRADE)
        
        time.sleep(2) # Prevent API rate limit issues

    print("✅ Hybrid Autopilot Cycle Complete.")

if __name__ == "__main__":
    print("--- SCRIPT INITIALIZED ---")
    send_msg("🚀 **Dual Bot V2 Engaged**\nStarting Hybrid Market Scan...")
    run_autopilot()
