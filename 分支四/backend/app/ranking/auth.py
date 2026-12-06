"""鉴权适配层。

契约（docs/api.md 2. 认证 / 11. WebSocket）：
- REST 走 `Authorization: Bearer <token>`
- WebSocket 走 `?token=<token>`

令牌格式假定为 HS256 JWT（secret 走环境变量 JWT_SECRET）。
如果分支二用的是别的方案（PASETO、数据库 session 等），
只需要替换本文件的 decode_token，其余模块不用动。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import Request

from .errors import ApiError

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
_DEFAULT_TTL_SECONDS = 12 * 3600


class AuthError(Exception):
    pass


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def encode_token(payload: dict, secret: str | None = None) -> str:
    """签发令牌。生产环境由分支二/五的登录接口负责，这里给演示与单测用。"""
    key = (secret or JWT_SECRET).encode("utf-8")
    header = {"alg": "HS256", "typ": "JWT"}
    body = dict(payload)
    body.setdefault("iat", int(time.time()))
    body.setdefault("exp", int(time.time()) + _DEFAULT_TTL_SECONDS)
    segments = ".".join(
        [
            _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8")),
            _b64url_encode(
                json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ),
        ]
    )
    signature = hmac.new(key, segments.encode("ascii"), hashlib.sha256).digest()
    return f"{segments}.{_b64url_encode(signature)}"


def decode_token(token: str, secret: str | None = None) -> dict:
    """校验并解出令牌载荷。任何问题都抛 AuthError，不泄露细节。"""
    if not token:
        raise AuthError("missing token")

    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("malformed token")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected = hmac.new(
        (secret or JWT_SECRET).encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    try:
        actual = _b64url_decode(parts[2])
    except Exception as exc:  # noqa: BLE001 - 解码失败统一当作非法令牌
        raise AuthError("bad signature encoding") from exc
    if not hmac.compare_digest(actual, expected):
        raise AuthError("bad signature")

    try:
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise AuthError("bad payload") from exc
    if not isinstance(payload, dict):
        raise AuthError("bad payload")

    exp = payload.get("exp")
    if exp is not None:
        try:
            if float(exp) < time.time():
                raise AuthError("expired")
        except (TypeError, ValueError) as exc:
            raise AuthError("bad exp") from exc
    return payload


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    # 大屏场景允许 ?token= 兜底，方便直接用浏览器打开
    return request.query_params.get("token", "").strip()


def current_user(request: Request) -> dict:
    """FastAPI 依赖：校验通过返回令牌载荷，否则 401 + AUTH_REQUIRED。"""
    try:
        return decode_token(bearer_token(request))
    except AuthError:
        raise ApiError("AUTH_REQUIRED", "未登录或 token 失效", 401) from None


def user_id_of(payload: dict) -> int | None:
    for key in ("sub", "userId", "user_id", "id"):
        value = payload.get(key)
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None
