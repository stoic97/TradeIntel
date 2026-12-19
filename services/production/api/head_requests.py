"""HEAD for every GET page.

Link preview fetchers may ask with HEAD, and FastAPI's GET routes answer it with 405. A HEAD is
answered here by running the GET as a signed-out visitor and keeping only the status and
headers. The cookie is left out because a signed-in GET can fetch from the broker or write an
audit row, and a HEAD must do neither.

/static is passed through: StaticFiles answers HEAD itself, without reading the file.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class HeadAsGet:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "HEAD"
            or scope["path"].startswith("/static/")
        ):
            await self.app(scope, receive, send)
            return

        async def headers_only(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message["headers"] if k.lower() != b"set-cookie"]
                message = {**message, "headers": headers}
            elif message["type"] == "http.response.body":
                message = {**message, "body": b""}
            await send(message)

        # A copy: the server and the request log still see the HEAD that was asked.
        visitor = [(k, v) for k, v in scope["headers"] if k != b"cookie"]
        await self.app({**scope, "method": "GET", "headers": visitor}, receive, headers_only)
