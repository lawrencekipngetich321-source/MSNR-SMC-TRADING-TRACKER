import shutil
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from PIL import Image

import dashboard
import report
from chart_reader import MULTIPLIERS, fetch_link, read_chart

APP_TITLE = "MSNR-SMC Trading System Tracker"
STRATEGY_NAME = "MSNR-SMC TRADING SYSTEM"
DATA_FILE = Path("msnr_smc_trades.csv")
COLUMNS = ("trade_id trade_date trade_time instrument setup direction status entry_price stop_loss take_profit "
           "account_size risk_percent lot_size contract_multiplier open_positions initial_risk_usd "
           "planned_reward_usd planned_rr net_pnl fees r_multiple cumulative_r mae_r mfe_r execution_grade "
           "notes screenshot_name created_at exit_type partial_pnl tp1_positions tp2_positions").split()

BALANCE_FILE = Path("msnr_start_balance.txt")
EXITS = ["Full target (TP1 and TP2)", "Partial: TP1 hit, rest at break-even", "Partial: TP1 hit, rest stopped out",
         "Break-even (closed before any target)", "Stop loss", "Manual amount (other exit)"]
EXPLAIN = {
    "Closed trades": "The number of finished trades in your journal. More trades give more trustworthy statistics; below about thirty, treat every figure as an early clue rather than proven performance.",
    "Win rate": "Out of every hundred closed trades, how many made money after fees. Break-even trades are not wins. A high rate alone does not guarantee profit if your losses are large.",
    "Average win": "The typical amount you make on a winning trade, after fees. Compare it with your average loss: bigger winners let you stay profitable even when you win less often.",
    "Average loss": "The typical amount you lose on a losing trade, including fees. Keeping this small and consistent protects your account and shows that you respect your planned stop loss.",
    "Average R": "Your typical result measured against what you risked. Plus one R means you earned your risk amount; minus one R means you lost the full amount you planned to risk.",
    "Expectancy": "The average money each closed trade has made or lost. A positive number suggests your method has earned so far; a negative number means it has been losing overall.",
    "Profit factor": "Total money won divided by total money lost. Above one means profit overall. For example, two means you won two dollars for every one dollar that you lost.",
    "SQN": "A score for how steady your results are, using average R, how much results vary, and trade count. Higher is better; it needs many trades before it is reliable.",
    "Max drawdown": "The biggest fall from your highest account balance to a later low, shown as a percentage. Smaller is safer, because large falls require even larger gains to recover.",
    "Equity curve": "This line follows your account balance after every closed trade. A steady rise is healthy, while sharp drops show periods where risk or discipline deserves a closer look.",
    "Partials banked": "Profit already secured by positions closed at your first target while other positions stayed open. It is included in each trade result, net profit and your current account balance.",
}
HELP = {
    "instrument": "The market you traded, for example XAUUSD (gold).",
    "direction": "Long means you bought expecting price to rise. Short means you sold expecting it to fall.",
    "mult": "Money gained or lost when price moves 1.00 with one full lot. Gold is usually 100.",
    "entry": "The price where your trade opened.",
    "stop": "The price where you accept the loss and get out.",
    "account": "Your balance now: starting balance plus all closed profits and losses.",
    "lot": "The size of each single position.",
    "count1": "How many positions you close at the first target, 3 times your risk away.",
    "count2": "How many positions you hold for the second target, 5 times your risk away.",
    "exit": "How the trade actually finished.",
    "fees": "Commission and swap your broker charged. These reduce your result.",
    "grade": "A: followed your plan. B: small mistake. F: broke your rules.",
    "mae": "How far price went against you, measured in multiples of your risk.",
    "mfe": "How far price went in your favour, measured in multiples of your risk.",
}


def exit_pnl(kind, each, n1, n2):
    """Return (gross P&L, partial profit banked at TP1). Manual exits return (None, 0)."""
    first = 3 * each * n1
    return {EXITS[0]: (first + 5 * each * n2, first if n2 else 0), EXITS[1]: (first, first),
            EXITS[2]: (first - each * n2, first), EXITS[3]: (0.0, 0.0),
            EXITS[4]: (-each * (n1 + n2), 0.0)}.get(kind, (None, 0.0))


