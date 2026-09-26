import pytest

from app.shared.constants import ImageTransformStyle
from workers.image_toon.presets import load_presets


@pytest.mark.unit
def test_worker_presets_given_api_styles_will_define_every_style_exactly() -> None:
    # API 與 worker 不共用程式碼；任一邊新增或更名風格而漏改另一邊，worker 會找不到設定
    assert set(load_presets()) == {style.value for style in ImageTransformStyle}
