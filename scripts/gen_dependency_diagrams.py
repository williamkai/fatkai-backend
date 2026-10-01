"""分析 app/ 的 import 關係，產生 Mermaid 依賴圖並檢查 AGENTS.md 的分層規則。

輸出到 docs/diagrams/dependencies/README.md。只用標準庫的 `ast`，不需要額外套件。
輸出排序固定，重跑不會產生無意義的 git diff。

分析限制（R-130，僅為靜態參考圖，不可直接當 CI gate）：
- 不展開 package re-export：`from pkg import X` 只記到 `pkg`，不追到實際定義模組。
- `if TYPE_CHECKING:` 的 `else` 分支也沿用型別專用標記，可能把執行期 import 誤標為型別 import。
若未來要當 CI gate，需先補 re-export、TYPE_CHECKING if-else 的反例驗證。

執行方式：make diagrams-deps
"""

import ast
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

_ROOT = Path(__file__).resolve().parent.parent
_APP_DIR = _ROOT / "app"
_OUT_FILE = _ROOT / "docs" / "diagrams" / "dependencies" / "README.md"
_HEADER = "<!-- 此檔由 scripts/gen_dependency_diagrams.py 產生，請勿手動修改；重跑：make diagrams-deps -->"

_FEATURE_LAYERS = frozenset({"models", "repositories", "services", "schemas", "use_cases"})
_INFRA_FEATURE = "file"
_KERNEL_FEATURE = "user"
_VIOLATION = "違規"
_REVIEW = "待檢視"
_EXPECTED = "組裝層（預期）"
_LEVEL_ORDER = {_VIOLATION: 0, _REVIEW: 1, _EXPECTED: 2}
# 負責把應用程式接起來的檔案：依賴業務層是職責所在，僅列出、不計為待檢視
_COMPOSITION_ROOTS = ("app/core/factory.py", "app/core/bootstrap.py", "app/core/setup/")


@dataclass(frozen=True)
class Node:
    """模組的分類：範圍（scope）、所屬 feature、層（layer）。"""

    scope: str
    feature: str | None
    layer: str

    @property
    def category(self) -> str:
        if self.scope == "feature":
            return f"features.{self.layer}"
        return self.layer if self.scope == "api" else self.scope


@dataclass(frozen=True)
class Edge:
    src_module: str
    src_file: str
    line: int
    dst_module: str
    type_checking: bool


@dataclass(frozen=True)
class Finding:
    rule: str
    level: str
    edge: Edge


def classify(module: str) -> Node | None:
    """依模組路徑分類；不在 app 內或無法歸類回傳 None。"""
    parts = module.split(".")
    if parts[0] != "app" or len(parts) < 2:
        return None
    head = parts[1]
    if head == "features" and len(parts) >= 3:
        layer = parts[3] if len(parts) > 3 and parts[3] in _FEATURE_LAYERS else "other"
        return Node("feature", parts[2], layer)
    if head == "api":
        return Node("api", None, _api_layer(parts))
    if head == "use_cases":
        return Node("root_use_cases", None, "use_cases")
    return Node(head, None, head)


def _api_layer(parts: list[str]) -> str:
    if "endpoints" in parts:
        return "endpoints"
    if "docs" in parts:
        return "docs"
    if "guards" in parts:
        return "guards"
    if "providers" in parts:
        return "providers"
    return "api_other"


def _module_name(path: Path) -> tuple[str, bool]:
    rel = path.relative_to(_ROOT).with_suffix("")
    parts = list(rel.parts)
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts.pop()
    return ".".join(parts), is_pkg


def _resolve(node: ast.ImportFrom, module: str, is_pkg: bool) -> str | None:
    """把 from-import 還原成絕對模組名（處理相對匯入）。"""
    if node.level == 0:
        return node.module
    base = module.split(".")
    if not is_pkg:
        base = base[:-1]
    base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
    return ".".join([*base, *([node.module] if node.module else [])])