st.set_page_config(page_title=APP_TITLE, page_icon="📈", layout="wide", initial_sidebar_state="expanded")
st.markdown("""<style>
.block-container {padding-top:3.5rem;}
.hero {padding:1rem 1.3rem; border-radius:14px; border:1px solid rgba(13,148,136,.3); margin-bottom:1rem;
       background:linear-gradient(115deg,rgba(13,148,136,.14),rgba(59,130,246,.10));}
div[data-testid="stMetric"] {border:1px solid rgba(128,128,128,.25); border-radius:12px; padding:.7rem .85rem;
       box-shadow:0 1px 4px rgba(0,0,0,.06);}
</style>""", unsafe_allow_html=True)


# ---------------- Data and analytics ----------------
def load_trades():
    if DATA_FILE.exists():
        try:
            return pd.read_csv(DATA_FILE).reindex(columns=COLUMNS).astype(object)
        except Exception:
            backup = DATA_FILE.with_suffix(f".{datetime.now():%Y%m%d%H%M%S}.bak")
            shutil.copy(DATA_FILE, backup)
            st.warning(f"The saved CSV could not be read. A copy was kept as {backup.name}.")
    return pd.DataFrame(columns=COLUMNS, dtype=object)


def save_trades(df):
    r = pd.to_numeric(df["r_multiple"], errors="coerce")
    order = df.sort_values(["trade_date", "trade_time"]).index
    df["cumulative_r"] = r.loc[order].fillna(0).cumsum()
    st.session_state.trades = df[COLUMNS]
    df[COLUMNS].to_csv(DATA_FILE, index=False)


def num(value, default=None):
    try:
        out = float(value)
        return default if pd.isna(out) else out
    except (TypeError, ValueError):
        return default


def money(value):
    return "—" if num(value) is None else f"${value:,.2f}"


def ratio(value, suffix=""):
    if value is None or pd.isna(value):
        return "—"
    return "∞" if value == float("inf") else f"{value:.2f}{suffix}"


def analytics(df):
    c = df[df["status"].astype(str).str.lower() == "closed"].copy()
    for col in ("net_pnl", "r_multiple", "account_size"):
        c[col] = pd.to_numeric(c[col], errors="coerce")
    c = c.dropna(subset=["net_pnl"])
    if c.empty:
        return {}
    c["sort_dt"] = pd.to_datetime(c["trade_date"].astype(str) + " " + c["trade_time"].astype(str), errors="coerce")
    c = c.sort_values(["sort_dt", "created_at"])
    pnl = c["net_pnl"]
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    gp, gl = wins.sum(), -losses.sum()
    base = START
    c["equity_change"] = pnl.cumsum()
    equity = base + c["equity_change"]
    peak = equity.cummax().clip(lower=base)
    dd = ((peak - equity) / peak.where(peak > 0)).max() * 100
    r = c["r_multiple"].dropna()
    std = r.std() if len(r) > 1 else 0
    avg_win = wins.mean() if len(wins) else 0.0
    avg_loss = -losses.mean() if len(losses) else 0.0
    return {"closed": c, "base": base, "total": len(df), "count": len(c), "wins": len(wins),
            "losses": len(losses), "win_rate": len(wins) / len(c) * 100, "net": pnl.sum(),
            "avg_win": avg_win, "avg_loss": avg_loss, "expectancy": pnl.mean(),
            "pf": gp / gl if gl else (float("inf") if gp else None),
            "avg_rr": avg_win / avg_loss if avg_loss else None,
            "max_dd": None if pd.isna(dd) else dd, "avg_r": r.mean() if len(r) else None,
            "sqn": r.mean() / std * min(len(r), 100) ** .5 if std > 0 else None}


def feedback(s):
    exp, pf, wr, sqn, dd = s["expectancy"], s["pf"], s["win_rate"], s["sqn"], s["max_dd"]
    tips = [("success", f"Positive expectancy: {money(exp)} per closed trade.") if exp > 0 else
            ("error", f"Expectancy is {money(exp)} per trade. Review entries, exits and costs.")]
    if pf is None or pf <= 1:
        tips.append(("error", "Profit factor is at or below 1.00."))
    else:
        tips.append(("success" if pf >= 1.5 else "warning", f"Profit factor {ratio(pf)} "
                     + ("(strong)." if pf >= 2 else "(encouraging)." if pf >= 1.5 else "(thin; watch costs).")))
    tips.append(("success" if wr >= 60 else "warning",
                 f"Win rate {wr:.1f}%. Judge it alongside expectancy and average win versus loss."))
    if sqn is None:
        tips.append(("warning", "SQN needs at least two R results that differ."))
    else:
        label = "excellent" if sqn >= 3 else "average to good" if sqn >= 2 else "below average" if sqn >= 1.6 else "weak"
        tips.append(("success" if sqn >= 2 else "warning" if sqn >= 1.6 else "error", f"SQN {sqn:.2f}: {label}."))
    if dd is not None:
        tips.append(("success" if dd <= 5 else "warning" if dd <= 10 else "error", f"Maximum drawdown {dd:.2f}%."))
    return tips


