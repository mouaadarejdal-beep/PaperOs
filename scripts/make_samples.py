"""Draws the samples nobody photographed: known content in a handwriting font, on shaded, tilted, ruled paper.

Cleaner than real handwriting, so passing on these proves less than passing on a photo.
Run: .venv\\Scripts\\python scripts\\make_samples.py
"""
import io
import json
from pathlib import Path

import cv2

import matplotlib
import numpy as np
from PIL import Image, ImageChops, ImageFilter

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
font_manager.fontManager.addfont("C:/Windows/Fonts/Inkfree.ttf")
plt.rcParams.update({"font.family": "Ink Free", "mathtext.fontset": "custom", "mathtext.rm": "Ink Free",
                     "mathtext.it": "Ink Free", "mathtext.bf": "Ink Free", "text.color": "#20307a"})

EQUATIONS = {
    "generated-quadratic": r"$x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}$",
    "generated-integral": r"$\int_0^1 x^2 \, dx = \frac{1}{3}$",
    "generated-sum": r"$\sum_{k=1}^{n} k = \frac{n(n+1)}{2}$",
}


PHOTOS = {  # sample -> (name of its photo on a desk, how much the page is bent)
    "charts/generated-bar.jpg": ("desk-bar.jpg", 0.0),
    "text/generated-notes.jpg": ("desk-notes.jpg", 0.0),
    "code/generated-python.jpg": ("desk-python.jpg", 0.0),
    "mixed/generated-page.jpg": ("desk-page.jpg", 0.0),
    "equations/generated-quadratic.jpg": ("desk-quadratic.jpg", 0.0),
    "text/generated-letter.jpg": ("desk-letter-bent.jpg", 0.06),
    "code/generated-java.jpg": ("desk-java-bent.jpg", 0.05),
}
CORNERS: dict[str, list] = {}


