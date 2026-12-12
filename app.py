import io
import re
import json
from datetime import datetime, date, time
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from PIL import Image, ImageOps, ImageEnhance

# Optional OCR. The app remains usable when Tesseract is not installed.
try:
    import pytesseract
    OCR_AVAILABLE = True
except Exception:
    pytesseract = None
    OCR_AVAILABLE = False

APP_TITLE = "MSNR-SMC Trading System Tracker"
DATA_FILE = Path("msnr_smc_trades.csv")
STRATEGY_NAME = "MSNR-SMC TRADING SYSTEM"

st.set_page_config(
    page_title=APP_TITLE,
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ----------------------------- Styling ---------------------------------------
st.markdown("""
<style>
    .block-container {padding-top: 1.35rem; padding-bottom: 2rem;}
    [data-testid="stSidebar"] {border-right: 1px solid rgba(120,120,120,.18);}
    .hero {padding: 1.1rem 1.3rem; border-radius: 14px;
           background: linear-gradient(115deg, rgba(16,124,106,.16), rgba(55,105,180,.10));
           border: 1px solid rgba(100,140,150,.25); margin-bottom: 1rem;}
    .hero h1 {margin: 0 0 .2rem 0; font-size: 1.75rem;}
    .muted {color: #8b949e; font-size: .9rem;}
    .metric-note {font-size:.82rem; color: #8b949e;}
    .good {color:#15966d; font-weight:700;}
    .warn {color:#c58a18; font-weight:700;}
    .bad {color:#d9534f; font-weight:700;}
    div[data-testid="stMetric"] {border:1px solid rgba(128,128,128,.18);
      padding: .75rem .85rem; border-radius: 12px; background: rgba(128,128,128,.035);}
</style>
""", unsafe_allow_html=True)

COLUMNS = [
    "trade_id", "trade_date", "trade_time", "instrument", "setup", "direction",
    "status", "entry_price", "stop_loss", "take_profit", "account_size",
    "risk_percent", "lot_size", "contract_multiplier", "open_positions",
    "initial_risk_usd", "planned_reward_usd", "planned_rr", "net_pnl",
    "fees", "r_multiple", "cumulative_r", "mae_r", "mfe_r",
    "execution_grade", "notes", "screenshot_name", "created_at"
]

# ----------------------------- Data helpers ----------------------------------
def load_trades():
    if DATA_FILE.exists():
        try:
            df = pd.read_csv(DATA_FILE)
            for col in COLUMNS:
                if col not in df.columns:
                    df[col] = None
            return df[COLUMNS]
        except Exception:
            st.warning("The saved CSV could not be read. A fresh trade ledger will be used.")
    return pd.DataFrame(columns=COLUMNS)


def save_trades(df):
    df.to_csv(DATA_FILE, index=False)


def numeric(value):
    try:
        if pd.isna(value) or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def safe_div(a, b):
    return a / b if b not in (None, 0) and pd.notna(b) else None


def calculate_setup(direction, entry, stop, target, lot, multiplier, account, risk_pct):
    if None in (entry, stop, target):
        return None, None, None, ["Enter entry, stop-loss and take-profit prices to calculate the setup."]
    if direction == "Long":
        risk_distance = entry - stop
        reward_distance = target - entry
    else:
        risk_distance = stop - entry
        reward_distance = entry - target

    warnings = []
    if risk_distance <= 0:
        warnings.append("Stop-loss is on the wrong side of entry for this direction.")
    if reward_distance <= 0:
        warnings.append("Take-profit is on the wrong side of entry for this direction.")
    if risk_distance <= 0 or reward_distance <= 0:
        return None, None, None, warnings

    risk_cash = risk_distance * lot * multiplier if lot and multiplier else None
    reward_cash = reward_distance * lot * multiplier if lot and multiplier else None
    rr = reward_distance / risk_distance
    if risk_cash is not None and account:
        actual_pct = (risk_cash / account) * 100
        if actual_pct > 2:
            warnings.append(f"Estimated risk is {actual_pct:.2f}% of account equity (high relative exposure).")
        elif actual_pct > 1:
            warnings.append(f"Estimated risk is {actual_pct:.2f}% of account equity (elevated exposure).")
        else:
            warnings.append(f"Estimated risk is {actual_pct:.2f}% of account equity.")
    if rr < 1:
        warnings.append("Planned reward is smaller than planned risk (R:R below 1:1).")
    elif rr >= 2:
        warnings.append("Planned R:R is 2:1 or better.")
    return risk_cash, reward_cash, rr, warnings


def ocr_screenshot(image):
    """Best-effort OCR. Detected values are suggestions and must be checked."""
    if not OCR_AVAILABLE:
        return {}, "OCR package is not installed. Enter the values manually."
    try:
        img = ImageOps.grayscale(image)
        img = ImageEnhance.Contrast(img).enhance(2.0)
        text = pytesseract.image_to_string(img, config="--psm 6")
    except Exception as exc:
        return {}, f"OCR could not read this image: {exc}"

    found = {}
    # TradingView position tool labels commonly contain these phrases.
    patterns = {
        # TradingView's "Target:" and "Stop:" labels often show DISTANCE,
        # not the actual price level. Preserve them as distances only.
        "target_distance": [r"Target:\s*[-+]?\d[\d,]*(?:\.\d+)?"],
        "stop_distance": [r"Stop:\s*[-+]?\d[\d,]*(?:\.\d+)?"],
        "net_pnl": [
            r"Closed\s*PnL:\s*[-+]?\$?\s*[-+]?\d[\d,]*(?:\.\d+)?",
            r"PnL:\s*[-+]?\$?\s*[-+]?\d[\d,]*(?:\.\d+)?",
        ],
        "lot_size": [r"Qty:\s*([-+]?\d[\d,]*(?:\.\d+)?)"],
        "planned_rr": [r"Risk/reward\s*ratio:\s*([-+]?\d+(?:\.\d+)?)"],
    }
    for key, regs in patterns.items():
        for pattern in regs:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                number = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", match.group(0))
                if number:
                    found[key] = float(number.group(0).replace(",", ""))
                    break

    # The chart's price-axis labels are not reliably distinguishable from candles.
    # Target/Stop tool labels are distances, not necessarily price levels.
    # Do not guess entry, instrument, account size, direction or actual SL/TP prices.
    found["_ocr_text"] = text[:2500]
    return found, "OCR completed. Review every detected value before saving; chart screenshots can be ambiguous."


def fmt_money(value):
    return "—" if value is None or pd.isna(value) else f"${value:,.2f}"


def build_analytics(df):
    if df.empty:
        return {}
    closed = df[df["status"].astype(str).str.lower().eq("closed")].copy()
    if closed.empty:
        return {"closed": closed, "total": len(df)}
    for c in ["net_pnl", "initial_risk_usd", "r_multiple"]:
        closed[c] = pd.to_numeric(closed[c], errors="coerce")
    closed = closed.dropna(subset=["net_pnl"])
    if closed.empty:
        return {"closed": closed, "total": len(df)}

    wins = closed[closed.net_pnl > 0]
    losses = closed[closed.net_pnl < 0]
    gross_profit = wins.net_pnl.sum()
    gross_loss = abs(losses.net_pnl.sum())
    win_rate = len(wins) / len(closed) * 100
    avg_win = wins.net_pnl.mean() if len(wins) else 0.0
    avg_loss = abs(losses.net_pnl.mean()) if len(losses) else 0.0
    expectancy = (win_rate / 100 * avg_win) - ((1 - win_rate / 100) * avg_loss)
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else (float("inf") if gross_profit > 0 else None)
    avg_rr = avg_win / avg_loss if avg_loss > 0 else None

    # Equity curve based on realized P&L, ordered chronologically.
    closed["sort_dt"] = pd.to_datetime(
        closed["trade_date"].astype(str) + " " + closed["trade_time"].astype(str),
        errors="coerce"
    )
    closed = closed.sort_values(["sort_dt", "created_at"], na_position="last")
    closed["equity_change"] = closed["net_pnl"].fillna(0).cumsum()
    closed["equity_peak"] = closed["equity_change"].cummax()
    closed["drawdown_cash"] = closed["equity_change"] - closed["equity_peak"]
    # Drawdown percentage uses a starting equity reference where available.
    starting_equity = pd.to_numeric(closed["account_size"], errors="coerce").dropna()
    base = starting_equity.iloc[0] if len(starting_equity) else 0
    equity = base + closed["equity_change"]
    peak_equity = equity.cummax()
    dd_pct = ((equity - peak_equity) / peak_equity.replace(0, pd.NA)) * 100
    closed["drawdown_pct"] = dd_pct
    max_dd = abs(dd_pct.min()) if dd_pct.notna().any() else None

    r_values = pd.to_numeric(closed["r_multiple"], errors="coerce").dropna()
    expectancy_r = r_values.mean() if len(r_values) else None
    std_r = r_values.std(ddof=1) if len(r_values) > 1 else None
    sqn = (expectancy_r / std_r) * (min(len(r_values), 100) ** 0.5) if std_r and std_r > 0 else None

    return {
        "closed": closed, "total": len(df), "closed_count": len(closed),
        "wins": len(wins), "losses": len(losses), "win_rate": win_rate,
        "gross_profit": gross_profit, "gross_loss": gross_loss,
        "net_profit": closed.net_pnl.sum(), "avg_win": avg_win,
        "avg_loss": avg_loss, "expectancy": expectancy,
        "profit_factor": profit_factor, "avg_rr": avg_rr,
        "max_dd": max_dd, "expectancy_r": expectancy_r, "sqn": sqn,
    }


def metric_feedback(stats):
    if not stats or not stats.get("closed_count"):
        return ["Close and record trades to unlock meaningful system-performance feedback."]
    tips = []
    wr = stats["win_rate"]
    pf = stats["profit_factor"]
    exp = stats["expectancy"]
    sqn = stats["sqn"]
    dd = stats["max_dd"]

    if exp > 0:
        tips.append(("good", f"Positive expectancy: average realized result is {fmt_money(exp)} per closed trade."))
    else:
        tips.append(("bad", f"Negative or zero expectancy: average realized result is {fmt_money(exp)} per closed trade. Review entries, exits and costs."))

    if pf is not None and pf >= 2:
        tips.append(("good", f"Strong profit factor ({pf:.2f}): gross profits are at least twice gross losses."))
    elif pf is not None and pf >= 1.5:
        tips.append(("good", f"Profit factor {pf:.2f}: encouraging, but continue collecting a larger sample."))
    elif pf is not None and pf > 1:
        tips.append(("warn", f"Profit factor {pf:.2f}: positive but relatively thin; costs and slippage may matter."))
    else:
        tips.append(("bad", "Profit factor is at or below 1.00; gross losses equal or exceed gross profits."))

    if wr >= 60:
        tips.append(("good", f"Win rate {wr:.1f}% is high in this sample. Check average win versus average loss too."))
    elif wr >= 45:
        tips.append(("warn", f"Win rate {wr:.1f}% is moderate. Judge it alongside expectancy and R:R."))
    else:
        tips.append(("warn", f"Win rate {wr:.1f}% is low; a low win rate can still work only if average wins sufficiently outweigh losses."))

    if sqn is not None:
        if sqn >= 3:
            tips.append(("good", f"SQN {sqn:.2f}: excellent-range score under the supplied guide."))
        elif sqn >= 2:
            tips.append(("good", f"SQN {sqn:.2f}: average-to-good range under the supplied guide."))
        elif sqn >= 1.6:
            tips.append(("warn", f"SQN {sqn:.2f}: below-average/tradable range in the supplied guide."))
        else:
            tips.append(("bad", f"SQN {sqn:.2f}: weak consistency/expectancy in this sample."))
    else:
        tips.append(("warn", "SQN needs at least two valid R-multiple results with non-zero variation."))

    if dd is not None:
        if dd <= 5:
            tips.append(("good", f"Maximum drawdown is {dd:.2f}% in the recorded equity series."))
        elif dd <= 10:
            tips.append(("warn", f"Maximum drawdown is {dd:.2f}%; monitor recovery and position sizing."))
        else:
            tips.append(("bad", f"Maximum drawdown is {dd:.2f}%; this is a substantial decline in the recorded equity series."))
    return tips


def weekly_best_time(closed):
    if closed.empty:
        return None, None
    x = closed.copy()
    x["trade_date"] = pd.to_datetime(x["trade_date"], errors="coerce")
    x["weekday"] = x["trade_date"].dt.day_name()
    x["hour"] = pd.to_datetime(x["trade_time"].astype(str), format="%H:%M:%S", errors="coerce").dt.hour
    x["net_pnl"] = pd.to_numeric(x["net_pnl"], errors="coerce")
    x["r_multiple"] = pd.to_numeric(x["r_multiple"], errors="coerce")
    day = x.groupby("weekday").agg(trades=("net_pnl", "count"), win_rate=("net_pnl", lambda s: (s > 0).mean()*100), avg_pnl=("net_pnl", "mean"), avg_r=("r_multiple", "mean")).reset_index()
    hour = x.dropna(subset=["hour"]).groupby("hour").agg(trades=("net_pnl", "count"), win_rate=("net_pnl", lambda s: (s > 0).mean()*100), avg_pnl=("net_pnl", "mean"), avg_r=("r_multiple", "mean")).reset_index()
    return day, hour


# ----------------------------- Export helpers --------------------------------
def create_pdf(df, stats, title=STRATEGY_NAME):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=16*mm, leftMargin=16*mm, topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="SmallNote", parent=styles["BodyText"], fontSize=8, leading=11, textColor=colors.HexColor("#555555")))
    story = [
        Paragraph(title, styles["Title"]),
        Paragraph("Trading performance report", styles["Heading2"]),
        Paragraph(f"Generated: {datetime.now().strftime('%d %b %Y, %H:%M')}", styles["SmallNote"]),
        Spacer(1, 8*mm),
    ]
    if not stats or not stats.get("closed_count"):
        story.append(Paragraph("No closed trades with recorded net P&amp;L are available yet.", styles["BodyText"]))
    else:
        rows = [
            ["Metric", "Result", "Meaning"],
            ["Closed trades", str(stats["closed_count"]), "Trades included in realized performance calculations"],
            ["Win rate", f'{stats["win_rate"]:.2f}%', "Winning trades divided by closed trades"],
            ["Net P&L", fmt_money(stats["net_profit"]), "Sum of recorded net results"],
            ["Expectancy", fmt_money(stats["expectancy"]), "Average money result per closed trade"],
            ["Profit factor", "∞" if stats["profit_factor"] == float("inf") else (f'{stats["profit_factor"]:.2f}' if stats["profit_factor"] is not None else "—"), "Gross profit divided by absolute gross loss"],
            ["Average win/loss", f'{stats["avg_rr"]:.2f}' if stats["avg_rr"] is not None else "—", "Average winning amount divided by average losing amount"],
            ["Maximum drawdown", f'{stats["max_dd"]:.2f}%' if stats["max_dd"] is not None else "—", "Largest peak-to-trough decline in recorded equity"],
            ["SQN", f'{stats["sqn"]:.2f}' if stats["sqn"] is not None else "—", "R-multiple expectancy adjusted for variability and sample size"],
        ]
        table = Table(rows, colWidths=[37*mm, 30*mm, 105*mm], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#174c48")),
            ("TEXTCOLOR", (0,0), (-1,0), colors.white),
            ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
            ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#c9d3d3")),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("FONTSIZE", (0,0), (-1,-1), 8),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f1f6f5")]),
            ("PADDING", (0,0), (-1,-1), 6),
        ]))
        story += [table, Spacer(1, 6*mm), Paragraph("System feedback", styles["Heading2"])]
        for level, msg in metric_feedback(stats):
            story.append(Paragraph(f"• {msg}", styles["BodyText"]))
            story.append(Spacer(1, 2*mm))

        story += [Spacer(1, 4*mm), Paragraph("Trade ledger", styles["Heading2"])]
        c = stats["closed"].copy()
        ledger = [["Date", "Time", "Instrument", "Direction", "Net P&L", "R"]]
        for _, row in c.tail(35).iterrows():
            ledger.append([
                str(row.get("trade_date", "")), str(row.get("trade_time", "")),
                str(row.get("instrument", "")), str(row.get("direction", "")),
                fmt_money(numeric(row.get("net_pnl"))),
                f'{numeric(row.get("r_multiple")):.2f}R' if numeric(row.get("r_multiple")) is not None else "—"
            ])
        t2 = Table(ledger, colWidths=[25*mm, 19*mm, 42*mm, 22*mm, 28*mm, 15*mm], repeatRows=1)
        t2.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#174c48")),
            ("TEXTCOLOR", (0,0), (-1,0), colors.white),
            ("GRID", (0,0), (-1,-1), .3, colors.HexColor("#d0d7d7")),
            ("FONTSIZE", (0,0), (-1,-1), 7),
            ("PADDING", (0,0), (-1,-1), 4),
        ]))
        story.append(t2)
    story += [Spacer(1, 7*mm), Paragraph("Methodology and limitations", styles["Heading2"]),
              Paragraph("Results are calculated from the trades entered into this journal. Screenshot OCR is only an aid and is not a verified market-data feed. Planned risk estimates depend on the contract multiplier supplied by the user. SQN is capped at 100 trades as specified in the journal methodology. Weekly patterns are descriptive and are not proof of future performance.", styles["SmallNote"])]
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def create_pptx(df, stats):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    def add_slide(title, bullets=None, subtitle=None):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = RGBColor(245, 248, 248)
        bar = slide.shapes.add_shape(1, 0, 0, prs.slide_width, Inches(.22))
        bar.fill.solid(); bar.fill.fore_color.rgb = RGBColor(18, 105, 91); bar.line.fill.background()
        box = slide.shapes.add_textbox(Inches(.7), Inches(.55), Inches(12), Inches(.75))
        p = box.text_frame.paragraphs[0]; p.text = title; p.font.size = Pt(27); p.font.bold = True; p.font.color.rgb = RGBColor(25, 55, 58)
        if subtitle:
            sub = slide.shapes.add_textbox(Inches(.75), Inches(1.35), Inches(11.8), Inches(.45))
            sp = sub.text_frame.paragraphs[0]; sp.text = subtitle; sp.font.size = Pt(12); sp.font.color.rgb = RGBColor(95, 110, 112)
        if bullets:
            tb = slide.shapes.add_textbox(Inches(.9), Inches(2.0), Inches(11.5), Inches(4.7))
            tf = tb.text_frame; tf.word_wrap = True
            for i, item in enumerate(bullets):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.text = str(item); p.font.size = Pt(19); p.font.color.rgb = RGBColor(45, 60, 62); p.space_after = Pt(14)
        return slide

    add_slide(STRATEGY_NAME, ["Trading journal and system review", f"Report generated {datetime.now():%d %B %Y}", "Performance is based only on records entered in this tracker."], "15-slide performance review")
    if stats and stats.get("closed_count"):
        slides = [
            ("Executive summary", [f"Total trades logged: {stats['total']}", f"Closed trades analysed: {stats['closed_count']}", f"Net realized P&L: {fmt_money(stats['net_profit'])}"]),
            ("Win rate", [f"Win rate: {stats['win_rate']:.2f}%", f"Winners: {stats['wins']}", f"Losers: {stats['losses']}", "A high win rate alone does not establish a profitable edge."]),
            ("Expectancy", [f"Expectancy: {fmt_money(stats['expectancy'])} per closed trade", "Positive expectancy indicates a positive average result in this sample.", "Formula: (Win rate × Average win) − (Loss rate × Average loss)."]),
            ("Profit factor", [("Profit factor: Infinite" if stats["profit_factor"] == float("inf") else (f"Profit factor: {stats['profit_factor']:.2f}" if stats["profit_factor"] is not None else "Profit factor: Not available")), "Formula: gross profit ÷ absolute gross loss.", "The supplied guide considers 1.5+ solid and 2.0+ strong."]),
            ("Average win / loss", [f"Average win: {fmt_money(stats['avg_win'])}", f"Average loss: {fmt_money(stats['avg_loss'])}", f"Average win-to-loss ratio: {stats['avg_rr']:.2f}" if stats['avg_rr'] is not None else "Average win-to-loss ratio: not available"]),
            ("Drawdown", [f"Maximum drawdown: {stats['max_dd']:.2f}%" if stats['max_dd'] is not None else "Maximum drawdown: not available", "Drawdown measures decline from a prior equity peak.", "Equity curve depends on the starting account size recorded in the ledger."]),
            ("R-multiple review", [f"Average R: {stats['expectancy_r']:.2f}R" if stats['expectancy_r'] is not None else "Average R: not available", f"SQN: {stats['sqn']:.2f}" if stats['sqn'] is not None else "SQN: not available", "R-multiple = net P&L ÷ initial risk in dollars."]),
            ("SQN interpretation", ["1.6–1.9: below-average/tradable range in the supplied guide.", "2.0–2.9: average-to-good range.", "3.0+: excellent range.", "The supplied formula caps the trade count at 100."]),
            ("Weekly timing", ["Compare weekday and hour groups using average P&L, average R and win rate.", "Treat small groups as observations, not reliable conclusions.", "The app's Statistics page shows the best observed groups."]),
            ("Execution quality", ["Execution grade A: followed the plan.", "Execution grade B: minor hesitation or slippage.", "Execution grade F: impulsive or broke rules.", "Compare A-grade trades with B/F trades when sample sizes allow."]),
            ("Risk controls", ["Define stop-loss before entry and calculate 1R.", "Review account risk percentage and aggregate open exposure.", "Do not interpret a visually attractive R:R as proof of positive expectancy."]),
            ("MAE and MFE", ["MAE: maximum adverse excursion while the trade was open.", "MFE: maximum favourable excursion while the trade was open.", "Record both in R units to assess stop and target efficiency."]),
            ("MSNR-SMC setup review", ["Tag each trade with its setup or confluence.", "Compare results by instrument, direction and setup label.", "Keep rules consistent so comparisons are meaningful."]),
            ("Conclusions and next review", [f"Current sample: {stats['closed_count']} closed trades.", "Review in blocks of 20–30 trades as specified in the strategy notes.", "Avoid changing rules based on one or two outcomes."]),
        ]
        for title, bullets in slides:
            add_slide(title, bullets)
    else:
        for title, bullets in [
            ("Executive summary", ["No closed trades with net P&L are available yet."]),
            ("What to record", ["Entry, stop-loss, take-profit, direction, lot size and account size.", "After closing: net P&L, fees, MAE, MFE and execution grade."]),
            ("Expectancy", ["Average expected money result per trade.", "Requires closed trade outcomes."]),
            ("Profit factor", ["Gross profit divided by absolute gross loss.", "Requires winning and losing outcomes."]),
            ("Win rate", ["Winning closed trades divided by all closed trades.", "A high win rate alone is not enough."]),
            ("Risk-to-reward", ["Planned reward distance divided by planned risk distance."]),
            ("R-multiple", ["Net P&L divided by initial dollar risk."]),
            ("Drawdown", ["Largest decline from a previous equity peak."]),
            ("SQN", ["Uses average R, R variability and up to 100 trades."]),
            ("Weekly timing", ["Record dates and times consistently to identify patterns."]),
            ("Execution grade", ["A: followed plan; B: minor execution issue; F: broke rules."]),
            ("MAE and MFE", ["Record maximum adverse and favourable excursion in R."]),
            ("Risk controls", ["Review per-trade risk and total open exposure."]),
            ("Next steps", ["Log at least 20–30 trades before drawing strong conclusions."]),
        ]:
            add_slide(title, bullets)
    # Always exactly 15 slides: title + 14 analysis slides.
    output = io.BytesIO()
    prs.save(output); output.seek(0)
    return output.getvalue()


