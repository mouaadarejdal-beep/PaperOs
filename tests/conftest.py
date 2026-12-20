import json
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
load_dotenv(ROOT / ".env")


def expected(kind: str) -> dict:
    return json.loads((ROOT / "tests" / "expected" / f"{kind}.json").read_text("utf-8"))


def pytest_collection_modifyitems(items):
    if os.environ.get("GEMINI_API_KEY"):
        return
    skip = pytest.mark.skip(reason="GEMINI_API_KEY is not set: image reading NOT tested")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
