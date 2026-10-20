"""食物推薦引擎手動基準腳本（#11）：以記憶體內合成資料量測耗時與展開節點數。

- 不連資料庫、不依賴 .env、不經 HTTP，直接呼叫引擎（與 RecommendFoodUseCase._solve_templates 同一流程）。
- 合成商品以固定 seed 產生，同參數重跑得到相同資料與相同展開節點數（耗時當然會浮動）。
- 本腳本不屬自動測試，也不以時間做斷言；數字僅供人在目標機器上決定暫定常數是否調整。

執行方式：make bench-food-recommendation [args="--foods 400 --repeats 20 --seed 20260101 --json"]
"""

import argparse
import json
import os
import platform
import random
import statistics
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import cast

from app.features.nutrition.constants import (
    RECOMMEND_BAND_PERCENT,
    RECOMMEND_MAX_NODES,
    RECOMMEND_SLOT_CANDIDATE_MAX,
    RECOMMEND_TIMEOUT_SECONDS,
)
from app.features.nutrition.utils.recommendation_engine import (
    Candidate,
    EngineResult,
    NutrientValues,
    RangeBounds,
    RangeValues,
    SearchLimits,
    Truncation,
    build_candidate,
    build_pools,
    recommend_template,
)

CATEGORY_STAPLE = 1
CATEGORY_SIDE = 2
CATEGORY_DRINK = 3
CATEGORY_SNACK = 4
CATEGORY_DESSERT = 5

_BUNDLE_COUNT = 5
_POOL_SIZE = 20
_DEFAULT_FOODS = 400
_DEFAULT_REPEATS = 20
_DEFAULT_SEED = 20260101

_Span = tuple[int, int]
_Bounds = tuple[int | None, int | None]


@dataclass(frozen=True, slots=True)
class CategoryProfile:
    """單一分類的合成資料分布：佔比與各營養素整包值的均勻分布區間（熱量 kcal；其餘 g）。"""

    category_id: int
    weight: int
    calories: _Span
    protein: _Span
    fat: _Span
    carbohydrates: _Span


# 分布取自全家常見品類的大致量級（飯糰／便當、沙拉／蛋類／關東煮、飲料、零食、甜點）
_PROFILES: tuple[CategoryProfile, ...] = (
    CategoryProfile(CATEGORY_STAPLE, 30, (180, 800), (5, 32), (3, 32), (30, 110)),
    CategoryProfile(CATEGORY_SIDE, 25, (30, 320), (2, 26), (1, 22), (1, 32)),
    CategoryProfile(CATEGORY_DRINK, 25, (0, 360), (0, 14), (0, 14), (0, 62)),
    CategoryProfile(CATEGORY_SNACK, 10, (80, 520), (1, 12), (3, 32), (8, 62)),
    CategoryProfile(CATEGORY_DESSERT, 10, (120, 560), (2, 12), (4, 34), (14, 80)),
)
_SERVINGS_CHOICES: tuple[int, ...] = (1, 1, 1, 1, 2, 3)  # 多數商品一包一份，少數多份


@dataclass(frozen=True, slots=True)
class BenchFood:
    """合成商品：分類加上已建立整包營養素的候選。"""

    category_id: int
    candidate: Candidate


@dataclass(frozen=True, slots=True)
class Scenario:
    """量測情境：templates 為各 Template 的各 Slot 分類（None 代表不限分類）。"""

    key: str
    description: str
    templates: tuple[tuple[int | None, ...], ...]
    calories: _Bounds
    protein: _Bounds
    fat: _Bounds
    carbohydrates: _Bounds


@dataclass(frozen=True, slots=True)
class RunSample:
    """單次執行的量測：引擎（含全部 Template）與 Pool 耗時、節點數、截斷原因與搭配數。"""

    engine_ms: float
    pool_ms: float
    nodes: int
    truncations: tuple[str, ...]
    bundles: int


def _scaled(rng: random.Random, span: _Span, places: int, factor: int) -> Decimal:
    """在區間內均勻取值後除以份數，回傳每份值（build_candidate 會乘回整包）。"""
    low, high = span
    return Decimal(str(round(rng.uniform(low, high) / factor, places)))


def _pick_profile(rng: random.Random) -> CategoryProfile:
    return rng.choices(_PROFILES, weights=[p.weight for p in _PROFILES])[0]


def generate_foods(count: int, seed: int) -> list[BenchFood]:
    """產生 count 個擬真商品；food_id 從 1 起連號，相同 count 與 seed 結果完全一致。"""
    rng = random.Random(seed)  # noqa: S311 基準資料非密碼學用途
    foods: list[BenchFood] = []
    for food_id in range(1, count + 1):
        profile = _pick_profile(rng)
        servings = rng.choice(_SERVINGS_CHOICES)
        serving = NutrientValues(
            calories=_scaled(rng, profile.calories, 1, servings),
            protein=_scaled(rng, profile.protein, 2, servings),
            fat=_scaled(rng, profile.fat, 2, servings),
            carbohydrates=_scaled(rng, profile.carbohydrates, 2, servings),
        )
        candidate = build_candidate(food_id, serving, Decimal(servings))
        foods.append(BenchFood(category_id=profile.category_id, candidate=candidate))
    return foods