def _is_type_checking(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _collect(tree: ast.AST, module: str, is_pkg: bool, rel: str, in_tc: bool = False) -> list[Edge]:
    edges: list[Edge] = []
    for child in ast.iter_child_nodes(tree):
        if isinstance(child, ast.Import):
            edges += [Edge(module, rel, child.lineno, a.name, in_tc) for a in child.names]
        elif isinstance(child, ast.ImportFrom):
            target = _resolve(child, module, is_pkg)
            if target:
                edges.append(Edge(module, rel, child.lineno, target, in_tc))
        else:
            tc = in_tc or (isinstance(child, ast.If) and _is_type_checking(child.test))
            edges += _collect(child, module, is_pkg, rel, tc)
    return edges


def _scan() -> tuple[list[Edge], list[tuple[str, int]]]:
    """回傳所有 app 內部 import，以及 Repository 內的 .commit() 呼叫位置。"""
    edges: list[Edge] = []
    commits: list[tuple[str, int]] = []
    for path in sorted(_APP_DIR.rglob("*.py")):
        module, is_pkg = _module_name(path)
        rel = path.relative_to(_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        edges += [e for e in _collect(tree, module, is_pkg, rel) if e.dst_module.split(".")[0] == "app"]
        if "/repositories/" in rel:
            commits += [(rel, n.lineno) for n in ast.walk(tree) if _is_commit_call(n)]
    return edges, commits


def _is_commit_call(node: ast.AST) -> TypeGuard[ast.Call]:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "commit"


# ─────────────────────────────────────────────────────────────────────────────
# 規則檢查
# ─────────────────────────────────────────────────────────────────────────────

_DATA_LAYERS = frozenset({"services", "repositories", "models"})


_CROSS_LAYER_RULES: dict[str, tuple[str, str]] = {
    "services": ("Service 不得依賴其他 feature 的 Service／Repository／Model", _VIOLATION),
    "repositories": ("Repository 跨 feature 引用（僅 JOIN 無可避免時允許）", _REVIEW),
    "use_cases": ("feature 內 Use Case 跨 feature 協調（應放 app/use_cases/）", _REVIEW),
}
_INFRA_RULE = ("Infrastructure Feature 不應依賴業務 feature", _REVIEW)
_MODEL_RULE = "Model 跨 feature 引用應放在 TYPE_CHECKING 內"


def _cross_feature_exempt(s: Node, d: Node) -> bool:
    """AGENTS.md 明文允許的跨 feature 依賴：auth→user、Service→file 的 Service。"""
    if s.feature == "auth" and d.feature == _KERNEL_FEATURE:
        return True
    return d.feature == _INFRA_FEATURE and s.layer == "services" and d.layer == "services"


def _cross_feature(e: Edge, s: Node, d: Node) -> Finding | None:
    """跨 feature 的依賴：對照 AGENTS.md 的 Feature Boundaries。"""
    if s.scope != "feature" or d.scope != "feature" or s.feature == d.feature:
        return None
    if _cross_feature_exempt(s, d):
        return None
    if s.layer == "models":
        flagged = d.layer == "models" and not e.type_checking
        return Finding(_MODEL_RULE, _REVIEW, e) if flagged else None
    rule = _INFRA_RULE if s.feature == _INFRA_FEATURE else _CROSS_LAYER_RULES.get(s.layer)
    if rule is None or d.layer not in _DATA_LAYERS:
        return None
    return Finding(rule[0], rule[1], e)


def _inversion(e: Edge, s: Node, d: Node) -> Finding | None:
    """下層不得依賴上層。"""
    if d.scope == "api" and s.scope in {"feature", "root_use_cases", "shared", "database", "utils"}:
        return Finding("業務層／基礎層不得依賴 app/api", _VIOLATION, e)
    if s.scope == "feature" and d.scope == "root_use_cases":
        return Finding("feature 不得依賴 app/use_cases（跨 feature 協調層）", _VIOLATION, e)
    if s.scope == "feature" and s.layer == "repositories" and d.scope == "feature" and d.layer == "services":
        return Finding("Repository 不得依賴 Service", _VIOLATION, e)
    if s.scope == "shared" and (d.scope in {"feature", "root_use_cases"}):
        return Finding("shared 只放純工具，不得依賴業務層", _VIOLATION, e)
    if s.category == "endpoints" and d.category == "features.repositories":
        return Finding("Endpoint 直接依賴 Repository（應經 Service／Use Case）", _REVIEW, e)
    return None


def _core_inversion(e: Edge, s: Node, d: Node) -> Finding | None:
    """core 是基礎層，不應依賴業務層；組裝層（factory／bootstrap／setup）例外但仍列出。"""
    if s.scope != "core" or d.scope not in {"feature", "root_use_cases", "api"}:
        return None
    if e.src_file.startswith(_COMPOSITION_ROOTS):
        return Finding("core 組裝層依賴業務層（負責接線，預期內）", _EXPECTED, e)
    return Finding("core 依賴業務層（應改由組裝層注入，避免基礎層反向依賴）", _REVIEW, e)


def _check(edges: list[Edge]) -> list[Finding]:
    findings: list[Finding] = []
    for e in edges:
        s, d = classify(e.src_module), classify(e.dst_module)
        if s is None or d is None:
            continue
        for rule in (_cross_feature, _inversion, _core_inversion):
            if (f := rule(e, s, d)) is not None:
                findings.append(f)
    return findings


# ─────────────────────────────────────────────────────────────────────────────
# Mermaid 輸出
# ─────────────────────────────────────────────────────────────────────────────

_LAYER_LABELS = {
    "endpoints": "Endpoint",
    "docs": "OpenAPI docs",
    "guards": "guards",
    "providers": "providers",
    "root_use_cases": "app/use_cases",
    "features.use_cases": "feature Use Case",
    "features.services": "Service",
    "features.repositories": "Repository",
    "features.models": "Model",
    "features.schemas": "Schema",
    "features.other": "feature 其他",
    "core": "core",
    "database": "database",
    "shared": "shared",
    "utils": "utils",
    "models": "app/models 匯聚",
    "api_other": "api 其他",
}


def _node_id(category: str) -> str:
    return "n_" + category.replace(".", "_")


def _layer_graph(edges: list[Edge], categories: frozenset[str]) -> list[str]:
    counts: Counter[tuple[str, str]] = Counter()
    for e in edges:
        s, d = classify(e.src_module), classify(e.dst_module)
        if s and d and s.category != d.category and {s.category, d.category} <= categories:
            counts[(s.category, d.category)] += 1
    used = sorted({c for pair in counts for c in pair})
    lines = ["flowchart TB", *(f'    {_node_id(c)}["{_LAYER_LABELS.get(c, c)}"]' for c in used)]
    lines += [f"    {_node_id(a)} -->|{n}| {_node_id(b)}" for (a, b), n in sorted(counts.items())]
    return lines


def _feature_graph(edges: list[Edge]) -> tuple[list[str], list[tuple[str, str, int, int]]]:
    runtime: Counter[tuple[str, str]] = Counter()
    typing_only: Counter[tuple[str, str]] = Counter()
    for e in edges:
        s, d = classify(e.src_module), classify(e.dst_module)
        if s and d and s.scope == d.scope == "feature" and s.feature != d.feature:
            key = (s.feature or "", d.feature or "")
            (typing_only if e.type_checking else runtime)[key] += 1
    keys = sorted(set(runtime) | set(typing_only))
    names = sorted({n for pair in keys for n in pair})
    lines = ["flowchart LR", *(f"    {n}" for n in names)]
    for a, b in keys:
        lines.append(
            f"    {a} -->|{runtime[(a, b)]}| {b}" if runtime[(a, b)] else f"    {a} -.->|{typing_only[(a, b)]}| {b}"
        )
    return lines, [(a, b, runtime[(a, b)], typing_only[(a, b)]) for a, b in keys]


def _findings_section(findings: list[Finding], commits: list[tuple[str, int]]) -> list[str]:
    grouped: dict[tuple[str, str], list[Edge]] = defaultdict(list)
    for f in findings:
        grouped[(f.level, f.rule)].append(f.edge)
    lines = [
        "## 規則檢查結果",
        "",
        "等級：**違規**＝明確抵觸 `AGENTS.md`；**待檢視**＝可能合理，需人工判斷；"
        "**組裝層（預期）**＝`core/factory.py`、`core/bootstrap.py`、`core/setup/` 負責接線，"
        "依賴業務層屬預期，只列出不計入待檢視。",
        "",
    ]
    if commits:
        lines += ["### 違規：Repository 不得 commit", "", *(f"- `{p}:{n}`" for p, n in commits), ""]
    else:
        lines += ["- ✅ Repository 內沒有 `.commit()` 呼叫", ""]
    for (level, rule), es in sorted(grouped.items(), key=lambda kv: (_LEVEL_ORDER[kv[0][0]], kv[0][1])):
        lines += [f"### {level}：{rule}（{len(es)} 處）", ""]
        lines += [
            f"- `{e.src_file}:{e.line}` → `{e.dst_module}`" for e in sorted(es, key=lambda x: (x.src_file, x.line))
        ]
        lines.append("")
    if not grouped:
        lines.append("- ✅ 沒有發現分層依賴違規")
    return lines


def render(edges: list[Edge], commits: list[tuple[str, int]]) -> str:
    business = frozenset(_LAYER_LABELS) - {"core", "database", "shared", "utils", "models", "docs", "api_other"}
    feature_lines, matrix = _feature_graph(edges)
    table = [f"| {a} | {b} | {r} | {t} |" for a, b, r, t in matrix]
    body = [
        _HEADER,
        "# 第 3 層：依賴關係圖與規則檢查",
        "",
        "由 `ast` 分析 `app/` 內所有 import 產生。線上的數字是 import 語句數量，不是呼叫次數。",
        "",
        "## 1. 業務分層之間的依賴",
        "",
        "不含 core／database／shared／utils／docs，只看業務分層。",
        "",
        "```mermaid",
        *_layer_graph(edges, business),
        "```",
        "",
        "## 2. Feature 之間的依賴",
        "",
        "實線是執行期 import，虛線是只在 `TYPE_CHECKING` 內的型別引用。",
        "",
        "```mermaid",
        *feature_lines,
        "```",
        "",
        "| 來源 feature | 目標 feature | 執行期 import | 僅型別（TYPE_CHECKING） |",
        "|---|---|---|---|",
        *table,
        "",
        *_findings_section(_check(edges), commits),
    ]
    return "\n".join(body) + "\n"


def main() -> None:
    edges, commits = _scan()
    _OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    _OUT_FILE.write_text(render(edges, commits), encoding="utf-8")
    print(f"已分析 {len(edges)} 條 import → {_OUT_FILE}")


if __name__ == "__main__":
    main()