# ----------------------------- App state -------------------------------------
if "trades" not in st.session_state:
    st.session_state.trades = load_trades()
if "ocr_values" not in st.session_state:
    st.session_state.ocr_values = {}
if "ocr_message" not in st.session_state:
    st.session_state.ocr_message = ""

df = st.session_state.trades.copy()
stats = build_analytics(df)

# ----------------------------- Sidebar ---------------------------------------
with st.sidebar:
    st.markdown("## 📈 MSNR-SMC")
    st.caption("Trading system journal")
    page = st.radio("Navigation", ["Home", "Statistics", "Trade Log", "Reports"], label_visibility="collapsed")
    st.divider()
    st.markdown("**Strategy**")
    st.caption(STRATEGY_NAME)
    st.caption("Local CSV storage")
    st.caption(f"{len(df)} trades recorded")
    if st.button("↻ Reload saved ledger", use_container_width=True):
        st.session_state.trades = load_trades()
        st.rerun()

# ----------------------------- Shared header ---------------------------------
st.markdown(f"""
<div class="hero">
  <h1>{APP_TITLE}</h1>
  <div class="muted">A readable journal for risk, execution, consistency and performance — not a signal service.</div>
</div>
""", unsafe_allow_html=True)

# ----------------------------- HOME ------------------------------------------
if page == "Home":
    st.subheader("Dashboard")
    if stats and stats.get("closed_count"):
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Net P&L", fmt_money(stats["net_profit"]))
        k2.metric("Win rate", f'{stats["win_rate"]:.1f}%')
        k3.metric("Profit factor", "∞" if stats["profit_factor"] == float("inf") else (f'{stats["profit_factor"]:.2f}' if stats["profit_factor"] is not None else "—"))
        k4.metric("Expectancy", fmt_money(stats["expectancy"]))
        k5.metric("Max drawdown", f'{stats["max_dd"]:.2f}%' if stats["max_dd"] is not None else "—")
    else:
        st.info("Your performance dashboard will populate after you save and close trades with a net P&L.")
        k1, k2, k3 = st.columns(3)
        k1.metric("Trades logged", len(df))
        k2.metric("Open positions", int((df["status"].astype(str).str.lower() == "open").sum()) if not df.empty else 0)
        k3.metric("Closed trades", int((df["status"].astype(str).str.lower() == "closed").sum()) if not df.empty else 0)

    st.divider()
    st.subheader("Add a trade")
    st.write("Upload a chart screenshot to try automatic text extraction, then verify or correct every field. OCR is a helper, not a source of truth.")

    uploaded = st.file_uploader("Upload trade screenshot", type=["png", "jpg", "jpeg", "webp"], key="trade_screenshot")
    screenshot_name = uploaded.name if uploaded else ""
    if uploaded:
        image = Image.open(uploaded).convert("RGB")
        left, right = st.columns([1.1, 1])
        with left:
            st.image(image, caption="Uploaded screenshot", use_container_width=True)
        with right:
            if st.button("🔎 Read screenshot values", type="secondary"):
                vals, message = ocr_screenshot(image)
                st.session_state.ocr_values = vals
                st.session_state.ocr_message = message
                st.rerun()
            if st.session_state.ocr_message:
                st.info(st.session_state.ocr_message)
            if st.session_state.ocr_values.get("target_distance") is not None or st.session_state.ocr_values.get("stop_distance") is not None:
                st.warning(
                    "Detected chart-tool distances: "
                    + (f"target distance {st.session_state.ocr_values.get('target_distance')}; " if st.session_state.ocr_values.get("target_distance") is not None else "")
                    + (f"stop distance {st.session_state.ocr_values.get('stop_distance')}. " if st.session_state.ocr_values.get("stop_distance") is not None else "")
                    + "These are NOT auto-filled as TP/SL prices. Enter actual price levels manually."
                )
            if st.session_state.ocr_values.get("_ocr_text"):
                with st.expander("View extracted text"):
                    st.text(st.session_state.ocr_values["_ocr_text"])

    ocr = st.session_state.ocr_values
    with st.form("trade_entry_form", clear_on_submit=True):
        st.markdown("**1. Trade identification**")
        c1, c2, c3 = st.columns(3)
        with c1:
            trade_date = st.date_input("Trade date", value=date.today())
            trade_time = st.time_input("Trade time", value=datetime.now().time().replace(second=0, microsecond=0))
            instrument = st.text_input("Instrument / symbol", placeholder="e.g. XAUUSD, EURUSD, NAS100")
        with c2:
            direction = st.selectbox("Direction", ["Long", "Short"])
            status = st.selectbox("Position status", ["Open", "Closed"])
            setup = st.text_input("MSNR-SMC setup / model", placeholder="e.g. sweep + displacement + FVG")
        with c3:
            open_positions = st.number_input("Total open positions after this entry", min_value=0, max_value=100, value=1, step=1)
            execution_grade = st.selectbox("Execution grade", ["A", "B", "F"])
            screenshot_field = st.text_input("Screenshot filename", value=screenshot_name, disabled=True)

        st.markdown("**2. Prices and position sizing**")
        c1, c2, c3 = st.columns(3)
        with c1:
            entry = st.number_input("Entry price", min_value=0.0, value=float(0), format="%.5f")
            stop = st.number_input("Stop-loss price", min_value=0.0, value=0.0, format="%.5f")
            target = st.number_input("Take-profit price", min_value=0.0, value=0.0, format="%.5f")
        with c2:
            account_size = st.number_input("Account size (account currency)", min_value=0.0, value=10000.0, step=100.0)
            risk_percent = st.number_input("Planned account risk (%)", min_value=0.0, max_value=100.0, value=1.0, step=0.1)
            lot_size = st.number_input("Lot size / quantity", min_value=0.0, value=float(ocr.get("lot_size", 0) or 0), step=0.01, format="%.3f")
        with c3:
            contract_multiplier = st.number_input("Value per 1.0 price move per lot (USD)", min_value=0.0, value=1.0, step=1.0, help="Set this to your broker's contract value. It varies by instrument and broker; do not assume 1.0 is correct.")
            fees = st.number_input("Commissions / fees (USD)", min_value=0.0, value=0.0, step=0.1)
            pnl_default = float(ocr.get("net_pnl", 0) or 0)
            net_pnl_input = st.number_input("Realized P&L before fees (USD; closed trades)", value=pnl_default, step=1.0, help="Enter the realized result before commissions/fees; the fee amount above is deducted to calculate net P&L.")
        st.markdown("**3. Post-trade review**")
        c1, c2, c3 = st.columns(3)
        with c1:
            mae_r = st.number_input("MAE (R)", min_value=0.0, value=0.0, step=0.1, help="Maximum adverse excursion expressed as a positive number of R.")
        with c2:
            mfe_r = st.number_input("MFE (R)", min_value=0.0, value=0.0, step=0.1, help="Maximum favourable excursion expressed as a positive number of R.")
        with c3:
            notes = st.text_input("Trade notes / rule adherence", placeholder="Why did you take it? Did you follow the plan?")

        submitted = st.form_submit_button("＋ Save trade to journal", type="primary", use_container_width=True)

    if submitted:
        if not instrument.strip():
            st.error("Enter the instrument / symbol before saving.")
        elif entry <= 0 or stop <= 0 or target <= 0:
            st.error("Enter valid positive entry, stop-loss and take-profit prices.")
        else:
            risk_cash, reward_cash, rr, warnings = calculate_setup(direction, entry, stop, target, lot_size, contract_multiplier, account_size, risk_percent)
            if risk_cash is None:
                for warning in warnings:
                    st.error(warning)
            else:
                if risk_cash == 0:
                    st.error("The calculated initial risk is zero. Check lot size and contract multiplier.")
                else:
                    net_pnl = net_pnl_input - fees if status == "Closed" else None
                    r_multiple = (net_pnl / risk_cash) if net_pnl is not None and risk_cash else None
                    trade_id = f"MSNR-{datetime.now():%Y%m%d-%H%M%S}"
                    new_row = {
                        "trade_id": trade_id, "trade_date": trade_date.isoformat(),
                        "trade_time": trade_time.strftime("%H:%M:%S"), "instrument": instrument.strip().upper(),
                        "setup": setup, "direction": direction, "status": status,
                        "entry_price": entry, "stop_loss": stop, "take_profit": target,
                        "account_size": account_size, "risk_percent": risk_percent,
                        "lot_size": lot_size, "contract_multiplier": contract_multiplier,
                        "open_positions": int(open_positions), "initial_risk_usd": risk_cash,
                        "planned_reward_usd": reward_cash, "planned_rr": rr, "net_pnl": net_pnl,
                        "fees": fees, "r_multiple": r_multiple, "cumulative_r": None,
                        "mae_r": mae_r if mae_r > 0 else None, "mfe_r": mfe_r if mfe_r > 0 else None,
                        "execution_grade": execution_grade, "notes": notes,
                        "screenshot_name": screenshot_name, "created_at": datetime.now().isoformat(timespec="seconds")
                    }
                    current = st.session_state.trades.copy()
                    current = pd.concat([current, pd.DataFrame([new_row])], ignore_index=True)
                    # Cumulative R across closed trades, in chronological entry order.
                    current["r_multiple"] = pd.to_numeric(current["r_multiple"], errors="coerce")
                    current["cumulative_r"] = current["r_multiple"].fillna(0).cumsum()
                    st.session_state.trades = current[COLUMNS]
                    save_trades(st.session_state.trades)
                    st.success(f"Trade saved: {trade_id}")
                    for warning in warnings:
                        st.warning(warning)
                    if status == "Open":
                        st.info("Open trade saved. Add its realized net P&L and change status to Closed in Trade Log when it is completed.")
                    st.rerun()

    st.divider()
    st.subheader("How the setup is being evaluated")
    with st.expander("See metric definitions and interpretation"):
        st.markdown("""
        - **Initial risk (1R):** estimated cash loss if the stop is hit, based on price distance × lot size × the contract multiplier you enter.
        - **Planned R:R:** reward distance ÷ risk distance. This is a setup calculation, not evidence that the trade will win.
        - **R-multiple:** realized net P&L ÷ initial dollar risk. A +2R result means the trade earned twice its initial risk.
        - **Expectancy:** (win rate × average win) − (loss rate × average loss). This is average realized money per closed trade.
        - **Profit factor:** gross winning P&L ÷ absolute gross losing P&L.
        - **Maximum drawdown:** largest peak-to-trough decline in the recorded equity curve.
        - **SQN:** (average R ÷ standard deviation of R) × √min(number of trades, 100).
        - **MAE / MFE:** maximum adverse / favourable excursion, recorded in R units.
        """)
        st.caption("Risk labels in this tracker are descriptive thresholds, not universal rules. Broker contract specifications, leverage, slippage, spread, currency conversion and correlated open positions can change actual exposure.")

