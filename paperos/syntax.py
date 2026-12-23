"""Find the first line of a program that cannot be right as written. Code is parsed, never run, and never corrected."""
import ast
import warnings
from typing import NamedTuple, Optional

from paperos.model import Code


class Problem(NamedTuple):
    line: int  # counted from 1
    message: str


# Where a comment starts, per language. Strings are skipped for every language.
_COMMENT = {"python": "#", "ruby": "#", "bash": "#", "r": "#", "matlab": "%", "sql": "--", "html": None, "css": None, "other": None}
_PAIRS = {")": "(", "]": "[", "}": "{"}


def find_problem(code: Code) -> Optional[Problem]:
    if code.language == "python":
        return _python(code.source)
    if code.language == "other":  # pseudo-code has no rules to break
        return None
    return _brackets(code)


def _python(source: str) -> Optional[Problem]:
    try:
        with warnings.catch_warnings():  # "invalid escape sequence" and the like are not errors
            warnings.simplefilter("ignore")
            ast.parse(source)  # builds the syntax tree only: nothing is executed
    except SyntaxError as e:
        return Problem(e.lineno or 1, f"Python cannot read this line: {e.msg}.")
    except (ValueError, RecursionError, MemoryError):
        return None
    return None


def _brackets(code: Code) -> Optional[Problem]:
    """Brackets that are closed without being opened, closed by the wrong one, or never closed."""
    comment = _COMMENT.get(code.language, "//")
    open_: list[tuple[str, int]] = []
    in_block = False  # inside /* ... */
    for number, line in enumerate((line.text for line in code.lines), 1):
        i, quote = 0, None
        while i < len(line):
            ch = line[i]
            if in_block:
                if line.startswith("*/", i):
                    in_block, i = False, i + 1
            elif quote:
                if ch == "\\":
                    i += 1
                elif ch == quote:
                    quote = None
            elif ch in "\"'`" and not (ch == "'" and code.language in ("rust", "html")):  # 'a lifetimes, apostrophes in text
                quote = ch
            elif comment and line.startswith(comment, i):
                break
            elif comment == "//" and line.startswith("/*", i):
                in_block, i = True, i + 1
            elif ch in "([{":
                open_.append((ch, number))
            elif ch in _PAIRS:
                if not open_:
                    return Problem(number, f"'{ch}' closes a bracket that was never opened.")
                opened, where = open_.pop()
                if opened != _PAIRS[ch]:
                    return Problem(where, f"'{opened}' is not closed before the '{ch}' on line {number}.")
            i += 1
    if open_:
        opened, where = open_[-1]
        return Problem(where, f"'{opened}' is never closed.")
    return None


def describe(problem: Problem) -> str:
    """The warning shown on the review page."""
    return (f"Line {problem.line}: {problem.message} This may be a misreading or a mistake on the paper; "
            "PaperOS did not change it.")

