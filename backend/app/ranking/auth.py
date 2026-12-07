"""鉴权适配层。

契约（docs/api.md 2. 认证 / 11. WebSocket）：
- REST 走 `Authorization: Bearer <token>`
- WebSocket 走 `?token=<token>`

令牌格式假定为 HS256 JWT（secret 走环境变量 JWT_SECRET）。
如果分支二用的是别的方案（PASETO、数据库 session 等），
只需要替换本文件的 decode_token，其余模块不用动。
"""
from __future__ import annotations

import time

import jwt
from fastapi import Request

from ..security import ALGORITHM, SECRET_KEY
from .errors import ApiError

_DEFAULT_TTL_SECONDS = 12 * 3600


class AuthError(Exception):
    pass


def encode_token(payload: dict, secret: str | None = None) -> str:
    """签发令牌。和交易/管理端用同一把密钥，登录一次三端通用。"""
    body = dict(payload)
    body.setdefault("iat", int(time.time()))
    body.setdefault("exp", int(time.time()) + _DEFAULT_TTL_SECONDS)
    return jwt.encode(body, secret or SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str, secret: str | None = None) -> dict:
    """校验并解出令牌载荷。任何问题都抛 AuthError，不泄露细节。"""
    if not token:
        raise AuthError("missing token")
    try:
        payload = jwt.decode(token, secret or SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise AuthError(str(exc)) from exc
    if not isinstance(payload, dict):
        raise AuthError("bad payload")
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
