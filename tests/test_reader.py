"""The Gemini reader's handling of busy or slow models, without network."""
from types import SimpleNamespace

import httpx2
import pytest
from google.genai import errors
from PIL import Image

from paperos.reader import LAST_RESORT, GeminiReader, ReaderError

ANSWER = '{"rows": [[{"text": "hi"}]]}'
IMAGE = Image.new("RGB", (10, 10))


def busy(code=503):
    return errors.ServerError(code, {"error": {"code": code, "message": "busy"}})


def reader(replies, models=("first", "second")):
    r = GeminiReader("fake-key", models)
    r.wait = 0
    calls = []

    def generate_content(model, **kwargs):
        calls.append(model)
        reply = replies[model]
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=reply)

    r.client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return r, calls


@pytest.mark.parametrize("problem", [busy(), busy(504), httpx2.ReadTimeout("slow"), "{cut off"])
def test_falls_back_to_next_model(problem):
    r, calls = reader({"first": problem, "second": ANSWER})
    assert r.read(IMAGE, "table").table.grid() == [["hi"]]
    assert calls == ["first", "second"]


def test_all_busy_gives_readable_error():
    r, _ = reader({"first": busy(), "second": httpx2.ReadTimeout("slow"), LAST_RESORT: busy()})
    with pytest.raises(ReaderError, match="busy|slow"):
        r.read(IMAGE, "table")


def test_weak_model_is_only_used_after_a_second_try():
    r, calls = reader({"first": busy(429), "second": busy(), LAST_RESORT: busy()})
    with pytest.raises(ReaderError, match="limit"):
        r.read(IMAGE, "table")
    assert calls == ["first", "second"] * 2 + [LAST_RESORT]


def test_bad_key_does_not_try_other_models():
    r, calls = reader({"first": errors.ClientError(400, {"error": {"message": "API key not valid"}})})
    with pytest.raises(ReaderError, match="API key not valid"):
        r.read(IMAGE, "table")
    assert calls == ["first"]
