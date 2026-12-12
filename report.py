"""Ten-page PDF performance report."""
import io
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY, TEAL, PALE = colors.HexColor("#0b1f33"), colors.HexColor("#0d9488"), colors.HexColor("#f1f7f7")
GREEN, RED, GREY = colors.HexColor("#16a34a"), colors.HexColor("#dc2626"), colors.HexColor("#94a3b8")
W, H = A4
CW = W - 84
CSS = getSampleStyleSheet()
CSS.add(ParagraphStyle("Cell", fontSize=8, leading=10))


def usd(v):
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"


def p(text, style="BodyText"):
    return Paragraph(escape(str(text)), CSS[style])


def table(rows, widths=None):
    cells = [rows[0]] + [[p(v, "Cell") for v in r] for r in rows[1:]]
    t = Table(cells, colWidths=widths or [CW / len(rows[0])] * len(rows[0]), repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
                           ("LINEBELOW", (0, 0), (-1, -1), .4, colors.HexColor("#d5e0e0")),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def tiles(items):
    big = ParagraphStyle("Big", fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=NAVY)
    cells = [[p(k, "Cell"), Paragraph(escape(v), big)] for k, v in items]
    t = Table([cells[i:i + 3] for i in range(0, len(cells), 3)], colWidths=[CW / 3] * 3)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE), ("GRID", (0, 0), (-1, -1), 4, colors.white),
                           ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    return t


