"""Turn the text of a cell into a typed value, without guessing when it is ambiguous."""
import re
from typing import NamedTuple, Optional, Union

_NUMBER = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?|\.(\d+)")


# Arabic digits with their decimal and thousands marks and percent sign.
_DIGITS = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9\u066b\u066c\u066a", "01234567890123456789.,%")
_AFTER = re.compile(r"(?<=\d)\s*(\u20ac|\u00a3|\$|DHS?|MAD|DA|DT|\u062f\.\u0645\.?|\u062f\u0631\u0647\u0645)$", re.I)
_FRENCH = re.compile(r"(\d{1,3}(?:[ \u00a0\u202f.]\d{3})+|\d+),(\d{1,2}|\d{4,})")
_SPACED = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:\.\d+)?")


def _to_english(body: str) -> str:
    """1 234,50 -> 1,234.50. A comma before exactly three digits stays a thousands mark: "1,234" could be either."""
    if m := _FRENCH.fullmatch(body):
        return re.sub(r"[ \u00a0\u202f.]", ",", m[1]) + "." + m[2]
    return re.sub(r"[ \u00a0\u202f]", ",", body) if _SPACED.fullmatch(body) else body


class Value(NamedTuple):
    value: Union[int, float, str, None]
    number_format: Optional[str]


def parse_value(raw: str) -> Value:
    text = raw.strip()
    if not text:
        return Value(None, None)
    body, sign = text.translate(_DIGITS), 1
    if body.startswith("(") and body.endswith(")"):
        body, sign = body[1:-1].strip(), -1
    elif body[0] in "-\u2212":
        body, sign = body[1:].strip(), -1
    currency = ""
    if body[:1] and body[:1] in "$€£¥":
        currency, body = body[0], body[1:].strip()
        if body[:1] and body[0] in "-\u2212":
            body, sign = body[1:].strip(), -1
    after = _AFTER.search(body)
    if after and not currency:
        currency, body = after[1], body[:after.start()].strip()
    percent = body.endswith("%")
    if percent:
        body = body[:-1].strip()
    body = _to_english(body)
    match = _NUMBER.fullmatch(body)
    # A leading zero means an identifier (postcode, phone), not a quantity.
    if not match or re.match(r"0\d", body):
        return Value(text, None)
    decimals = len(match.group(1) or match.group(2) or "")
    digits = body.replace(",", "")
    if len(digits.replace(".", "")) > 15:
        return Value(text, None)  # Excel would silently round it
    value = sign * (float(digits) if decimals else int(digits))
    if percent:
        value = round(value / 100, decimals + 2)
    fmt = "#,##0" if currency or "," in body else "0"
    fmt += "." + "0" * decimals if decimals else ""
    if currency:
        fmt = f'{fmt} "{currency}"' if after else f'"{currency}"{fmt}'
    return Value(value, fmt + ("%" if percent else ""))
