"""Who may talk to the backend. The app has no login, so this is the lock.

Reflex's default lets the websocket accept any Origin: any web page a tailnet
device opens could drive the app. The tailnet name comes from
HEARTH_ALLOWED_HOST (setup.sh --host writes it); each household sets its own.
"""
import os

from starlette.middleware.trustedhost import TrustedHostMiddleware

LOCAL_HOSTS = ("localhost", "127.0.0.1")
LOCAL_PORTS = ("3000", "3100")  # the container's and hearth.sh's port


def _tailnet_host() -> str:
    """The host name alone: a pasted https://name/ or name:443 means the same host."""
    host = os.environ.get("HEARTH_ALLOWED_HOST", "").strip()
    host = host.split("://", 1)[-1].split("/", 1)[0]
    return host.rsplit(":", 1)[0] if ":" in host else host


def allowed_hosts() -> list[str]:
    return [h for h in (_tailnet_host(), *LOCAL_HOSTS) if h]


def allowed_origins() -> list[str]:
    ports = dict.fromkeys((*LOCAL_PORTS, os.environ.get("PORT", "3000")))
    local = [f"http://{h}:{p}" for p in ports for h in LOCAL_HOSTS]
    host = _tailnet_host()
    return ([f"https://{host}"] if host else []) + local


def trusted_hosts(app):
    """Answer only our own Host names: a DNS-rebinding page sends its own."""
    return TrustedHostMiddleware(app, allowed_hosts=allowed_hosts())


def relative_redirects(app):
    """Tailscale serve takes https and hands the app plain http, so a redirect
    the app builds itself (/us -> /us/ on a reload) names http://host/us/, a
    port nothing listens on. A path-only Location keeps the browser's scheme."""
    async def wrapped(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        host = dict(scope["headers"]).get(b"host", b"")

        async def send_path_only(msg):
            if msg["type"] == "http.response.start" and 300 <= msg["status"] < 400:
                msg["headers"] = [(k, _path_only(v, host)) if k == b"location" else (k, v)
                                  for k, v in msg.get("headers", [])]
            await send(msg)
        return await app(scope, receive, send_path_only)
    return wrapped


def _path_only(location: bytes, host: bytes) -> bytes:
    """http://ourhost/us/?a=1 -> /us/?a=1. Other hosts (OAuth) stay absolute."""
    for scheme in (b"http://", b"https://"):
        own = scheme + host
        if host and location.startswith(own) and location[len(own):len(own) + 1] in (b"/", b"?", b""):
            return location[len(own):] or b"/"
    return location
