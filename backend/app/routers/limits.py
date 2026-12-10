"""Stop an oversized upload while it arrives, before the multipart parser spools it to disk."""

from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.routers import registry

MULTIPART_ALLOWANCE = 64 * 1024  # boundaries and part headers around the file itself


class UploadSizeLimit:
    """Raise HTTP 413 once the upload route's body passes the cap (declared or received)."""

    def __init__(self, app: ASGIApp, path: str) -> None:
        self.app = app
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self.path:
            await self.app(scope, receive, send)
            return
        limit = registry.max_upload_bytes() + MULTIPART_ALLOWANCE
        declared = dict(scope["headers"]).get(b"content-length", b"")
        received = 0

        async def limited() -> Message:
            nonlocal received
            if declared.isdigit() and int(declared) > limit:
                raise HTTPException(413, str(registry.too_large()))
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, str(registry.too_large()))
            return message

        await self.app(scope, limited, send)
