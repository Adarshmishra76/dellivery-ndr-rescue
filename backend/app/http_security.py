"""Bound HTTP input and prevent sensitive exception details reaching ASGI logs."""
import asyncio
import logging
from starlette.responses import JSONResponse

logger = logging.getLogger("ndr")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; media-src 'self'; font-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


class SafeHTTPMiddleware:
    """Read a bounded request body before dispatch, also for chunked requests.

    The application handles JSON rather than uploads. Never log request URLs,
    supplied headers, exception text or body. Preserve existing response schemas.
    """
    def __init__(self, app, max_body_bytes=65536, production=False):
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.production = production

    def secure_headers(self, message):
        headers = {
            b"cache-control": b"no-store",
            b"referrer-policy": b"no-referrer",
            b"x-content-type-options": b"nosniff",
            b"x-frame-options": b"DENY",
            b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
        }
        if self.production:
            headers[b"content-security-policy"] = CSP.encode("ascii")
            headers[b"strict-transport-security"] = b"max-age=31536000"
        message["headers"] = [(k,v) for k,v in message.get("headers",[]) if k.lower() not in headers] + list(headers.items())

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def send_safe(message):
            nonlocal started
            if message["type"] == "http.response.start":
                self.secure_headers(message)
                started = True
            await send(message)

        async def reject(status, detail):
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send_safe)

        if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            lengths = [v for k, v in scope["headers"] if k.lower() == b"content-length"]
            if len(lengths) > 1:
                return await reject(400, "Invalid request length")
            if lengths:
                try:
                    if not lengths[0].isdigit():
                        raise ValueError
                    length = int(lengths[0])
                except ValueError:
                    return await reject(400, "Invalid request length")
                if length > self.max_body_bytes:
                    return await reject(413, "Request body too large")
            body = bytearray()
            try:
                async with asyncio.timeout(15):
                    while True:
                        event = await receive()
                        if event["type"] == "http.disconnect":
                            return
                        if event["type"] != "http.request":
                            continue
                        chunk = event.get("body", b"")
                        if len(body) + len(chunk) > self.max_body_bytes:
                            return await reject(413, "Request body too large")
                        body.extend(chunk)
                        if not event.get("more_body", False):
                            break
            except TimeoutError:
                return await reject(408, "Request timeout")
            if lengths and len(body) != length:
                return await reject(400, "Invalid request length")
            original_receive = receive
            first = True
            async def replay():
                nonlocal first
                if first:
                    first = False
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await original_receive()
            receive = replay
        try:
            await self.app(scope, receive, send_safe)
        except Exception:
            # If streaming already started, do not emit a second response.
            logger.error("unexpected_request_failure")
            if not started:
                await reject(500, "Internal server error")
