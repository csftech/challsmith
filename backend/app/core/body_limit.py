import json
import re


class BodyLimit:
    """Cap request bodies before routing: FastAPI parses JSON bodies before require_session runs.

    Exempt routes authenticate first and enforce their own limits while streaming."""

    def __init__(self, app, max_bytes: int, exempt: re.Pattern):
        self.app, self.max_bytes, self.exempt = app, max_bytes, exempt

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self.exempt.match(scope["path"]):
            return await self.app(scope, receive, send)
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            return await self._reject(send)

        seen, started, over = 0, False, False

        async def counted():
            nonlocal seen, over
            if over:
                return {"type": "http.disconnect"}  # stop feeding the app
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > self.max_bytes:
                    over = True
                    return {"type": "http.disconnect"}
            return msg

        async def watched(msg):
            nonlocal started
            if over and not started:  # the app's own answer to the cut-off body (e.g. a 400) is replaced by the 413
                return
            started = started or msg["type"] == "http.response.start"
            await send(msg)

        try:
            await self.app(scope, counted, watched)
        except Exception:
            if not over:  # an app that choked on the cut-off body is expected; anything else is real
                raise
        if over and not started:
            await self._reject(send)

    @staticmethod
    async def _reject(send):
        body = json.dumps({"detail": "request body too large", "code": "body_too_large"}).encode()
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": 413, "headers": headers})
        await send({"type": "http.response.body", "body": body})
