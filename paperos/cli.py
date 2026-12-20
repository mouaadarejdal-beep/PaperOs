"""python -m paperos photo.jpg -o table.xlsx"""
import argparse
import sys
from pathlib import Path

from PIL import UnidentifiedImageError

from paperos.cleanup import clean_image
from paperos.exporters.table import to_xlsx
from paperos.reader import ReaderError, get_reader


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="paperos", description="Turn a photo of a table into an Excel file.")
    parser.add_argument("image", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="default: the image name with .xlsx")
    args = parser.parse_args(argv)
    output = args.output or args.image.with_suffix(".xlsx")
    try:
        doc = get_reader().read(clean_image(args.image), "table")
        if not doc.table or not doc.table.rows:
            raise ReaderError("No table found in this image.")
        to_xlsx(doc.table, output)
    except (ReaderError, OSError, UnidentifiedImageError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    for warning in doc.warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    print(f"Saved {output}")
    return 0
