"""nginx 上傳大小的靜態保證：每個 multipart 上傳端點都必須落在有放寬 client_max_body_size 的 location。

新增上傳端點卻忘了改 deploy/nginx/nginx.conf，會落到全域 1M 上限：大檔在 nginx 就被截斷，
前端只看到請求卡死。這個測試讓遺漏在 CI 前就失敗。
"""

import re
from pathlib import Path

import pytest

from app.main import app

pytestmark = pytest.mark.unit

_NGINX = (Path(__file__).resolve().parents[2] / "deploy/nginx/nginx.conf").read_text(encoding="utf-8")
_GLOBAL_LIMIT_MB = 1
_LOCATION = re.compile(r"location\s+(=\s+|~\s+)?(\S+)\s*\{(.*?)\n        \}", flags=re.DOTALL)
_LIMIT = re.compile(r"client_max_body_size\s+(\d+)M;")


def _multipart_paths() -> list[str]:
    paths: list[str] = []
    for path, methods in app.openapi()["paths"].items():
        for operation in methods.values():
            content = (operation.get("requestBody") or {}).get("content", {})
            if "multipart/form-data" in content:
                paths.append(path)
    return sorted(set(paths))


def _limit_mb_for(path: str) -> int:
    """依 nginx 的比對順序（精確 > 正規表示式）找出此路徑實際生效的上限；沒有放寬就是全域 1M。"""
    concrete = re.sub(r"\{[^}]+\}", "1", path)
    locations = _LOCATION.findall(_NGINX)
    for kind, pattern, body in locations:
        if kind.strip() == "=" and pattern == concrete and (limit := _LIMIT.search(body)):
            return int(limit.group(1))
    for kind, pattern, body in locations:
        if kind.strip() == "~" and re.search(pattern, concrete) and (limit := _LIMIT.search(body)):
            return int(limit.group(1))
    return _GLOBAL_LIMIT_MB


def test_multipart_endpoints_given_openapi_will_each_have_a_raised_nginx_body_limit() -> None:
    paths = _multipart_paths()

    unprotected = [path for path in paths if _limit_mb_for(path) <= _GLOBAL_LIMIT_MB]

    assert paths, "找不到任何 multipart 端點，測試本身可能壞了"
    assert unprotected == [], f"這些上傳端點沒有對應的 nginx client_max_body_size location：{unprotected}"
