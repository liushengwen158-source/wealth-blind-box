"""选手端后端自测：登录 -> 读取本人信息 -> 读取席位 -> 未登录拦截。

运行：
    cd server
    python test_smoke.py
"""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def main() -> None:
    # 1. 登录
    resp = client.post(
        "/api/v1/auth/login",
        json={"studentNo": "20260001", "nickname": "小王", "inviteCode": "WB2026"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == 0
    token = body["data"]["token"]
    user = body["data"]["user"]
    assert user["role"] == "PLAYER"

    # 2. 读取本人信息
    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text
    me = resp.json()["data"]
    assert me["studentNo"] == "20260001"

    # 3. 读取席位
    resp = client.get("/api/v1/seat/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text
    assert "seatNo" in resp.json()["data"]

    # 4. 未带 token 应被拦截
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401

    print("smoke test passed: login / me / seat / auth-guard 全部通过")


if __name__ == "__main__":
    main()
