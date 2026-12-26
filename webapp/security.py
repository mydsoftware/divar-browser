"""Strict loopback Host/Origin validation for the local-only API."""
from __future__ import annotations

from urllib.parse import urlsplit

_ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


def _authority(value: str, *, origin: bool = False):
    if not value or any(ch in value for ch in "\\\r\n\t"):
        return None
    try:
        if origin:
            parsed = urlsplit(value)
            if parsed.scheme != "http" or not parsed.netloc or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                return None
        else:
            parsed = urlsplit("//" + value)
            if parsed.path or parsed.query or parsed.fragment:
                return None
        host = (parsed.hostname or "").lower().rstrip(".")
        if host not in _ALLOWED_HOSTS or parsed.username or parsed.password:
            return None
        port = parsed.port
        if port is not None and not (1 <= port <= 65535):
            return None
        return host, port or (80 if origin else None)
    except ValueError:
        return None


def validate_local_request(host: str | None, origin: str | None = None) -> bool:
    """Accept only loopback authorities; if Origin exists it must match Host."""
    host_authority = _authority(host or "")
    if host_authority is None:
        return False
    if origin is None:
        return True
    origin_authority = _authority(origin, origin=True)
    if origin_authority is None:
        return False
    host_name, host_port = host_authority
    origin_name, origin_port = origin_authority
    effective_host_port = host_port or 80
    return host_name == origin_name and effective_host_port == origin_port


class LocalOnlyMiddleware:
    """ASGI middleware rejecting non-loopback Host and cross-origin browser calls."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        host = headers.get("host")
        origin = headers.get("origin")
        if not validate_local_request(host, origin):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                body = b'{"detail":"local access only"}'
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json"),
                                        (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
