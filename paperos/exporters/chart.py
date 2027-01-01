"""Chart -> Excel (with a real chart), CSV, a Python script, and the preview of the review page."""
import csv
import io
from pathlib import Path

from paperos.model import UNSURE_BELOW, Chart


def names(c: Chart) -> list[str]:
    return [s.name or (c.y_label if len(c.series) == 1 else "") or f"Series {i}" for i, s in enumerate(c.series, 1)]


def _tidy(value):
    return int(value) if value is not None and value == int(value) else value


def rows(c: Chart) -> list[list]:
    """Header, then one row per category. Short series are filled with blanks."""
    out = [[c.x_label or "Category", *names(c)]]
    for i, category in enumerate(c.categories):
        out.append([category, *(_tidy(s.points[i].value) if i < len(s.points) else None for s in c.series)])
    return out


def to_csv(c: Chart, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(rows(c))


def to_xlsx(c: Chart, path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Chart"
    for r, row in enumerate(rows(c), 1):
        for k, value in enumerate(row, 1):
            cell = ws.cell(r, k, value)
            if isinstance(value, str):
                cell.data_type = "s"  # never a formula
            if r == 1:
                cell.font = Font(bold=True)
    for k, series in enumerate(c.series, 2):
        for r, point in enumerate(series.points[:len(c.categories)], 2):
            if point.confidence < UNSURE_BELOW:
                ws.cell(r, k).fill = PatternFill("solid", fgColor="FFF2CC")
    ws.column_dimensions["A"].width = min(40, max(12, *(len(x) + 3 for x in c.categories)) if c.categories else 12)

    chart = LineChart() if c.kind == "line" else BarChart()
    last = len(c.categories) + 1
    chart.add_data(Reference(ws, min_col=2, max_col=len(c.series) + 1, min_row=1, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=last))
    chart.title, chart.x_axis.title, chart.y_axis.title = c.title or None, c.x_label or None, c.y_label or None
    chart.x_axis.delete = chart.y_axis.delete = False  # otherwise Excel hides the axes
    if len(c.series) == 1:
        chart.legend = None
    ws.add_chart(chart, f"{chr(ord('A') + min(len(c.series) + 2, 20))}2")
    wb.save(path)


_SCRIPT = '''"""Redraws a chart read from a photo by PaperOS. The values are estimates read off the drawing."""
import matplotlib.pyplot as plt

title = {title}
x_label = {x_label}
y_label = {y_label}
categories = {categories}
series = {{
{series}
}}

positions = range(len(categories))
fig, ax = plt.subplots(figsize=(8, 5))
{draw}
ax.set_xticks(list(positions), categories)
ax.set_title(title)
ax.set_xlabel(x_label)
ax.set_ylabel(y_label)
if len(series) > 1:
    ax.legend()
fig.tight_layout()
fig.savefig("chart.png", dpi=150)
plt.show()
'''
_DRAW = {
    "bar": '''width = 0.8 / len(series)
for i, (name, values) in enumerate(series.items()):
    ax.bar([p - 0.4 + width * (i + 0.5) for p in positions], values, width, label=name)''',
    "line": '''for name, values in series.items():
    ax.plot(positions, values, marker="o", label=name)''',
}


def to_py(c: Chart, path: Path) -> None:
    def quote(text: str) -> str:  # repr() keeps any text from the photo inside a string; \$ stops matplotlib's math mode
        return repr(text.replace("$", r"\$"))

    series = {}
    for k, name in enumerate(names(c), 1):
        while name in series:
            name += "'"
        series[name] = [row[k] for row in rows(c)[1:]]
    lines = []
    for name, values in series.items():
        numbers = ", ".join("float('nan')" if v is None else repr(v) for v in values)
        lines.append(f"    {quote(name)}: [{numbers}],")
    path.write_text(_SCRIPT.format(title=quote(c.title), x_label=quote(c.x_label), y_label=quote(c.y_label),
                                   categories="[" + ", ".join(map(quote, c.categories)) + "]",
                                   series="\n".join(lines), draw=_DRAW[c.kind]), "utf-8")


def picture(c: Chart, fmt: str, size: tuple[float, float] = (7, 4)) -> bytes:
    """`size` in inches. A small chart is drawn larger and scaled down, so that its labels fit."""
    from matplotlib.figure import Figure  # no pyplot: it is not safe in a web server

    grow = max(1.0, 4.0 / size[0], 2.4 / size[1])
    figure = Figure(figsize=(size[0] * grow, size[1] * grow))
    ax = figure.subplots()
    data = rows(c)[1:]
    width = 0.8 / max(1, len(c.series))
    for i, name in enumerate(names(c)):
        values = [float("nan") if row[i + 1] is None else row[i + 1] for row in data]
        if c.kind == "line":
            ax.plot(range(len(data)), values, marker="o", label=name)
        else:
            ax.bar([p - 0.4 + width * (i + 0.5) for p in range(len(data))], values, width, label=name)
    ax.set_xticks(range(len(data)), c.categories, parse_math=False)
    ax.set_title(c.title, parse_math=False)
    ax.set_xlabel(c.x_label, parse_math=False)
    ax.set_ylabel(c.y_label, parse_math=False)
    if len(c.series) > 1:
        for text in ax.legend().get_texts():
            text.set_parse_math(False)
    figure.tight_layout()
    out = io.BytesIO()
    figure.savefig(out, format=fmt, dpi=200)
    return out.getvalue()


def to_svg_text(c: Chart, size: tuple[float, float] = (7, 4)) -> str:
    svg = picture(c, "svg", size).decode("utf-8")
    return svg[svg.index("<svg"):]
