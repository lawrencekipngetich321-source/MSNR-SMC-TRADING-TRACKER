"""Interactive Home dashboard: filters, KPI cards, charts and trade log."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

GREEN, RED, TEAL = "#16a34a", "#dc2626", "#0d9488"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def money(v):
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"


def numbers(series):
    """Accept broker formats such as $1,200.50 or (45.00)."""
    text = series.astype(str).str.replace(r"[$,\s]", "", regex=True).str.replace(r"^\((.*)\)$", r"-\1", regex=True)
    return pd.to_numeric(text, errors="coerce")


def tidy(raw):
    """Turn journal rows or a broker CSV into one standard layout."""
    raw = raw.rename(columns=lambda c: str(c).strip().lower())
    raw = raw.rename(columns={"trade_date": "date", "instrument": "symbol", "direction": "side",
                              "net_pnl": "pnl", "initial_risk_usd": "risk"})
    raw = raw.loc[:, ~raw.columns.duplicated()]
    missing = {"date", "symbol", "pnl"} - set(raw.columns)
    if missing:
        raise ValueError(f"Missing column(s): {', '.join(sorted(missing))}")
    out = pd.DataFrame(index=raw.index)
    dates = pd.to_datetime(raw["date"].astype(str), errors="coerce", format="mixed", utc=True)
    out["date"] = dates.dt.tz_localize(None).dt.normalize()
    out["time"] = raw["trade_time"].astype(str) if "trade_time" in raw else ""
    out["pnl"] = numbers(raw["pnl"])
    for col, default in [("symbol", "Unknown"), ("side", "Not set"), ("setup", "Not set"),
                         ("exit_type", "Not set"), ("notes", "")]:
        values = raw[col] if col in raw else pd.Series(default, index=raw.index)
        out[col] = values.fillna(default).astype(str).str.strip().replace("", default)
    risk = numbers(raw["risk"]) if "risk" in raw else pd.Series(np.nan, index=raw.index)
    r = numbers(raw["r_multiple"]) if "r_multiple" in raw else pd.Series(np.nan, index=raw.index)
    out["r_multiple"] = r.fillna(out["pnl"] / risk.where(risk > 0))
    out["partial"] = numbers(raw["partial_pnl"]).fillna(0) if "partial_pnl" in raw else 0.0
    return out.dropna(subset=["date", "pnl"])


def sample():
    rng = np.random.default_rng(42)
    n = 120
    wins = rng.random(n) < .48
    r = np.where(wins, rng.uniform(1.2, 3.5, n), rng.uniform(-1.1, -.8, n)).round(2)
    return pd.DataFrame({"date": pd.bdate_range(end=pd.Timestamp.today(), periods=n),
                         "symbol": rng.choice(["XAUUSD", "EURUSD", "NAS100", "BTCUSD"], n),
                         "side": rng.choice(["Long", "Short"], n),
                         "setup": rng.choice(["Breakout", "Pullback", "Liquidity Sweep"], n),
                         "pnl": (r * 100).round(2), "risk": 100.0, "r_multiple": r})


def chart(fig, title, **layout):
    fig.update_layout(title=title, height=320, margin=dict(l=10, r=10, t=45, b=10), showlegend=False, **layout)
    st.plotly_chart(fig, width="stretch")


def bars(table, title, horizontal=False):
    labels, values = list(table.index), list(table.values)
    x, y = (values, labels) if horizontal else (labels, values)
    chart(go.Figure(go.Bar(x=x, y=y, orientation="h" if horizontal else "v",
                           marker_color=[GREEN if v >= 0 else RED for v in values])), title)


def render(df, analytics, base):
    st.subheader("Trade evaluation dashboard")
    with st.sidebar:
        st.divider()
        st.markdown("**Dashboard data and filters**")
        source = st.radio("Data shown", ["My journal", "Upload CSV", "Sample preview"])
        upload = st.file_uploader("Broker CSV (date, symbol, pnl)", type="csv") if source == "Upload CSV" else None

    try:
        if source == "Sample preview":
            data = tidy(sample())
            st.warning("Simulated sample data. These are not your trades.")
        elif source == "Upload CSV":
            if upload is None:
                st.info("Upload a CSV in the sidebar. It is only viewed here, not saved to your journal.")
                return
            raw = pd.read_csv(upload)
            data = tidy(raw)
            if len(data) < len(raw):
                st.warning(f"{len(raw) - len(data)} row(s) skipped: unreadable date or P&L.")
        else:
            data = tidy(df[df["status"].astype(str).str.lower() == "closed"])
    except Exception as exc:
        st.error(f"Could not read this data: {exc}")
        return
    if data.empty:
        st.info("No closed trades yet. Add one below, or choose Sample preview in the sidebar.")
        return

    data = data.sort_values(["date", "time"]).reset_index(drop=True)
    with st.sidebar:
        first, last = data["date"].min().date(), data["date"].max().date()
        period = st.date_input("Date range", (first, last), min_value=first, max_value=last)
        picks = {}
        for label, col in [("Symbols", "symbol"), ("Setups", "setup"), ("Direction", "side"), ("Exit results", "exit_type")]:
            options = sorted(data[col].unique())
            picks[col] = st.multiselect(label, options, default=options)

    start_day, end_day = (period if len(period) == 2 else (first, last))
    start = base + data.loc[data["date"] < pd.Timestamp(start_day), "pnl"].sum()
    view = data[data["date"].between(pd.Timestamp(start_day), pd.Timestamp(end_day))]
    for col, chosen in picks.items():
        view = view[view[col].isin(chosen)]
    if view.empty:
        st.warning("No trades match these filters.")
        return

    pnl = view["pnl"]
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    equity = pd.Series([start] + list(start + pnl.cumsum()))
    peak = equity.cummax()
    drop = equity - peak
    drop_pct = (drop / peak.where(peak > 0) * 100).fillna(0)
    pf = wins.sum() / -losses.sum() if len(losses) else None
    avg_r = view["r_multiple"].mean()

    k = st.columns(3)
    k[0].metric("Net P&L", money(pnl.sum()), f"{pnl.sum() / start * 100:+.1f}%" if start > 0 else None)
    k[1].metric("Win rate", f"{len(wins) / len(view):.1%}", f"{len(wins)}W / {len(losses)}L / {len(view) - len(wins) - len(losses)}BE",
                delta_color="off")
    k[2].metric("Profit factor", f"{pf:.2f}" if pf is not None else ("No losses" if len(wins) else "—"))
    k = st.columns(3)
    k[0].metric("Expectancy per trade", money(pnl.mean()), None if pd.isna(avg_r) else f"{avg_r:+.2f}R average", delta_color="off")
    k[1].metric("Average win / loss", f"{money(wins.mean() if len(wins) else 0)} / {money(-losses.mean() if len(losses) else 0)}")
    k[2].metric("Max drawdown", money(drop.min()), f"{drop_pct.min():.2f}%", delta_color="off")
    st.caption(f"{len(view)} trades shown. Balance after these trades: {money(equity.iloc[-1])}. "
               "")

    # Slots appear only when a partial or break-even actually happened.
    partials = int((view["partial"] != 0).sum())
    flat = int((view["exit_type"].str.contains("reak-even") | (view["pnl"] == 0)).sum())
    slots = ([("Trades with partials", partials), ("Partial profit banked", money(view["partial"].sum()))] if partials else []) \
        + ([("Break-even exits", flat)] if flat else [])
    if slots:
        for col, (name, value) in zip(st.columns(3), slots):
            col.metric(name, value)

    with st.expander("What these numbers mean"):
        st.markdown("""
