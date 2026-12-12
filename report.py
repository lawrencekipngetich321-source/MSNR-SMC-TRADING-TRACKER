"""PDF report (flows to any length) and 10-slide PowerPoint."""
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
from reportlab.platypus import CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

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
    canvas.drawRightString(W - 42, 24, f"Page {doc.page}")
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
    canvas.drawString(42, 60, "Private trading journal")
    canvas.restoreState()


def summary(s, start):
    """Figures shared by the PDF and the slides."""
    if not s:
        return None
    c = s["closed"].copy()
    c["weekday"] = c["sort_dt"].dt.day_name()
    c["hour"] = c["sort_dt"].dt.strftime("%H:00")
    pf = "-" if s["pf"] is None else "No losses" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    partial = c["partial_pnl"].astype(float).fillna(0)
    breakeven = int((c["exit_type"].astype(str).str.contains("reak-even") | (c["net_pnl"] == 0)).sum())
    values = {"Closed trades": str(s["count"]), "Win rate": f"{s['win_rate']:.1f}%", "Average win": usd(s["avg_win"]),
              "Average loss": usd(s["avg_loss"]), "Average R": "-" if s["avg_r"] is None else f"{s['avg_r']:.2f}R",
              "Expectancy": usd(s["expectancy"]), "Profit factor": pf,
              "SQN": "-" if s["sqn"] is None else f"{s['sqn']:.2f}",
              "Max drawdown": "-" if s["max_dd"] is None else f"{s['max_dd']:.2f}%",
              "Partials banked": usd(partial.sum())}
    head = [("Starting balance", usd(start)), ("Current balance", usd(start + s["net"])), ("Net P&L", usd(s["net"])),
            ("Trades with partials", str(int((partial != 0).sum()))), ("Break-even exits", str(breakeven))]
    return {"c": c, "values": values, "head": head + list(values.items())[:7],
            "balance": [round(start, 2)] + (start + c["equity_change"]).round(2).tolist(),
            "exits": c["exit_type"].fillna("Not recorded").astype(str).value_counts()}


def grouped(c, column):
    g = c.groupby(c[column].fillna("Not set").astype(str).replace("", "Not set"))["net_pnl"].agg(["count", "sum", "mean"])
    return g.sort_values("sum", ascending=False)


def create_pdf(s, start, tips, explain):
    d = summary(s, start)
    story = [Spacer(1, 1), PageBreak()]

    def section(title, *items, room=150):
        story.extend([CondPageBreak(room), p(title, "Heading1"), *items, Spacer(1, 10)])

    if not d:
        section("No data yet", p("Record a closed trade to build the report."))
    else:
        c = d["c"]
        daily = c.groupby(c["trade_date"].astype(str))["net_pnl"].sum()
        section("Executive summary", tiles(d["head"]), Spacer(1, 10), *[p("• " + m) for _, m in tips], room=400)
        section("Equity and profit", chart(d["balance"], list(range(len(d["balance"]))), "Account balance after each trade", True),
                p(explain["Equity curve"]),
                KeepTogether(chart(daily.values, daily.index, "Daily net P&L")),
                KeepTogether(chart(c["net_pnl"], list(range(1, len(c) + 1)), "Net P&L per trade")), room=300)
        section("Trade outcomes", pie([("Wins", s["wins"]), ("Losses", s["losses"]),
                ("Flat", s["count"] - s["wins"] - s["losses"])], "Wins, losses and flat trades"),
                KeepTogether(table([["Exit result", "Trades"]] + [[k, int(v)] for k, v in d["exits"].items()])), room=360)
        section("Statistics explained", table([["Statistic", "Value", "What it means"]] +
                [[k, v, explain[k]] for k, v in d["values"].items()], [90, 70, CW - 160]), room=250)
        breakdown = []
        for column, title in [("weekday", "Weekday"), ("hour", "Entry hour"), ("instrument", "Instrument"),
                              ("direction", "Direction"), ("setup", "Setup"), ("execution_grade", "Execution grade")]:
            g = grouped(c, column)
            rows = [[title, "Trades", "Net P&L", "Average"]]
            rows += [[str(k)[:40], int(r["count"]), usd(r["sum"]), usd(r["mean"])] for k, r in g.iterrows()]
            best = g["mean"].idxmax()
            block = [p(title, "Heading3"), table(rows), p(f"Best: {best}, averaging {usd(g.loc[best, 'mean'])} per trade.")]
            breakdown.extend([KeepTogether(block)] if len(rows) < 20 else block)
        section("Performance breakdown", *breakdown)
        rows = [["Date", "Instrument", "Side", "Exit result", "Partial", "Net P&L"]]
        for t in c.iloc[::-1].itertuples():
            part = 0.0 if str(t.partial_pnl) in ("nan", "None") else float(t.partial_pnl)
            rows.append([t.trade_date, t.instrument, t.direction,
                         "-" if str(t.exit_type) in ("nan", "None") else t.exit_type, usd(part), usd(t.net_pnl)])
        section("Trade ledger", table(rows, [62, 66, 36, CW - 294, 60, 70]))
        section("Action plan", *[p("• " + x) for x in [
            "Record every closed trade, including break-even, partial and losing trades.",
            "Keep risk per trade consistent and define the stop before entry.",
            "Review after each block of 20 to 30 trades before changing rules.",
            "Treat results from small groups as early observations."]])
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=54, bottomMargin=44).build(
        story, onFirstPage=cover, onLaterPages=frame)
    return buf.getvalue()


