"""獨立擷取全家商品資料並匯出 JSON；不啟動 API，也不連接資料庫。"""

import argparse
import json
import math
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

import httpx

from app.core.exceptions.base import AppExceptionError
from app.utils.date_utils import now_utc

type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
type JsonObject = dict[str, JsonValue]

_MAX_CONSECUTIVE_FAILURES = 5
_BASE_URL = "https://foodsafety.family.com.tw/Web_FFD_2022"
_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "origin": "https://foodsafety.family.com.tw",
    "user-agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
    ),
}


class FamilyExportError(AppExceptionError):
    """來源請求、資料格式或匯出檔案失敗。"""

    code = "FAMILY_EXPORT_FAILED"


class FamilyProductNotFoundError(FamilyExportError):
    """來源回應「查無資料」：商品已下架或清單過期。"""

    code = "FAMILY_PRODUCT_NOT_FOUND"


def _objects(value: JsonValue, field: str) -> list[JsonObject]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise FamilyExportError(f"來源欄位 {field} 必須是物件陣列")
    return cast(list[JsonObject], value)


def _text(value: JsonValue, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FamilyExportError(f"來源欄位 {field} 必須是非空字串")
    return value


def _optional_text(value: JsonValue, field: str) -> str | None:
    """來源可能缺值：None 或空白字串一律存成 null，其餘必須是字串。"""
    if value is None:
        return None
    if not isinstance(value, str):
        raise FamilyExportError(f"來源欄位 {field} 必須是字串或 null")
    return value.strip() or None


def _text_list(value: JsonValue, field: str) -> list[str]:
    """來源字串陣列欄位可為空：None、空陣列與 [""] 都視為沒有資料，空白元素會被濾掉。"""
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise FamilyExportError(f"來源欄位 {field} 必須是字串陣列或 null")
    return [text for item in value if (text := cast(str, item).strip())]


def request_list(client: httpx.Client, endpoint: str, payload: JsonObject, referer: str) -> list[JsonObject]:
    try:
        response = client.post(f"{_BASE_URL}/ws/{endpoint}", json=payload, headers={"referer": referer})
        response.raise_for_status()
        data = cast(JsonValue, response.json())
    except (httpx.HTTPError, ValueError) as error:
        raise FamilyExportError(f"{endpoint} 請求失敗：{error}") from error
    if isinstance(data, dict) and data.get("RESULT_CODE") == "99" and data.get("RESULT_DESC") == "查無資料":
        raise FamilyProductNotFoundError(f"{endpoint} 查無資料")
    if not isinstance(data, dict) or data.get("RESULT_CODE") != "00":
        raise FamilyExportError(f"{endpoint} 未回傳成功的 RESULT_CODE")
    return _objects(data.get("LIST"), "LIST")


@dataclass
class ListSelection:
    """使用者已確認的清單條件、清單檔與擷取模式。"""

    qkq_ids: list[int] = field(default_factory=list)
    fs01_codes: list[str] = field(default_factory=list)
    ids_file: Path | None = None
    list_only: bool = False

    def queries(self) -> list[tuple[str, JsonObject, str]]:
        common: JsonObject = {"MEMBER": "N", "KEYWORD": ""}
        return [
            ("QueryFsProductListByQKQ", {**common, "QKQ_ID": value}, f"{_BASE_URL}/results")
            for value in dict.fromkeys(self.qkq_ids)
        ] + [
            ("QueryFsProductListByFilter", {**common, "FS01": value}, _BASE_URL)
            for value in dict.fromkeys(self.fs01_codes)
        ]


def collect_ids(client: httpx.Client, selection: ListSelection, interval: float) -> list[str]:
    if selection.ids_file is not None:
        return read_ids(selection.ids_file)
    ids: dict[str, None] = {}
    for endpoint, payload, referer in selection.queries():
        time.sleep(interval)
        categories = request_list(client, endpoint, payload, referer)
        for category in categories:
            for item in _objects(category.get("ITEM"), "ITEM"):
                ids[_text(item.get("CMNO"), "CMNO")] = None
    if not ids:
        raise FamilyExportError("清單沒有商品，請確認 QKQ_ID／FS01 與來源回應")
    return list(ids)


def read_ids(path: Path) -> list[str]:
    try:
        data = cast(JsonValue, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise FamilyExportError(f"無法讀取 CMNO 清單：{error}") from error
    if not isinstance(data, dict) or data.get("source") != "family" or data.get("format_version") != 1:
        raise FamilyExportError("CMNO 清單必須是本腳本匯出的 family 格式版本 1")
    values = data.get("selected_cmnos")
    if not isinstance(values, list) or not values:
        raise FamilyExportError("CMNO 清單的 selected_cmnos 必須是非空陣列")
    return list(dict.fromkeys(_text(value, "CMNO") for value in values))


def select_product(item: JsonObject, cmno: str) -> JsonObject:
    if _text(item.get("CMNO"), "CMNO") != cmno:
        raise FamilyExportError(f"詳細資料的 CMNO 與請求 {cmno} 不一致")
    nutrients = _objects(item.get("NUTRIENTS"), "NUTRIENTS")
    picture = item.get("PROD_PIC")
    if picture is not None and not isinstance(picture, str):
        raise FamilyExportError("來源欄位 PROD_PIC 必須是字串或 null")
    return {
        "CMNO": cmno,
        "PRODNAME": _text(item.get("PRODNAME"), "PRODNAME"),
        "VEND_DESC": _optional_text(item.get("VEND_DESC"), "VEND_DESC"),
        "CATEGORY_ID": _optional_text(item.get("CATEGORY_ID"), "CATEGORY_ID"),
        "CATEGORY_NAME": _text(item.get("CATEGORY_NAME"), "CATEGORY_NAME"),
        "NOTE": _text(item.get("NOTE"), "NOTE"),
        "PROD_PIC": picture,
        "NUTRIENTS": cast(JsonValue, nutrients),
        "ANAPHY": cast(JsonValue, _text_list(item.get("ANAPHY"), "ANAPHY")),
    }


def save_export(output: Path, document: JsonObject) -> None:
    """先完成暫存檔，再原子替換，避免中斷時破壞上一份進度。"""
    document["updated_at"] = now_utc().isoformat()
    try:
        with TemporaryDirectory(dir=output.parent) as temporary_dir:
            temporary_path = Path(temporary_dir) / "export.json"
            with temporary_path.open("w", encoding="utf-8") as temporary:
                json.dump(document, temporary, ensure_ascii=False, indent=2, allow_nan=False)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, output)
    except (OSError, ValueError) as error:
        raise FamilyExportError(f"無法儲存 JSON：{error}") from error


def build_document(selection: ListSelection, ids: list[str], selected: list[str]) -> JsonObject:
    return {
        "format_version": 1,
        "source": "family",
        "source_url": _BASE_URL,
        "qkq_ids": cast(JsonValue, selection.qkq_ids),
        "fs01_codes": cast(JsonValue, selection.fs01_codes),
        "ids_file": str(selection.ids_file) if selection.ids_file is not None else None,
        "started_at": now_utc().isoformat(),
        "status": "in_progress",
        "discovered_count": len(ids),
        "selected_count": len(selected),
        "selected_cmnos": cast(JsonValue, selected),
        "completed_cmnos": [],
        "skipped_cmnos": [],
        "failed_cmnos": [],
        "coverage_note": "僅涵蓋指定 QKQ_ID／FS01 的清單回應；尚未確認全站篩選與分頁完整性。",
        "products": [],
    }


def fetch_product_items(client: httpx.Client, cmno: str) -> list[JsonObject] | None:
    """抓單一商品詳細資料；查無資料（已下架）回傳 None，其餘錯誤以 FamilyExportError 拋出。"""
    try:
        items = request_list(client, "QueryFsProductByItem", {"CMNO": cmno}, f"{_BASE_URL}/product/{cmno}")
    except FamilyProductNotFoundError:
        return None
    if not items:
        raise FamilyExportError(f"商品 {cmno} 沒有詳細資料")
    return items


def crawl_details(
    client: httpx.Client, output: Path, document: JsonObject, selected: list[str], interval: float
) -> None:
    """逐筆抓詳細資料：單筆失敗記入 failed_cmnos 並繼續，連續失敗過多才中止。"""
    products = cast(list[JsonValue], document["products"])
    completed = cast(list[JsonValue], document["completed_cmnos"])
    skipped = cast(list[JsonValue], document["skipped_cmnos"])
    failed = cast(list[JsonValue], document["failed_cmnos"])
    consecutive_failures = 0
    for index, cmno in enumerate(selected, start=1):
        time.sleep(interval)
        label = f"[{index}/{len(selected)}]"
        try:
            items = fetch_product_items(client, cmno)
            if items is None:
                skipped.append(cmno)
                print(f"{label} 查無資料，已跳過 {cmno}")
            else:
                products.extend(select_product(item, cmno) for item in items)
                completed.append(cmno)
                print(f"{label} 已儲存 {cmno}")
            consecutive_failures = 0
        except FamilyExportError as error:
            consecutive_failures += 1
            failed.append({"cmno": cmno, "reason": error.message})
            print(f"{label} 失敗，已記錄 {cmno}：{error.message}", file=sys.stderr)
        save_export(output, document)
        if consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
            raise FamilyExportError(f"連續 {consecutive_failures} 筆失敗，可能被限流或來源異常，已保存目前進度")


def export_products(
    client: httpx.Client,
    output: Path,
    selection: ListSelection,
    interval: float,
    limit: int | None,
) -> None:
    if output.exists():
        raise FamilyExportError("輸出檔已存在，請改用新的 --output 路徑")
    ids = collect_ids(client, selection, interval)
    selected = ids if limit is None else ids[:limit]
    document = build_document(selection, ids, selected)
    if selection.list_only:
        document["status"] = "ids_collected"
        save_export(output, document)
        print(f"已保存 {len(selected)} 個去重後的 CMNO，尚未抓取詳細資料")
        return
    save_export(output, document)
    crawl_details(client, output, document, selected, interval)
    document["status"] = "completed"
    save_export(output, document)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="JSON 輸出路徑，檔案不可已存在")
    parser.add_argument("--qkq-id", type=int, action="append", help="可重複指定；未指定清單條件時使用 2")
    parser.add_argument("--fs01", action="append", help="可重複指定已確認的 FS01 篩選代碼，例如 FS01001")
    parser.add_argument("--filter", type=int, choices=range(1, 6), action="append", help="篩選編號 1–5，可重複指定")
    parser.add_argument("--list-only", action="store_true", help="只保存 CMNO 清單，不抓取商品詳細資料")
    parser.add_argument("--ids-file", type=Path, help="讀取先前匯出的 CMNO 清單，跳過清單 API")
    parser.add_argument("--interval", type=float, default=1.0, help="每次請求前等待秒數，至少 1 秒")
    parser.add_argument("--limit", type=int, help="僅抓取前幾個商品，建議首次設為 3")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    output = cast(Path, args.output)
    interval = cast(float, args.interval)
    limit = cast(int | None, args.limit)
    fs01_codes = cast(list[str] | None, args.fs01) or []
    fs01_codes += [f"FS0100{value}" for value in cast(list[int] | None, args.filter) or []]
    ids_file = cast(Path | None, args.ids_file)
    if ids_file is not None and (fs01_codes or args.qkq_id):
        parser.error("--ids-file 不可與 --filter、--fs01 或 --qkq-id 同時指定")
    qkq_ids = cast(list[int] | None, args.qkq_id) or ([] if fs01_codes or ids_file else [2])
    selection = ListSelection(qkq_ids, fs01_codes, ids_file, cast(bool, args.list_only))
    if not math.isfinite(interval) or interval < 1 or (limit is not None and limit < 1):
        parser.error("--interval 必須是至少 1 秒的有限數值，--limit 必須為正整數")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with httpx.Client(headers=_HEADERS, timeout=30.0) as client:
            export_products(client, output, selection, interval, limit)
    except (FamilyExportError, OSError) as error:
        print(f"匯出停止：{error}；若已建立輸出檔，可查看已保存的進度。", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"匯出完成：{output}")


if __name__ == "__main__":
    main()
