import yfinance as yf
import pandas as pd
import numpy as np

class SilentBacktester:
    def __init__(self, ticker, start_date=None, end_date=None, initial_capital=10000, fee=0.001):
        self.ticker = ticker
        self.start = start_date
        self.end = end_date
        self.capital = initial_capital
        self.fee = fee
        self.data = None

    def fetch_data(self):
        # Fetch data safely
        try:
            self.data = yf.download(self.ticker, period="1y", interval="1d", progress=False, auto_adjust=True)
            
            # --- FIX: Flatten MultiIndex columns (The cause of your error) ---
            if isinstance(self.data.columns, pd.MultiIndex):
                self.data.columns = self.data.columns.get_level_values(0)
            # -----------------------------------------------------------------
            
        except Exception as e:
            print(f"Error fetching data for {self.ticker}: {e}")
            self.data = pd.DataFrame()

    def apply_strategy(self):
        if self.data is None or self.data.empty:
            return

        df = self.data.copy()

        # --- INDICATORS ---
        # 1. Trend (MA20)
        df['MA20'] = df['Close'].rolling(window=20).mean()

        # 2. Volatility (RVOL)
        df['AvgVol'] = df['Volume'].rolling(window=20).mean()
        df['RVOL'] = df['Volume'] / df['AvgVol']

        # 3. Momentum (RSI)
        delta = df['Close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=7).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=7).mean()
        rs = gain / loss
        df['RSI'] = 100 - (100 / (1 + rs))

        # 4. ATR (Added because main_autopilot.py needs it for Stop Loss)
        high_low = df['High'] - df['Low']
        high_close = np.abs(df['High'] - df['Close'].shift())
        low_close = np.abs(df['Low'] - df['Close'].shift())
        ranges = pd.concat([high_low, high_close, low_close], axis=1)
        true_range = np.max(ranges, axis=1)
        df['ATR'] = true_range.rolling(14).mean()

        # --- DUAL SIGNALS ---
        df['Signal'] = 'HOLD' # Default

        # LONG Logic
        cond_long = (df['Close'] > df['MA20']) & (df['RVOL'] > 1.5) & (df['RSI'] < 70)
        cond_panic = (df['RSI'] < 30)

        # SHORT Logic
        cond_short = (df['Close'] < df['MA20']) & (df['RVOL'] > 1.5) & (df['RSI'] > 30)
        cond_mania = (df['RSI'] > 70)

        # Assign Signals
        df.loc[cond_long, 'Signal'] = 'BUY'
        df.loc[cond_panic, 'Signal'] = 'BUY'
        df.loc[cond_short, 'Signal'] = 'SELL_SHORT'
        df.loc[cond_mania, 'Signal'] = 'SELL_SHORT'

        self.data = df
