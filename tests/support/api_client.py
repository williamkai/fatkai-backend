from httpx import AsyncClient

from app.core.exceptions import AppExceptionError
from tests.utility.factory import ApiUserCredentials


class ApiTestSetupError(AppExceptionError):
    """API 測試前置行為失敗。"""

    status_code = 500
    code = "TEST_API_SETUP_ERROR"
    message = "API 測試前置行為失敗"


def auth_headers(access_token: str) -> dict[str, str]:
    """以 Cookie 模擬已登入的 Web Session，不使用 Bearer header。"""
    return {"Cookie": f"access_token={access_token}"}


async def async_login(client: AsyncClient, credentials: ApiUserCredentials) -> str:
    """登入、取出 access token，並清除 jar 以供顯式 Cookie header 測試使用。"""
    access_token = await async_cookie_login(client, username=credentials.username, password=credentials.password)
    client.cookies.clear()
    return access_token


async def async_cookie_login(client: AsyncClient, *, username: str, password: str) -> str:
    """透過公開 login 建立 Cookie Session。"""
    response = await client.post(
        "/v1/auth/login",
        json={"username": username, "password": password, "turnstile_token": "dummy"},
    )
    if response.status_code != 200:
        raise ApiTestSetupError(f"測試使用者登入失敗：status={response.status_code}")
    access_token = client.cookies.get("access_token")
    if not access_token:
        raise ApiTestSetupError("登入後未取得 access_token Cookie")
    return access_token