def group(c, column):
    return c.groupby(column, dropna=False).agg(
        trades=("net_pnl", "count"), win_rate=("net_pnl", lambda x: (x > 0).mean() * 100),
        avg_pnl=("net_pnl", "mean"), net_pnl=("net_pnl", "sum"), avg_r=("r_multiple", "mean")
    ).reset_index().sort_values("avg_pnl", ascending=False)


# ---------------- Exports ----------------
# ---------------- State and sidebar ----------------
if "trades" not in st.session_state:
    st.session_state.trades = load_trades()
df = st.session_state.trades.copy()
first = pd.to_numeric(df.sort_values("created_at")["account_size"], errors="coerce").dropna()
saved = num(BALANCE_FILE.read_text(), None) if BALANCE_FILE.exists() else None
with st.sidebar:
    START = st.number_input("Starting account balance (USD)", 0.0,
                            value=saved if saved is not None else float(first.iloc[0]) if len(first) else 10000.0,
                            step=100.0, help="Your balance before the first trade in this journal.")
if len(df) or saved is not None:
    BALANCE_FILE.write_text(str(START))
BALANCE = START + pd.to_numeric(df["net_pnl"], errors="coerce").sum()
stats = analytics(df)

with st.sidebar:
    st.markdown("## 📈 MSNR-SMC")
    st.caption("Trading system journal")
    page = st.radio("Navigation", ["Home", "Statistics", "Trade Log", "Reports"], label_visibility="collapsed")
    st.divider()
    st.caption(f"{STRATEGY_NAME} • Local CSV storage • {len(df)} trades recorded")
    if st.button("↻ Reload saved ledger"):
        st.session_state.trades = load_trades()
        st.rerun()

st.markdown(f'<div class="hero"><h2>{APP_TITLE}</h2>A journal for risk, execution, consistency and performance, '
            'not a signal service.</div>', unsafe_allow_html=True)
for kind, msg in st.session_state.pop("flash", []):
    getattr(st, kind)(msg)

