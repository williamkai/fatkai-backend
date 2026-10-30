"""全專案 schema 契約：送 null 會被拒絕的欄位，JSON Schema 不得宣告 null。"""

import importlib
import inspect
import pkgutil
from types import ModuleType

import pytest
from pydantic import BaseModel, ValidationError

import app.features
import app.use_cases
from app.features.coaching.schemas.training_schema import TemplateUpdate


def _schema_classes() -> list[type[BaseModel]]:
    classes: list[type[BaseModel]] = []
    packages: tuple[ModuleType, ...] = (app.features, app.use_cases)
    for package in packages:
        for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
            if ".schemas" not in info.name:
                continue
            module = importlib.import_module(info.name)
            classes.extend(
                cls
                for _, cls in inspect.getmembers(module, inspect.isclass)
                if issubclass(cls, BaseModel) and cls.__module__ == module.__name__
            )
    return classes


def _required_field_defaults(cls: type[BaseModel]) -> dict[str, object]:
    """為 int／str 必填欄位補上最小合法值，避免「缺必填」的錯誤讓 after validator 根本沒執行。"""
    values: dict[str, object] = {}
    for name, info in cls.model_fields.items():
        if not info.is_required():
            continue
        if info.annotation is int:
            values[name] = max((meta.ge for meta in info.metadata if getattr(meta, "ge", None) is not None), default=1)
        elif info.annotation is str:
            values[name] = "x"
    return values


def _rejects_explicit_null(cls: type[BaseModel], field_name: str) -> bool:
    payload = {**_required_field_defaults(cls), field_name: None}
    try:
        cls.model_validate(payload)
    except ValidationError as error:
        return any("不可設為 null" in str(item.get("msg", "")) for item in error.errors())
    return False


def _allows_null(property_schema: dict[str, object]) -> bool:
    if property_schema.get("type") == "null":
        return True
    variants = property_schema.get("anyOf", [])
    return isinstance(variants, list) and any(
        isinstance(variant, dict) and variant.get("type") == "null" for variant in variants
    )


@pytest.mark.unit
def test_patch_schemas_given_field_rejecting_null_will_not_declare_null_in_json_schema() -> None:
    offenders = [
        f"{cls.__module__}.{cls.__name__}.{field_name}"
        for cls in _schema_classes()
        for field_name in cls.model_fields
        if _rejects_explicit_null(cls, field_name) and _allows_null(cls.model_json_schema()["properties"][field_name])
    ]

    assert offenders == []


@pytest.mark.unit
def test_rejects_explicit_null_given_required_field_present_will_detect_null_contract() -> None:
    # TemplateUpdate 有必填 expected_version；補上後 sets=None 必須真的被偵測為「拒絕 null」，否則契約測試形同虛設
    assert _rejects_explicit_null(TemplateUpdate, "sets") is True
