import streamlit as st
import pandas as pd
import sqlalchemy
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, time
import pytz
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import GetOrdersRequest
from alpaca.trading.enums import QueryOrderStatus
import subprocess
import sys
import os
from dotenv import load_dotenv

# --- LOAD SECRETS ---
load_dotenv()

ALPHA_KEY = os.getenv("ALPACA_KEY")
ALPHA_SECRET = os.getenv("ALPACA_SECRET")
DUAL_KEY = os.getenv("DUAL_KEY")
DUAL_SECRET = os.getenv("DUAL_SECRET")

# --- CONFIGURATION ---
st.set_page_config(
    page_title="Silent Swing | Command Center",
    layout="wide",
    page_icon="⚡",
    initial_sidebar_state="expanded"
)

# --- PRO STYLING (The "Glass" Look) ---
st.markdown("""
<style>
    /* Main Background & Cards */
    .stApp {
        background-color: #0E1117;
    }
    div[data-testid="stMetric"] {
        background-color: #1a1c24;
        border: 1px solid #333;
        border-radius: 12px;
        padding: 20px;
        box-shadow: 0 4px 10px rgba(0,0,0,0.5);
    }
    div[data-testid="stMetric"]:hover {
        border-color: #4CAF50; /* Green glow on hover */
    }

    /* Tables */
    div[data-testid="stDataFrame"] {
        border-radius: 10px;
        border: 1px solid #333;
    }

    /* Sidebar Status Pulse */
    .status-box {
        padding: 10px;
        border-radius: 8px;
        text-align: center;
        font-weight: bold;
        margin-bottom: 20px;
    }
    .open { background-color: rgba(76, 175, 80, 0.2); color: #4CAF50; border: 1px solid #4CAF50; }
    .closed { background-color: rgba(244, 67, 54, 0.2); color: #F44336; border: 1px solid #F44336; }

    /* Custom Headers */
    h1, h2, h3 { font-family: 'Helvetica Neue', sans-serif; font-weight: 700; }
</style>
""", unsafe_allow_html=True)

# --- LOGIC: MARKET STATUS ---
def get_market_status():
    ny_tz = pytz.timezone('America/New_York')
    now = datetime.now(ny_tz)

    # Simple check (9:30 AM - 4:00 PM ET, Mon-Fri)
    market_open = time(9, 30)
    market_close = time(16, 0)
    is_weekday = now.weekday() < 5
    is_open = is_weekday and (market_open <= now.time() <= market_close)

    if is_open:
        return "MARKET OPEN 🟢", "open"
    else:
        return "MARKET CLOSED 🔴", "closed"

status_text, status_class = get_market_status()