# ----------------------------- STATISTICS ------------------------------------
elif page == "Statistics":
    st.subheader("Statistical view")
    if not stats or not stats.get("closed_count"):
        st.info("Statistics require at least one closed trade with a recorded net P&L.")
    else:
        cols = st.columns(4)
        cols[0].metric("Closed trades", stats["closed_count"])
        cols[1].metric("Average win", fmt_money(stats["avg_win"]))
        cols[2].metric("Average loss", fmt_money(stats["avg_loss"]))
        cols[3].metric("Average R", f'{stats["expectancy_r"]:.2f}R' if stats["expectancy_r"] is not None else "—")

        st.markdown("### System quality feedback")
        for level, message in metric_feedback(stats):
            if level == "good":
                st.success(message)
            elif level == "warn":
                st.warning(message)
            else:
                st.error(message)

        closed = stats["closed"].copy()
        st.markdown("### Equity and R-multiple progression")
        c1, c2 = st.columns(2)
        with c1:
            fig = px.line(closed, x="sort_dt", y="equity_change", markers=True, title="Cumulative realized P&L (change from start)")
            fig.update_layout(xaxis_title="Trade date/time", yaxis_title="Cumulative P&L")
            st.plotly_chart(fig, use_container_width=True)
        with c2:
            rplot = closed.dropna(subset=["r_multiple"]).copy()
            if not rplot.empty:
                rplot["trade_number"] = range(1, len(rplot) + 1)
                fig = px.bar(rplot, x="trade_number", y="r_multiple", title="R-multiple by closed trade")
                fig.add_hline(y=0, line_dash="dash")
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("Add initial risk and realized P&L to calculate R-multiples.")

        st.markdown("### Weekly timing analysis")
        day, hour = weekly_best_time(closed)
        if day is not None and not day.empty:
            day = day.sort_values("avg_pnl", ascending=False)
            hour = hour.sort_values("avg_pnl", ascending=False) if hour is not None and not hour.empty else hour
            best_day = day.iloc[0]
            st.write(f"**Best observed weekday by average P&L:** {best_day['weekday']} — {fmt_money(best_day['avg_pnl'])} average across {int(best_day['trades'])} trade(s), {best_day['win_rate']:.1f}% win rate.")
            if hour is not None and not hour.empty:
                best_hour = hour.iloc[0]
                st.write(f"**Best observed entry hour:** {int(best_hour['hour']):02d}:00–{int(best_hour['hour']):02d}:59 — {fmt_money(best_hour['avg_pnl'])} average across {int(best_hour['trades'])} trade(s), {best_hour['win_rate']:.1f}% win rate.")
            st.caption("These are historical group averages. A group with only one or two trades is not a dependable timing edge; compare groups with adequate sample sizes.")
            a, b = st.columns(2)
            with a:
                st.dataframe(day.rename(columns={"weekday":"Weekday","trades":"Trades","win_rate":"Win rate %","avg_pnl":"Average P&L","avg_r":"Average R"}), use_container_width=True, hide_index=True)
            with b:
                if hour is not None and not hour.empty:
                    st.dataframe(hour.rename(columns={"hour":"Entry hour","trades":"Trades","win_rate":"Win rate %","avg_pnl":"Average P&L","avg_r":"Average R"}), use_container_width=True, hide_index=True)

        st.markdown("### Performance by setup and execution grade")
        a, b = st.columns(2)
        with a:
            by_setup = closed.groupby("setup", dropna=False).agg(trades=("net_pnl","count"), win_rate=("net_pnl", lambda s:(s>0).mean()*100), avg_pnl=("net_pnl","mean"), net_pnl=("net_pnl","sum")).reset_index()
            st.dataframe(by_setup, use_container_width=True, hide_index=True)
        with b:
            by_grade = closed.groupby("execution_grade", dropna=False).agg(trades=("net_pnl","count"), win_rate=("net_pnl", lambda s:(s>0).mean()*100), avg_pnl=("net_pnl","mean"), net_pnl=("net_pnl","sum")).reset_index()
            st.dataframe(by_grade, use_container_width=True, hide_index=True)

