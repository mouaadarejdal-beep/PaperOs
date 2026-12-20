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


if __name__ == "__main__":
    equations()
