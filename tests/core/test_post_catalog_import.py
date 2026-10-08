"""Catalog Import 送出工具：選項組裝、逐批彙總與失敗時停止。"""

import argparse
import json
from pathlib import Path

import httpx
import pytest

from scripts.post_catalog_import import CatalogImportPostError, build_body, build_parser, run, write_request_bodies

pytestmark = pytest.mark.unit


def _args(files: list[Path], *extra: str) -> argparse.Namespace:
    return build_parser().parse_args(["--cookie", "tok", "--files", *map(str, files), *extra])


def _batch_file(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"vendor_code": "family_mart", "items": [{"vendor_product_code": "1", "name": "x"}]}))
    return path


def test_build_body_given_default_options_will_be_a_plain_non_dry_run_create() -> None:
    body = build_body({"vendor_code": "v", "items": []}, _args([Path("a.json")]))

    assert body == {"vendor_code": "v", "items": [], "dry_run": False}


def test_build_body_given_update_flags_will_carry_every_option() -> None:
    args = _args([Path("a.json")], "--dry-run", "--update", "--include-edited", "--update-forks")

    body = build_body({"vendor_code": "v", "items": []}, args)

    assert (body["dry_run"], body["on_existing"], body["include_edited"], body["update_forks"]) == (
        True,
        "update",
        True,
        True,
    )


def test_run_given_two_batches_will_sum_counts_and_send_the_cookie(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["cookie"])
        return httpx.Response(200, json={"data": {"created": 2, "linked": 1, "forks_updated": 1}})

    files = [_batch_file(tmp_path, "a.json"), _batch_file(tmp_path, "b.json")]

    totals = run(_args(files, "--dry-run"), httpx.MockTransport(handler))

    assert (totals["created"], totals["linked"], totals["forks_updated"], totals["failed"]) == (4, 2, 2, 0)
    assert seen == ["access_token=tok", "access_token=tok"]


def test_run_given_failed_batch_will_stop_with_item_level_problems(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        report = {
            "items": [
                {"index": 3, "vendor_product_code": "9", "name": "壞掉的", "status": "failed", "reason": "找不到分類"}
            ]
        }
        return httpx.Response(400, json={"message": "匯入內容有 1 筆問題，整批未寫入", "data": report})

    files = [_batch_file(tmp_path, "a.json"), _batch_file(tmp_path, "b.json")]

    with pytest.raises(CatalogImportPostError, match="第 3 筆 9 壞掉的：找不到分類"):
        run(_args(files), httpx.MockTransport(handler))

    assert calls == 1


def test_write_request_bodies_given_update_flags_will_write_dry_run_and_apply_versions(tmp_path: Path) -> None:
    source = _batch_file(tmp_path, "family-import-001.json")
    args = _args([source], "--update", "--include-edited", "--update-forks")

    written = write_request_bodies([source], tmp_path / "out", args)

    dry = json.loads((tmp_path / "out" / "dry-run" / "family-import-001.json").read_text())
    apply = json.loads((tmp_path / "out" / "apply" / "family-import-001.json").read_text())
    assert len(written) == 2
    assert (dry["dry_run"], apply["dry_run"]) == (True, False)
    for body in (dry, apply):
        assert (body["on_existing"], body["include_edited"], body["update_forks"]) == ("update", True, True)
        assert body["vendor_code"] == "family_mart"