_MEAL = (CATEGORY_STAPLE, CATEGORY_SIDE, CATEGORY_DRINK)
_TYPICAL: dict[str, _Bounds] = {
    "calories": (500, 800),
    "protein": (25, 45),
    "fat": (10, 30),
    "carbohydrates": (60, 100),
}


def build_scenarios() -> list[Scenario]:
    """五個必測情境；範圍數字是針對合成分布挑的「典型一餐」，人可直接改這裡調整。"""
    return [
        Scenario("typical", "典型：主食／小菜／飲料 3 Slot、四營養素皆設、單 Template", (_MEAL,), **_TYPICAL),
        Scenario(
            "single_slot",
            "單 Slot（主食）、四營養素皆設",
            ((CATEGORY_STAPLE,),),
            (300, 600),
            (10, 30),
            (5, 25),
            (40, 80),
        ),
        Scenario(
            "worst_shape",
            "最壞形狀：3 個 Template 各 3 Slot（含不限分類 Slot）、典型範圍",
            (_MEAL, (CATEGORY_STAPLE, CATEGORY_SNACK, CATEGORY_DRINK), (None, None, None)),
            **_TYPICAL,
        ),
        Scenario(
            "tight",
            "範圍很緊：每個營養素區間只有一格，幾乎無解",
            (_MEAL,),
            (600, 610),
            (30, 31),
            (20, 21),
            (70, 71),
        ),
        Scenario(
            "loose",
            "範圍很鬆：只設熱量寬區間，解極多",
            (_MEAL,),
            (200, 1500),
            (None, None),
            (None, None),
            (None, None),
        ),
    ]


def _bounds(pair: _Bounds) -> RangeBounds:
    low, high = pair
    return RangeBounds(None if low is None else Decimal(low), None if high is None else Decimal(high))


def _ranges(scenario: Scenario) -> RangeValues:
    return RangeValues(
        calories=_bounds(scenario.calories),
        protein=_bounds(scenario.protein),
        fat=_bounds(scenario.fat),
        carbohydrates=_bounds(scenario.carbohydrates),
    )


def _build_templates(scenario: Scenario, foods: list[BenchFood]) -> list[list[list[Candidate]]]:
    """依 Slot 分類從共用候選分配（與 Use Case 的 _slot_candidates 相同語意）。"""
    return [
        [[f.candidate for f in foods if category is None or f.category_id == category] for category in slots]
        for slots in scenario.templates
    ]


def _truncation_names(results: list[EngineResult]) -> tuple[str, ...]:
    return tuple(r.truncation.value for r in results if r.truncation is not None)


def run_once(
    templates: list[list[list[Candidate]]], ranges: RangeValues, seed: int, max_nodes: int, timeout: float
) -> RunSample:
    """依 Use Case 流程執行一次：共用單一 deadline，依序跑各 Template，最後抽 Pool。"""
    start = time.perf_counter()
    limits = SearchLimits(max_nodes=max_nodes, deadline=time.monotonic() + timeout)
    results = [
        recommend_template(slots, ranges, _BUNDLE_COUNT, seed + index, limits=limits)
        for index, slots in enumerate(templates)
    ]
    engine_done = time.perf_counter()
    pool = build_pools(templates, ranges, _POOL_SIZE, seed, limits)
    pool_done = time.perf_counter()
    truncations = _truncation_names(results)
    if pool.truncation is Truncation.TIMEOUT:
        truncations = (*truncations, f"pool_{Truncation.TIMEOUT.value}")
    return RunSample(
        engine_ms=(engine_done - start) * 1000,
        pool_ms=(pool_done - engine_done) * 1000,
        nodes=sum(r.nodes_expanded for r in results),
        truncations=truncations,
        bundles=sum(len(r.bundles) for r in results),
    )