# ---------------- Home ----------------
if page == "Home":
    dashboard.render(df, analytics, START)

    st.divider()
    st.subheader("Add a trade from a chart")
    link = st.text_input("TradingView snapshot link", placeholder="https://www.tradingview.com/x/...")
    uploaded = st.file_uploader("…or upload a chart screenshot", type=["png", "jpg", "jpeg", "webp"])
    source = f"{uploaded.name}-{uploaded.size}" if uploaded else link.strip()
    if source != st.session_state.get("source"):
        st.session_state.update(source=source, ocr={}, image=None, notes="",
                                now=datetime.now().replace(second=0, microsecond=0))
        if source:
            try:
                st.session_state.image = Image.open(uploaded).convert("RGB") if uploaded else fetch_link(link)
                with st.spinner("Reading chart..."):
                    st.session_state.ocr, notes = read_chart(st.session_state.image)
                st.session_state.notes = " ".join(notes)
            except Exception as exc:
                st.session_state.notes = f"Could not open the chart: {exc}"
    ocr, now = st.session_state.ocr, st.session_state.now
    if st.session_state.image is not None:
        st.image(st.session_state.image, width="stretch")
    if st.session_state.notes:
        st.warning(st.session_state.notes)
    if ocr:
        for col, key in zip(st.columns(5), ["instrument", "entry", "stop", "target", "rr"]):
            col.metric(key.upper(), ocr.get(key, "—"))
        if ocr.get("outcome_hint"):
            st.warning(f"Candles appear to reach the {ocr['outcome_hint'].upper()} first. Confirm your actual fill.")

    def parsed(kind, key, fallback):
        try:
            return kind.fromisoformat(ocr[key])
        except (KeyError, TypeError, ValueError):
            return fallback

    st.markdown("#### Position plan: TP1 at 1:3, TP2 at 1:5")
    a, b, d = st.columns(3)
    instrument = a.text_input("Instrument / symbol", str(ocr.get("instrument", "")), help=HELP["instrument"]).strip().upper()
    direction = a.selectbox("Direction", ["Long", "Short"], int(ocr.get("direction") == "Short"), help=HELP["direction"])
    mult = a.number_input("Value per 1.0 price move per lot (USD)", 0.0,
                          value=MULTIPLIERS.get(instrument, 1.0), help=HELP["mult"])
    entry = b.number_input("Entry price", 0.0, value=max(num(ocr.get("entry"), 0.0), 0.0), format="%.3f", help=HELP["entry"])
    stop = b.number_input("Stop-loss price", 0.0, value=max(num(ocr.get("stop"), 0.0), 0.0), format="%.3f", help=HELP["stop"])
    account = max(float(BALANCE), 0.0)
    b.number_input("Current account size (USD)", value=round(float(BALANCE), 2), disabled=True, help=HELP["account"])
    lot = d.number_input("Lot size per position", 0.01, value=0.01, step=0.01, format="%.2f", help=HELP["lot"])
    count1 = d.number_input("Positions for TP1 (1:3)", 0, 100, 1, help=HELP["count1"])
    count2 = d.number_input("Positions for TP2 (1:5)", 0, 100, 1, help=HELP["count2"])

    sign = 1 if direction == "Long" else -1
    move = (entry - stop) * sign
    positions = count1 + count2
    valid = entry > 0 and stop > 0 and move > 0
    if valid:
        tp1, tp2 = entry + sign * 3 * move, entry + sign * 5 * move
        each = move * lot * mult  # risk of one position
        risk, reward = each * positions, each * (3 * count1 + 5 * count2)
        m = st.columns(4)
        m[0].metric("TP1 price", f"{tp1:,.3f}")
        m[1].metric("TP2 price", f"{tp2:,.3f}")
        m[2].metric("Total risk", money(risk), f"{risk / account:.2%} of account" if account else None, delta_color="off")
        m[3].metric("Profit if both targets hit", money(reward))
        if instrument == "XAUUSD":
            # 1 pip = 0.01 price move = $0.01 on 0.01 lot
            pips = move / 0.01
            st.info(f"Gold: {money(lot * mult * 0.01)} per pip on {lot:.2f} lot. Stop {pips:,.0f} pips ({money(each)}), "
                    f"TP1 {3 * pips:,.0f} pips ({money(3 * each)}), TP2 {5 * pips:,.0f} pips ({money(5 * each)}) per position.")
    elif entry > 0 and stop > 0:
        st.error("The stop-loss is on the wrong side of entry for this direction.")

    st.markdown("#### Optional: partial or break-even (tick only if it happened)")
    total_lot = round(lot * positions, 2)
    part_lot = be_lot = part_price = rest_price = 0.0
    a, b = st.columns(2)
    took_part = a.checkbox("I took a partial profit")
    took_be = b.checkbox("I closed some or all at break-even")
    if took_part:
        part_price = a.number_input("Partial exit price", 0.0, value=float(max(entry + sign * 3 * move, 0.0)) if valid else 0.0, format="%.3f")
        part_lot = a.number_input("Lots closed at partial", 0.0, value=float(min(lot * max(count1, 1), total_lot)), step=0.01, format="%.2f")
    if took_be:
        be_lot = b.number_input("Lots closed at break-even (entry price)", 0.0,
                                value=float(max(round(total_lot - part_lot, 2), 0.0)), step=0.01, format="%.2f")
    rest_lot = round(total_lot - part_lot - be_lot, 2)
    used_slots = took_part or took_be
    if used_slots:
        if rest_lot > 0:
            rest_price = st.number_input(f"Exit price for the remaining {rest_lot:.2f} lots", 0.0,
                                         value=float(stop), format="%.3f")
        slot_partial = (part_price - entry) * sign * part_lot * mult
        slot_gross = slot_partial + ((rest_price - entry) * sign * rest_lot * mult if rest_lot > 0 else 0.0)
        st.caption(f"Result from these slots: {money(slot_gross)} before fees. This replaces the Exit result list below.")

    with st.form("trade_entry_form"):
        a, b, d = st.columns(3)
        trade_date = a.date_input("Trade date", parsed(date, "date", now.date()))
        trade_time = a.time_input("Trade time", parsed(time, "time", now.time()), step=300)
        guess = 4 if ocr.get("outcome_hint") == "stop" else None
        kind = b.selectbox("Exit result (closed trades only)", EXITS, guess, placeholder="Choose how it closed", help=HELP["exit"])
        setup = b.text_input("MSNR-SMC setup / model", placeholder="e.g. sweep + displacement + FVG")
        grade = d.selectbox("Execution grade", ["A", "B", "F"], help=HELP["grade"])
        notes_text = d.text_input("Trade notes / rule adherence")
        a, b = st.columns(2)
        fees = a.number_input("Commissions / fees (USD)", 0.0, value=0.0, step=0.1, help=HELP["fees"])
        manual = b.number_input("Manual exit: P&L before fees (USD)", value=0.0, step=1.0)
        banked = b.number_input("Manual exit: of which taken as partials (USD)", 0.0, value=0.0, step=1.0)
        mae = a.number_input("MAE (R)", 0.0, value=0.0, step=0.1, help=HELP["mae"])
        mfe = a.number_input("MFE (R)", 0.0, value=0.0, step=0.1, help=HELP["mfe"])
        submitted = st.form_submit_button("＋ Save trade to journal", type="primary", width="stretch")

    if submitted:
        if not instrument:
            st.error("Enter the instrument / symbol.")
        elif not valid or positions == 0 or mult <= 0:
            st.error("Check entry and stop-loss, the contract value, and use at least one position.")
        elif used_slots and (rest_lot < 0 or (took_part and (part_lot <= 0 or part_price <= 0))
                             or (rest_lot > 0 and rest_price <= 0)):
            st.error("Check the partial / break-even slots: lots cannot exceed the total and prices must be above zero.")
        elif kind is None and not used_slots:
            st.error("Choose the exit result. Only closed trades are recorded.")
        elif not used_slots and kind in EXITS[1:3] and not (count1 and count2):
            st.error("A partial exit needs at least one TP1 position and one TP2 position.")
        else:
            if used_slots:
                gross, partial = slot_gross, slot_partial if took_part else 0.0
                kind = "Partial and break-even" if took_part and took_be else "Partial taken" if took_part else "Break-even exit"
                notes_text += (f" | partial {part_lot:.2f} lot @ {part_price:.3f}" if took_part else "") + \
                              (f" | break-even {be_lot:.2f} lot @ {entry:.3f}" if took_be else "") + \
                              (f" | rest {rest_lot:.2f} lot @ {rest_price:.3f}" if rest_lot > 0 else "")
            else:
                gross, partial = exit_pnl(kind, each, count1, count2)
                if gross is None:
                    gross, partial = manual, banked
            net, status = gross - fees, "Closed"
            if not used_slots and kind in (EXITS[1], EXITS[3]):
                notes_text += f" | Break-even exit at entry {entry:.3f}"
            row = [f"MSNR-{datetime.now():%Y%m%d-%H%M%S-%f}", trade_date.isoformat(), trade_time.strftime("%H:%M:%S"),
                   instrument, setup, direction, status, entry, stop, tp2 if count2 else tp1, account,
                   risk / account * 100 if account else 0, lot * positions,
                   mult, positions, risk, reward, reward / risk, net, fees,
                   net / risk, None, mae or None, mfe or None, grade,
                   f"{notes_text} | TP1 x{count1} @ {tp1:.3f}; TP2 x{count2} @ {tp2:.3f}",
                   source, datetime.now().isoformat(timespec="seconds"), kind, partial, count1, count2]
            save_trades(pd.concat([df, pd.DataFrame([row], columns=COLUMNS, dtype=object)], ignore_index=True))
            used = risk / account * 100 if account else 0
            st.session_state.flash = [("success", "Trade saved."),
                                      ("warning" if used > 1 else "info", f"Estimated risk: {used:.2f}% of account.")]
            st.rerun()

    with st.expander("What each setting means (plain English)"):
        for label, key in [("Instrument", "instrument"), ("Direction", "direction"), ("Contract value", "mult"),
                           ("Entry", "entry"), ("Stop loss", "stop"), ("Account size", "account"), ("Lot size", "lot"),
                           ("TP1 positions", "count1"), ("TP2 positions", "count2"), ("Exit result", "exit"),
                           ("Fees", "fees"), ("Execution grade", "grade"), ("MAE", "mae"), ("MFE", "mfe")]:
            st.markdown(f"**{label}:** {HELP[key]}")

