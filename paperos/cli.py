"""python -m paperos photo.jpg -o table.xlsx   |   python -m paperos serve"""
import argparse
import sys
from pathlib import Path

from paperos.exporters import FORMATS, ExportError
from paperos.pipeline import read_photos
from paperos.reader import ReaderError


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["serve"]:
        return serve(argv[1:])
    if argv[:1] == ["measure"]:
        from paperos.corrections import measure
        return 0 if measure() is not None else 1
    parser = argparse.ArgumentParser(prog="paperos", description="Turn a photo of paper into an editable file.",
                                     epilog="Use 'paperos serve' to open the web app, and 'paperos measure' to test it on pages you corrected.")
    parser.add_argument("image", type=Path, nargs="+", help="one photo, or several that make one document")
    parser.add_argument("-o", "--output", type=Path, help="the extension picks the format")
    parser.add_argument("-t", "--type", choices=sorted(FORMATS), help="default: detected")
    args = parser.parse_args(argv)
    try:
        _, doc = read_photos(args.image, args.type)
        formats = FORMATS[doc.type]
        output = args.output or args.image[0].with_suffix("." + next(iter(formats)))
        fmt = formats.get(output.suffix.lower().lstrip("."))
        if not fmt:
            raise ReaderError(f"A {doc.type} can be saved as: {', '.join(formats)}.")
        output = fmt.write(doc, output) or output
    except (ReaderError, ExportError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    for warning in doc.warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    print(f"Saved {output}")
    return 0


def serve(argv) -> int:
    import uvicorn

    parser = argparse.ArgumentParser(prog="paperos serve")
    parser.add_argument("--port", type=int, default=8000)
    port = parser.parse_args(argv).port
    print(f"PaperOS is running on http://127.0.0.1:{port} (Ctrl+C to stop)")
    uvicorn.run("paperos.server:app", host="127.0.0.1", port=port, log_level="warning")
    return 0
