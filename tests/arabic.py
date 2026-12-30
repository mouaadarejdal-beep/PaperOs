"""A page with Arabic, French and a mix of both, used by the tests."""
from paperos.model import Block, Box, Cell, Chart, Diagram, Document, Edge, Node, Point, Run, Series, Table, Text

NOTES = Text(blocks=[
    Block(kind="heading", text="قانون نيوتن الثاني"),
    Block(text="القوة تساوي الكتلة في التسارع، وتقاس بوحدة newton (N) في 3 أبعاد.",
          runs=[Run(text="القوة", bold=True, size=16), Run(text=" تساوي الكتلة في التسارع، وتقاس بوحدة newton (N) في 3 أبعاد.")]),
    Block(kind="bullet", text="الكتلة بالكيلوغرام"), Block(kind="bullet", text="التسارع"),
    Block(kind="number", text="أولا"), Block(kind="number", text="ثانيا"),
    Block(text="L'élève écrit « قوة » à côté du schéma, où ça gêne.")])
TABLE = Table(rows=[[Cell(text="المادة"), Cell(text="الكمية"), Cell(text="الثمن")],
                    [Cell(text="دفتر"), Cell(text="٣"), Cell(text="12,50 DH")],
                    [Cell(text="قلم"), Cell(text="10"), Cell(text="25")],
                    [Cell(text="المجموع", colspan=2), Cell(text="37,50 DH")]])
FLOW = Diagram(width=400, height=300, nodes=[
    Node(id="a", text="بداية", x=40, y=20, w=140, h=50), Node(id="b", text="هل العدد زوجي؟", x=30, y=130, w=170, h=100, shape="diamond"),
    Node(id="c", text="Données (بيانات)", x=250, y=150, w=140, h=60)],
    edges=[Edge(source="a", target="b"), Edge(source="b", target="c", label="نعم")])
SALES = Chart(kind="bar", title="المبيعات", x_label="اليوم", y_label="العدد", categories=["الاثنين", "الثلاثاء"],
              series=[Series(name="", points=[Point(value=3), Point(value=5)])])


def page(arrange="clean") -> Document:
    def part(y, h, x=0.05, w=0.9, **content):
        return Document(type=next(iter(content)), box=Box(x=x, y=y, w=w, h=h), **content)
    return Document(type="mixed", sheets=[(1000, 1400)], arrange=arrange, parts=[
        part(0.03, 0.3, text=NOTES), part(0.36, 0.16, x=0.35, w=0.6, table=TABLE), part(0.55, 0.2, x=0.45, w=0.5, diagram=FLOW),
        part(0.78, 0.2, x=0.45, w=0.5, chart=SALES)])
