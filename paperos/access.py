"""One shared access code (PAPEROS_CODE) in front of everything that costs Gemini requests. Without it the app is open.

There is no database: the cookie holds the day it ends, signed with the code itself. A new code signs everybody out."""
import hashlib
import hmac
import os
import time
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

COOKIE = "paperos"
DAYS = 30
TRIES, WINDOW = 10, 600  # wrong codes from one address, in this many seconds
OPEN = ("/api/login", "/api/logout", "/api/session")

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
router = APIRouter()
_wrong: dict[str, list[float]] = {}


def _code() -> str:
    return os.environ.get("PAPEROS_CODE", "").strip()


def _sign(end: str, code: str) -> str:
    # Slow on purpose: a stolen cookie must not make it easy to guess a short code.
    key = hashlib.scrypt(code.encode(), salt=b"paperos-access", n=2 ** 12, r=8, p=1)
    return hmac.new(key, end.encode(), "sha256").hexdigest()


def _valid(cookie: Optional[str], code: str) -> bool:
    end, _, signature = (cookie or "").partition(".")
    return end.isascii() and end.isdigit() and int(end) > time.time() and hmac.compare_digest(
        signature.encode(), _sign(end, code).encode())


def is_open(request: Request) -> bool:
    code = _code()
    return not code or _valid(request.cookies.get(COOKIE), code)


async def guard(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path not in OPEN and not is_open(request):
        return JSONResponse({"detail": "Enter the access code first."}, 401)
    return await call_next(request)


class Attempt(BaseModel):
    code: str = Field(max_length=200)


@router.get("/api/session")
def session(request: Request):
    return {"needed": bool(_code()), "open": is_open(request)}


@router.post("/api/login")
def login(attempt: Attempt, request: Request, response: Response):
    code, now = _code(), time.time()
    if not code:
        return {"open": True}
    who = request.client.host if request.client else ""
    for address in list(_wrong):
        _wrong[address] = [t for t in _wrong[address] if now - t < WINDOW]
        if not _wrong[address]:
            del _wrong[address]
    if len(_wrong.get(who, [])) >= TRIES:
        raise HTTPException(429, "Too many wrong codes. Try again in ten minutes.")
    if not hmac.compare_digest(attempt.code.strip().encode(), code.encode()):
        _wrong.setdefault(who, []).append(now)
        time.sleep(0.5)
        raise HTTPException(403, "That is not the access code.")
    _wrong.pop(who, None)
    end = str(int(now) + DAYS * 86400)
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(COOKIE, f"{end}.{_sign(end, code)}", max_age=DAYS * 86400, httponly=True, samesite="lax", secure=https)
    return {"open": True}


@router.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"open": False}
