from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.database.base import Base
from app.database.postgres import engine


@dataclass
class CapturedEmail:
    to_email: str
    verify_link: str


class FakeEmailSender:
    def __init__(self) -> None:
        self.captured: list[CapturedEmail] = []

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        self.captured.append(CapturedEmail(to_email=to_email, verify_link=verify_link))


def _extract_token_from_verify_link(verify_link: str) -> str:
    query = verify_link.split("?", 1)[1]
    for part in query.split("&"):
        key, _, value = part.partition("=")
        if key == "token":
            return value
    raise AssertionError("verify_link 不包含 token")


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # 這裡也釋放掉 pool，避免後續 TestClient 在不同 event loop 中取到
    # 先前 loop 綁定的 asyncpg Future，造成 "attached to a different loop"。
    await engine.dispose()


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def test_register_verify_login_refresh_flow_success() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    fake_sender = FakeEmailSender()
    app = create_app()
    app.dependency_overrides[ResendEmailSender] = lambda: fake_sender
    asyncio.run(_create_schema())
    try:
        with TestClient(app) as client:
            register_resp = client.post(
                f"{settings.API_V1_STR}/users/register",
                json={
                    "username": "api_user_1",
                    "email": "api_verify1@example.com",
                    "password": "password123",
                    "turnstile_token": "dummy",
                },
            )
            assert register_resp.status_code == 200
            register_body = register_resp.json()
            assert register_body["result"] is True
            assert "帳號已建立" in register_body["data"]["message"]
            assert len(fake_sender.captured) == 1

            token_plain_1 = _extract_token_from_verify_link(fake_sender.captured[0].verify_link)

            verify_resp = client.post(
                f"{settings.API_V1_STR}/auth/verify-email",
                json={"token": token_plain_1},
            )
            assert verify_resp.status_code == 200
            verify_body = verify_resp.json()
            assert verify_body["result"] is True

            login_resp = client.post(
                f"{settings.API_V1_STR}/auth/login",
                json={"username": "api_user_1", "password": "password123", "turnstile_token": "dummy"},
            )
            assert login_resp.status_code == 200
            login_body = login_resp.json()
            assert login_body["result"] is True
            assert login_body["data"]["token_type"] == "bearer"
            assert login_body["data"]["access_token"]
            assert login_body["data"]["refresh_token"]

            refresh_resp = client.post(
                f"{settings.API_V1_STR}/auth/refresh",
                json={"refresh_token": login_body["data"]["refresh_token"]},
            )
            assert refresh_resp.status_code == 200
            refresh_body = refresh_resp.json()
            assert refresh_body["result"] is True
            assert refresh_body["data"]["token_type"] == "bearer"
            assert refresh_body["data"]["access_token"]
            assert refresh_body["data"]["refresh_token"]
    finally:
        asyncio.run(_drop_schema())


def test_resend_revokes_old_token_and_old_verify_fails() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    fake_sender = FakeEmailSender()
    app = create_app()
    app.dependency_overrides[ResendEmailSender] = lambda: fake_sender
    asyncio.run(_create_schema())
    try:
        with TestClient(app) as client:
            register_resp = client.post(
                f"{settings.API_V1_STR}/users/register",
                json={
                    "username": "api_user_2",
                    "email": "api_verify2@example.com",
                    "password": "password123",
                    "turnstile_token": "dummy",
                },
            )
            assert register_resp.status_code == 200
            assert len(fake_sender.captured) == 1
            token_plain_1 = _extract_token_from_verify_link(fake_sender.captured[0].verify_link)

            # 未驗證前 resend 應成功並產生新 token
            resend_resp = client.post(
                f"{settings.API_V1_STR}/auth/resend-verification",
                json={"email": "api_verify2@example.com", "turnstile_token": "dummy"},
            )
            assert resend_resp.status_code == 200
            resend_body = resend_resp.json()
            assert resend_body["result"] is True
            assert len(fake_sender.captured) == 2
            assert "已重新寄出驗證信" in resend_body["data"]["message"]

            token_plain_2 = _extract_token_from_verify_link(fake_sender.captured[1].verify_link)

            # 舊 token 被 revoke：驗證應失敗
            verify_old_resp = client.post(
                f"{settings.API_V1_STR}/auth/verify-email",
                json={"token": token_plain_1},
            )
            assert verify_old_resp.status_code == 401
            verify_old_body = verify_old_resp.json()
            assert verify_old_body["result"] is False
            assert verify_old_body["code"] == "AUTH_FAILED"
            assert "驗證連結無效" in verify_old_body["message"]

            # 新 token 可驗證成功
            verify_new_resp = client.post(
                f"{settings.API_V1_STR}/auth/verify-email",
                json={"token": token_plain_2},
            )
            assert verify_new_resp.status_code == 200
            verify_new_body = verify_new_resp.json()
            assert verify_new_body["result"] is True

            # 可登入
            login_resp = client.post(
                f"{settings.API_V1_STR}/auth/login",
                json={"username": "api_user_2", "password": "password123", "turnstile_token": "dummy"},
            )
            assert login_resp.status_code == 200
            login_body = login_resp.json()
            assert login_body["result"] is True
            assert login_body["data"]["token_type"] == "bearer"
    finally:
        asyncio.run(_drop_schema())