- **Net P&L:** total profit or loss after fees.
- **Win rate:** how often a trade made money. BE means break-even.
- **Profit factor:** money won for each dollar lost.
- **Expectancy:** average money per trade.
- **Average R:** result compared with the amount risked.
- **Max drawdown:** biggest fall from a high point.
- **Filters:** choosing only some trades shows results as if you took only those.""")

    x = list(range(len(equity)))
    a, b = st.columns([2, 1])
    with a:
        line = go.Figure(go.Scatter(x=x, y=equity, mode="lines+markers", line=dict(color=TEAL, width=3)))
        line.add_hline(y=start, line_dash="dash", line_color="gray")
        chart(line, "Equity curve", xaxis_title="Trade number")
    with b:
        chart(go.Figure(go.Scatter(x=x, y=drop_pct, fill="tozeroy", line=dict(color=RED))), "Drawdown %")
    a, b, c = st.columns(3)
    with a:
        bars(view.groupby("setup")["pnl"].sum().sort_values(), "P&L by setup", True)
    with b:
        bars(view.groupby("symbol")["pnl"].sum().sort_values(), "P&L by symbol")
    with c:
        bars(view.groupby(view["date"].dt.day_name())["pnl"].sum().reindex(DAYS).dropna(), "P&L by weekday")
    a, b = st.columns(2)
    with a:
        bars(view.groupby(view["date"].dt.strftime("%Y-%m-%d"))["pnl"].sum(), "Daily P&L")
    with b:
        bars(view.groupby("side")["pnl"].sum(), "P&L by direction")

    st.markdown("**Filtered trade log**")
    log = view.iloc[::-1].assign(date=lambda d: d["date"].dt.date)
    st.dataframe(log, width="stretch", hide_index=True)
    st.download_button("⬇ Download filtered trades", log.to_csv(index=False).encode(), "filtered_trades.csv", "text/csv")
