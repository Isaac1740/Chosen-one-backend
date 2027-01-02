"""The app configured as deployed: a frontend on another site (Vercel) calling this API.

Settings are read at import, so each run needs its own process. No database is touched.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = """
from fastapi.testclient import TestClient
from starlette.responses import Response
from starlette.websockets import WebSocketDisconnect

from app.core.cookies import set_auth_cookies
from app.main import app

GOOD, BAD = "https://chosen-one-frontend.vercel.app", "https://evil.example"
client = TestClient(app, base_url="https://testserver")

def preflight(origin, method):
    return client.options("/api/v1/auth/login", headers={
        "Origin": origin, "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": "content-type,x-csrf-intent",
    })

for method in ("GET", "POST", "PATCH", "DELETE"):
    r = preflight(GOOD, method)
    assert r.status_code == 200, (method, r.text)
    assert r.headers["access-control-allow-origin"] == GOOD
    assert r.headers["access-control-allow-credentials"] == "true"

# The request from the bug report: an error response must carry the headers too.
r = client.get("/api/v1/auth/me", headers={"Origin": GOOD})
assert r.status_code == 401
assert r.headers["access-control-allow-origin"] == GOOD
assert r.headers["access-control-allow-credentials"] == "true"

for r in (preflight(BAD, "POST"), client.get("/api/v1/auth/me", headers={"Origin": BAD})):
    assert "access-control-allow-origin" not in r.headers
r = client.post("/api/v1/auth/logout", headers={"Origin": BAD, "X-CSRF-Intent": "1"})
assert r.status_code == 403

# Cross-site cookies are only sent with SameSite=None and Secure.
response = Response()
set_auth_cookies(response, "a", "r")
cookies = [c.lower() for c in response.headers.getlist("set-cookie")]
assert len(cookies) == 2
for cookie in cookies:
    assert "samesite=none" in cookie and "secure" in cookie and "httponly" in cookie

# CORS does not cover WebSockets: the handshake checks the origin itself.
try:
    with client.websocket_connect("/api/v1/chat/ws", headers={"origin": BAD}):
        raise AssertionError("handshake accepted")
except WebSocketDisconnect as exc:
    assert exc.code == 1008
with client.websocket_connect("/api/v1/chat/ws", headers={"origin": GOOD}) as ws:
    ws.send_json({"type": "auth", "ticket": "not-a-ticket"})
    try:
        ws.receive_json()
        raise AssertionError("bad ticket accepted")
    except WebSocketDisconnect as exc:
        assert exc.code == 1008
print("ok")
"""


def test_cross_site_frontend_is_allowed_and_others_are_not():
    env = {
        **os.environ,
        "ENVIRONMENT": "production",
        "DB_PASSWORD": "unused",
        "JWT_SECRET_KEY": "x" * 40,
        "CORS_ALLOWED_ORIGINS": "https://chosen-one-frontend.vercel.app",
        "COOKIE_SECURE": "true",
        "COOKIE_SAMESITE": "none",
    }
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True,
        timeout=60,
    )
    assert result.stdout.strip() == "ok", result.stderr