def create_pptx(s, start, tips, explain):
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE as CT, XL_TICK_LABEL_POSITION
    from pptx.util import Inches, Pt

    navy, teal, white = RGBColor(11, 31, 51), RGBColor(13, 148, 136), RGBColor(255, 255, 255)
    pale, ink = RGBColor(241, 247, 247), RGBColor(40, 55, 70)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def rect(slide, x, y, w, h, color):
        r = slide.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(h))
        r.fill.solid()
        r.fill.fore_color.rgb = color
        r.line.fill.background()

    def text(slide, value, x, y, w, h, size=14, color=ink, bold=False):
        tf = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        tf.word_wrap = True
        tf.text = str(value)
        for para in tf.paragraphs:
            para.font.size, para.font.bold, para.font.color.rgb = Pt(size), bold, color
            para.space_after = Pt(8)

    def slide(title):
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        rect(sl, 0, 0, 13.333, 1.05, navy)
        rect(sl, 0, 1.05, 13.333, .07, teal)
        text(sl, title, .5, .2, 12, .7, 28, white, True)
        text(sl, f"MSNR-SMC performance review | {len(prs.slides)} / 10", .5, 6.95, 8, .4, 10)
        return sl

    def graph(sl, kind, labels, values, title, x, y, w, h):
        data = CategoryChartData()
        data.categories = [str(v) for v in labels]
        data.add_series(title, [float(v) for v in values])
        ch = sl.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), data).chart
        ch.font.size = Pt(11)
        ch.has_title = True
        ch.chart_title.text_frame.text = title
        ch.has_legend = kind == CT.DOUGHNUT
        series = ch.plots[0].series[0]
        if kind != CT.DOUGHNUT:  # keep axis labels below negative bars
            ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        if kind == CT.DOUGHNUT:
            ch.legend.include_in_layout = False
            for i, color in enumerate([RGBColor(22, 163, 74), RGBColor(220, 38, 38), RGBColor(148, 163, 184)]):
                fill = series.points[i].format.fill
                fill.solid()
                fill.fore_color.rgb = color
        elif kind == CT.LINE:
            series.smooth = False
            series.format.line.color.rgb = teal
        else:
            series.invert_if_negative = False
            for i, v in enumerate(values):
                fill = series.points[i].format.fill
                fill.solid()
                fill.fore_color.rgb = RGBColor(22, 163, 74) if v >= 0 else RGBColor(220, 38, 38)

    def cards(sl, items):
        for i, (label, value) in enumerate(items):
            x, y = .5 + (i % 4) * 3.1, 1.45 + (i // 4) * 1.35
            rect(sl, x, y, 2.95, 1.2, pale)
            text(sl, label, x + .1, y + .08, 2.7, .35, 12)
            text(sl, value, x + .1, y + .48, 2.7, .6, 24, navy, True)

    def definitions(title, names):
        sl = slide(title)
        for i, name in enumerate(names):
            y = 1.35 + i * 1.1
            rect(sl, .5, y, 12.3, 1.0, pale)
            text(sl, name, .65, y + .12, 2.3, .4, 15, navy, True)
            text(sl, d["values"][name] if d else "-", .65, y + .52, 2.3, .4, 16, teal, True)
            text(sl, explain[name], 3.1, y + .15, 9.5, .8, 14)

    d = summary(s, start)
    cover_slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(cover_slide, 0, 0, 13.333, 7.5, navy)
    rect(cover_slide, .9, 2.0, 1.6, .09, teal)
    text(cover_slide, "MSNR-SMC Trading Performance", .8, 2.3, 11.5, 1, 40, white, True)
    text(cover_slide, f"Professional trader review | {datetime.now():%d %B %Y}", .85, 3.5, 11, .5, 18, white)

    sl = slide("Executive summary")
    if d:
        cards(sl, d["head"])
        text(sl, "\n".join(m for _, m in tips[:3]), .6, 5.6, 12, 1.3, 14)
    else:
        text(sl, "No closed trades yet.", .6, 2, 10, 1, 20)

    sl = slide("Equity curve")
    if d:
        graph(sl, CT.LINE, range(len(d["balance"])), d["balance"], "Account balance", .5, 1.35, 12.3, 4.7)
        text(sl, explain["Equity curve"], .6, 6.15, 12, .7)

    sl = slide("Profit and loss")
    if d:
        c = d["c"]
        daily = c.groupby(c["trade_date"].astype(str))["net_pnl"].sum().tail(20)
        last = c["net_pnl"].tail(40)
        graph(sl, CT.COLUMN_CLUSTERED, daily.index, daily.values, "Daily P&L (last 20 days)", .5, 1.35, 6, 5.4)
        graph(sl, CT.COLUMN_CLUSTERED, range(1, len(last) + 1), last.values, "P&L per trade (last 40)", 6.8, 1.35, 6, 5.4)

    sl = slide("Outcomes, partials and break-even")
    if d:
        graph(sl, CT.DOUGHNUT, ["Wins", "Losses", "Flat"], [s["wins"], s["losses"], s["count"] - s["wins"] - s["losses"]],
              "Trade outcomes", .5, 1.35, 6, 5)
        graph(sl, CT.BAR_CLUSTERED, [k[:38] for k in d["exits"].index], d["exits"].values, "Exit results", 6.8, 1.35, 6, 5)
        text(sl, f"{d['head'][3][0]}: {d['head'][3][1]}   |   {d['head'][4][0]}: {d['head'][4][1]}   |   "
                 f"Partials banked: {d['values']['Partials banked']}", .6, 6.45, 12, .4, 14, navy, True)

    definitions("Performance measures explained", ["Win rate", "Average win", "Average loss", "Expectancy", "Profit factor"])
    definitions("Risk and consistency explained", ["Average R", "SQN", "Max drawdown", "Partials banked", "Closed trades"])

    for title, pairs in [("Timing analysis", [("weekday", "Net P&L by weekday"), ("hour", "Net P&L by entry hour")]),
                         ("Instruments and setups", [("instrument", "Net P&L by instrument"), ("setup", "Net P&L by setup")])]:
        sl = slide(title)
        if d:
            for i, (column, name) in enumerate(pairs):
                g = grouped(d["c"], column).head(8)
                x = .5 + i * 6.3
                graph(sl, CT.COLUMN_CLUSTERED, g.index, g["sum"], name, x, 1.35, 6, 4.8)
                best = g["mean"].idxmax()
                text(sl, f"Best average: {best} ({usd(g.loc[best, 'mean'])}, {int(g.loc[best, 'count'])} trades)",
                     x, 6.3, 6, .5, 14, navy, True)

    sl = slide("Evaluation and action plan")
    rect(sl, .5, 1.45, 6, 5.2, pale)
    rect(sl, 6.8, 1.45, 6, 5.2, pale)
    text(sl, "What the data says", .7, 1.6, 5.6, .5, 18, navy, True)
    text(sl, "\n".join(m for _, m in tips) or "Record closed trades first.", .7, 2.25, 5.6, 4.2, 15)
    text(sl, "Next steps", 7.0, 1.6, 5.6, .5, 18, navy, True)
    text(sl, "Record every trade, including partial and break-even exits.\nKeep risk per trade consistent.\n"
             "Review every 20 to 30 trades.\nChange one rule at a time.", 7.0, 2.25, 5.6, 4.2, 15)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
