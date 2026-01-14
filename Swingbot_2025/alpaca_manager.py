import os
import pandas as pd
import sqlalchemy
import math
from datetime import datetime
from dotenv import load_dotenv

# Alpaca Imports
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest, TrailingStopOrderRequest, GetOrdersRequest
from alpaca.trading.enums import OrderSide, TimeInForce, QueryOrderStatus
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockLatestTradeRequest

# Import Telegram Notifier (Make sure notifier.py is in the same folder)
try:
    from notifier import send_msg
except ImportError:
    def send_msg(msg): print(f"Telegram Alert: {msg}")

# --- CONFIGURATION ---
load_dotenv()

API_KEY = os.getenv("ALPACA_KEY")
SECRET_KEY = os.getenv("ALPACA_SECRET")
PAPER = os.getenv("ALPACA_PAPER") == "True"

if not API_KEY or not SECRET_KEY:
    raise ValueError("❌ CRITICAL: API Keys not found in .env file!")

# Database Setup
engine = sqlalchemy.create_engine('sqlite:///silent_swing.db')

class AlpacaExecutor:
    def __init__(self):
        self.trading_client = TradingClient(API_KEY, SECRET_KEY, paper=PAPER)
        self.data_client = StockHistoricalDataClient(API_KEY, SECRET_KEY)

    def get_buying_power(self):
        try:
            account = self.trading_client.get_account()
            return float(account.buying_power)
        except Exception as e:
            print(f"⚠️ Error fetching account info: {e}")
            return 0.0

    def get_current_positions(self):
        try:
            positions = self.trading_client.get_all_positions()
            return [p.symbol for p in positions]
        except Exception as e:
            print(f"⚠️ Error fetching positions: {e}")
            return []

    def get_pending_buy_symbols(self):
        try:
            req = GetOrdersRequest(status=QueryOrderStatus.OPEN, side=OrderSide.BUY)
            orders = self.trading_client.get_orders(filter=req)
            return [o.symbol for o in orders]
        except Exception as e:
            print(f"⚠️ Error fetching pending orders: {e}")
            return []

    def get_latest_price(self, ticker):
        try:
            req = StockLatestTradeRequest(symbol_or_symbols=ticker)
            trade = self.data_client.get_stock_latest_trade(req)
            return float(trade[ticker].price)
        except Exception as e:
            print(f"⚠️ Alpaca Data Failed for {ticker}: {e}")
            return 0.0

    def execute_buy(self, ticker, stop_price_unused=None, allocation_pct=0.10):
        """
        Executes a Buy Order followed immediately by a Trailing Stop.
        Note: stop_price argument is kept for compatibility but overridden by trailing logic.
        """
        try:
            # 1. Get accurate price
            latest_price = self.get_latest_price(ticker)
            if latest_price == 0.0:
                print(f"❌ Aborting Buy: Could not fetch price for {ticker}")
                return

            # 2. Calculate WHOLE share quantity (The Fix)
            account_cash = float(self.trading_client.get_account().cash)
            spend_amount = account_cash * allocation_pct
            
            # Use int() to force a clean integer, avoiding "264.0" float rejection
            qty = int(math.floor(spend_amount / latest_price))

            if qty < 1:
                print(f"⚠️ Insufficient funds for even 1 share of {ticker}")
                return

            print(f"🔄 Executing Infinite-Run Logic for {ticker}: Qty {qty}...")

            # 3. Submit Market BUY (Simple Order to save Buying Power)
            buy_order_data = MarketOrderRequest(
                symbol=ticker,
                qty=qty,
                side=OrderSide.BUY,
                time_in_force=TimeInForce.DAY
            )
            buy_order = self.trading_client.submit_order(buy_order_data)
            self.log_trade(ticker, "BUY_MARKET", latest_price, qty, buy_order.id)
            print(f"✅ BUY SENT: {qty} shares of {ticker}")

            # 4. Submit Trailing Stop (The Protection)
            # We set a 5% trailing stop. This moves up automatically as price rises.
            # It replaces the need for "Replace Order" logic and complex Brackets.
            trail_order_data = TrailingStopOrderRequest(
                symbol=ticker,
                qty=qty,
                side=OrderSide.SELL,
                trail_percent=5.0,  # 5% breathing room
                time_in_force=TimeInForce.GTC
            )
            self.trading_client.submit_order(trail_order_data)
            print(f"🛡️ SAFETY NET: 5% Trailing Stop attached to {ticker}")

            # Notify Telegram
            send_msg(f"🚀 **EXECUTED:** {ticker}\n**Price:** ${latest_price}\n**Qty:** {qty}\n🛡️ **Auto-Trail:** 5%")

        except Exception as e:
            error_msg = f"❌ **EXECUTION FAILED:** {ticker}\nReason: {str(e)}"
            print(error_msg)
            # Critical: Alert the user so they know why a trade didn't happen
            send_msg(error_msg)

    def log_trade(self, ticker, action, price, qty, order_id):
        """Saves trade details to the local database for the dashboard."""
        df = pd.DataFrame([{
            'date': datetime.now(),
            'ticker': ticker,
            'action': action,
            'price': price,
            'qty': qty,
            'order_id': str(order_id)
        }])
        try:
            df.to_sql('trade_history', engine, if_exists='append', index=False)
        except Exception as e:
            print(f"⚠️ Database Log Error: {e}")

if __name__ == "__main__":
    try:
        bot = AlpacaExecutor()
        print(f"Executor Online. Buying Power: ${bot.get_buying_power():,.2f}")
    except Exception as e:
        print(f"Startup Failed: {e}")
