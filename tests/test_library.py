"""My pages: what was read and corrected stays in the browser."""
from conftest import SAMPLES
from paperos.model import Block, Cell, Document, Table, Text

PHOTO = SAMPLES / "whiteboard" / "wb-flowchart.jpg"


def read(page, fake_reader, document):
    fake_reader(document)
    page.set_input_files("input[type=file]", PHOTO)
    page.wait_for_selector("#review > *")
    page.wait_for_function("document.querySelector('#saved').textContent.startsWith('Saved')")


def note(title):
    return Document(type="text", text=Text(blocks=[Block(kind="heading", text=title), Block(text="Des mots écrits, كِتَاب")]))


def test_a_refresh_loses_nothing(page, fake_reader):
    read(page, fake_reader, Document(type="table", table=Table(rows=[[Cell(text="Pen"), Cell(text="$7", confidence=0.4)]])))
    page.locator("#review td").nth(1).click()
    page.keyboard.press("Control+a")
    page.keyboard.type("$12")
    page.wait_for_timeout(1000)
    page.reload()
    page.wait_for_selector("#review td")
    assert page.locator("#review td").all_inner_texts() == ["Pen", "$12"]
    assert page.locator("td.unsure").count() == 0 and page.locator("#photo").evaluate("i => i.decode().then(() => i.naturalWidth)") > 0
    assert page.locator("#exports button").count() >= 2


def test_search_rename_open_and_delete(page, fake_reader):
    page.on("dialog", lambda d: d.accept())
    read(page, fake_reader, note("Énergie cinétique"))
    page.click("#again")
    read(page, fake_reader, note("Shopping"))
    page.click("#mine")
    names = lambda: page.locator(".cards .name").evaluate_all("all => all.map(x => x.value)")
    page.wait_for_selector(".cards li")
    assert names() == ["Shopping", "Énergie cinétique"]
    page.fill("#library input[type=search]", "energie")
    assert names() == ["Énergie cinétique"]
    page.fill("#library input[type=search]", "كتاب")
    assert len(names()) == 2, "Arabic is found without its vowel signs"
    page.fill("#library input[type=search]", "nowhere")
    assert names() == [] and page.get_by_text("No page has these words.").is_visible()
    page.fill("#library input[type=search]", "")
    page.locator(".cards .name").first.fill("Groceries")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    page.reload()
    page.wait_for_selector(".cards li")
    assert names()[0] == "Groceries"
    page.locator(".cards .picture").nth(1).click()
    page.wait_for_selector("#review .ql-editor")
    assert "Énergie" in page.locator("#review .ql-editor").inner_text()
    page.click("#mine")
    page.locator(".cards").get_by_role("button", name="Delete").first.click()
    page.wait_for_function("document.querySelectorAll('.cards li').length === 1")
    page.get_by_role("button", name="Delete all").click()
    page.get_by_text("Nothing here yet").wait_for()


def test_leaving_right_after_a_change_still_saves(page, fake_reader):
    read(page, fake_reader, Document(type="table", table=Table(rows=[[Cell(text="Pen")]])))
    page.locator("#review td").first.click()
    page.keyboard.type("cil ")
    page.click("#mine")
    page.wait_for_selector(".cards .picture")
    page.wait_for_timeout(300)
    page.locator(".cards .picture").click()
    page.wait_for_selector("#review td")
    assert "cil" in page.locator("#review td").first.inner_text()
