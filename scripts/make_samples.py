"""Draws the samples nobody photographed: known content in a handwriting font, on shaded, tilted, ruled paper.

Cleaner than real handwriting, so passing on these proves less than passing on a photo.
Run: .venv\\Scripts\\python scripts\\make_samples.py
"""
import io
from pathlib import Path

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
