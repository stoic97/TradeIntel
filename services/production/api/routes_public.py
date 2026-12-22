"""The public counts, for plusev.in's line "{N} tradebooks · {M} trades read so far".

No sign-in, and nothing of any trader's: two whole numbers, worked out at most once an hour
(``public_count.both``). plusev.in reads it from its own server once an hour, so no browser
calls this and no cross-site header is needed.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from services.production.api import public_count

router = APIRouter()


@router.get("/public/tradebooks-read")
def tradebooks_read(request: Request) -> JSONResponse:
    tradebooks, trades = public_count.both(request.app.state.engine)
    return JSONResponse(
        {"tradebooks_read": tradebooks, "trades_read": trades},
        headers={"Cache-Control": f"public, max-age={public_count.KEEP_SECONDS}"},
    )
