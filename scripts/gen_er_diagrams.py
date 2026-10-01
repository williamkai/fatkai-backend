"""從 SQLAlchemy `Base.metadata` 產生 Mermaid ER 圖，輸出到 docs/diagrams/er/。

- 每個 feature 一份：本 feature 的表列出全部欄位，被跨 feature 外鍵指到的表只列主鍵（stub）。
- README.md 另附全專案總覽（僅表名與外鍵關係）。
- 輸出排序固定，重跑不會產生無意義的 git diff。

分析限制（R-130，僅為靜態參考圖，不可直接當 CI gate）：
- 唯一／一對一只依 `col.unique` 判斷，不涵蓋 table-level `UniqueConstraint` 與 partial unique index。
若未來要當 CI gate，需先補唯一 constraint 的反例驗證。

執行方式：make diagrams-er
"""

import re
from collections import defaultdict
from pathlib import Path

from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.dialects import postgresql

import app.models  # noqa: F401  # 匯入即註冊所有 Table 到 Base.metadata
from app.database.base import Base

_OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "diagrams" / "er"
_HEADER = "<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->"
_FEATURE_RE = re.compile(r"^app\.features\.([a-z_]+)\.")
_UNKNOWN_FEATURE = "other"


def _table_features() -> dict[str, str]:
    """由 ORM 類別的所在模組推得每張表所屬 feature；沒有 ORM 類別的表歸入 other。"""
    mapping: dict[str, str] = {}
    for mapper in Base.registry.mappers:
        table = mapper.local_table
        if not isinstance(table, Table):
            continue
        match = _FEATURE_RE.match(mapper.class_.__module__)
        mapping[table.name] = match.group(1) if match else _UNKNOWN_FEATURE
    for name in Base.metadata.tables:
        mapping.setdefault(name, _UNKNOWN_FEATURE)
    return mapping


def _type_name(col: Column) -> str:
    """Mermaid 型別不可含空白與逗號，統一換成底線。"""
    raw = col.type.compile(dialect=postgresql.dialect())
    return re.sub(r"[^A-Za-z0-9_()\[\]-]", "_", raw)


def _attr_line(col: Column) -> str:
    keys: list[str] = []
    if col.primary_key:
        keys.append("PK")
    if col.foreign_keys:
        keys.append("FK")
    if col.unique:
        keys.append("UK")
    key_part = f" {', '.join(keys)}" if keys else ""
    # Mermaid 會把成對的 `~` 當泛型語法解析而失敗，註解中的 `~` 改用全形 `～`
    comment = (col.comment or "").replace('"', "'").replace("\n", " ").replace("~", "～").strip()
    comment_part = f' "{comment}"' if comment else ""
    return f"        {_type_name(col)} {col.name}{key_part}{comment_part}"


def _entity_block(table: Table, *, pk_only: bool) -> list[str]:
    cols = [c for c in table.columns if c.primary_key] if pk_only else list(table.columns)
    return [f"    {table.name} {{", *(_attr_line(c) for c in cols), "    }"]


def _relation_line(table: Table, fk: ForeignKey) -> str:
    """子表外鍵指向父表；可為 NULL 用「零或一」，其餘為「恰好一」，唯一外鍵視為一對一。"""
    col = fk.parent
    parent = fk.column.table.name
    left = "|o" if col.unique else "}o"
    right = "o|" if col.nullable else "||"
    return f'    {table.name} {left}--{right} {parent} : "{col.name}"'


def _relation_lines(tables: list[Table]) -> list[str]:
    lines = [_relation_line(t, fk) for t in tables for fk in sorted(t.foreign_keys, key=lambda f: f.parent.name)]
    return sorted(set(lines))


def _render_feature(feature: str, own: list[Table], features: dict[str, str]) -> str:
    own_names = {t.name for t in own}
    stub_names = sorted(
        {fk.column.table.name for t in own for fk in t.foreign_keys} - own_names,
    )
    body: list[str] = ["erDiagram"]
    for table in own:
        body += _entity_block(table, pk_only=False)
    for name in stub_names:
        body += _entity_block(Base.metadata.tables[name], pk_only=True)
    body += _relation_lines(own)
    stubs = "、".join(f"`{n}`（{features[n]}）" for n in stub_names) or "無"
    return "\n".join(
        [
            _HEADER,
            f"# ER 圖：{feature}",
            "",
            f"- 本 feature 的表：{'、'.join(f'`{t.name}`' for t in own)}",
            f"- 跨 feature 參照（僅列主鍵）：{stubs}",
            "",
            "```mermaid",
            *body,
            "```",
            "",
        ]
    )


def _render_overview(by_feature: dict[str, list[Table]]) -> str:
    all_tables = sorted(Base.metadata.tables.values(), key=lambda t: t.name)
    body = ["erDiagram", *(f"    {t.name}" for t in all_tables), *_relation_lines(all_tables)]
    index = [f"- [{feature}](./{feature}.md)（{len(tables)} 張表）" for feature, tables in by_feature.items()]
    return "\n".join(
        [
            _HEADER,
            "# 全專案 ER 總覽",
            "",
            "只列表名與外鍵關係；欄位細節請看各 feature 頁面。",
            "",
            *index,
            "",
            "```mermaid",
            *body,
            "```",
            "",
        ]
    )


def main() -> None:
    features = _table_features()
    by_feature: dict[str, list[Table]] = defaultdict(list)
    for name in sorted(Base.metadata.tables):
        by_feature[features[name]].append(Base.metadata.tables[name])
    ordered = dict(sorted(by_feature.items()))

    _OUT_DIR.mkdir(parents=True, exist_ok=True)
    for feature, tables in ordered.items():
        (_OUT_DIR / f"{feature}.md").write_text(_render_feature(feature, tables, features), encoding="utf-8")
    (_OUT_DIR / "README.md").write_text(_render_overview(ordered), encoding="utf-8")
    print(f"已產生 {len(ordered)} 個 feature 頁面與總覽 → {_OUT_DIR}")


if __name__ == "__main__":
    main()
