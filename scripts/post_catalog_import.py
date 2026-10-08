"""把 build_family_import 產生的批次檔依序送到 Catalog Import API；先 dry_run 再正式寫入。

認證用 HttpOnly Cookie `access_token`：先在瀏覽器以 Admin 登入，從開發者工具複製該 Cookie 的值傳進 --cookie。
任何一批失敗就停止，並印出逐筆問題；API 是全有或全無，失敗的那一批不會寫入。
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx

from app.core.exceptions.base import AppExceptionError

_IMPORT_PATH = "/v1/admin/food-items/import"
_TIMEOUT_SECONDS = 120.0


class CatalogImportPostError(AppExceptionError):
    """送出匯入批次失敗。"""

    code = "CATALOG_IMPORT_POST_FAILED"


def build_body(batch: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    """批次檔內容加上本次執行的選項。"""
    body = dict(batch)
    body["dry_run"] = args.dry_run
    if args.update:
        body["on_existing"] = "update"
        body["include_edited"] = args.include_edited
        body["update_forks"] = args.update_forks
    return body


def post_batch(client: httpx.Client, path: Path, body: dict[str, Any]) -> dict[str, Any]:
    """送出單一批次；非 200 時把 API 回報的問題整理成錯誤訊息。"""
    response = client.post(_IMPORT_PATH, json=body)
    if response.status_code == httpx.codes.OK:
        return response.json()["data"]
    payload: dict[str, Any] = (
        response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
    )
    problems = [i for i in (payload.get("data") or {}).get("items", []) if i["status"] == "failed"]
    detail = "\n".join(
        f"  - 第 {i['index']} 筆 {i['vendor_product_code']} {i['name']}：{i['reason']}" for i in problems
    )
    raise CatalogImportPostError(
        f"{path.name} 失敗（HTTP {response.status_code}）：{payload.get('message', response.text)}\n{detail}"
    )


def write_request_bodies(files: list[Path], out_dir: Path, args: argparse.Namespace) -> list[Path]:
    """把批次檔加上選項後寫成可直接送出的請求檔（dry-run／apply 各一份），給 Postman 等工具使用。"""
    written: list[Path] = []
    for dry_run in (True, False):
        folder = out_dir / ("dry-run" if dry_run else "apply")
        folder.mkdir(parents=True, exist_ok=True)
        options = argparse.Namespace(**{**vars(args), "dry_run": dry_run})
        for file in files:
            body = build_body(json.loads(file.read_text(encoding="utf-8")), options)
            target = folder / file.name
            target.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            written.append(target)
    return written


def summarize(name: str, data: dict[str, Any]) -> str:
    keys = ("created", "linked", "updated", "skipped", "failed", "forks_updated")
    return f"{name}: " + "  ".join(f"{key}={data.get(key, 0)}" for key in keys)


def run(args: argparse.Namespace, transport: httpx.BaseTransport | None = None) -> dict[str, int]:
    totals: dict[str, int] = {}
    headers = {"Cookie": f"access_token={args.cookie}"}
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=_TIMEOUT_SECONDS, transport=transport) as client:
        for file in args.files:
            batch = json.loads(file.read_text(encoding="utf-8"))
            data = post_batch(client, file, build_body(batch, args))
            print(summarize(file.name, data))
            for key in ("created", "linked", "updated", "skipped", "failed", "forks_updated"):
                totals[key] = totals.get(key, 0) + data.get(key, 0)
    print(("【試跑，未寫入】" if args.dry_run else "【已寫入】") + summarize("合計", totals))
    return totals


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--cookie", help="Admin 登入後 access_token Cookie 的值（送出時必填）")
    parser.add_argument(
        "--write-bodies", type=Path, help="不送出，改把加好選項的請求檔寫到這個資料夾（dry-run／apply）"
    )
    parser.add_argument("--files", type=Path, nargs="+", required=True, help="批次檔，依給定順序送出")
    parser.add_argument("--dry-run", action="store_true", help="只回報結果，不寫入")
    parser.add_argument("--update", action="store_true", help="身分已存在時更新來源擁有的欄位（on_existing=update）")
    parser.add_argument("--include-edited", action="store_true", help="連已被人工編輯過的一併更新（需 --update）")
    parser.add_argument("--update-forks", action="store_true", help="同步更新私人 Fork 中未被調整的欄位（需 --update）")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if (args.include_edited or args.update_forks) and not args.update:
        parser.error("--include-edited、--update-forks 需搭配 --update")
    if args.write_bodies is not None:
        written = write_request_bodies(args.files, args.write_bodies, args)
        print(f"已寫出 {len(written)} 個請求檔到 {args.write_bodies}")
        return
    if not args.cookie:
        parser.error("送出時需要 --cookie")
    try:
        run(args)
    except (CatalogImportPostError, httpx.HTTPError) as error:
        print(f"匯入停止：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
