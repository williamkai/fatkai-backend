"""OpenAPI schema 名稱不可因同名衝突被改成模組全名，否則前端自動產生的型別名稱會悄悄改變。"""

import pytest

from app.main import app

pytestmark = pytest.mark.unit


def test_openapi_given_all_routes_will_not_contain_module_qualified_schema_names() -> None:
    schemas = app.openapi()["components"]["schemas"]

    qualified = sorted(name for name in schemas if name.startswith("app__"))

    assert qualified == [], f"schema 名稱重複，FastAPI 改用模組全名：{qualified}；請為新 schema 取不重複的名稱"
