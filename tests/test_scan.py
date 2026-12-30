"""Better scans: the sheet is found on the desk and seen from above, bent pages are flattened (UVDoc, when installed),
whiteboards lose their glare. Then the same reading tests pass on the photos as on the clean samples."""
import re

import numpy as np
import pytest
from PIL import Image, ImageDraw

from conftest import SAMPLES, expected
from paperos import uvdoc
from paperos.cleanup import clean_image, load, whiteboard
from paperos.latex import canonical
from paperos.model import UNSURE_BELOW
from paperos.pipeline import read_photo
from paperos.scan import find_part, find_sheet, scan

PHOTOS = {k: v for k, v in expected("photos").items() if not k.startswith("_")}
BOARDS = {k: v for k, v in expected("whiteboard").items() if not k.startswith("_")}
BENT = [name for name in PHOTOS if "bent" in name]


def worst_error(name: str) -> float:
    """Distance from the true corners, as a share of the photo's long side."""
    image = Image.open(SAMPLES / "photos" / name)
    found = find_sheet(image)
    assert found is not None, f"no sheet found in {name}"
    return float(np.abs(found - np.array(PHOTOS[name]["corners"])).max() / max(image.size))


@pytest.mark.parametrize("name", [n for n in PHOTOS if n not in BENT])
def test_flat_sheet_is_found_on_the_desk(name):
    assert worst_error(name) < 0.015


@pytest.mark.parametrize("name", BENT)
def test_bent_sheet_is_found_on_the_desk(name):
    assert worst_error(name) < 0.04


def test_cut_sheet_has_no_desk_left():
    flat = scan(Image.open(SAMPLES / "photos" / "desk-notes.jpg"), flatten=False)
    gray = np.asarray(flat.convert("L"), float)
    assert gray[:12].mean() > 150 and gray[-12:].mean() > 150, "the desk is dark brown: none of it is left"
    assert gray[:, :12].mean() > 140 and gray[:, -12:].mean() > 140


def drawn_page(size=(1200, 900)) -> Image.Image:
    """A page that fills the photo, with a large table drawn on it."""
    page = Image.new("RGB", size, (238, 236, 230))
    draw = ImageDraw.Draw(page)
    draw.rectangle((150, 120, 1050, 780), outline="#20307a", width=6)
    for y in (280, 440, 600):
        draw.line((150, y, 1050, y), fill="#20307a", width=4)
    draw.text((40, 30), "Title outside the table", fill="#20307a")
    return page


def test_a_table_on_the_page_is_not_mistaken_for_the_sheet():
    assert find_sheet(drawn_page()) is None


@pytest.mark.parametrize("name", ["diagrams/Screenshot 2026-12-20 032031.png", "text/generated-notes.jpg",
                                  "code/generated-python.jpg", "equations/Screenshot 2026-12-20 031928.png"])
def test_samples_without_a_clear_sheet_are_left_alone(name):
    image = load(SAMPLES / name)
    assert scan(image) is image


def test_a_sheet_seen_in_part_is_cut_out_without_guessing_its_corners():
    """A notebook photographed from close by: its left side is outside the photo, the desk is above and below it."""
    desk = Image.new("RGB", (700, 1600), (70, 66, 62))
    draw = ImageDraw.Draw(desk)
    draw.polygon([(-40, 360), (660, 350), (690, 1360), (-40, 1385)], fill=(236, 230, 210))
    for y in range(450, 1300, 60):
        draw.line((40, y, 600, y), fill="#20307a", width=3)
    assert find_sheet(desk) is None
    left, top, right, bottom = find_part(desk)
    assert left == 0 and abs(top - 350) < 15 and abs(right - 690) < 15 and abs(bottom - 1385) < 15
    assert scan(desk).size == (right - left, bottom - top)
    assert find_part(drawn_page()) is None


def test_everything_works_without_pytorch(monkeypatch):
    monkeypatch.setattr(uvdoc, "available", lambda: False)
    flat = scan(Image.open(SAMPLES / "photos" / "desk-java-bent.jpg"))
    assert flat.size[0] > 1000


