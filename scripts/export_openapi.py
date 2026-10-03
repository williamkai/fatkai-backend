"""離線匯出 OpenAPI 規格（不需啟動伺服器、資料庫或 Redis），供前端產生 TypeScript 型別。

- 輸出鍵排序固定，後端沒有 API 異動時重跑不會產生差異。
- 預設寫到 stdout；指定路徑時寫入該檔案。

執行方式：make openapi-export [out=/path/to/openapi.json]
"""

import json
import sys
from pathlib import Path

from app.main import app


def main(argv: list[str]) -> None:
    spec_text = json.dumps(app.openapi(), ensure_ascii=False, sort_keys=True, indent=1)
    if len(argv) > 1:
        Path(argv[1]).write_text(spec_text + "\n", encoding="utf-8")
        return
    sys.stdout.write(spec_text + "\n")


if __name__ == "__main__":
    main(sys.argv)