def chart(values, labels, title, line=False):
    d = Drawing(CW, 230)
    d.add(String(0, 216, title, fontName="Helvetica-Bold", fontSize=11, fillColor=NAVY))
    c = HorizontalLineChart() if line else VerticalBarChart()
    c.x, c.y, c.width, c.height = 45, 35, CW - 55, 165
    c.data = [list(values) or [0]]
    step = max(len(labels) // 8, 1)
    c.categoryAxis.categoryNames = [str(x) if i % step == 0 else "" for i, x in enumerate(labels)] or [""]
    c.categoryAxis.labels.fontSize = 7
    c.categoryAxis.labelAxisMode = "low"
    if line:
        c.lines[0].strokeColor, c.lines[0].strokeWidth = TEAL, 2
    else:
        c.valueAxis.forceZero = 1
        c.bars[0].strokeColor = None
        for i, v in enumerate(c.data[0]):
            c.bars[(0, i)].fillColor = GREEN if v >= 0 else RED
    d.add(c)
    return d


def pie(pairs, title):
    d = Drawing(CW, 190)
    d.add(String(0, 176, title, fontName="Helvetica-Bold", fontSize=11, fillColor=NAVY))
    pairs = [(k, v) for k, v in pairs if v] or [("No data", 1)]
    c = Pie()
    c.x, c.y, c.width, c.height = CW / 2 - 70, 15, 140, 140
    c.data = [v for _, v in pairs]
    c.labels = [f"{k} ({v})" for k, v in pairs]
    c.sideLabels = 1
    c.slices.fontSize = 8
    for i, col in enumerate([GREEN, RED, GREY, TEAL, NAVY, colors.orange]):
        c.slices[i].fillColor = col
    d.add(c)
    return d


def groups(s, column, title):
    c = s["closed"].copy()
    if column == "weekday":
        c[column] = c["sort_dt"].dt.day_name()
    if column == "hour":
        c[column] = c["sort_dt"].dt.strftime("%H:00")
    g = c.groupby(c[column].fillna("Not set").astype(str).replace("", "Not set"))["net_pnl"].agg(["count", "sum", "mean"])
    g = g.sort_values("mean", ascending=False)
    rows = [[title, "Trades", "Net P&L", "Average"]]
    rows += [[str(k)[:40], int(r["count"]), usd(r["sum"]), usd(r["mean"])] for k, r in g.head(7).iterrows()]
    best = g.index[0]
    return [p(title, "Heading3"), table(rows),
            p(f"Best: {best}, averaging {usd(g.iloc[0]['mean'])} over {int(g.iloc[0]['count'])} trade(s).")]


def frame(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(NAVY)
    canvas.rect(0, H - 34, W, 34, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 9)
    canvas.drawString(42, H - 21, "MSNR-SMC TRADING SYSTEM | Performance Report")
    canvas.setFillColor(GREY)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(42, 24, "Educational analytics only. Not financial advice.")
    canvas.drawRightString(W - 42, 24, f"Page {doc.page} of 10")
    canvas.restoreState()


def cover(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, W, H, fill=1, stroke=0)
    canvas.setFillColor(TEAL)
    canvas.rect(42, H - 290, 90, 6, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 34)
    canvas.drawString(42, H - 340, "MSNR-SMC")
    canvas.drawString(42, H - 380, "Trading Performance")
    canvas.setFont("Helvetica", 13)
    canvas.drawString(42, H - 415, f"Closed-trade review | {datetime.now():%d %B %Y}")
    canvas.drawString(42, 60, "Page 1 of 10 | Private trading journal")
    canvas.restoreState()


def create_pdf(s, start, tips, explain):
    def page(title, *items):
        return [PageBreak(), p(title, "Heading1"), *items]

    empty = [p("No closed trades yet. Record a trade to fill this page.")]
    story = [Spacer(1, 1)]
    if not s:
        for title in ["Executive summary", "Equity curve", "Profit and loss", "Trade outcomes", "Statistics explained",
                      "Timing", "Instruments and setups", "Trade ledger", "Evaluation and action plan"]:
            story += page(title, *empty)
    else:
        c = s["closed"]
        pf = "-" if s["pf"] is None else "No losses" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
        dd = "-" if s["max_dd"] is None else f"{s['max_dd']:.2f}%"
        avg_r = "-" if s["avg_r"] is None else f"{s['avg_r']:.2f}R"
        sqn = "-" if s["sqn"] is None else f"{s['sqn']:.2f}"
        partial = c["partial_pnl"].astype(float).fillna(0).sum()
        balance = [start] + (start + c["equity_change"]).tolist()
        daily = c.groupby(c["trade_date"].astype(str))["net_pnl"].sum()
        exits = c["exit_type"].fillna("Not recorded").astype(str).value_counts()
        story += page("Executive summary", tiles([
            ("Starting balance", usd(start)), ("Current balance", usd(start + s["net"])), ("Net P&L", usd(s["net"])),
            ("Closed trades", str(s["count"])), ("Win rate", f"{s['win_rate']:.1f}%"), ("Profit factor", pf),
            ("Expectancy", usd(s["expectancy"])), ("Max drawdown", dd), ("Partials banked", usd(partial))]),
            Spacer(1, 16), p("Headline findings", "Heading2"), *[p("• " + m) for _, m in tips])
        story += page("Equity curve", chart(balance, list(range(len(balance))), "Account balance after each trade", True),
                      p(explain["Equity curve"]), Spacer(1, 12),
                      table([["Measure", "Value"], ["Highest balance", usd(max(balance))],
                             ["Lowest balance", usd(min(balance))], ["Maximum drawdown", dd]]))
        story += page("Profit and loss", chart(daily.values, daily.index, "Daily net P&L"),
                      chart(c["net_pnl"], list(range(1, len(c) + 1)), "Net P&L per trade"))
        story += page("Trade outcomes", pie([("Wins", s["wins"]), ("Losses", s["losses"]),
                      ("Break-even", s["count"] - s["wins"] - s["losses"])], "Wins, losses and break-even"),
                      p("Exit results", "Heading2"), table([["Exit result", "Trades"]] + [[k, int(v)] for k, v in exits.items()]),
                      Spacer(1, 8), p(f"Partial profits banked at TP1: {usd(partial)}. These are included in net P&L and balance."))
        values = {"Closed trades": s["count"], "Win rate": f"{s['win_rate']:.1f}%", "Average win": usd(s["avg_win"]),
                  "Average loss": usd(s["avg_loss"]), "Average R": avg_r, "Expectancy": usd(s["expectancy"]),
                  "Profit factor": pf, "SQN": sqn, "Max drawdown": dd}
        story += page("Statistics explained", table([["Statistic", "Value", "What it means"]] +
                      [[k, v, explain[k]] for k, v in values.items()], [90, 70, CW - 160]))
        story += page("Timing", *groups(s, "weekday", "Weekday"), *groups(s, "hour", "Entry hour"))
        story += page("Instruments and setups", *groups(s, "instrument", "Instrument"),
                      *groups(s, "direction", "Direction"), *groups(s, "setup", "Setup"))
        rows = [["Date", "Instrument", "Side", "Exit result", "Partial", "Net P&L"]]
        rows += [[t.trade_date, t.instrument, t.direction, "-" if str(t.exit_type) in ("nan", "None") else t.exit_type,
                  usd(float(t.partial_pnl)) if str(t.partial_pnl) not in ("nan", "None") else "-", usd(t.net_pnl)]
                 for t in c.tail(22).iloc[::-1].itertuples()]
        story += page("Trade ledger", p("Most recent 22 closed trades, newest first."),
                      table(rows, [62, 66, 36, CW - 294, 60, 70]))
        grades = c.groupby("execution_grade")["net_pnl"].agg(["count", "mean"])
        story += page("Evaluation and action plan", *[p("• " + m) for _, m in tips], p("Execution quality", "Heading2"),
                      table([["Grade", "Trades", "Average P&L"]] + [[k, int(r["count"]), usd(r["mean"])] for k, r in grades.iterrows()]),
                      p("Next steps", "Heading2"),
                      *[p("• " + x) for x in ["Record every closed trade, including break-even and losses.",
                        "Keep risk per trade consistent and define the stop before entry.",
                        "Review after each block of 20 to 30 trades before changing rules.",
                        "Treat results from fewer than 20 trades as early observations."]])
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=54, bottomMargin=44).build(
        story, onFirstPage=cover, onLaterPages=frame)
    return buf.getvalue()
