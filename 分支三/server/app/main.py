"""财富盲盒 · 选手端分支后端入口（feat/player-web 副责部分）。

启动：
    uvicorn app.main:app --reload --port 8000

仅承载选手认证 / 用户信息 / 席位接口；其余业务后端由对应分支实现。
"""
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import auth

app = FastAPI(title="财富盲盒 · 选手端后端", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)


@app.get("/healthz")
def healthz():
    return {"code": 0, "message": "ok", "data": {"status": "UP"}}


ERROR_MESSAGES = {
    "AUTH_REQUIRED": "未登录或登录已失效",
    "AUTH_INVALID": "学号或昵称不正确",
    "FORBIDDEN": "无权限访问",
}


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException):
    # 统一错误结构：{ code, message, data: null }
    code = str(exc.detail)
    message = ERROR_MESSAGES.get(code, "服务异常，请稍后重试")
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": code, "message": message, "data": None},
    )
