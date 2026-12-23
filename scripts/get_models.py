"""Downloads the optional page-flattening model (UVDoc, MIT License) to models/uvdoc.pkl.

PaperOS works without it. With it, and with PyTorch installed (pip install torch), curved pages are flattened before reading.
Run: .venv\\Scripts\\python scripts\\get_models.py
"""
import hashlib
import urllib.request
from pathlib import Path

URL = "https://github.com/tanguymagne/UVDoc/raw/main/model/best_model.pkl"
SHA256 = "7e90861b8a516eb4bc51f84bd889cb77275743d2d1d3ca8091951ec9f2b7da23"
TARGET = Path(__file__).resolve().parent.parent / "models" / "uvdoc.pkl"


def main() -> None:
    if TARGET.exists():
        print(f"Already there: {TARGET}")
        return
    TARGET.parent.mkdir(exist_ok=True)
    part = TARGET.with_suffix(".part")
    print(f"Downloading {URL} (32 MB)...")
    urllib.request.urlretrieve(URL, part)
    if hashlib.sha256(part.read_bytes()).hexdigest() != SHA256:
        part.unlink()
        raise SystemExit("The downloaded file is not the expected model. Nothing was saved.")
    part.replace(TARGET)
    print(f"Saved {TARGET}")


if __name__ == "__main__":
    main()