def on_desk(page: Image.Image, name: str, seed: int, bend: float) -> None:
    """The page photographed from an angle, lying on a wooden desk, maybe bent like an open notebook."""
    rng = np.random.default_rng(seed + 1000)
    w, h = page.size
    frame = (1600, 1200) if w >= h else (1200, 1600)
    y, x = np.mgrid[0:frame[1], 0:frame[0]].astype(float)
    grain = np.sin(x / 9 + 3 * np.sin(y / 140) + rng.uniform(0, 6)) * 10 + rng.normal(0, 6, x.shape)
    desk = np.stack([128 + grain, 88 + grain * 0.8, 56 + grain * 0.5], -1) * np.linspace(0.65, 1.05, frame[0])[None, :, None]
    sheet = np.dstack([np.asarray(page, float), np.full((h, w), 255.0)])
    if bend:  # the middle of the page sags: rows move down more in the middle than at the sides
        tall = int(h * (1 + bend)) + 2
        sheet = np.pad(sheet, ((0, tall - h), (0, 0), (0, 0)))
        ys, xs = np.mgrid[0:tall, 0:w].astype(np.float32)
        sag = (bend * h * np.sin(np.pi * xs / (w - 1))).astype(np.float32)
        sheet = cv2.remap(sheet.astype(np.float32), xs, ys - sag, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    sh, sw = sheet.shape[:2]
    fit = 0.72 * min(frame[0] / sw, frame[1] / sh)
    cx, cy = frame[0] / 2, frame[1] / 2
    corners = np.array([[cx - sw * fit / 2, cy - sh * fit / 2], [cx + sw * fit / 2, cy - sh * fit / 2],
                        [cx + sw * fit / 2, cy + sh * fit / 2], [cx - sw * fit / 2, cy + sh * fit / 2]])
    corners += rng.uniform(-0.06, 0.06, (4, 2)) * frame  # seen from an angle
    matrix = cv2.getPerspectiveTransform(np.float32([[0, 0], [sw, 0], [sw, sh], [0, sh]]), corners.astype(np.float32))
    warped = cv2.warpPerspective(sheet.astype(np.float32), matrix, frame, flags=cv2.INTER_LINEAR)
    alpha = warped[..., 3:] / 255
    shadow = cv2.GaussianBlur(np.roll(alpha[..., 0], (14, 10), (0, 1)), (0, 0), 12)[..., None]
    photo = desk * (1 - 0.45 * shadow)
    photo = photo * (1 - alpha) + warped[..., :3] * alpha
    photo *= np.linspace(1.08, 0.85, frame[1])[:, None, None]  # light from the top
    photo += rng.normal(0, 3, photo.shape)
    out = SAMPLES / "photos" / name
    out.parent.mkdir(exist_ok=True)
    Image.fromarray(np.clip(photo, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.7)).save(out, quality=88)
    CORNERS[name] = corners.round(1).tolist()


def on_paper(figure, path: Path, seed: int) -> None:
    buffer = io.BytesIO()
    figure.savefig(buffer, dpi=150, facecolor="white")
    plt.close(figure)
    ink = Image.open(buffer).convert("RGB")
    w, h = ink.size
    rng = np.random.default_rng(seed)
    paper = np.full((h, w, 3), (226, 222, 212), float)
    paper[40::60] = (120, 120, 125)  # ruled lines
    paper *= np.linspace(0.72, 1.0, w)[None, :, None]  # shadow from one side
    paper += rng.normal(0, 4, (h, w, 1))
    page = ImageChops.multiply(Image.fromarray(np.clip(paper, 0, 255).astype("uint8")), ink)
    sample = f"{path.parent.name}/{path.name}"
    if sample in PHOTOS:
        on_desk(page, PHOTOS[sample][0], seed, PHOTOS[sample][1])
    page = page.rotate(float(rng.uniform(-3, 3)), resample=Image.BICUBIC, expand=True, fillcolor=(90, 88, 92))
    path.parent.mkdir(exist_ok=True)
    page.filter(ImageFilter.GaussianBlur(0.8)).save(path, quality=85)


def equations() -> None:
    for seed, (name, latex) in enumerate(EQUATIONS.items()):
        figure = plt.figure(figsize=(8, 3.5))
        figure.text(0.5, 0.5, latex, fontsize=46, ha="center", va="center")
        on_paper(figure, SAMPLES / "equations" / f"{name}.jpg", seed)


def charts() -> None:
    with plt.rc_context({"path.sketch": (1.5, 120, 2), "font.size": 17, "axes.edgecolor": "#20307a",
                         "xtick.color": "#20307a", "ytick.color": "#20307a", "axes.labelcolor": "#20307a"}):
        figure, ax = plt.subplots(figsize=(8, 6), layout="constrained")
        ax.bar(["Mon", "Tue", "Wed", "Thu", "Fri"], [12, 19, 7, 15, 22], color="white", edgecolor="#20307a", linewidth=2)
        ax.set(title="Coffees per day", ylabel="Coffees", yticks=range(0, 26, 5))
        on_paper(figure, SAMPLES / "charts" / "generated-bar.jpg", 11)
        figure, ax = plt.subplots(figsize=(8, 6), layout="constrained")
        ax.plot(["Jan", "Feb", "Mar", "Apr", "May", "Jun"], [30, 45, 40, 60, 55, 75], color="#20307a", marker="o", linewidth=2)
        ax.set(title="Pages read", ylabel="Pages", yticks=range(0, 81, 10), ylim=(0, 80))
        on_paper(figure, SAMPLES / "charts" / "generated-line.jpg", 12)


def texts() -> None:
    pages = {
        "generated-notes": [("Lab meeting", 34), ("Present: Sara, Omar and Lina", 24), ("- Finish the report by 14 March", 24),
                            ("- Order 3 new sensors", 24), ("- Book room B204", 24)],
        "generated-letter": [("Dear Adam,", 26), ("Thank you for lending me your camera.", 26),
                             ("I will bring it back on Tuesday at 18:30.", 26), ("See you soon!", 26)],
    }
    for seed, (name, lines) in enumerate(pages.items(), 21):
        figure = plt.figure(figsize=(8, 1.2 + 0.8 * len(lines)))
        for i, (line, size) in enumerate(lines):
            figure.text(0.08, 1 - (i + 1) / (len(lines) + 1), line, fontsize=size, va="center")
        on_paper(figure, SAMPLES / "text" / f"{name}.jpg", seed)


PROGRAMS = {
    "generated-python": ("python", [
        "def average(marks):",
        "    total = 0",
        "    for m in marks:",
        "        if m >= 0:",
        "            total += m",
        "    return total / len(marks)",
        "",
        "print(average([12, 15, 9]))"]),
    "generated-java": ("java", [
        "public class Hello {",
        "    public static void main(String[] args) {",
        "        for (int i = 1; i <= 3; i++) {",
        '            System.out.println("Hi " + i);',
        "        }",
        "    }",
        "}"]),
    "generated-c": ("c", [
        "#include <stdio.h>",
        "",
        "int main() {",
        "    int n = 5;",
        '    printf("%d\\n", n * n);',
        "    return 0;",
        "}"]),
    "generated-javascript": ("javascript", [
        "function greet(name) {",
        '    const text = "Hello, " + name;',
        "    console.log(text);",
        "}",
        'greet("Lina");']),
    "generated-python-bug": ("python", [  # the colon is missing on purpose: PaperOS must keep it missing
        "def is_even(n)",
        "    return n % 2 == 0",
        "",
        "print(is_even(4))"]),
}


def write_code(figure, lines: list[str], top: float, bottom: float, size: int = 22) -> None:
    """One line of code per row; indentation is drawn as distance, as a person writes it."""
    step = (top - bottom) / max(1, len(lines) - 1) if len(lines) > 1 else 0
    for i, line in enumerate(lines):
        level = (len(line) - len(line.lstrip())) // 4
        if line.strip():
            figure.text(0.06 + 0.055 * level, top - i * step, line.strip(), fontsize=size, va="center")


def code() -> None:
    for seed, (name, (_, lines)) in enumerate(PROGRAMS.items(), 41):
        figure = plt.figure(figsize=(8, 1.0 + 0.6 * len(lines)))
        write_code(figure, lines, 1 - 0.5 / (1.0 + 0.6 * len(lines)) - 0.04, 0.5 / (1.0 + 0.6 * len(lines)) + 0.04)
        on_paper(figure, SAMPLES / "code" / f"{name}.jpg", seed)
    figure = plt.figure(figsize=(8, 8))
    figure.text(0.06, 0.93, "Loops in Python", fontsize=32, va="center")
    figure.text(0.06, 0.84, "A for loop repeats the same lines", fontsize=22, va="center")
    figure.text(0.06, 0.78, "for every item of a list:", fontsize=22, va="center")
    write_code(figure, ["for name in names:", "    print(name)"], 0.66, 0.59)
    figure.text(0.06, 0.46, "A while loop repeats while a test is true:", fontsize=22, va="center")
    write_code(figure, ["n = 3", "while n > 0:", "    n = n - 1"], 0.36, 0.22)
    on_paper(figure, SAMPLES / "code" / "generated-notes-with-code.jpg", 47)


MARKERS = {"blue": "#1f4fbf", "red": "#d02a2a", "green": "#1d8a3a", "black": "#222222"}


def on_whiteboard(figure, name: str, seed: int, glare: tuple[float, float]) -> None:
    """Marker on a glossy board: a bright glare spot that washes out the writing under it, marks of old writing,
    a metal frame, photographed from an angle."""
    buffer = io.BytesIO()
    figure.savefig(buffer, dpi=120, facecolor="white")
    plt.close(figure)
    ink = np.asarray(Image.open(buffer).convert("RGB"), float)
    h, w = ink.shape[:2]
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(float)
    board = np.full((h, w, 3), (236, 239, 242), float) * np.linspace(0.8, 1.0, w)[None, :, None]
    for _ in range(6):  # ghosts of erased writing
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        board -= 14 * np.exp(-(((x - cx) / rng.uniform(40, 120)) ** 2 + ((y - cy) / rng.uniform(8, 25)) ** 2))[..., None]
    page = board * ink / 255
    gx, gy = glare[0] * w, glare[1] * h
    shine = np.exp(-(((x - gx) / (0.16 * w)) ** 2 + ((y - gy) / (0.11 * h)) ** 2))[..., None]
    page = page * (1 - 0.8 * shine) + 255 * 0.8 * shine  # the glare hides most of the ink under it
    frame = 18
    page = np.pad(page, ((frame, frame), (frame, frame), (0, 0)), constant_values=0)
    page[:frame] = page[-frame:] = page[:, :frame] = page[:, -frame:] = (168, 172, 178)
    page = np.clip(page + rng.normal(0, 3, page.shape), 0, 255)
    sh, sw = page.shape[:2]
    out_size = (1600, 1200)
    wall = np.full((out_size[1], out_size[0], 3), (205, 196, 180), float) * np.linspace(0.75, 1.0, out_size[1])[:, None, None]
    fit = 0.85 * min(out_size[0] / sw, out_size[1] / sh)
    cx, cy = out_size[0] / 2, out_size[1] / 2
    corners = np.array([[cx - sw * fit / 2, cy - sh * fit / 2], [cx + sw * fit / 2, cy - sh * fit / 2],
                        [cx + sw * fit / 2, cy + sh * fit / 2], [cx - sw * fit / 2, cy + sh * fit / 2]])
    corners += rng.uniform(-0.04, 0.04, (4, 2)) * out_size
    matrix = cv2.getPerspectiveTransform(np.float32([[0, 0], [sw, 0], [sw, sh], [0, sh]]), corners.astype(np.float32))
    rgba = np.dstack([page, np.full((sh, sw), 255.0)]).astype(np.float32)
    warped = cv2.warpPerspective(rgba, matrix, out_size, flags=cv2.INTER_LINEAR)
    alpha = warped[..., 3:] / 255
    photo = wall * (1 - alpha) + warped[..., :3] * alpha
    path = SAMPLES / "whiteboard" / name
    path.parent.mkdir(exist_ok=True)
    Image.fromarray(np.clip(photo, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.8)).save(path, quality=86)


def whiteboards() -> None:
    from matplotlib.patches import FancyBboxPatch, Polygon

    figure = plt.figure(figsize=(12, 8))
    ax = figure.add_axes((0, 0, 1, 1))
    ax.set(xlim=(0, 12), ylim=(0, 8))
    ax.axis("off")
    boxes = {"Start": (2, 6.6, "blue"), "Read data": (2, 4.4, "blue"), "Save": (2, 1.4, "green"), "Error": (8.4, 4.4, "red")}
    for text, (bx, by, color) in boxes.items():
        ax.add_patch(FancyBboxPatch((bx - 1.2, by - 0.5), 2.4, 1.0, boxstyle="round,pad=0.05", fill=False,
                                    edgecolor=MARKERS[color], linewidth=4))
        ax.text(bx, by, text, fontsize=30, ha="center", va="center", color=MARKERS[color])
    ax.add_patch(Polygon([(5.2, 3.6), (6.6, 2.9), (5.2, 2.2), (3.8, 2.9)], fill=False, edgecolor=MARKERS["red"], linewidth=4))
    ax.text(5.2, 2.9, "valid?", fontsize=26, ha="center", va="center", color=MARKERS["red"])
    arrow = dict(arrowstyle="-|>", color=MARKERS["black"], linewidth=3.5, mutation_scale=30)
    for (x0, y0), (x1, y1), label in [((2, 6.1), (2, 4.95), ""), ((2.7, 3.9), (4.3, 3.2), ""), ((4.3, 2.6), (2.7, 1.95), "yes"),
                                      ((6.4, 3.2), (7.6, 3.95), "no")]:
        ax.annotate("", (x1, y1), (x0, y0), arrowprops=arrow)
        if label:
            ax.text((x0 + x1) / 2 + 0.35, (y0 + y1) / 2 - 0.15, label, fontsize=24, color=MARKERS["black"])
    on_whiteboard(figure, "wb-flowchart.jpg", 61, glare=(0.42, 0.55))

    figure = plt.figure(figsize=(12, 8))
    for y, color, size, line in ((0.88, "red", 40, "Sprint plan"), (0.70, "blue", 30, "- Fix the login bug"),
                                 (0.55, "blue", 30, "- Write tests for export"), (0.40, "green", 30, "- Demo on Friday"),
                                 (0.20, "black", 26, "Next meeting: 9 May")):
        figure.text(0.08, y, line, fontsize=size, va="center", color=MARKERS[color])
    on_whiteboard(figure, "wb-notes.jpg", 62, glare=(0.35, 0.55))


def mixed() -> None:
    figure = plt.figure(figsize=(8, 9))
    for y, size, line in ((0.93, 32, "Kinetic energy"), (0.84, 22, "A moving body has the energy"),
                          (0.56, 22, "We measured these speeds:")):
        figure.text(0.08, y, line, fontsize=size, va="center")
    figure.text(0.5, 0.70, r"$E = \frac{1}{2} m v^2$", fontsize=38, ha="center", va="center")
    ax = figure.add_axes((0.08, 0.08, 0.84, 0.40))
    ax.set(xlim=(0, 3), ylim=(4, 0))
    ax.axis("off")
    for x in range(4):
        ax.plot([x, x], [0, 4], color="#20307a", linewidth=2, clip_on=False)
    for y in range(5):
        ax.plot([0, 3], [y, y], color="#20307a", linewidth=2, clip_on=False)
    for r, row in enumerate([("Run", "Mass", "Speed"), ("1", "20", "3.5"), ("2", "40", "2.8"), ("3", "60", "1.9")]):
        for c, value in enumerate(row):
            ax.text(c + 0.5, r + 0.5, value, fontsize=22, ha="center", va="center")
    on_paper(figure, SAMPLES / "mixed" / "generated-page.jpg", 31)


if __name__ == "__main__":
    equations()
    charts()
    texts()
    mixed()
    code()
    whiteboards()
    (SAMPLES.parent / "tests" / "expected" / "photos.json").write_text(json.dumps(
        {"_comment": "Generated by scripts/make_samples.py: corners of the sheet in each photo (top left, top right, bottom right, "
                     "bottom left), and the sample it shows.", **{name: {"sample": sample, "corners": CORNERS[name]}
                                                                  for sample, (name, _) in PHOTOS.items()}}, indent=1) + "\n", "utf-8")
