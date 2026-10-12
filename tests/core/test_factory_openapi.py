"""正式環境不掛載免登入的 OpenAPI 路由，測試及離線匯出仍可產生 schema。"""

import pytest

from app.core.config import settings
from app.core.factory import create_app

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("mode", ("development", "testing", "production"))
def test_app_factory_given_environment_will_expose_openapi_only_for_development_and_testing(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(settings, "MODE", mode)
    app = create_app()
    paths = {getattr(route, "path", None) for route in app.routes}
    assert ("/openapi.json" in paths) == (mode != "production")
    assert app.openapi()["paths"]
