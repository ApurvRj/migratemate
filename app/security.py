"""Application security helpers and middleware for MigrateMate."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import ipaddress
import logging
import socket
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from typing import Any, Callable, Iterable

from fastapi import Depends, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response


# JWT helpers use HMAC-SHA256. Set JWT_SECRET before production startup.
_EPHEMERAL_JWT_SECRET = secrets.token_urlsafe(48)


def get_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    if secret:
        if len(secret) < 32:
            raise RuntimeError("JWT_SECRET must be at least 32 characters")
        return secret
    if os.getenv("ENVIRONMENT", "").lower() in {"production", "prod"}:
        raise RuntimeError("JWT_SECRET is required in production")
    return _EPHEMERAL_JWT_SECRET


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_jwt(subject: str, role: str = "user", ttl_seconds: int = 3600) -> str:
    header = _b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64encode(json.dumps({
        "sub": subject,
        "role": role,
        "iat": int(time.time()),
        "exp": int(time.time()) + max(60, ttl_seconds),
    }, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = hmac.new(get_jwt_secret().encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64encode(signature)}"


def verify_jwt(token: str) -> dict[str, Any]:
    try:
        header_value, payload_value, signature_value = token.split(".")
        signing_input = f"{header_value}.{payload_value}".encode("ascii")
        expected = hmac.new(get_jwt_secret().encode(), signing_input, hashlib.sha256).digest()
        supplied = _b64decode(signature_value)
        if not hmac.compare_digest(expected, supplied):
            raise ValueError("invalid signature")
        payload = json.loads(_b64decode(payload_value))
        if int(payload["exp"]) < int(time.time()):
            raise ValueError("expired token")
        return payload
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token") from exc


def require_role(required: Iterable[str]):
    def dependency(request: Request) -> dict[str, Any]:
        authorization = request.headers.get("authorization", "")
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Authentication required")
        payload = verify_jwt(authorization.split(" ", 1)[1].strip())
        if payload.get("role") not in set(required):
            raise HTTPException(status_code=403, detail="Insufficient privileges")
        return payload

    return Depends(dependency)


requireAdmin = require_role({"admin", "super_admin"})
requireSuperAdmin = require_role({"super_admin"})


def trusted_client_ip(request: Request) -> str:
    direct_ip = request.client.host if request.client else "unknown"
    trusted_proxy_cidrs = [
        item.strip() for item in os.getenv("TRUSTED_PROXY_IPS", "").split(",") if item.strip()
    ]
    if not trusted_proxy_cidrs:
        return direct_ip
    try:
        if not any(ipaddress.ip_address(direct_ip) in ipaddress.ip_network(cidr, strict=False) for cidr in trusted_proxy_cidrs):
            return direct_ip
    except ValueError:
        return direct_ip
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        candidate = forwarded.split(",", 1)[0].strip()
        try:
            ipaddress.ip_address(candidate)
            return candidate
        except ValueError:
            return direct_ip
    return direct_ip


def hash_visitor_ip(ip: str) -> str:
    salt = os.getenv("VISITOR_IP_SALT", "migratemate-local-salt")
    return hashlib.sha256(f"{salt}:{ip}".encode("utf-8")).hexdigest()


def sanitize_text(value: str, max_chars: int = 20_000) -> str:
    value = "".join(character for character in value if character.isprintable() or character in "\n\r\t")
    return html.escape(value[:max_chars], quote=True)


def sanitize_payload(value: Any, max_chars: int = 20_000) -> Any:
    if isinstance(value, str):
        value = "".join(character for character in value if character.isprintable() or character in "\n\r\t")
        return value[:max_chars]
    if isinstance(value, list):
        return [sanitize_payload(item, max_chars) for item in value[:1000]]
    if isinstance(value, dict):
        return {str(key)[:200]: sanitize_payload(item, max_chars) for key, item in list(value.items())[:1000]}
    return value


def prompt_token_budget(text: str, max_tokens: int = 12_000) -> str:
    text = sanitize_text(text, max_tokens * 4)
    words = text.split()
    if len(words) > max_tokens:
        raise HTTPException(status_code=413, detail="Prompt exceeds the AI token budget")
    return text


def validate_external_url(raw_url: str, allowed_hosts: set[str] | None = None) -> str:
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in {"https", "http"}:
        raise HTTPException(status_code=400, detail="Only HTTP(S) URLs are allowed")
    if not parsed.hostname:
        raise HTTPException(status_code=400, detail="Invalid URL")
    if allowed_hosts and parsed.hostname.lower() not in allowed_hosts:
        raise HTTPException(status_code=400, detail="URL host is not allowed")
    try:
        resolved = {item for item in socket.getaddrinfo(parsed.hostname, None, type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail="URL hostname could not be resolved") from exc
    addresses: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
    for resolved_item in resolved:
        address_text = resolved_item[4][0]
        try:
            addresses.add(ipaddress.ip_address(address_text))
        except ValueError:
            continue
    if not addresses:
        addresses.add(ipaddress.ip_address(parsed.hostname)) if _is_literal_ip(parsed.hostname) else set()
    if any(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast for ip in addresses):
        raise HTTPException(status_code=400, detail="Private or local network URLs are blocked")
    return raw_url


def reject_honeypot(payload: dict[str, Any]) -> None:
    honey_keys = {"honeypot", "website", "fax", "company_url", "hp_field"}
    if any(key.lower() in honey_keys and payload.get(key) not in (None, "") for key in payload):
        raise HTTPException(status_code=400, detail="Invalid form submission")


def validate_json_upload(filename: str, content: bytes, max_bytes: int = 2_000_000) -> bytes:
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail="Upload exceeds the 2 MB size limit")
    if not filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    safe_name = sanitize_filename(filename)
    if not safe_name.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="Only JSON files are allowed")
    stripped = content.lstrip()
    if not stripped.startswith((b"{", b"[")):
        raise HTTPException(status_code=400, detail="Invalid JSON upload")
    try:
        json.loads(stripped)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON upload") from exc
    return stripped


def sanitize_filename(filename: str) -> str:
    name = filename.strip().replace("\\", "_").replace("/", "_")
    name = "".join(character for character in name if character.isascii() and (character.isalnum() or character in "._-"))
    name = name.strip("._-")
    name = name.replace("..", ".")
    return name[:255] or "upload.json"


def verify_razorpay_webhook(raw_body: bytes, signature: str, secret: str) -> bool:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, signature)


def verify_stripe_webhook(raw_body: bytes, signature_header: str, secret: str, tolerance_seconds: int = 300) -> bool:
    parts = dict(item.split("=", 1) for item in signature_header.split(",") if "=" in item)
    timestamp = parts.get("t")
    supplied = parts.get("v1")
    if not timestamp or not supplied:
        return False
    try:
        if abs(int(time.time()) - int(timestamp)) > tolerance_seconds:
            return False
    except ValueError:
        return False
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)


def filter_blocked_url(raw_url: str) -> str:
    validate_external_url(raw_url)
    hostname = (urllib.parse.urlparse(raw_url).hostname or "").lower()
    blocked_hosts = {
        item.strip().lower()
        for item in os.getenv("BLOCKED_URL_HOSTS", "").split(",")
        if item.strip()
    }
    if hostname in blocked_hosts:
        raise HTTPException(status_code=400, detail="Blocked URL host")
    allowed_hosts = {
        item.strip().lower()
        for item in os.getenv("ALLOWED_URL_HOSTS", "").split(",")
        if item.strip()
    }
    if allowed_hosts and hostname not in allowed_hosts:
        raise HTTPException(status_code=400, detail="URL host is not allowed")
    return raw_url


def _is_literal_ip(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


def audit_log(action: str, actor: str, ip: str, outcome: str = "success") -> None:
    logger = logging.getLogger("migratemate.audit")
    logger.info("audit action=%s actor=%s ip_hash=%s outcome=%s", action, actor, hash_visitor_ip(ip), outcome)


def verify_turnstile(token: str, remote_ip: str) -> bool:
    secret = os.getenv("TURNSTILE_SECRET_KEY", "")
    if not secret:
        return os.getenv("ENVIRONMENT", "").lower() not in {"production", "prod"}
    payload = urllib.parse.urlencode({"secret": secret, "response": token, "remoteip": remote_ip}).encode()
    try:
        with urllib.request.urlopen("https://challenges.cloudflare.com/turnstile/v0/siteverify", payload, timeout=3) as response:
            result = json.loads(response.read().decode("utf-8"))
        return bool(result.get("success"))
    except Exception:
        return False


def validate_password(password: str) -> None:
    if len(password) < 12:
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters")
    if not any(char.isupper() for char in password):
        raise HTTPException(status_code=400, detail="Password must contain an uppercase letter")
    if not any(char.islower() for char in password):
        raise HTTPException(status_code=400, detail="Password must contain a lowercase letter")
    if not any(char.isdigit() for char in password):
        raise HTTPException(status_code=400, detail="Password must contain a digit")
    if not any(char in "!@#$%^&*()-_=+[]{};:,.?/" for char in password):
        raise HTTPException(status_code=400, detail="Password must contain a special character")


def hash_password(password: str) -> str:
    validate_password(password)
    import bcrypt
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, encoded: str) -> bool:
    import bcrypt
    return bcrypt.checkpw(password.encode("utf-8"), encoded.encode("ascii"))


def timing_safe_compare(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def verify_cron_secret(request: Request) -> None:
    expected = os.getenv("CRON_SECRET", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Cron endpoint is not configured")
    supplied = request.headers.get("authorization", "")
    if not supplied.startswith("Bearer ") or not timing_safe_compare(supplied[7:], expected):
        raise HTTPException(status_code=401, detail="Unauthorized cron request")


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Callable, window_seconds: int = 60, max_requests: int = 60) -> None:
        super().__init__(app)
        self.window_seconds = window_seconds
        self.max_requests = max_requests
        self._requests: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.method in {"POST", "PUT", "PATCH"}:
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > 2_000_000:
                        return JSONResponse({"detail": "Request body exceeds the 2 MB limit"}, status_code=413)
                except ValueError:
                    return JSONResponse({"detail": "Invalid content length"}, status_code=400)

        if os.getenv("FORCE_HTTPS", "0") == "1" and request.url.scheme != "https":
            forwarded = request.headers.get("x-forwarded-proto", "").lower()
            if forwarded != "https":
                host = request.headers.get("host")
                if host:
                    location = f"https://{host}{request.url.path}"
                    if request.url.query:
                        location += f"?{request.url.query}"
                    return Response(status_code=308, headers={"Location": location})

        ip = trusted_client_ip(request)
        now = time.monotonic()
        bucket = self._requests[ip]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(bucket[0] + self.window_seconds - now))
            return JSONResponse({"detail": "Too many requests"}, status_code=429, headers={"Retry-After": str(retry_after)})
        bucket.append(now)

        if request.url.path.startswith("/admin"):
            authorization = request.headers.get("authorization", "")
            if not authorization.lower().startswith("bearer "):
                return JSONResponse({"detail": "Authentication required"}, status_code=401)
            try:
                payload = verify_jwt(authorization.split(" ", 1)[1].strip())
            except HTTPException:
                return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)
            if payload.get("role") not in {"admin", "super_admin"}:
                return JSONResponse({"detail": "Insufficient privileges"}, status_code=403)

        origin = request.headers.get("origin")
        allowed_origins = {item.strip() for item in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if item.strip()}
        if origin and allowed_origins and origin not in allowed_origins:
            return JSONResponse({"detail": "Origin not allowed"}, status_code=403)

        try:
            response = await call_next(request)
        except Exception:
            if os.getenv("ENVIRONMENT", "").lower() in {"production", "prod"}:
                return JSONResponse({"detail": "Internal server error"}, status_code=500)
            raise

        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response.headers["X-Visitor-IP-Hash"] = hash_visitor_ip(ip)
        return response
