"""FoodImportItem.external_image_url 驗證測試。"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.features.nutrition.schemas.food_import_schema import FoodImportItem


def _item(**overrides: Any) -> FoodImportItem:
    data: dict[str, Any] = {
        "vendor_product_code": "CM001",
        "name": "測試便當",
        "category_code": "bento",
        "serving_amount": "1",
        "serving_unit": "份",
        "total_servings": "1",
        "calories": "500",
        "protein": "20",
        "fat": "10",
        "carbohydrates": "60",
    }
    data.update(overrides)
    return FoodImportItem.model_validate(data)


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "https://img.vendor.com/a.png",
        "https://img.vendor.com:8443/path/a.jpg?v=1",
        "https://cdn.example.tw/%E5%9C%96.png",
    ],
)
def test_import_item_given_valid_https_url_will_keep_original_string(url: str) -> None:
    assert _item(external_image_url=url).external_image_url == url


@pytest.mark.unit
def test_import_item_given_null_or_omitted_url_will_stay_none() -> None:
    assert _item(external_image_url=None).external_image_url is None
    assert _item().external_image_url is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "https://",
        "https:// bad host/a.png",
        "https:///a.png",
        "http://img.vendor.com/a.png",
        "ftp://img.vendor.com/a.png",
        "img.vendor.com/a.png",
        "https://img.vendor.com/a b.png",
    ],
)
def test_import_item_given_invalid_url_will_raise_validation_error(url: str) -> None:
    with pytest.raises(ValidationError):
        _item(external_image_url=url)


@pytest.mark.unit
@pytest.mark.parametrize("url", [" https://img.vendor.com/a.png", "https://img.vendor.com/a.png "])
def test_import_item_given_url_with_outer_whitespace_will_store_stripped_url(url: str) -> None:
    # AutoSchema 全域 str_strip_whitespace：前後空白在驗證前已被去除，實際儲存的是乾淨網址
    assert _item(external_image_url=url).external_image_url == "https://img.vendor.com/a.png"


@pytest.mark.unit
def test_import_item_given_url_over_500_chars_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        _item(external_image_url="https://img.vendor.com/" + "a" * 500)
