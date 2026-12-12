import io
import shutil
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from PIL import Image

from chart_reader import MULTIPLIERS, fetch_link, read_chart

APP_TITLE = "MSNR-SMC Trading System Tracker"
STRATEGY_NAME = "MSNR-SMC TRADING SYSTEM"
DATA_FILE = Path("msnr_smc_trades.csv")
COLUMNS = ("trade_id trade_date trade_time instrument setup direction status entry_price stop_loss take_profit "
           "account_size risk_percent lot_size contract_multiplier open_positions initial_risk_usd "
           "planned_reward_usd planned_rr net_pnl fees r_multiple cumulative_r mae_r mfe_r execution_grade "
           "notes screenshot_name created_at").split()

st.set_page_config(page_title=APP_TITLE, page_icon="📈", layout="wide", initial_sidebar_state="expanded")
st.markdown("""<style>
.stApp {background:#0f1115; color:#e6e9ef;}
[data-testid="stSidebar"] {background:#171a20;}
.block-container {padding-top:3.5rem;}
.hero {padding:1rem 1.3rem; border-radius:14px; border:1px solid #2a3340; margin-bottom:1rem;
       background:linear-gradient(115deg,rgba(34,211,238,.14),rgba(55,105,180,.08));}
div[data-testid="stMetric"] {border:1px solid #2a3340; border-radius:12px; padding:.7rem .85rem; background:#171a20;}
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
    sizes = c["account_size"].dropna()
    base = sizes.iloc[0] if len(sizes) else 0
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
def create_pdf(s):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    styles = getSampleStyleSheet()
    para = lambda t, k="BodyText": Paragraph(escape(t), styles[k])

    def table(rows):
        t = Table(rows, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#174c48")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                               ("GRID", (0, 0), (-1, -1), .3, colors.lightgrey)]))
        return t

    story = [para(STRATEGY_NAME, "Title"), para(f"Performance report, {datetime.now():%d %b %Y %H:%M}", "Heading2")]
    if not s:
        story.append(para("No closed trades with net P&L are available yet."))
    else:
        story.append(table([["Metric", "Result"], ["Closed trades", s["count"]], ["Win rate", f"{s['win_rate']:.2f}%"],
                            ["Net P&L", money(s["net"])], ["Expectancy", money(s["expectancy"])],
                            ["Profit factor", ratio(s["pf"])], ["Average win/loss", ratio(s["avg_rr"])],
                            ["Maximum drawdown", ratio(s["max_dd"], "%")], ["SQN", ratio(s["sqn"])]]))
        story.append(para("System feedback", "Heading2"))
        story += [para("• " + msg) for _, msg in feedback(s)]
        story.append(para("Recent trades", "Heading2"))
        rows = [["Date", "Time", "Instrument", "Direction", "Net P&L", "R"]]
        rows += [[str(t.trade_date), str(t.trade_time), str(t.instrument), str(t.direction), money(t.net_pnl),
                  ratio(t.r_multiple, "R")] for t in s["closed"].tail(35).itertuples()]
        story.append(table(rows))
    story += [para("Methodology and limitations", "Heading2"),
              para("Results come from journal entries. Chart reading is an aid, not a verified data feed. Risk depends "
                   "on the contract value entered. SQN caps the trade count at 100. Past patterns do not predict results.")]
    buf = io.BytesIO()
    SimpleDocTemplate(buf).build(story)
    return buf.getvalue()


def create_pptx(s):
    from pptx import Presentation
    from pptx.util import Pt

    if s:
        stats = [
            ("Executive summary", [f"Trades logged: {s['total']}", f"Closed trades: {s['count']}", f"Net P&L: {money(s['net'])}"]),
            ("Win rate", [f"Win rate: {s['win_rate']:.2f}%", f"Winners: {s['wins']}", f"Losers: {s['losses']}"]),
            ("Expectancy", [f"{money(s['expectancy'])} per closed trade", "Average realized result per trade."]),
            ("Profit factor", [f"Profit factor: {ratio(s['pf'])}", "1.5+ is solid, 2.0+ is strong."]),
            ("Average win / loss", [f"Average win: {money(s['avg_win'])}", f"Average loss: {money(s['avg_loss'])}", f"Ratio: {ratio(s['avg_rr'])}"]),
            ("Drawdown", [f"Maximum drawdown: {ratio(s['max_dd'], '%')}", "Decline from a prior equity peak."]),
            ("R-multiple review", [f"Average R: {ratio(s['avg_r'], 'R')}", f"SQN: {ratio(s['sqn'])}", "R = net P&L ÷ initial risk."]),
        ]
    else:
        stats = [(t, ["Requires closed trades with net P&L."]) for t in
                 ("Executive summary", "Win rate", "Expectancy", "Profit factor", "Average win / loss", "Drawdown", "R-multiple review")]
    guide = [
        ("SQN interpretation", ["1.6–1.9: below average but tradable.", "2.0–2.9: average to good.", "3.0+: excellent."]),
        ("Weekly timing", ["Compare weekday and hour groups.", "Small groups are observations, not conclusions."]),
        ("Execution quality", ["A: followed the plan.", "B: minor hesitation or slippage.", "F: broke the rules."]),
        ("Risk controls", ["Define the stop before entry.", "Review account risk and total open exposure."]),
        ("MAE and MFE", ["Maximum adverse and favourable excursion in R.", "Use them to assess stops and targets."]),
        ("MSNR-SMC setup review", ["Tag every trade with its setup.", "Compare by instrument, direction and setup."]),
        ("Next review", ["Review in blocks of 20–30 trades.", "Do not change rules after one or two outcomes."]),
    ]
    prs = Presentation()
    cover = (STRATEGY_NAME, ["Trading journal and system review", f"Generated {datetime.now():%d %B %Y}"])
    for title, bullets in [cover] + stats + guide:  # 15 slides
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        body.text = "\n".join(bullets)
        for p in body.paragraphs:
            p.font.size = Pt(22)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------------- State and sidebar ----------------
if "trades" not in st.session_state:
    st.session_state.trades = load_trades()
df = st.session_state.trades.copy()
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
    st.subheader("Analytics overview")
    sizes = pd.to_numeric(df["account_size"], errors="coerce").dropna()
    base = stats.get("base") or (sizes.iloc[0] if len(sizes) else 10000.0)
    c = stats.get("closed")
    today = c.loc[c["trade_date"].astype(str) == date.today().isoformat(), "net_pnl"].sum() if stats else 0.0
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Current equity", money(base + stats.get("net", 0)), f"{stats.get('net', 0) / base * 100:+.2f}%")
    k2.metric("P&L for trades dated today", money(today))
    k3.metric("Win rate", ratio(stats.get("win_rate"), "%"))
    k4.metric("Profit factor", ratio(stats.get("pf")))
    left, right = st.columns([2.2, 1])
    with left, st.container(border=True):
        st.markdown("**Equity curve**")
        if stats:
            y = [base] + (base + c["equity_change"]).tolist()
            fig = px.line(x=list(range(len(y))), y=y, markers=True, template="plotly_dark")
            fig.update_traces(line_color="#22d3ee", line_width=3)
            fig.update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0), xaxis_title="Closed trade", yaxis_title=None)
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("The curve appears after your first closed trade.")
    with right, st.container(border=True):
        st.markdown("**System evaluation**")
        dd, n = stats.get("max_dd") or 0.0, stats.get("count", 0)
        grades = df["execution_grade"].dropna()
        share = float((grades == "A").mean()) if len(grades) else 0.0
        st.progress(float(min(dd / 10, 1)), text=f"Max drawdown {dd:.2f}% (full at 10%)")
        st.progress(min(n / 30, 1.0), text=f"Sample {n} of 30 closed trades")
        st.progress(share, text=f"A-grade execution {share:.0%}")
        st.caption(f"Open positions: {(df['status'] == 'Open').sum()}")
    st.markdown("**Recent trades**")
    st.dataframe(df[["instrument", "direction", "trade_date", "trade_time", "lot_size", "entry_price", "stop_loss",
                     "take_profit", "planned_rr", "net_pnl"]].tail(8).iloc[::-1], width="stretch", hide_index=True)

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

    with st.form("trade_entry_form"):
        a, b, d = st.columns(3)
        trade_date = a.date_input("Trade date", parsed(date, "date", now.date()))
        trade_time = a.time_input("Trade time", parsed(time, "time", now.time()), step=300)
        instrument = a.text_input("Instrument / symbol", str(ocr.get("instrument", "")))
        direction = b.selectbox("Direction", ["Long", "Short"], int(ocr.get("direction") == "Short"))
        status = b.selectbox("Position status", ["Open", "Closed"], int("outcome_hint" in ocr))
        setup = b.text_input("MSNR-SMC setup / model", placeholder="e.g. sweep + displacement + FVG")
        positions = d.number_input("Total open positions after this entry", 0, 100, 1)
        grade = d.selectbox("Execution grade", ["A", "B", "F"])
        notes_text = d.text_input("Trade notes / rule adherence")
        a, b, d = st.columns(3)
        entry = a.number_input("Entry price", 0.0, value=max(num(ocr.get("entry"), 0.0), 0.0), format="%.5f")
        stop = a.number_input("Stop-loss price", 0.0, value=max(num(ocr.get("stop"), 0.0), 0.0), format="%.5f")
        target = a.number_input("Take-profit price", 0.0, value=max(num(ocr.get("target"), 0.0), 0.0), format="%.5f")
        account = b.number_input("Account size", 0.0, value=10000.0, step=100.0)
        risk_pct = b.number_input("Planned account risk (%)", 0.0, 100.0, 1.0, 0.1)
        lot = b.number_input("Lot size (0 = size from risk %)", 0.0, value=0.0, format="%.3f")
        mult = d.number_input("Value per 1.0 price move per lot (USD)", 0.0,
                              value=MULTIPLIERS.get(ocr.get("instrument"), 1.0), help="Confirm with your broker.")
        fees = d.number_input("Commissions / fees (USD)", 0.0, value=0.0, step=0.1)
        gross = d.number_input("P&L before fees (0 = estimate from chart outcome)", value=0.0, step=1.0)
        a, b = st.columns(2)
        mae = a.number_input("MAE (R)", 0.0, value=0.0, step=0.1)
        mfe = b.number_input("MFE (R)", 0.0, value=0.0, step=0.1)
        submitted = st.form_submit_button("＋ Save trade to journal", type="primary", width="stretch")

    if submitted:
        sign = 1 if direction == "Long" else -1
        risk_move, reward_move = (entry - stop) * sign, (target - entry) * sign
        if not instrument.strip():
            st.error("Enter the instrument / symbol.")
        elif min(entry, stop, target) <= 0 or risk_move <= 0 or reward_move <= 0:
            st.error("Check entry, stop-loss and take-profit: they must be positive and match the direction.")
        elif mult <= 0 or (lot <= 0 and account * risk_pct <= 0):
            st.error("Enter a contract value, plus a lot size or an account size and risk %.")
        else:
            lot = lot or account * risk_pct / 100 / (risk_move * mult)
            risk, reward = risk_move * lot * mult, reward_move * lot * mult
            if gross == 0:
                gross = {"stop": -risk, "target": reward}.get(ocr.get("outcome_hint"), 0.0)
            net = gross - fees if status == "Closed" else None
            row = [f"MSNR-{datetime.now():%Y%m%d-%H%M%S-%f}", trade_date.isoformat(), trade_time.strftime("%H:%M:%S"),
                   instrument.strip().upper(), setup, direction, status, entry, stop, target, account, risk_pct, lot,
                   mult, positions, risk, reward, reward_move / risk_move, net, fees,
                   None if net is None else net / risk, None, mae or None, mfe or None, grade, notes_text,
                   source, datetime.now().isoformat(timespec="seconds")]
            save_trades(pd.concat([df, pd.DataFrame([row], columns=COLUMNS, dtype=object)], ignore_index=True))
            used = risk / account * 100 if account else 0
            st.session_state.flash = [("success", "Trade saved."),
                                      ("warning" if used > 1 else "info", f"Estimated risk: {used:.2f}% of account.")]
            st.rerun()

    with st.expander("Metric definitions"):
        st.markdown("""
- **1R:** price distance to stop × lot size × contract value.
- **Planned R:R:** reward distance ÷ risk distance.
- **R-multiple:** net P&L ÷ initial risk.
- **Expectancy:** average net result per closed trade.
- **Profit factor:** gross wins ÷ gross losses.
- **Maximum drawdown:** largest peak-to-trough equity decline.
- **SQN:** (average R ÷ standard deviation of R) × √min(trades, 100).
- **MAE / MFE:** maximum adverse / favourable excursion in R.""")

# ---------------- Statistics ----------------
elif page == "Statistics":
    st.subheader("Statistical view")
    if not stats:
        st.info("Statistics require at least one closed trade.")
    else:
        c = stats["closed"]
        k = st.columns(4)
        k[0].metric("Closed trades", stats["count"])
        k[1].metric("Average win", money(stats["avg_win"]))
        k[2].metric("Average loss", money(stats["avg_loss"]))
        k[3].metric("Average R", ratio(stats["avg_r"], "R"))
        for kind, msg in feedback(stats):
            getattr(st, kind)(msg)
        a, b = st.columns(2)
        a.plotly_chart(px.line(c, x="sort_dt", y="equity_change", markers=True, title="Cumulative realized P&L"), width="stretch")
        r = c.dropna(subset=["r_multiple"])
        if not r.empty:
            b.plotly_chart(px.bar(x=list(range(1, len(r) + 1)), y=r["r_multiple"].tolist(), title="R-multiple by trade"), width="stretch")
        t = c.assign(weekday=c["sort_dt"].dt.day_name(), hour=c["sort_dt"].dt.hour)
        st.caption("Groups with only a few trades are not a dependable edge.")
        for heading, column in [("Weekday", "weekday"), ("Entry hour", "hour"), ("Instrument", "instrument"),
                                ("Direction", "direction"), ("Setup", "setup"), ("Execution grade", "execution_grade")]:
            st.markdown(f"**By {heading.lower()}** (best average P&L first)")
            st.dataframe(group(t, column), width="stretch", hide_index=True)

# ---------------- Trade log ----------------
elif page == "Trade Log":
    st.subheader("Trade ledger")
    if df.empty:
        st.info("No trades have been recorded.")
    else:
        st.dataframe(df, width="stretch", hide_index=True)
        st.download_button("⬇ Download full CSV ledger", df.to_csv(index=False).encode(), "msnr_smc_trade_ledger.csv", "text/csv")
        selected = st.selectbox("Select trade ID", df["trade_id"].astype(str).tolist())
        idx = df.index[df["trade_id"].astype(str) == selected][0]
        row = df.loc[idx]
        old_fees = num(row["fees"], 0.0)
        with st.form(f"update_{selected}"):
            status = st.selectbox("Status", ["Open", "Closed"], int(row["status"] == "Closed"))
            gross = st.number_input("P&L before fees (USD)", value=num(row["net_pnl"], -old_fees) + old_fees, step=1.0)
            fees = st.number_input("Fees / commissions (USD)", value=old_fees, step=0.1)
            mae = st.number_input("MAE (R)", 0.0, value=num(row["mae_r"], 0.0), step=0.1)
            mfe = st.number_input("MFE (R)", 0.0, value=num(row["mfe_r"], 0.0), step=0.1)
            grades = ["A", "B", "F"]
            grade = st.selectbox("Execution grade", grades, grades.index(row["execution_grade"]) if row["execution_grade"] in grades else 1)
            notes_text = st.text_input("Notes", "" if pd.isna(row["notes"]) else str(row["notes"]))
            update = st.form_submit_button("Save trade update", type="primary")
        if update:
            net = gross - fees if status == "Closed" else None
            risk = num(row["initial_risk_usd"])
            changes = {"status": status, "fees": fees, "net_pnl": net, "mae_r": mae or None, "mfe_r": mfe or None,
                       "r_multiple": net / risk if net is not None and risk else None,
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
    a.download_button("⬇ Download PDF report", create_pdf(stats), "MSNR_SMC_Performance_Report.pdf",
                      "application/pdf", width="stretch")
    b.download_button("⬇ Download 15-slide PowerPoint", create_pptx(stats), "MSNR_SMC_15_Slide_Performance.pptx",
                      "application/vnd.openxmlformats-officedocument.presentationml.presentation", width="stretch")
    st.metric("Closed trades in report", stats.get("count", 0))

st.divider()
st.caption("Local CSV journal • Educational analytics only. No trading signals or guaranteed results.")
