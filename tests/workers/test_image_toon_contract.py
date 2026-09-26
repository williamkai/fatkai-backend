# tests/workers/test_image_toon_contract.py
"""API 與 image_toon worker 的 job 訊息契約一致性測試。

兩邊刻意不共用程式碼（ADR-0008），只靠欄位與範圍對齊；任一邊改了欄位、數值範圍或取樣器而漏改另一邊時，
API 送出的參數會被 worker 拒收並移到 dead letter，Job 要等逾時才會失敗。
"""

from typing import Any

import pytest

from app.features.image_transform.schemas.generation_params_schema import ResolvedGenerationParams
from app.features.image_transform.schemas.job_message_schema import (
    ImageTransformJobMessage,
    ImageTransformResultMessage,
)
from workers.image_toon.contract import JobMessageV2, JobParams, ResultMessageV1

# API 可以比 worker 嚴格的限制（長度上限、必填），不影響 worker 能否接受 API 送出的值
_API_ONLY_KEYS = frozenset({"maxLength", "default", "title", "description"})


def _constraints(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把 JSON schema 的每個欄位整理成只含驗證限制的 dict，並把 $ref 展開成實際的 enum。"""
    defs = schema.get("$defs", {})
    result: dict[str, dict[str, Any]] = {}
    for name, prop in schema["properties"].items():
        resolved = defs[prop["$ref"].rsplit("/", 1)[-1]] if "$ref" in prop else prop
        result[name] = {key: value for key, value in resolved.items() if key not in _API_ONLY_KEYS}
    return result


@pytest.mark.unit
def test_generation_params_given_api_and_worker_models_will_share_fields_and_bounds() -> None:
    api = ResolvedGenerationParams.model_json_schema(mode="validation")
    worker = JobParams.model_json_schema(mode="validation")

    assert _constraints(api) == _constraints(worker)
    assert _constraints(api["$defs"]["LoraSpec"]) == _constraints(worker["$defs"]["LoraSpec"])


@pytest.mark.unit
def test_job_message_given_api_payload_will_be_accepted_by_worker() -> None:
    params = ResolvedGenerationParams.model_validate(
        {
            "base_model": "toon.safetensors",
            "loras": [{"file": f"lora_{index}.safetensors", "scale": 2.0} for index in range(5)],
            "prompt": "p" * 1000,
            "negative_prompt": "n" * 1000,
            "strength": 1.0,
            "steps": 100,
            "guidance_scale": 30.0,
            "size": 1024,
            "seed": 2**32 - 1,
            "clip_skip": 4,
            "scheduler": "euler_a",
        }
    )
    payload = ImageTransformJobMessage(job_id=1, source_filename="a" * 32 + ".png", params=params).model_dump_json()

    message = JobMessageV2.model_validate_json(payload)

    assert message.params.model_dump() == JobParams.model_validate(params.model_dump()).model_dump()


@pytest.mark.unit
def test_result_message_given_worker_statuses_will_all_be_accepted_by_api() -> None:
    for status in ("started", "succeeded", "failed"):
        payload = ResultMessageV1(job_id=1, status=status).model_dump_json()

        assert ImageTransformResultMessage.model_validate_json(payload).status == status