# --- SIDEBAR ---
with st.sidebar:
    st.markdown("## ⚡ COMMAND CENTER")

    # 1. Market Status Pulse
    st.markdown(f'<div class="status-box {status_class}">{status_text}</div>', unsafe_allow_html=True)

    # 2. Strategy Selector
    query_params = st.query_params
    default_index = 1 if "bot" in query_params and query_params["bot"] == "Dual" else 0

    bot_choice = st.selectbox(
        "🧠 Select Brain:",
        ["🔴 Alpha Strategy", "🔵 Dual Momentum"],
        index=default_index
    )

    # 3. Connection Logic
    if bot_choice == "🔵 Dual Momentum":
        st.query_params["bot"] = "Dual"
        db_path = '../Swingbot_Dual/dual_swing.db'
        active_key, active_secret = DUAL_KEY, DUAL_SECRET
        script_path = "../Swingbot_Dual/main_autopilot.py"
        accent_color = "#2E86C1"
    else:
        st.query_params["bot"] = "Alpha"
        db_path = 'silent_swing.db'
        active_key, active_secret = ALPHA_KEY, ALPHA_SECRET
        script_path = "main_autopilot.py"
        accent_color = "#E74C3C"

    st.markdown("---")

    # 4. Mode Indicator (Paper vs Live)
    if active_key and active_key.startswith("PK"):
        is_paper = True
        st.info("🛠️ **MODE: PAPER TEST**\n\nMoney is fake.\nPractice fearlessly.")
    else:
        is_paper = False
        st.error("💸 **MODE: LIVE MONEY**\n\nReal capital at risk.")

    st.markdown("---")

    if st.button("🚀 LAUNCH SCANNER", type="primary", use_container_width=True):
        with st.spinner("Initializing Strategy..."):
            subprocess.Popen([sys.executable, script_path])
            st.toast("Scanner Running in Background", icon="✅")

    if st.button("🔄 REFRESH DATA", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

# --- INITIALIZE CONNECTION ---
try:
    engine = sqlalchemy.create_engine(f'sqlite:///{db_path}')
    alpaca = TradingClient(active_key, active_secret, paper=is_paper)
    account = alpaca.get_account()
except Exception as e:
    st.error(f"⚠️ Connection Failed: {e}")
    st.stop()

# --- FETCH DATA ---
def load_db_history():
    try:
        if not os.path.exists(db_path): return pd.DataFrame()
        try: df = pd.read_sql('trade_history', engine)
        except: df = pd.read_sql('trades', engine)
        df['date'] = pd.to_datetime(df['date'])
        return df.sort_values('date', ascending=False)
    except: return pd.DataFrame()

def get_positions():
    try:
        positions = alpaca.get_all_positions()
        data = []
        for p in positions:
            # Determine Side Tag
            side_tag = "🟢 LONG" if p.side == 'long' else "📉 SHORT"
            
            data.append({
                "Ticker": p.symbol,
                "Side": side_tag,  # NEW COLUMN
                "Qty": float(p.qty),
                "Entry": float(p.avg_entry_price),
                "Price": float(p.current_price),
                "Value": float(p.market_value),
                "PnL": float(p.unrealized_pl),
                "ROI": float(p.unrealized_plpc)
            })
        return pd.DataFrame(data)
    except: return pd.DataFrame()

history_df = load_db_history()
active_df = get_positions()

# Calculate Key Metrics
equity = float(account.equity)
cash = float(account.cash)
bp = float(account.buying_power)
start_balance = 100000.0
total_pnl = equity - start_balance
exposure_pct = ((equity - cash) / equity) * 100 if equity > 0 else 0

# --- DASHBOARD LAYOUT ---

# 1. THE DAILY BRIEFING (Plain English)
st.markdown(f"### 📡 Daily Briefing: {bot_choice}")

col_brief, col_gauge = st.columns([2, 1])

with col_brief:
    if total_pnl >= 0:
        mood = "positive 🟢"
        advice = "System is profitable. Let the winners run."
    else:
        mood = "drawing down 🔴"
        advice = "System is protecting capital. Waiting for better setups."

    invested_status = "heavily invested" if exposure_pct > 50 else "mostly cash"

    st.info(f"""
    **Status Report:**
    We are currently **{invested_status}** ({exposure_pct:.1f}% deployed).
    Total performance is **{mood}** at **${total_pnl:+,.2f}**.

    **Current Action:** {advice}
    """)

    # Key Metrics Row
    m1, m2, m3 = st.columns(3)
    m1.metric("Net Liquid Value", f"${equity:,.2f}", help="Cash + Shares if sold now")
    m2.metric("Cash on Hand", f"${cash:,.2f}", help="Dry powder ready to buy")

    # Replaced Buying Power with Total Profit
    m3.metric("Total Profit", f"${total_pnl:,.2f}", delta=f"{(total_pnl/start_balance)*100:.2f}%", help="Total PnL since inception")

with col_gauge:
    # RISK GAUGE (Visual Speedometer)
    fig_gauge = go.Figure(go.Indicator(
        mode = "gauge+number",
        value = exposure_pct,
        title = {'text': "Capital at Risk (%)"},
        gauge = {
            'axis': {'range': [None, 100]},
            'bar': {'color': accent_color},
            'steps': [
                {'range': [0, 20], 'color': "rgba(0, 255, 0, 0.1)"},  # Safe
                {'range': [20, 80], 'color': "rgba(255, 255, 0, 0.1)"}, # Active
                {'range': [80, 100], 'color': "rgba(255, 0, 0, 0.1)"} # Maxed
            ],
            'threshold': {
                'line': {'color': "red", 'width': 4},
                'thickness': 0.75,
                'value': 95
            }
        }
    ))
    fig_gauge.update_layout(height=250, margin=dict(l=20, r=20, t=30, b=20), paper_bgcolor='rgba(0,0,0,0)', font={'color': "white"})
    st.plotly_chart(fig_gauge, use_container_width=True)

st.markdown("---")

# 2. ACTIVE POSITIONS (The "Winning/Losing" Board)
st.subheader("📊 Active Holdings")

if not active_df.empty:
    # Styling the DataFrame for maximum readability
    # ROI and PnL get the heatmap treatment
    styled_df = (
        active_df[['Ticker', 'Side', 'Qty', 'Entry', 'Price', 'Value', 'PnL', 'ROI']].style
        .format({
            'Entry': '${:,.2f}',
            'Price': '${:,.2f}',
            'Value': '${:,.2f}',
            'PnL': '${:+,.2f}',
            'ROI': '{:+.2%}'
        })
        # Green to Red Gradient for PnL
        .background_gradient(subset=['PnL'], cmap='RdYlGn', vmin=-500, vmax=500)
        # Green to Red Gradient for ROI
        .background_gradient(subset=['ROI'], cmap='RdYlGn', vmin=-0.05, vmax=0.05)
    )
    st.dataframe(styled_df, use_container_width=True, height=400, hide_index=True)
else:
    st.success("✅ No Active Positions. Portfolio is 100% Safety Cash.")

st.markdown("---")


# -----------------------------------------------------------------------------
# 3. TRANSACTION LEDGER (With Realized Profit & Total Value)
# -----------------------------------------------------------------------------
c1, c2 = st.columns([2, 1]) # Give the table more width

with c1:
    st.subheader("📜 Recent Activity")
    if not history_df.empty:
        
        # --- PnL CALCULATION ENGINE ---
        # We must replay history from start to finish to know the cost basis for every sale
        df_calc = history_df.sort_values('date', ascending=True).copy()
        inventory = {} # Stores {ticker: {'qty': 0, 'avg_cost': 0}}
        pnl_results = []

        for _, row in df_calc.iterrows():
            t = row['ticker']
            a = str(row['action']).upper()
            p = float(row['price'])
            q = float(row['qty'])
            realized_pnl = None # Default is None (for Buys)

            if t not in inventory: inventory[t] = {'qty': 0.0, 'cost': 0.0}

            # 1. LONG LOGIC (Alpha Bot)
            if "BUY" in a and "COVER" not in a:
                # Entry: Update Weighted Average Cost
                curr_qty = inventory[t]['qty']
                curr_cost = inventory[t]['cost']
                new_cost = ((curr_qty * curr_cost) + (q * p)) / (curr_qty + q) if (curr_qty + q) > 0 else p
                inventory[t]['qty'] += q
                inventory[t]['cost'] = new_cost

            elif "SELL" in a and "SHORT" not in a:
                # Exit: Calculate Profit vs Average Cost
                avg_entry = inventory[t]['cost']
                realized_pnl = (p - avg_entry) * q
                inventory[t]['qty'] -= q
                if inventory[t]['qty'] < 0: inventory[t]['qty'] = 0

            # 2. SHORT LOGIC (Dual Bot)
            elif "SHORT" in a:
                # Short Entry (Sell to Open) - Track Cost Basis
                curr_qty = inventory[t]['qty']
                curr_cost = inventory[t]['cost']
                new_cost = ((curr_qty * curr_cost) + (q * p)) / (curr_qty + q) if (curr_qty + q) > 0 else p
                inventory[t]['qty'] += q
                inventory[t]['cost'] = new_cost
            
            elif "COVER" in a:
                # Short Exit (Buy to Cover) - Profit = (Entry - Current)
                avg_entry = inventory[t]['cost']
                realized_pnl = (avg_entry - p) * q # Inverted math for shorts
                inventory[t]['qty'] -= q
                if inventory[t]['qty'] < 0: inventory[t]['qty'] = 0

            pnl_results.append(realized_pnl)

        df_calc['Realized PnL'] = pnl_results

        # --- PREPARE DISPLAY ---
        # Sort back to newest first
        df_disp = df_calc.sort_values('date', ascending=False).head(15).copy()

        # 1. Create "Total Value" Column (Qty * Price)
        df_disp['Total Value'] = df_disp['qty'] * df_disp['price']

        # 2. Create Pretty Icons
        def get_icon(action):
            act = str(action).upper()
            if "BUY_LONG" in act: return "🟢 BUY"
            if "SELL_SHORT" in act: return "📉 SHORT"
            if "SELL" in act and "SHORT" not in act: return "💰 SELL (Close)"
            if "BUY" in act and "COVER" in act: return "🛡️ COVER (Close)"
            # Fallbacks
            if "BUY" in act: return "🟢 BUY"
            if "SELL" in act: return "🔴 SELL"
            return act

        df_disp['Type'] = df_disp['action'].apply(get_icon)

        # 3. Render Table
        st.dataframe(
            df_disp[['date', 'ticker', 'Type', 'Total Value', 'Realized PnL']],
            column_config={
                "date": st.column_config.DatetimeColumn("Time", format="MMM DD, HH:mm"),
                "ticker": st.column_config.TextColumn("Ticker"),
                "Type": st.column_config.TextColumn("Action"),
                "Total Value": st.column_config.NumberColumn("Value", format="$%.2f"),
                "Realized PnL": st.column_config.NumberColumn("Profit", format="$%.2f")
            },
            use_container_width=True, 
            hide_index=True
        )
        
        # Style Hack: Color the PnL Column
        st.markdown("""
        <style>
        /* Optional: Highlighting functionality if needed via Pandas Styler in future */
        </style>
        """, unsafe_allow_html=True)
        
    else:
        st.caption("No trades recorded yet.")

with c2:
    st.subheader("🍩 Asset Mix")
    if not active_df.empty:
        fig_donut = px.pie(active_df, values='Value', names='Ticker', hole=0.6,
                   color_discrete_sequence=px.colors.qualitative.Bold)
        fig_donut.update_traces(textinfo='label+percent')
        fig_donut.update_layout(showlegend=False, margin=dict(t=0, b=0, l=0, r=0), paper_bgcolor='rgba(0,0,0,0)')
        fig_donut.add_annotation(text="Portfolio", showarrow=False, font_size=20, font_color="white")
        st.plotly_chart(fig_donut, use_container_width=True)
    else:
        st.info("Waiting for data...")
