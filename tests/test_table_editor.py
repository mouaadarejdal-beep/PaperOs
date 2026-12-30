"""The table editor is a small spreadsheet: rows, columns, merged cells, paste from Excel, undo."""
import pytest

from conftest import SAMPLES
from paperos.model import Cell, Document, Table


@pytest.fixture
def editor(page, fake_reader):
    def use(rows):
        fake_reader(Document(type="table", table=Table(rows=rows)))
        page.set_input_files("input[type=file]", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
        page.wait_for_selector("#review table")
        return page
    return use


def grid(page):
    return page.locator("#review tr").evaluate_all("rows => rows.map(r => [...r.cells].map(c => c.innerText))")


def plain(*rows):
    return [[Cell(text=t) for t in row] for row in rows]


def tool(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def test_rows_columns_and_undo(editor):
    page = editor(plain("ab", "cd"))
    page.locator("#review td").first.click()
    tool(page, "+ Column")
    page.keyboard.type("new")
    assert grid(page) == [["a", "new", "b"], ["c", "", "d"]]
    tool(page, "+ Row")
    assert grid(page) == [["a", "new", "b"], ["", "", ""], ["c", "", "d"]]
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")
    assert grid(page) == [["a", "", "b"], ["c", "", "d"]]
    page.keyboard.press("Control+y")
    assert grid(page) == [["a", "new", "b"], ["c", "", "d"]]
    tool(page, "Delete column")
    tool(page, "Delete row")
    assert grid(page) == [["a", "b"]]
    tool(page, "Delete row")
    assert grid(page) == [["a", "b"]], "the last row stays"


def test_merged_cells_grow_and_shrink(editor):
    page = editor([[Cell(text="Both", colspan=2), Cell(text="Tall", rowspan=2)], [Cell(text="1"), Cell(text="2")]])
    page.locator("#review td", has_text="1").click()
    tool(page, "+ Column")
    spans = "cells => cells.map(c => [c.innerText, c.colSpan, c.rowSpan])"
    assert page.locator("#review td").evaluate_all(spans) == [["Both", 3, 1], ["Tall", 1, 2], ["1", 1, 1], ["", 1, 1], ["2", 1, 1]]
    page.locator("#review td", has_text="Both").click()
    tool(page, "+ Row")
    assert page.locator("#review td").evaluate_all(spans)[:2] == [["Both", 3, 1], ["Tall", 1, 3]]
    page.locator("#review td", has_text="Both").click()
    tool(page, "Delete row")
    assert page.locator("#review td").evaluate_all(spans) == [["", 1, 1], ["", 1, 1], ["", 1, 1], ["Tall", 1, 2], ["1", 1, 1], ["", 1, 1], ["2", 1, 1]]


def test_paste_from_a_spreadsheet_makes_room(editor):
    page = editor(plain("ab", "cd"))
    page.locator("#review td").nth(3).click()
    page.locator("#review td").nth(3).evaluate("""td => { const data = new DataTransfer(); data.setData("text/plain", "1\\t2\\r\\n3\\t4\\r\\n");
        td.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true })); }""")
    assert grid(page) == [["a", "b", ""], ["c", "1", "2"], ["", "3", "4"]]


def test_keys_move_between_cells(editor):
    page = editor(plain("ab", "cd"))
    page.locator("#review td").first.click()
    page.keyboard.press("ArrowDown")
    page.keyboard.type("x")
    page.keyboard.press("Tab")
    page.keyboard.press("Control+a")
    page.keyboard.type("y")
    page.keyboard.press("ArrowUp")
    page.keyboard.type("z")
    assert grid(page) == [["a", "z"], ["x", "y"]]
