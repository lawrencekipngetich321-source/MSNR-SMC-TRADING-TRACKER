"""Home dashboard: KPI cards and performance charts."""
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

GREEN, RED, CYAN = "#22c55e", "#ef4444", "#0d9488"


def money(v):
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"


def show(fig, title, height=280):
    fig.update_layout(title=title, height=height, showlegend=False, margin=dict(l=10, r=10, t=45, b=10))
    st.plotly_chart(fig, width="stretch")


def bars(x, y, title):
    show(go.Figure(go.Bar(x=list(x), y=list(y), marker_color=[GREEN if v >= 0 else RED for v in y])), title)


def render(df, analytics, base):
    st.subheader("Analytics overview")
    period = st.radio("Period", ["7 days", "30 days", "All time"], index=2, horizontal=True)
    days = {"7 days": 7, "30 days": 30}.get(period)
    view, earlier = df, 0.0
    if days:
        cutoff = (date.today() - timedelta(days=days - 1)).isoformat()
        before = df["trade_date"].astype(str) < cutoff
        view = df[~before]
        earlier = float(pd.to_numeric(df.loc[before & (df["status"] == "Closed"), "net_pnl"], errors="coerce").sum())
    s = analytics(view)
    start = base + earlier
    net = float(s.get("net", 0.0))
    pf, avg_r, sqn = s.get("pf"), s.get("avg_r"), s.get("sqn")

    # Equity, P&L and drawdown series for the selected period
    c = s.get("closed")
    pnl = c["net_pnl"].astype(float).tolist() if s else []
    equity = [start]
    for v in pnl:
        equity.append(equity[-1] + v)
    series = pd.Series(equity)
    drawdown = ((series / series.cummax() - 1) * 100).fillna(0)

    cards = [
        ("Current equity", money(start + net)),
        ("Net P&L", money(net)),
        ("Win rate", f"{s['win_rate']:.1f}%" if s else "—"),
        ("Profit factor", "—" if pf is None else "∞" if pf == float("inf") else f"{pf:.2f}"),
        ("Expectancy", money(s["expectancy"]) if s else "—"),
        ("Max drawdown", f"{-drawdown.min():.2f}%" if s else "—"),
        ("Average R", "—" if avg_r is None else f"{avg_r:.2f}R"),
        ("SQN", "—" if sqn is None else f"{sqn:.2f}"),
    ]
    for row in (cards[:4], cards[4:]):
        for col, (label, value) in zip(st.columns(4), row):
            col.metric(label, value)

    banked = float(pd.to_numeric(view["partial_pnl"], errors="coerce").sum())
    st.caption(f"Partial profits banked in this period: {money(banked)} (already included in equity and net P&L).")
    with st.expander("What these numbers mean"):
        st.markdown("""
- **Current equity:** your starting balance plus everything won or lost.
- **Net P&L:** total profit or loss after fees.
- **Win rate:** how often a trade made money.
- **Profit factor:** money won for each dollar lost.
- **Expectancy:** average money per trade.
- **Max drawdown:** biggest fall from a high point.
- **Average R:** result compared with the amount risked.
- **SQN:** how steady your results are.""")

    if not s:
        st.info("Charts appear once this period has a closed trade with a net P&L.")
    else:
        x = list(range(len(equity)))
        left, right = st.columns([2.2, 1])
        with left:
            show(go.Figure(go.Scatter(x=x, y=equity, mode="lines+markers", line=dict(color=CYAN, width=3))),
                 "Equity curve (by closed trade)", 320)
        with right:
            flat = s["count"] - s["wins"] - s["losses"]
            donut = go.Figure(go.Pie(labels=["Wins", "Losses", "Breakeven"], values=[s["wins"], s["losses"], flat],
                                     hole=.65, marker_colors=[GREEN, RED, "#94a3b8"], sort=False))
            donut.update_traces(textinfo="none")
            donut.update_layout(annotations=[dict(text=f"{s['win_rate']:.0f}% won", showarrow=False, font_size=20)])
            show(donut, "Wins and losses", 320)
        daily = c.groupby(c["trade_date"].astype(str))["net_pnl"].sum()
        a, b = st.columns(2)
        with a:
            bars(daily.index, daily.values, "Daily profit and loss")
            by = c.groupby("instrument")["net_pnl"].sum()
            bars(by.index, by.values, "P&L by instrument")
        with b:
            show(go.Figure(go.Scatter(x=x, y=drawdown, fill="tozeroy", line=dict(color=RED))), "Drawdown %")
            r = pd.to_numeric(c["r_multiple"], errors="coerce").dropna()
            bars(range(1, len(r) + 1), r, "R-multiple per trade")

    st.markdown("**Recent trades**")
    cols = ["instrument", "direction", "exit_type", "partial_pnl", "trade_date", "trade_time", "lot_size",
            "entry_price", "stop_loss", "take_profit", "planned_rr", "net_pnl"]
    st.dataframe(view.sort_values(["trade_date", "trade_time"], ascending=False)[cols].head(10),
                 width="stretch", hide_index=True)