# ---------------- Statistics ----------------
elif page == "Statistics":
    st.subheader("Statistical view")
    if not stats:
        st.info("Statistics require at least one closed trade.")
    else:
        c = stats["closed"]
        partial = pd.to_numeric(c["partial_pnl"], errors="coerce").sum()
        values = [("Closed trades", stats["count"]), ("Win rate", ratio(stats["win_rate"], "%")),
                  ("Average win", money(stats["avg_win"])), ("Average loss", money(stats["avg_loss"])),
                  ("Average R", ratio(stats["avg_r"], "R")), ("Expectancy", money(stats["expectancy"])),
                  ("Profit factor", ratio(stats["pf"])), ("SQN", ratio(stats["sqn"])),
                  ("Max drawdown", ratio(stats["max_dd"], "%")), ("Partials banked", money(partial))]
        for i in range(0, len(values), 2):
            for col, (name, value) in zip(st.columns(2), values[i:i + 2]):
                col.metric(name, value)
                col.caption(EXPLAIN[name])
        for kind, msg in feedback(stats):
            getattr(st, kind)(msg)
        a, b = st.columns(2)
        a.plotly_chart(px.line(c, x="sort_dt", y="equity_change", markers=True, title="Cumulative realized P&L"), width="stretch")
        r = c.dropna(subset=["r_multiple"])
        if not r.empty:
            b.plotly_chart(px.bar(x=list(range(1, len(r) + 1)), y=r["r_multiple"].tolist(), title="R-multiple by trade"), width="stretch")
        t = c.assign(weekday=c["sort_dt"].dt.day_name(), hour=c["sort_dt"].dt.hour)
        st.caption("Groups with only a few trades are not a dependable edge.")
        summary = []
        for heading, column in [("Weekday", "weekday"), ("Entry hour", "hour"), ("Instrument", "instrument"),
                                ("Direction", "direction"), ("Setup", "setup"), ("Execution grade", "execution_grade"),
                                ("Exit result", "exit_type")]:
            st.markdown(f"**By {heading.lower()}** (best average P&L first)")
            table = group(t, column)
            st.dataframe(table, width="stretch", hide_index=True)
            top, low = table.iloc[0], table.iloc[-1]

            def label(row):
                value = row[column]
                if pd.isna(value) or str(value) == "":
                    return "Not recorded"
                return f"{int(value):02d}:00 to {int(value):02d}:59" if column == "hour" else str(value)

            text = (f"Best: **{label(top)}**, averaging {money(top['avg_pnl'])} over {int(top['trades'])} trade(s) "
                    f"with a {top['win_rate']:.0f}% win rate.")
            if len(table) > 1:
                text += f" Weakest: {label(low)}, averaging {money(low['avg_pnl'])}."
            if top["trades"] < 5:
                text += " Too few trades to rely on yet."
            st.info(text.replace("$", r"\$"))
            if column in ("weekday", "hour", "instrument", "setup") and top["avg_pnl"] > 0:
                summary.append(f"{heading.lower()} {label(top)}")
        st.markdown("### General view")
        state = "profitable" if stats["net"] > 0 else "at break-even" if stats["net"] == 0 else "losing"
        view = (f"Over {stats['count']} closed trade(s) you are {state}, with a net result of {money(stats['net'])}. "
                + (f"Your strongest areas so far are: {', '.join(summary)}. " if summary else "No group is profitable yet. ")
                + ("Collect at least 30 trades before changing your rules." if stats["count"] < 30 else
                   "Focus on the strongest groups and review the weakest ones."))
        st.write(view.replace("$", r"\$"))