def measure(scenario: Scenario, foods: list[BenchFood], args: argparse.Namespace) -> dict[str, object]:
    """同一情境跑 repeats 次（引擎 seed 逐次遞增，涵蓋不同的 Slot 抽樣），彙整成一列結果。"""
    templates = _build_templates(scenario, foods)
    ranges = _ranges(scenario)
    samples = [run_once(templates, ranges, args.seed + i, args.max_nodes, args.timeout) for i in range(args.repeats)]
    engine = [s.engine_ms for s in samples]
    truncated = [s for s in samples if s.truncations]
    reasons = sorted({reason for s in truncated for reason in s.truncations})
    return {
        "scenario": scenario.key,
        "description": scenario.description,
        "slot_candidates": [[len(slot) for slot in template] for template in templates],
        "engine_ms_median": statistics.median(engine),
        "engine_ms_max": max(engine),
        "pool_ms_median": statistics.median(s.pool_ms for s in samples),
        "nodes_median": statistics.median(s.nodes for s in samples),
        "nodes_max": max(s.nodes for s in samples),
        "truncated_runs": len(truncated),
        "truncation_reasons": reasons,
        "bundles_median": statistics.median(s.bundles for s in samples),
    }


def cpu_model() -> str:
    """Linux 讀 /proc/cpuinfo 的型號；其他平台退回 platform.processor()。"""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or "unknown"


def environment_info(args: argparse.Namespace) -> dict[str, object]:
    """目前生效的常數與執行環境（--max-nodes／--timeout 覆寫後會反映在這裡）。"""
    return {
        "python": sys.version.split()[0],
        "cpu": cpu_model(),
        "cpu_count": os.cpu_count(),
        "foods": args.foods,
        "repeats": args.repeats,
        "seed": args.seed,
        "RECOMMEND_MAX_NODES": args.max_nodes,
        "RECOMMEND_TIMEOUT_SECONDS": args.timeout,
        "RECOMMEND_SLOT_CANDIDATE_MAX": RECOMMEND_SLOT_CANDIDATE_MAX,
        "RECOMMEND_BAND_PERCENT": RECOMMEND_BAND_PERCENT,
    }


_COLUMNS: tuple[tuple[str, str], ...] = (
    ("情境", "scenario"),
    ("耗時中位ms", "engine_ms_median"),
    ("耗時最大ms", "engine_ms_max"),
    ("節點中位", "nodes_median"),
    ("節點最大", "nodes_max"),
    ("截斷次數", "truncated"),
    ("搭配數中位", "bundles_median"),
    ("Pool中位ms", "pool_ms_median"),
)


def _cell(row: dict[str, object], key: str, repeats: int) -> str:
    if key == "truncated":
        reasons = "/".join(str(r) for r in cast(list[str], row["truncation_reasons"]))
        suffix = f" ({reasons})" if reasons else ""
        return f"{row['truncated_runs']}/{repeats}{suffix}"
    value = row[key]
    return f"{value:.1f}" if isinstance(value, float) else str(value)


def render_text(info: dict[str, object], rows: list[dict[str, object]]) -> str:
    """純文字輸出：環境與常數、結果表格、各情境說明與 Slot 候選數。"""
    lines = ["== 環境與常數 =="]
    lines.extend(f"{key}: {value}" for key, value in info.items())
    cells = [[_cell(row, key, int(str(info["repeats"]))) for _, key in _COLUMNS] for row in rows]
    header = [name for name, _ in _COLUMNS]
    widths = [max(len(header[i]), *(len(line[i]) for line in cells)) for i in range(len(header))]
    lines += ["", "== 結果 =="]
    for line in (header, *cells):
        lines.append(" | ".join(text.ljust(widths[i]) for i, text in enumerate(line)))
    lines += ["", "== 情境說明（Slot 候選數為抽樣上限前） =="]
    lines.extend(f"{row['scenario']}: {row['description']}；Slot 候選數 {row['slot_candidates']}" for row in rows)
    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="食物推薦引擎基準腳本（合成資料、記憶體內）")
    parser.add_argument("--foods", type=int, default=_DEFAULT_FOODS, help="合成商品數（預設 400）")
    parser.add_argument("--repeats", type=int, default=_DEFAULT_REPEATS, help="每個情境重複次數（預設 20）")
    parser.add_argument("--seed", type=int, default=_DEFAULT_SEED, help="資料與引擎起始 seed")
    parser.add_argument("--max-nodes", type=int, default=RECOMMEND_MAX_NODES, help="覆寫節點數上限（預設取常數）")
    parser.add_argument("--timeout", type=float, default=float(RECOMMEND_TIMEOUT_SECONDS), help="覆寫逾時秒數")
    parser.add_argument("--json", action="store_true", help="輸出 JSON 而非文字表格")
    args = parser.parse_args(argv)
    if args.foods < 1 or args.repeats < 1:
        parser.error("--foods 與 --repeats 必須 >= 1")
    return args


def main(argv: list[str]) -> None:
    args = parse_args(argv)
    foods = generate_foods(args.foods, args.seed)
    rows = [measure(scenario, foods, args) for scenario in build_scenarios()]
    info = environment_info(args)
    if args.json:
        sys.stdout.write(json.dumps({"environment": info, "results": rows}, ensure_ascii=False, indent=1) + "\n")
        return
    sys.stdout.write(render_text(info, rows) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