# ----------------------------- TRADE LOG -------------------------------------
elif page == "Trade Log":
    st.subheader("Trade ledger")
    if df.empty:
        st.info("No trades have been recorded.")
    else:
        show = df.copy()
        st.dataframe(show, use_container_width=True, hide_index=True)
        st.download_button("⬇ Download full CSV ledger", data=show.to_csv(index=False).encode("utf-8"), file_name="msnr_smc_trade_ledger.csv", mime="text/csv")
        st.markdown("### Update a trade")
        ids = show["trade_id"].dropna().astype(str).tolist()
        selected = st.selectbox("Select trade ID", ids)
        row = show[show.trade_id.astype(str) == selected].iloc[0]
        with st.form("update_trade_form"):
            new_status = st.selectbox("Status", ["Open", "Closed"], index=0 if str(row["status"]).lower()=="open" else 1)
            new_pnl = st.number_input("Realized P&L before fees (USD)", value=float((numeric(row["net_pnl"]) or 0.0) + (numeric(row["fees"]) or 0.0)), step=1.0)
            new_fees = st.number_input("Fees / commissions (USD)", value=float(numeric(row["fees"]) or 0.0), step=0.1)
            new_mae = st.number_input("MAE (R)", min_value=0.0, value=float(numeric(row["mae_r"]) or 0.0), step=0.1)
            new_mfe = st.number_input("MFE (R)", min_value=0.0, value=float(numeric(row["mfe_r"]) or 0.0), step=0.1)
            new_grade = st.selectbox("Execution grade", ["A","B","F"], index=["A","B","F"].index(str(row["execution_grade"]) if str(row["execution_grade"]) in ["A","B","F"] else "B"))
            new_notes = st.text_input("Notes", value=str(row["notes"]) if pd.notna(row["notes"]) else "")
            update = st.form_submit_button("Save trade update", type="primary")
        if update:
            idx = st.session_state.trades.index[st.session_state.trades.trade_id.astype(str) == selected]
            st.session_state.trades.loc[idx, "status"] = new_status
            st.session_state.trades.loc[idx, "fees"] = new_fees
            st.session_state.trades.loc[idx, "net_pnl"] = new_pnl if new_status == "Closed" else None
            risk_val = numeric(row["initial_risk_usd"])
            st.session_state.trades.loc[idx, "r_multiple"] = ((new_pnl - new_fees) / risk_val) if new_status == "Closed" and risk_val else None
            st.session_state.trades.loc[idx, "mae_r"] = new_mae if new_mae else None
            st.session_state.trades.loc[idx, "mfe_r"] = new_mfe if new_mfe else None
            st.session_state.trades.loc[idx, "execution_grade"] = new_grade
            st.session_state.trades.loc[idx, "notes"] = new_notes
            st.session_state.trades["cumulative_r"] = pd.to_numeric(st.session_state.trades["r_multiple"], errors="coerce").fillna(0).cumsum()
            save_trades(st.session_state.trades)
            st.success("Trade updated.")
            st.rerun()

