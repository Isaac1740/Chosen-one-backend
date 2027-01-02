"""The visitor's address, for the login rate limit (SEC-022).

Through the frontend's proxy every request arrives from Vercel, so the proxy passes the
visitor's address in a header. Anyone can call this API directly and send that header, so it is
believed only together with the secret that the proxy and this server share. Otherwise the
connection's own address is used.
"""

import hmac
import ipaddress

from fastapi import Request

from app.core.config import settings

SECRET_HEADER = "X-Proxy-Secret"
CLIENT_IP_HEADER = "X-Client-IP"


def client_ip(request: Request) -> str:
    secret = settings.PROXY_SHARED_SECRET
    if secret and hmac.compare_digest(
        request.headers.get(SECRET_HEADER, "").encode(), secret.encode()
    ):
        try:
            return str(ipaddress.ip_address(request.headers.get(CLIENT_IP_HEADER, "")))
        except ValueError:
            pass
    return request.client.host if request.client else "unknown"
