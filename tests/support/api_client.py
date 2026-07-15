from httpx import AsyncClient, Response

from app.core.exceptions import AppExceptionError
from tests.utility.factory import ApiUserCredentials


class ApiTestSetupError(AppExceptionError):
    """API 測試前置行為失敗。"""

    status_code = 500
    code = "TEST_API_SETUP_ERROR"
    message = "API 測試前置行為失敗"


def auth_headers(access_token: str) -> dict[str, str]:
    """建立 Android／非 Cookie client 使用的 Bearer header。"""
    return {"Authorization": f"Bearer {access_token}"}


async def async_login(client: AsyncClient, credentials: ApiUserCredentials) -> str:
    """以 factory credentials 取得 Bearer 測試 token。"""
    return await async_bearer_login(
        client,
        username=credentials.username,
        password=credentials.password,
    )


async def async_bearer_login(
    client: AsyncClient,
    *,
    username: str,
    password: str,
) -> str:
    """透過公開 login 取得 token，並清除 Cookie 以驗證 Bearer fallback。"""
    response = await client.post(
        "/v1/auth/login",
        json={
            "username": username,
            "password": password,
            "turnstile_token": "dummy",
        },
    )
    if response.status_code != 200:
        raise ApiTestSetupError(f"測試使用者登入失敗：status={response.status_code}")
    access_token = _extract_access_token(response)
    if not isinstance(access_token, str) or not access_token:
        raise ApiTestSetupError("登入回應未包含 access_token")
    client.cookies.clear()
    return access_token


def _extract_access_token(response: Response) -> object:
    try:
        body = response.json()
    except ValueError as e:
        raise ApiTestSetupError("登入回應不是有效 JSON") from e
    if not isinstance(body, dict):
        raise ApiTestSetupError("登入回應不是有效 envelope")
    data = body.get("data")
    if not isinstance(data, dict):
        raise ApiTestSetupError("登入回應未包含 access_token")
    return data.get("access_token")
