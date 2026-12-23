"""Flattens a curved or folded page with UVDoc, when PyTorch and the weights are installed. Otherwise nothing happens.

UVDoc predicts, for a grid of 45 x 31 points on the flat page, where each one lies in the photo; the photo is then
resampled along that grid.
"""
import logging
import os
import threading
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

log = logging.getLogger(__name__)
WEIGHTS = Path(os.environ.get("PAPEROS_UVDOC") or Path(__file__).resolve().parents[2] / "models" / "uvdoc.pkl")
INPUT = (488, 712)  # width, height the network was trained on
_lock = threading.Lock()
_model = None
_failed = False


def available() -> bool:
    if not WEIGHTS.is_file():
        return False
    try:
        import torch  # noqa: F401
    except ImportError:
        return False
    return True


def _load():
    global _model, _failed
    with _lock:
        if _model is None and not _failed:
            try:
                import torch

                from paperos.uvdoc.net import UVDocnet

                model = UVDocnet(num_filter=32, kernel_size=5)
                # weights_only: the file can only hold tensors, never code that runs when it is opened
                model.load_state_dict(torch.load(WEIGHTS, map_location="cpu", weights_only=True)["model_state"])
                _model = model.eval()
            except Exception as e:  # a broken install must not stop the reading
                log.warning("UVDoc could not be loaded, pages are not flattened: %s", e)
                _failed = True
    return _model


def flatten(image: Image.Image) -> Optional[Image.Image]:
    """The page flattened and cut out of the photo, or None when UVDoc is not installed."""
    if not available() or (model := _load()) is None:
        return None
    import torch
    import torch.nn.functional as F

    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255
    small = np.asarray(image.convert("RGB").resize(INPUT, Image.BILINEAR), dtype=np.float32) / 255
    with torch.inference_mode():
        grid, _ = model(torch.from_numpy(small.transpose(2, 0, 1))[None])
        size = (image.height, image.width)  # the flat page keeps the size of the photo, as in UVDoc's demo
        grid = F.interpolate(grid, size=size, mode="bilinear", align_corners=True)
        flat = F.grid_sample(torch.from_numpy(rgb.transpose(2, 0, 1))[None], grid.permute(0, 2, 3, 1), align_corners=True)
    return Image.fromarray((flat[0].numpy().transpose(1, 2, 0).clip(0, 1) * 255).astype(np.uint8))
