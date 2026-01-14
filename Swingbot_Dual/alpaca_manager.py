import os
import pandas as pd
import sqlalchemy
import math
import time
from datetime import datetime
from dotenv import load_dotenv

# Alpaca Imports
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest, TrailingStopOrderRequest, GetOrdersRequest
from alpaca.trading.enums import OrderSide, TimeInForce, QueryOrderStatus, OrderStatus
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockLatestTradeRequest

# Import Telegram Notifier
try:
    from notifier import send_msg
except ImportError:
    def send_msg(msg): print(f"Telegram Alert: {msg}")

# --- CONFIGURATION ---
load_dotenv()

API_KEY = os.getenv("ALPACA_KEY")
SECRET_KEY = os.getenv("ALPACA_SECRET")
PAPER = os.getenv("ALPACA_PAPER", "False").lower() == "true"

if not API_KEY or not SECRET_KEY:
    raise ValueError("❌ CRITICAL: API Keys not found in .env file!")

# Database Setup
engine = sqlalchemy.create_engine('sqlite:///dual_swing.db')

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

    def get_pending_orders(self):
        """Checks for ANY pending order (Buy or Sell)"""
        try:
            req = GetOrdersRequest(status=QueryOrderStatus.OPEN)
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

    def check_market_open(self):
        """Checks if the market is currently open."""
        try:
            clock = self.trading_client.get_clock()
            return clock.is_open
        except Exception as e:
            print(f"⚠️ Could not check market clock: {e}")
            return False

    def log_trade(self, ticker, action, price, qty, order_id):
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

    # ---------------------------------------------------------
    # LONG LOGIC (Buy Low, Sell High)
    # ---------------------------------------------------------
    def execute_buy(self, ticker, stop_price=None, allocation_pct=0.10):
        try:
            if not self.check_market_open():
                print(f"⛔ MARKET CLOSED. Skipping trade for {ticker}.")
                return

            latest_price = self.get_latest_price(ticker)
            if latest_price == 0.0: return

            # Calculate Quantity
            account_cash = float(self.trading_client.get_account().cash)
            spend_amount = account_cash * allocation_pct
            qty = int(math.floor(spend_amount / latest_price))

            if qty < 1:
                print(f"⚠️ Insufficient funds for {ticker}")
                return

            print(f"🔄 Executing LONG for {ticker}: Qty {qty}...")

            # Submit Market BUY
            buy_order = self.trading_client.submit_order(
                MarketOrderRequest(symbol=ticker, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.DAY)
            )
            self.log_trade(ticker, "BUY_LONG", latest_price, qty, buy_order.id)
            
            # Wait for Fill
            if self._wait_for_fill(buy_order.id):
                # Submit Trailing Stop SELL to protect long
                self.trading_client.submit_order(
                    TrailingStopOrderRequest(
                        symbol=ticker, qty=qty, side=OrderSide.SELL, trail_percent=5.0, time_in_force=TimeInForce.GTC
                    )
                )
                send_msg(f"🚀 **LONG EXECUTED:** {ticker}\n**Price:** ${latest_price}\n**Qty:** {qty}\n🛡️ **Trailing Stop:** 5%")

        except Exception as e:
            self._handle_error(ticker, "LONG", e)

    # ---------------------------------------------------------
    # SHORT LOGIC (Sell High, Buy Low)
    # ---------------------------------------------------------
    def execute_short(self, ticker, allocation_pct=0.10):
        try:
            if not self.check_market_open():
                print(f"⛔ MARKET CLOSED. Skipping trade for {ticker}.")
                return

            latest_price = self.get_latest_price(ticker)
            if latest_price == 0.0: return

            # Calculate Quantity
            account_value = float(self.trading_client.get_account().portfolio_value)
            spend_amount = account_value * allocation_pct
            qty = int(math.floor(spend_amount / latest_price))

            if qty < 1:
                print(f"⚠️ Insufficient equity for {ticker}")
                return

            print(f"📉 Executing SHORT for {ticker}: Qty {qty}...")

            # Submit Market SELL (Short)
            # Note: This will fail if asset is not shortable or ETB
            sell_order = self.trading_client.submit_order(
                MarketOrderRequest(symbol=ticker, qty=qty, side=OrderSide.SELL, time_in_force=TimeInForce.DAY)
            )
            self.log_trade(ticker, "SELL_SHORT", latest_price, qty, sell_order.id)

            # Wait for Fill
            if self._wait_for_fill(sell_order.id):
                # Submit Trailing Stop BUY to cover short
                self.trading_client.submit_order(
                    TrailingStopOrderRequest(
                        symbol=ticker, qty=qty, side=OrderSide.BUY, trail_percent=5.0, time_in_force=TimeInForce.GTC
                    )
                )
                send_msg(f"📉 **SHORT EXECUTED:** {ticker}\n**Price:** ${latest_price}\n**Qty:** {qty}\n🛡️ **Trailing Cover:** 5%")

        except Exception as e:
            self._handle_error(ticker, "SHORT", e)

    # ---------------------------------------------------------
    # HELPERS
    # ---------------------------------------------------------
    def _wait_for_fill(self, order_id):
        """Smart loop to wait for order fill"""
        print("⏳ Waiting for FILL confirmation...")
        for i in range(60):
            order = self.trading_client.get_order_by_id(order_id)
            if order.status == OrderStatus.FILLED:
                print(f"✅ Filled at ${order.filled_avg_price}!")
                return True
            elif order.status in [OrderStatus.CANCELED, OrderStatus.REJECTED]:
                print(f"❌ Order was {order.status}.")
                return False
            time.sleep(1)
        
        print("⚠️ Order timed out. Canceling.")
        self.trading_client.cancel_order_by_id(order_id)
        return False

    def _handle_error(self, ticker, side, e):
        error_msg = f"❌ **{side} FAILED:** {ticker}\nReason: {str(e)}"
        print(error_msg)
        send_msg(error_msg)

if __name__ == "__main__":
    try:
        bot = AlpacaExecutor()
        print(f"Executor Online. Buying Power: ${bot.get_buying_power():,.2f}")
    except Exception as e:
        print(f"Startup Failed: {e}")