# ----------------------------- REPORTS ---------------------------------------
elif page == "Reports":
    st.subheader("Export and print reports")
    st.write("Generate a PDF summary or a 15-slide PowerPoint review from the trades currently saved in your ledger.")
    st.caption("Reports are only as accurate as the trade data entered. Verify OCR values, broker contract multiplier and net P&L before exporting.")
    current_df = st.session_state.trades.copy()
    current_stats = build_analytics(current_df)
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("### PDF performance report")
        st.write("Includes key metrics, feedback, recent trade ledger and methodology notes.")
        pdf_bytes = create_pdf(current_df, current_stats)
        st.download_button("⬇ Download PDF report", data=pdf_bytes, file_name="MSNR_SMC_Performance_Report.pdf", mime="application/pdf", use_container_width=True)
    with c2:
        st.markdown("### 15-slide PowerPoint")
        st.write("Includes executive summary, risk metrics, R-multiples, timing, execution and review recommendations.")
        pptx_bytes = create_pptx(current_df, current_stats)
        st.download_button("⬇ Download 15-slide PowerPoint", data=pptx_bytes, file_name="MSNR_SMC_15_Slide_Performance.pptx", mime="application/vnd.openxmlformats-officedocument.presentationml.presentation", use_container_width=True)
    st.markdown("### Print")
    st.write("Use your browser's print command (Ctrl+P) on this page or download the PDF for a formatted report.")
    if current_stats and current_stats.get("closed_count"):
        st.metric("Trades included in report", current_stats["closed_count"])
    else:
        st.warning("No closed trades are available yet. You can still export a report template, but performance conclusions will be limited.")

# ----------------------------- Footer ----------------------------------------
st.divider()
st.caption("MSNR-SMC Trading System Tracker • Local CSV journal • Educational analytics only. It does not provide trading signals or guarantee future results.")

