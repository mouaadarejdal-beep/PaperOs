"""Turn the text of a cell into a typed value, without guessing when it is ambiguous."""
import re
from typing import NamedTuple, Optional, Union

_NUMBER = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?|\.(\d+)")


class Value(NamedTuple):
    value: Union[int, float, str, None]
    number_format: Optional[str]


def parse_value(raw: str) -> Value:
    text = raw.strip()
    if not text:
        return Value(None, None)
    body, sign = text, 1
    if body.startswith("(") and body.endswith(")"):
        body, sign = body[1:-1].strip(), -1
    elif body[0] in "-\u2212":
        body, sign = body[1:].strip(), -1
    currency = ""
    if body[:1] and body[:1] in "$€£¥":
        currency, body = body[0], body[1:].strip()
        if body[:1] and body[0] in "-\u2212":
            body, sign = body[1:].strip(), -1
    percent = body.endswith("%")
    if percent:
        body = body[:-1].strip()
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
        fmt = f'"{currency}"{fmt}'
    return Value(value, fmt + ("%" if percent else ""))
