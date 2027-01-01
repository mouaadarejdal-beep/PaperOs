"""Milestone 1: table photo -> Excel."""
import numpy as np
import openpyxl
import pytest
from PIL import Image

from conftest import SAMPLES, expected
from paperos.cleanup import clean_image
from paperos.cli import main
from paperos.exporters.table import to_xlsx
from paperos.model import Cell, Document, Table
from paperos.reader import _LookAnswer, _to_table
from paperos.values import parse_value

TABLES = expected("tables")


def load(path):
    ws = openpyxl.load_workbook(path).active
    return [[c.value for c in row] for row in ws.iter_rows()]


@pytest.mark.parametrize("raw, value, fmt", [
    ("$1,234.50", 1234.5, '"$"#,##0.00'),
    ("$100", 100, '"$"#,##0'),
    ("-12", -12, "0"),
    ("(45)", -45, "0"),
    ("12%", 0.12, "0%"),
    ("12.5%", 0.125, "0.0%"),
    ("3.14", 3.14, "0.00"),
    ("1,234", 1234, "#,##0"),
    ("01234", "01234", None),      # postcode / id: leading zero must survive
    ("03/04", "03/04", None),      # ambiguous date: keep as written
    ("East", "East", None),
    ("1,23", 1.23, "0.00"),        # a French decimal: no English number looks like this
    ("", None, None),
])
def test_parse_value(raw, value, fmt):
    got = parse_value(raw)
    assert got.value == value and type(got.value) is type(value)
    assert got.number_format == fmt


def test_excel_keeps_numbers_text_and_merges(tmp_path):
    table = Table(rows=[
        [Cell(text="Sales", colspan=2)],
        [Cell(text="Id"), Cell(text="Amount")],
        [Cell(text="007"), Cell(text="$1,200")],
        [Cell(text="=1+1"), Cell(text="5", confidence=0.4)],
    ])
    out = tmp_path / "t.xlsx"
    to_xlsx(table, out)
    ws = openpyxl.load_workbook(out).active
    assert [str(r) for r in ws.merged_cells.ranges] == ["A1:B1"]
    assert ws["A3"].value == "007"
    assert ws["B3"].value == 1200 and ws["B3"].number_format == '"$"#,##0'
    assert ws["A4"].data_type == "s", "text from a photo must never become a formula"
    assert ws["B4"].comment is not None, "unsure cells are flagged"


def test_rowspan_shifts_following_cells(tmp_path):
    table = Table(rows=[
        [Cell(text="A", rowspan=2), Cell(text="B")],
        [Cell(text="C")],
    ])
    assert table.grid() == [["A", "B"], ["", "C"]]


def test_cleanup_applies_exif_rotation_and_limits_size(tmp_path):
    img = Image.new("RGB", (4000, 1000), "white")
    exif = img.getexif()
    exif[0x0112] = 6  # camera was held sideways
    path = tmp_path / "p.jpg"
    img.save(path, exif=exif)
    out = clean_image(path)
    assert out.height > out.width
    assert max(out.size) <= 2048


def test_cleanup_evens_out_shadow():
    ramp = np.tile(np.linspace(90, 230, 600), (400, 1)).astype("uint8")
    ramp[200:204, 50:550] = 20
    out = np.asarray(clean_image(Image.fromarray(ramp).convert("RGB")).convert("L")).astype(int)
    assert abs(int(out[50, 60]) - int(out[50, 540])) < 25, "paper should be evenly lit"
    assert out[50, 300] - out[201, 300] > 80, "ink should stay dark"


def test_the_gap_between_two_ruled_lines_is_not_a_row():
    row = lambda *texts: [Cell(text=t) for t in texts]
    read = Table(rows=[row("Region", "Jan"), row("East", "100"), row("", " "), row("total", "")])
    assert _to_table(read).grid() == [["Region", "Jan"], ["East", "100"], ["total", ""]]
    merged = Table(rows=[[Cell(text="A", rowspan=2), Cell(text="1")], [Cell()], row("B", "2")])
    assert _to_table(merged).grid() == merged.grid(), "a merged cell covers the blank row"
    empty = Table(rows=[row("", ""), row("", "")])
    assert _to_table(empty).grid() == empty.grid()


def test_the_first_look_asks_for_every_answer():
    assert set(_LookAnswer.model_json_schema()["required"]) == set(_LookAnswer.model_fields)


def test_cli_with_fake_reader(tmp_path, fake_reader):
    doc = Document(type="table", table=Table(rows=[[Cell(text="x"), Cell(text="2")]]))
    fake_reader(doc)
    out = tmp_path / "r.xlsx"
    sample = SAMPLES / "tables" / next(iter(TABLES))
    assert main([str(sample), "-o", str(out)]) == 0
    assert load(out) == [["x", 2]]


@pytest.mark.live
@pytest.mark.parametrize("attempt", range(3))  # answers vary from run to run
@pytest.mark.parametrize("name", TABLES)
def test_sample_table_to_excel(name, attempt, tmp_path):
    out = tmp_path / "r.xlsx"
    assert main([str(SAMPLES / "tables" / name), "-o", str(out)]) == 0
    got, want = load(out), TABLES[name]
    assert [len(r) for r in got] == [len(r) for r in want], got
    flagged = {c.coordinate for row in openpyxl.load_workbook(out).active.iter_rows() for c in row if c.comment}
    # s/S or w/W cannot be told apart in handwriting, so labels ignore case.
    fold = lambda v: v.casefold() if isinstance(v, str) else v
    wrong = {f"{'ABCDE'[c]}{r + 1}": (got[r][c], want[r][c])
             for r in range(len(want)) for c in range(len(want[r])) if fold(got[r][c]) != fold(want[r][c])}
    print("wrong:", wrong, "flagged:", flagged)
    assert 1 - len(wrong) / sum(map(len, want)) >= 0.95, wrong
    silent = {k: v for k, v in wrong.items() if k not in flagged}
    assert not silent, f"wrong but not highlighted (got, expected): {silent}"
    assert len(flagged) <= 8, "highlighting everything would be useless"