# ---------------- Trade log ----------------
elif page == "Trade Log":
    st.subheader("Trade ledger")
    if df.empty:
        st.info("No trades have been recorded.")
    else:
        st.dataframe(df, width="stretch", hide_index=True)
        st.download_button("⬇ Download full CSV ledger", df.to_csv(index=False).encode(), "msnr_smc_trade_ledger.csv", "text/csv")
        st.markdown("### Edit or delete an entry")
        grades = ["A", "B", "F"]
        for idx, row in df.iloc[::-1].iterrows():
            k = f"{row['trade_id']}_{idx}"
            title = (f"{row['trade_date']} {row['trade_time']} • {row['instrument']} {row['direction']} • "
                     f"{'Not recorded' if pd.isna(row['exit_type']) else row['exit_type']} • {money(num(row['net_pnl']))}")
            with st.expander(title), st.form(f"form_{k}"):
                old_fees = num(row["fees"], 0.0)
                saved_kind = row["exit_type"]
                choices = EXITS + ([saved_kind] if isinstance(saved_kind, str) and saved_kind not in EXITS else [])
                kind = st.selectbox("Exit result", choices, choices.index(saved_kind) if saved_kind in choices else 5, key=f"exit_{k}")
                st.caption(f"Partials banked: {money(num(row['partial_pnl'], 0.0))}. Choosing a non-manual exit recalculates the P&L.")
                gross = st.number_input("P&L before fees (manual exit only)", value=num(row["net_pnl"], -old_fees) + old_fees, step=1.0, key=f"gross_{k}")
                fees = st.number_input("Fees / commissions (USD)", value=old_fees, step=0.1, key=f"fees_{k}")
                mae = st.number_input("MAE (R)", 0.0, value=num(row["mae_r"], 0.0), step=0.1, key=f"mae_{k}")
                mfe = st.number_input("MFE (R)", 0.0, value=num(row["mfe_r"], 0.0), step=0.1, key=f"mfe_{k}")
                grade = st.selectbox("Execution grade", grades, grades.index(row["execution_grade"]) if row["execution_grade"] in grades else 1, key=f"grade_{k}")
                notes_text = st.text_input("Notes", "" if pd.isna(row["notes"]) else str(row["notes"]), key=f"notes_{k}")
                confirm = st.checkbox("Tick to confirm deletion (cannot be undone)", key=f"confirm_{k}")
                a, b = st.columns(2)
                update = a.form_submit_button("💾 Save changes", type="primary", width="stretch", key=f"save_{k}")
                delete = b.form_submit_button("🗑 Delete entry", width="stretch", key=f"delete_{k}")
            if delete:
                if confirm:
                    save_trades(df.drop(index=idx).reset_index(drop=True))
                    st.session_state.flash = [("success", "Trade deleted.")]
                    st.rerun()
                st.error("Tick the confirmation box in that entry, then press Delete again.")
            if update:
                risk = num(row["initial_risk_usd"])
                n1, n2 = num(row["tp1_positions"]), num(row["tp2_positions"])
                partial = num(row["partial_pnl"], 0.0)
                if kind in EXITS[:5]:
                    if n1 is None or n2 is None or not risk:
                        st.error("This older entry has no TP position counts. Use Manual amount.")
                        st.stop()
                    gross, partial = exit_pnl(kind, risk / (n1 + n2), n1, n2)
                net = gross - fees
                changes = {"status": "Closed", "exit_type": kind, "partial_pnl": partial, "fees": fees, "net_pnl": net, "mae_r": mae or None, "mfe_r": mfe or None,
                           "r_multiple": net / risk if risk else None,
                           "execution_grade": grade, "notes": notes_text}
                for key, value in changes.items():
                    df.at[idx, key] = value
                save_trades(df)
                st.session_state.flash = [("success", "Trade updated.")]
                st.rerun()

# ---------------- Reports ----------------
else:
    st.subheader("Export and print reports")
    st.caption("Verify chart-read values, contract value and net P&L before exporting. Use Ctrl+P to print.")
    a, b = st.columns(2)
    a.download_button("⬇ Download PDF report", report.create_pdf(stats, START, feedback(stats) if stats else [], EXPLAIN), "MSNR_SMC_Performance_Report.pdf",
                      "application/pdf", width="stretch")
    b.download_button("⬇ Download 10-slide PowerPoint", report.create_pptx(stats, START, feedback(stats) if stats else [], EXPLAIN), "MSNR_SMC_10_Slide_Performance.pptx",
                      "application/vnd.openxmlformats-officedocument.presentationml.presentation", width="stretch")
    st.metric("Closed trades in report", stats.get("count", 0))

st.divider()
st.caption("Local CSV journal • Educational analytics only. No trading signals or guaranteed results.")
