"""选手端副责后端：登录、用户信息与选手席位接口。

范围说明：
- 本模块只实现契约第 2 节中选手相关的认证/席位接口；
- 行情、交易、结算、排行榜等后端职责归其他分支，不在本模块内实现。
"""
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1")

# ---- 内存会话与席位（单机单进程，符合契约“实时状态保存在内存”的约定） ----
_sessions: dict[str, dict] = {}
_seat_counter = {"no": 0}


class LoginRequest(BaseModel):
    studentNo: str = Field(..., description="学号")
    nickname: str = Field(..., description="昵称")
    inviteCode: str | None = Field(None, description="邀请码，可选")


def _new_user(student_no: str, nickname: str) -> dict:
    _seat_counter["no"] += 1
    return {
        "id": _seat_counter["no"],
        "studentNo": student_no,
        "nickname": nickname,
        "role": "PLAYER",
        "status": "ACTIVE",
        "seatNo": _seat_counter["no"],
        "joinedAt": datetime.now(timezone.utc).isoformat(),
    }


def _current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="AUTH_REQUIRED")
    token = authorization.removeprefix("Bearer ").strip()
    user = _sessions.get(token)
    if not user:
        raise HTTPException(status_code=401, detail="AUTH_REQUIRED")
    return user


@router.post("/auth/login")
def login(payload: LoginRequest):
    """选手登录：签发 token 并分配选手席位。"""
    if not payload.studentNo.strip() or not payload.nickname.strip():
        raise HTTPException(status_code=401, detail="AUTH_INVALID")

    user = _new_user(payload.studentNo.strip(), payload.nickname.strip())
    token = secrets.token_urlsafe(32)
    _sessions[token] = user
    return {
        "code": 0,
        "message": "ok",
        "data": {"token": token, "user": {k: user[k] for k in ("id", "studentNo", "nickname", "role")}},
    }


@router.get("/auth/me")
def me(user: dict = Depends(_current_user)):
    """返回当前登录用户与比赛席位。"""
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "id": user["id"],
            "studentNo": user["studentNo"],
            "nickname": user["nickname"],
            "role": user["role"],
            "status": user["status"],
            "seatNo": user["seatNo"],
        },
    }


@router.get("/seat/me")
def my_seat(user: dict = Depends(_current_user)):
    """选手席位信息（契约外补充字段，只增不删）。"""
    return {
        "code": 0,
        "message": "ok",
        "data": {"seatNo": user["seatNo"], "status": user["status"], "joinedAt": user["joinedAt"]},
    }
