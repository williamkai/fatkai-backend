"""全專案 schema 契約：送 null 會被拒絕的欄位，JSON Schema 不得宣告 null（L-013、L-015）。"""

import importlib
import inspect
import pkgutil
from types import ModuleType

import pytest
from pydantic import BaseModel, ValidationError

import app.features
import app.use_cases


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


def _rejects_explicit_null(cls: type[BaseModel], field_name: str) -> bool:
    try:
        cls.model_validate({field_name: None})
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
