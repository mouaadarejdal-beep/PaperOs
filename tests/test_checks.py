"""Double reading: a wrong number must never pass silently."""
from PIL import Image

from paperos.checks import CheckedReader, check_totals
from paperos.model import UNSURE_BELOW, Cell, Document, Table
from paperos.reader import ReaderError

IMAGE = Image.new("RGB", (10, 10))
GOOD = [["Region", "Jan", "Feb", "Sub-total"], ["East", "$1", "$2", "$3"], ["North", "$270", "$250", "$520"],
        ["Total", "", "", "$523"]]


def doc(rows):
    return Document(type="table", table=Table(rows=[[Cell(text=t) for t in row] for row in rows]))


def changed(r, c, text):
    rows = [list(row) for row in GOOD]
    rows[r][c] = text
    return rows


def unsure(document):
    return {(r, c) for r, c, cell in document.table.placed() if cell.confidence < UNSURE_BELOW}


class Fake:
    def __init__(self, answer):
        self.answer = answer

    def read(self, image, kind):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def read(first, second):
    wrap = lambda x: x if isinstance(x, Exception) else doc(x)
    return CheckedReader(Fake(wrap(first)), Fake(wrap(second))).read(IMAGE, "table")


def test_agreement_flags_nothing():
    got = read(GOOD, GOOD)
    assert unsure(got) == set() and got.warnings == []


def test_formatting_and_case_are_not_disagreements():
    assert unsure(read(GOOD, changed(2, 1, "$ 270"))) == set()
    assert unsure(read(GOOD, changed(3, 0, "total"))) == set()


def test_disagreement_is_flagged_and_the_read_that_adds_up_wins():
    for first, second in [(changed(2, 2, "$280"), GOOD), (GOOD, changed(2, 2, "$280"))]:
        got = read(first, second)
        assert got.table.grid()[2][2] == "$250"
        assert unsure(got) == {(2, 2)}


def test_same_mistake_twice_is_caught_by_the_totals():
    got = read(changed(2, 2, "$280"), changed(2, 2, "$280"))
    assert got.table.grid()[2][2] == "$280", "never silently compute a value"
    assert (2, 2) in unsure(got) and got.warnings


def test_different_shape_flags_everything():
    got = read(GOOD, GOOD[:-1])
    assert len(unsure(got)) == 16 and got.warnings


def test_one_failed_read_still_gives_a_result_with_a_warning():
    for pair in [(GOOD, ReaderError("busy")), (ReaderError("busy"), GOOD)]:
        got = read(*pair)
        assert got.table.grid() == GOOD and got.warnings


def test_same_model_twice_is_reported():
    one, two, three = Fake(doc(GOOD)), Fake(doc(GOOD)), Fake(doc(GOOD))
    one.used = two.used = "a"
    three.used = "b"
    assert "same one" in CheckedReader(one, two).read(IMAGE, "table").warnings[0]
    one.answer = doc(GOOD)
    assert CheckedReader(one, three).read(IMAGE, "table").warnings == []


def test_better_model_wins_when_totals_do_not_decide():
    weak, strong = Fake(doc([["a", "b"], ["1", "2"]])), Fake(doc([["a", "b"], ["1", "7"]]))
    weak.rank, strong.rank = 1, 0
    for pair in ((weak, strong), (strong, weak)):
        got = CheckedReader(*pair).read(IMAGE, "table")
        assert got.table.grid()[1] == ["1", "7"] and unsure(got) == {(1, 1)}
        strong.answer, weak.answer = doc([["a", "b"], ["1", "7"]]), doc([["a", "b"], ["1", "2"]])


def test_tables_without_totals_are_left_alone():
    assert check_totals(doc([["a", "b"], ["1", "2"], ["3", "9"]]).table) == set()
    assert check_totals(doc([["Item", "Total"], ["pen", "5"]]).table) == set()
