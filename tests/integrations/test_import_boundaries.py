"""所有第三方介接皆不可反向依賴業務、資料庫與 HTTP 層。"""

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_FORBIDDEN = ("app.features", "app.use_cases", "app.database", "app.api")
_ROOT = Path(__file__).resolve().parents[2]


def test_integrations_given_all_modules_will_keep_forbidden_layers_out_of_imports() -> None:
    violations: list[str] = []
    for path in sorted((_ROOT / "app/integrations").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            imports = _import_targets(node, path)
            for target in imports:
                if any(target == prefix or target.startswith(prefix + ".") for prefix in _FORBIDDEN):
                    violations.append(f"{path.relative_to(_ROOT)}:{node.lineno}: {target}")
    assert not violations, "\n".join(violations)


def _import_targets(node: ast.AST, path: Path) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if node.level:
            parts = path.relative_to(_ROOT).parent.parts
            module = ".".join((*parts[: len(parts) - node.level + 1], module)).rstrip(".")
        return [module, *(f"{module}.{alias.name}" for alias in node.names)]
    return []