@pytest.mark.skipif(not uvdoc.available(), reason="UVDoc is not installed: run scripts/get_models.py and pip install torch")
def test_uvdoc_straightens_the_lines_of_a_bent_page():
    photo = Image.open(SAMPLES / "photos" / "desk-letter-bent.jpg")

    def bend(image: Image.Image) -> float:
        """How much the ruled lines curve: their height in the middle against their height at the sides."""
        gray = np.asarray(image.convert("L"), float)
        w = gray.shape[1]
        def first_line(x0):
            column = gray[:, x0:x0 + w // 20].mean(axis=1)
            dark = np.where(column[len(column) // 4:] < np.median(column) - 25)[0]
            return (dark[0] + len(column) // 4) / gray.shape[0]
        return abs(first_line(w // 2) - (first_line(w // 10) + first_line(w * 17 // 20)) / 2)

    plain, flat = scan(photo, flatten=False), scan(photo)
    assert flat is not plain
    assert bend(flat) < bend(plain) / 2


def test_uvdoc_is_loaded_without_running_code_from_the_file():
    source = (uvdoc.WEIGHTS.parent.parent / "paperos" / "uvdoc" / "__init__.py").read_text("utf-8")
    assert "weights_only=True" in source

# ---------------------------------------------------------------- whiteboards


def test_whiteboard_cleanup_brings_back_faded_ink_and_clears_the_board():
    page = clean_image(scan(load(SAMPLES / "whiteboard" / "wb-notes.jpg")))
    clean = whiteboard(page)
    gray = np.asarray(clean.convert("L"))
    assert (gray > 250).mean() > 0.85, "the board is white"
    rgb = np.asarray(clean, int)
    title = rgb[: rgb.shape[0] // 5]
    red = (title[..., 0] - title[..., 2] > 60).sum()
    assert red > 200, "the red marker stays red"
    before, after = np.asarray(page.convert("L"), float), gray.astype(float)
    band = slice(int(0.55 * len(before)), int(0.62 * len(before)))  # the line under the glare
    assert after[band].min() < before[band].min() - 40, "faded writing under the glare is darker afterwards"


def test_whiteboard_cleanup_leaves_no_ghosts():
    page = clean_image(scan(load(SAMPLES / "whiteboard" / "wb-notes.jpg")))
    gray = np.asarray(whiteboard(page).convert("L"))
    right = gray[int(0.1 * page.height):int(0.85 * page.height), int(page.width * 0.7):int(page.width * 0.92)]  # old marks only
    assert (right < 200).mean() < 0.002

# ---------------------------------------------------------------- reading the photos


def plain(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


@pytest.mark.live
@pytest.mark.parametrize("name", PHOTOS)
def test_photo_on_a_desk_reads_like_the_sample(name):
    sample = PHOTOS[name]["sample"]
    kind = sample.split("/")[0]
    _, doc = read_photo(SAMPLES / "photos" / name)
    if kind == "charts":
        want = expected("charts")[sample.split("/")[1]]
        assert (doc.type, doc.chart.categories) == ("chart", want["categories"])
        for row, target in zip([[p.value for p in s.points] for s in doc.chart.series], want["values"]):
            assert row == pytest.approx(target, rel=0.05)
    elif kind == "text":
        want = expected("text")[sample.split("/")[1]]
        got = [[b.kind, plain(b.text)] for b in doc.text.blocks]
        print("got:", got)
        assert " ".join(t for _, t in got) == " ".join(t for _, t in want)
    elif kind == "code":
        want = [x for x in expected("code")[sample.split("/")[1]]["lines"] if x.strip()]
        got = [x for x in doc.code.lines if x.text.strip()]
        print("got:", [x.text for x in got])
        assert len(got) == len(want)
        for line, target in zip(got, want):
            assert re.sub(r"\s", "", line.text) == re.sub(r"\s", "", target) or line.confidence < UNSURE_BELOW
            assert len(line.text) - len(line.text.lstrip()) == len(target) - len(target.lstrip())
    elif kind == "equations":
        want = expected("equations")[sample.split("/")[1]]
        assert [canonical(e.latex) for e in doc.math.equations] in [[canonical(w)] for w in want]
    elif kind == "mixed":
        assert doc.type == "mixed" and {p.type for p in doc.parts} >= {"text", "math", "table"}


@pytest.mark.live
def test_whiteboard_flowchart():
    from test_m3_diagrams import clean, label, match_all, not_highlighted

    image, doc = read_photo(SAMPLES / "whiteboard" / "wb-flowchart.jpg")
    want = BOARDS["wb-flowchart.jpg"]
    assert doc.type == "diagram"
    by_id = {n.id: label(n, want["nodes"]) for n in doc.diagram.nodes}
    print("got:", list(by_id.values()), [(by_id[e.source], by_id[e.target], e.label) for e in doc.diagram.edges])
    nodes = match_all([(t,) for t in by_id.values()], [(p,) for p in want["nodes"]])
    named = [((by_id[e.source], by_id[e.target], clean(e.label)), e.confidence < UNSURE_BELOW) for e in doc.diagram.edges]
    edges = match_all([key for key, _ in named], want["edges"])
    edges["extra"] = not_highlighted(edges["extra"], [key for key, flagged in named if flagged])
    none = {"missing": [], "extra": []}
    assert (nodes, edges) == (none, none)
    assert (np.asarray(image.convert("L")) > 250).mean() > 0.8, "the review page shows the cleaned board"


@pytest.mark.live
def test_whiteboard_notes():
    _, doc = read_photo(SAMPLES / "whiteboard" / "wb-notes.jpg")
    want = BOARDS["wb-notes.jpg"]["blocks"]
    got = [[b.kind, plain(b.text)] for b in doc.text.blocks]
    print("got:", got)
    assert doc.type == "text"
    assert " ".join(t for _, t in got) == " ".join(t for _, t in want)


@pytest.mark.live
@pytest.mark.parametrize("name", BOARDS)
def test_whiteboard_is_recognised(name):
    from paperos.reader import get_reader

    assert get_reader().look(clean_image(SAMPLES / "whiteboard" / name)).whiteboard  # what read_photo shows it


@pytest.mark.parametrize("name", ["tables/Screenshot 2026-12-20 031846.png", "tests/mixed-faraday.png"])
def test_a_sheet_that_runs_off_the_photo_is_never_cut(name):
    """Its outline would follow the photo's border, which says nothing about where the sheet ends."""
    path = SAMPLES / name
    if not path.exists():
        pytest.skip("kept on the author's computer only")
    assert find_sheet(load(path)) is None
