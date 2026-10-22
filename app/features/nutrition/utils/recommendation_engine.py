"""食物推薦引擎：純函式，無 DB、無 async。

單 Slot 流程：整包營養素 → 範圍過濾 → 評分 → 候選帶 → 以 seed 在帶內抽樣。
多 Slot 流程：Slot 候選正規排序與上限抽樣 → 求解器（BundleSolver）窮舉可行組合
→ 評分 → 候選帶 → 抽樣（食物重複使用有上限）。
所有營養素數值走 Decimal 路徑；亂數只來自本次呼叫專屬的 `random.Random(seed)`。
"""

import hashlib
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from app.features.nutrition.constants import (
    PLACES_CALORIES,
    PLACES_MACROS,
    RECOMMEND_BAND_PERCENT,
    RECOMMEND_MAX_FOOD_USES,
    RECOMMEND_PROTEIN_WEIGHT,
    RECOMMEND_SLOT_CANDIDATE_MAX,
)
from app.shared.numeric import decimal_round, to_decimal

_ZERO = Decimal("0")
_TWO = Decimal("2")
_EMPTY_WARNING = "沒有任何食物的整包營養素同時落在所有營養素範圍內，請放寬範圍"
_EMPTY_COMBO_WARNING = "沒有任何搭配的整包營養素加總同時落在所有營養素範圍內，請放寬範圍或調整 Slot 篩選"


class Truncation(StrEnum):
    """搜尋被截斷的原因。"""

    NODE_LIMIT = "node_limit"
    TIMEOUT = "timeout"


_TRUNCATION_REASON: dict[Truncation, str] = {
    Truncation.NODE_LIMIT: "已達展開節點數上限",
    Truncation.TIMEOUT: "運算逾時",
}


@dataclass(frozen=True, slots=True)
class SearchLimits:
    """求解保險：節點數上限（確定性）與協作式 deadline（clock() 讀數，預設 time.monotonic）。

    deadline 為 None 代表不設逾時；時鐘可注入，測試不必比真實時間。
    """

    max_nodes: int
    deadline: float | None = None
    clock: Callable[[], float] = time.monotonic


@dataclass(frozen=True, slots=True)
class NutrientValues:
    """四種營養素數值（熱量 kcal；蛋白質、脂肪、碳水 g）。"""

    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbohydrates: Decimal


@dataclass(frozen=True, slots=True)
class RangeBounds:
    """單一營養素的範圍；None 代表該側不設限。"""

    minimum: Decimal | None = None
    maximum: Decimal | None = None


@dataclass(frozen=True, slots=True)
class RangeValues:
    """四種營養素的範圍。"""

    calories: RangeBounds = RangeBounds()
    protein: RangeBounds = RangeBounds()
    fat: RangeBounds = RangeBounds()
    carbohydrates: RangeBounds = RangeBounds()


@dataclass(frozen=True, slots=True)
class Candidate:
    """推薦候選：整包營養素只在建立時算一次，過濾、評分、食物卡、totals 共用。

    quantity 為購買包數（Purchase Quantity）；package 是 quantity 包的加總，total_servings 仍是單包份數。
    """

    food_id: int
    serving: NutrientValues
    total_servings: Decimal
    package: NutrientValues
    quantity: int = 1


@dataclass(frozen=True, slots=True)
class EngineResult:
    """引擎結果：bundles 每個元素是依 Slot 順序的 food_id。

    nodes_expanded 為多 Slot 求解的展開節點數（單 Slot 為 0）；truncation 非 None 代表搜尋被截斷，
    bundles 只來自截斷前已找到的可行組合（仍滿足全部硬性範圍，但可能不夠多）。
    quantities 與 bundles 逐項對應，是各食物的購買包數；bundles 為空時也為空。
    """

    bundles: tuple[tuple[int, ...], ...]
    warnings: tuple[str, ...]
    nodes_expanded: int = 0
    truncation: Truncation | None = None
    quantities: tuple[tuple[int, ...], ...] = ()


@dataclass(frozen=True, slots=True)
class SolverOutcome:
    """求解器輸出：可行組合（依 Slot 順序，被截斷時只含已找到者）、展開節點數與截斷原因。"""

    combos: tuple[tuple[Candidate, ...], ...]
    nodes_expanded: int
    truncation: Truncation | None = None


@dataclass(frozen=True, slots=True)
class PoolOutcome:
    """Pool 結果：(template_index, slot_index) → food_id（依 food_id 排序）。

    逾時時只含已完成的 Slot 群組，truncation 標記 TIMEOUT 並附提示。
    """

    pools: dict[tuple[int, int], tuple[int, ...]]
    warnings: tuple[str, ...] = ()
    truncation: Truncation | None = None


class BundleSolver(Protocol):
    """求解介面：給定各 Slot 的候選與範圍，列出所有落在範圍內、組內食物不重複的組合。"""

    def enumerate_feasible(
        self, slots: Sequence[Sequence[Candidate]], ranges: RangeValues, limits: SearchLimits | None = None
    ) -> SolverOutcome: ...


def build_candidate(food_id: int, serving: NutrientValues, total_servings: Decimal, quantity: int = 1) -> Candidate:
    """每份營養素乘以（包裝總份數 × 購買包數），熱量取 1 位、三大營養素取 2 位（ROUND_HALF_UP）。"""
    servings = to_decimal(total_servings)
    purchased = servings * quantity
    package = NutrientValues(
        calories=decimal_round(to_decimal(serving.calories) * purchased, PLACES_CALORIES),
        protein=decimal_round(to_decimal(serving.protein) * purchased, PLACES_MACROS),
        fat=decimal_round(to_decimal(serving.fat) * purchased, PLACES_MACROS),
        carbohydrates=decimal_round(to_decimal(serving.carbohydrates) * purchased, PLACES_MACROS),
    )
    return Candidate(food_id=food_id, serving=serving, total_servings=servings, package=package, quantity=quantity)


def expand_quantities(candidates: Sequence[Candidate], max_quantity: int) -> list[Candidate]:
    """每個候選展開成購買 1～max_quantity 包的變體，依 (food_id, quantity) 排序；max_quantity 為 1 時原樣回傳。"""
    base = [c for c in candidates if c.quantity == 1]
    expanded = [
        build_candidate(c.food_id, c.serving, c.total_servings, quantity)
        for c in base
        for quantity in range(1, max_quantity + 1)
    ]
    return sorted(expanded, key=lambda c: (c.food_id, c.quantity))


def sum_package(candidates: Sequence[Candidate]) -> NutrientValues:
    """加總多個候選的整包營養素（單 Slot 時等於該候選的 package）。"""
    return NutrientValues(
        calories=decimal_round(sum((c.package.calories for c in candidates), _ZERO), PLACES_CALORIES),
        protein=decimal_round(sum((c.package.protein for c in candidates), _ZERO), PLACES_MACROS),
        fat=decimal_round(sum((c.package.fat for c in candidates), _ZERO), PLACES_MACROS),
        carbohydrates=decimal_round(sum((c.package.carbohydrates for c in candidates), _ZERO), PLACES_MACROS),
    )


def recommend_single_slot(
    candidates: Sequence[Candidate], ranges: RangeValues, bundle_count: int, seed: int
) -> EngineResult:
    """單 Slot 推薦：每個 Bundle 一個食物，且 Bundle 互不相同（每個食物至多出現一次）。

    候選含多包變體時，同一食物只留第一個（最少包數）達標者。
    """
    qualified = list(
        {
            c.food_id: c  # 包數由大到小排序，同食物後寫入者（最少包數）覆蓋前者
            for c in sorted(
                (c for c in candidates if _within_ranges(c.package, ranges)),
                key=lambda c: (c.food_id, -c.quantity),
            )
        }.values()
    )
    if not qualified:
        return EngineResult(bundles=(), warnings=(_EMPTY_WARNING,))
    band = sorted(qualified, key=lambda c: (_score(c.package, ranges), _tiebreak(seed, (c.food_id,)), c.food_id))[
        : _band_width(len(qualified))
    ]
    picked = random.Random(seed).sample(band, min(bundle_count, len(band)))  # noqa: S311 推薦抽樣非密碼學用途
    warnings: tuple[str, ...] = ()
    if len(picked) < bundle_count:
        warnings = (f"符合條件的候選帶只有 {len(band)} 個食物，僅回傳 {len(picked)} 組搭配（要求 {bundle_count} 組）",)
    return EngineResult(
        bundles=tuple((c.food_id,) for c in picked),
        warnings=warnings,
        quantities=tuple((c.quantity,) for c in picked),
    )


class PruningBundleSolver:
    """窮舉加剪枝：逐 Slot 展開，累計值超過任一 max 或剩餘 Slot 已湊不到 min 就不再展開該分支。

    節點 = 在某一層放入一個候選（含隨即被剪掉者）；nodes_expanded 是確定性的，供測試斷言剪枝有生效。
    """

    def enumerate_feasible(
        self, slots: Sequence[Sequence[Candidate]], ranges: RangeValues, limits: SearchLimits | None = None
    ) -> SolverOutcome:
        search = _Search(slots, ranges, limits)
        search.walk(0, (), _ZERO_VECTOR)
        return SolverOutcome(combos=tuple(search.combos), nodes_expanded=search.nodes, truncation=search.truncation)


def recommend_template(  # noqa: PLR0913 solver、limits 與 max_quantity 皆為可注入的選用參數
    slots: Sequence[Sequence[Candidate]],
    ranges: RangeValues,
    bundle_count: int,
    seed: int,
    solver: BundleSolver | None = None,
    limits: SearchLimits | None = None,
    max_quantity: int = 1,
) -> EngineResult:
    """備援式購買包數：先只用 1 包跑；結果不足 bundle_count 且未被截斷時，
    才把每個候選展開成 1～max_quantity 包的變體重跑（超集，原本的 1 包組合仍在內），並以第二次的結果為準。
    """
    result = _recommend_once(slots, ranges, bundle_count, seed, solver, limits)
    if max_quantity <= 1 or result.truncation is not None or len(result.bundles) >= bundle_count:
        return result
    expanded = [expand_quantities(candidates, max_quantity) for candidates in slots]
    retried = _recommend_once(expanded, ranges, bundle_count, seed, solver, limits)
    # 重跑逾時而什麼都沒產出時，保留第一次已找到的結果
    return retried if retried.bundles or not result.bundles else result


def _recommend_once(  # noqa: PLR0913 solver 與 limits 皆為可注入的選用參數
    slots: Sequence[Sequence[Candidate]],
    ranges: RangeValues,
    bundle_count: int,
    seed: int,
    solver: BundleSolver | None = None,
    limits: SearchLimits | None = None,
) -> EngineResult:
    """單一 Template 的推薦：slots 為各 Slot 已篩選的候選。單 Slot 沿用既有路徑，不套用 Slot 候選上限。

    牆鐘 deadline 涵蓋整段引擎：進入時、每個 Slot 準備前、窮舉中（逐節點）、窮舉結束後都會檢查。
    逾時一律標記 Truncation.TIMEOUT 並只回傳「已完成且嚴格滿足範圍」的結果。
    被截斷時只就已找到的可行組合建帶（組合必然滿足全部範圍），評分與候選帶規則不變。
    """
    if _expired(limits):
        return timeout_result()
    if len(slots) == 1:
        return recommend_single_slot(slots[0], ranges, bundle_count, seed)
    rng = random.Random(seed)  # noqa: S311 推薦抽樣非密碼學用途
    prepared: list[list[Candidate]] = []
    warnings: list[str] = []
    for index, candidates in enumerate(slots):
        if index > 0 and _expired(limits):
            return timeout_result(tuple(warnings))
        kept, sampled_from = _prepare_slot(candidates, ranges, rng)
        prepared.append(kept)
        if sampled_from:
            warnings.append(
                f"第 {index + 1} 個 Slot 有 {sampled_from} 個候選，"
                f"超過上限 {RECOMMEND_SLOT_CANDIDATE_MAX}，已以 seed 抽樣縮小"
            )
    outcome = (solver or PruningBundleSolver()).enumerate_feasible(prepared, ranges, limits)
    # 窮舉結束後若 deadline 已過，仍標記逾時。評分／排序的工作量受節點數上限約束（組合數 <= max_nodes）
    # 且是把「已找到的組合」收尾所必需，故不中途中止，只在階段邊界檢查。
    truncation = outcome.truncation or (Truncation.TIMEOUT if _expired(limits) else None)
    if truncation is not None:
        warnings.append(_truncation_warning(truncation, len(outcome.combos)))
    if not outcome.combos:
        if truncation is None:
            warnings.append(_EMPTY_COMBO_WARNING)
        return EngineResult((), tuple(warnings), outcome.nodes_expanded, truncation)
    picked = _rank_and_pick(outcome.combos, ranges, bundle_count, (seed, rng), warnings)
    return EngineResult(
        bundles=tuple(tuple(c.food_id for c in combo) for combo in picked),
        warnings=tuple(warnings),
        nodes_expanded=outcome.nodes_expanded,
        truncation=truncation,
        quantities=tuple(tuple(c.quantity for c in combo) for combo in picked),
    )


def build_pools(
    templates: Sequence[Sequence[Sequence[Candidate]]],
    ranges: RangeValues,
    pool_size: int,
    seed: int,
    limits: SearchLimits | None = None,
) -> PoolOutcome:
    """每個 (Template, Slot) 各抽一個 Pool：剔除單品就超過任一 max 者、依 food_id 正規排序，再以 seed 抽樣。

    每組用自己的 `random.Random`（種子含 Template 與 Slot 序號），與 Bundle 的亂數序列互不干擾，
    因此有無 Pool、pool_size 多大都不會改變 Bundle。不套用 Slot 候選上限（那是窮舉專用）。
    deadline 與 Bundle 共用：每組抽取前檢查，逾時即停並只回傳已完成的群組。
    """
    pools: dict[tuple[int, int], tuple[int, ...]] = {}
    total = sum(len(slots) for slots in templates)
    for template_index, slots in enumerate(templates):
        for slot_index, candidates in enumerate(slots):
            if _expired(limits):
                warning = f"候選池抽取逾時，僅回傳前 {len(pools)} 個 Slot 的候選池（共 {total} 個），可縮小篩選後重試"
                return PoolOutcome(pools, (warning,), Truncation.TIMEOUT)
            fits = sorted((c for c in candidates if _within_maximums(c.package, ranges)), key=lambda c: c.food_id)
            rng = random.Random(f"pool:{seed}:{template_index}:{slot_index}")  # noqa: S311 推薦抽樣非密碼學用途
            picked = rng.sample(fits, min(pool_size, len(fits)))
            pools[(template_index, slot_index)] = tuple(sorted(c.food_id for c in picked))
    return PoolOutcome(pools)


def timeout_result(warnings: tuple[str, ...] = ()) -> EngineResult:
    """deadline 已過、尚未產出任何搭配時的結果：空 bundles 加逾時截斷提示。"""
    return EngineResult((), (*warnings, _truncation_warning(Truncation.TIMEOUT, 0)), 0, Truncation.TIMEOUT)


def _expired(limits: SearchLimits | None) -> bool:
    return limits is not None and limits.deadline is not None and limits.clock() >= limits.deadline


def _rank_and_pick(
    combos: Sequence[tuple[Candidate, ...]],
    ranges: RangeValues,
    bundle_count: int,
    seeded_rng: tuple[int, random.Random],
    warnings: list[str],
) -> list[tuple[Candidate, ...]]:
    """整組加總評分 → 候選帶 → 帶內抽樣（食物重複使用有上限）。

    seeded_rng 為 (seed, 該次呼叫專屬 rng)；同分時以 seed 派生的穩定雜湊決定次序，避免帶永遠鎖在 food_id 最小群。
    """
    seed, rng = seeded_rng
    band = sorted(
        combos,
        key=lambda combo: (
            _score(sum_package(combo), ranges),
            _tiebreak(seed, tuple(c.food_id for c in combo)),
            tuple(c.food_id for c in combo),
        ),
    )[: _band_width(len(combos))]
    picked = _pick_within_use_cap(band, bundle_count, rng)
    if len(picked) < bundle_count:
        warnings.append(
            f"候選帶只有 {len(band)} 組搭配（同一食物最多出現 {RECOMMEND_MAX_FOOD_USES} 次），"
            f"僅回傳 {len(picked)} 組搭配（要求 {bundle_count} 組）"
        )
    return picked


def _truncation_warning(truncation: Truncation, found: int) -> str:
    return (
        f"搜尋被截斷（{_TRUNCATION_REASON[truncation]}），僅就已找到的 {found} 組可行搭配推薦，結果可能不完整；"
        "可縮小篩選或放寬範圍後重試"
    )


def _tiebreak(seed: int, food_ids: tuple[int, ...]) -> bytes:
    """同分時的次序鍵：由 seed 與 food_id（組合則為依 Slot 順序的 id）派生的 sha256 摘要。

    不用內建 hash()（隨進程變動）；相同 seed 完全決定性，不同 seed 的次序彼此近似獨立，
    使同分群內每個候選都有機會進入候選帶。
    """
    return hashlib.sha256(f"{seed}:{','.join(map(str, food_ids))}".encode()).digest()


def _band_width(qualified_count: int) -> int:
    """候選帶寬 = ceil(N × 30%)，至少 1。"""
    return max(1, (qualified_count * RECOMMEND_BAND_PERCENT + 99) // 100)


def _pairs(values: NutrientValues, ranges: RangeValues) -> list[tuple[Decimal, Decimal, RangeBounds]]:
    """(權重, 數值, 範圍)；蛋白質權重較高。"""
    weights = Decimal(RECOMMEND_PROTEIN_WEIGHT)
    one = Decimal("1")
    return [
        (one, values.calories, ranges.calories),
        (weights, values.protein, ranges.protein),
        (one, values.fat, ranges.fat),
        (one, values.carbohydrates, ranges.carbohydrates),
    ]


def _within_ranges(values: NutrientValues, ranges: RangeValues) -> bool:
    """整包值需落在所有已設的 min / max 內（含邊界）。"""
    for _, value, bounds in _pairs(values, ranges):
        if bounds.minimum is not None and value < bounds.minimum:
            return False
        if bounds.maximum is not None and value > bounds.maximum:
            return False
    return True


def _score(values: NutrientValues, ranges: RangeValues) -> Decimal:
    """加權偏差總和，越低越好；只計有設範圍的營養素，全部未設則為 0。"""
    return sum((weight * _deviation(value, bounds) for weight, value, bounds in _pairs(values, ranges)), _ZERO)


def _deviation(value: Decimal, bounds: RangeBounds) -> Decimal:
    """雙邊：區間中心 0、邊緣 1；單邊：以該界限為錨點（偏好接近界限）；皆未設不計分。"""
    low, high = bounds.minimum, bounds.maximum
    if low is not None and high is not None:
        if high == low:
            return _ZERO
        return abs(value - (low + high) / _TWO) / ((high - low) / _TWO)
    anchor = low if low is not None else high
    if anchor is None or anchor == _ZERO:
        return _ZERO
    return abs(value - anchor) / anchor


# ─────────────────────────────────────────────────────────────────────────────
# 多 Slot 私有實作
# ─────────────────────────────────────────────────────────────────────────────

_Vector = tuple[Decimal, Decimal, Decimal, Decimal]
_ZERO_VECTOR: _Vector = (_ZERO, _ZERO, _ZERO, _ZERO)


def _vector(values: NutrientValues) -> _Vector:
    return (values.calories, values.protein, values.fat, values.carbohydrates)


def _bound_list(ranges: RangeValues) -> tuple[RangeBounds, ...]:
    return (ranges.calories, ranges.protein, ranges.fat, ranges.carbohydrates)


def _add(left: _Vector, right: _Vector) -> _Vector:
    return (left[0] + right[0], left[1] + right[1], left[2] + right[2], left[3] + right[3])


def _extreme(vectors: Sequence[_Vector], pick: Callable[[Iterable[Decimal]], Decimal]) -> _Vector:
    """逐營養素取各候選的最小或最大值。"""
    return (
        pick(v[0] for v in vectors),
        pick(v[1] for v in vectors),
        pick(v[2] for v in vectors),
        pick(v[3] for v in vectors),
    )


class _Search:
    """單次窮舉的狀態：各 Slot 剩餘可加入的最小／最大值（後綴）只算一次，供下限與上限剪枝。"""

    def __init__(
        self, slots: Sequence[Sequence[Candidate]], ranges: RangeValues, limits: SearchLimits | None = None
    ) -> None:
        self.slots = slots
        self.limits = limits
        self.truncation: Truncation | None = None
        self.bounds = _bound_list(ranges)
        self.combos: list[tuple[Candidate, ...]] = []
        self.nodes = 0
        self.rest_min: list[_Vector] = [_ZERO_VECTOR] * (len(slots) + 1)
        self.rest_max: list[_Vector] = [_ZERO_VECTOR] * (len(slots) + 1)
        for depth in range(len(slots) - 1, -1, -1):
            vectors = [_vector(c.package) for c in slots[depth]] or [_ZERO_VECTOR]
            self.rest_min[depth] = _add(self.rest_min[depth + 1], _extreme(vectors, min))
            self.rest_max[depth] = _add(self.rest_max[depth + 1], _extreme(vectors, max))

    def walk(self, depth: int, chosen: tuple[Candidate, ...], total: _Vector) -> None:
        used = {c.food_id for c in chosen}
        for candidate in self.slots[depth]:
            if candidate.food_id in used:
                continue
            if self._should_stop():
                return
            self.nodes += 1
            running = _add(total, _vector(candidate.package))
            if not self._viable(depth + 1, running):
                continue
            if depth + 1 == len(self.slots):
                self.combos.append((*chosen, candidate))
            else:
                self.walk(depth + 1, (*chosen, candidate), running)

    def _should_stop(self) -> bool:
        """展開下一個節點前檢查保險；一旦截斷就保持截斷，讓遞迴各層直接返回（協作式中止）。"""
        if self.truncation is not None:
            return True
        limits = self.limits
        if limits is None:
            return False
        if self.nodes >= limits.max_nodes:
            self.truncation = Truncation.NODE_LIMIT
        elif limits.deadline is not None and limits.clock() >= limits.deadline:
            self.truncation = Truncation.TIMEOUT
        return self.truncation is not None

    def _viable(self, next_depth: int, running: _Vector) -> bool:
        """累計值加上剩餘 Slot 的最小值仍超過 max，或加上最大值仍不到 min，這個分支就不可能合格。"""
        for index, bounds in enumerate(self.bounds):
            if bounds.maximum is not None and running[index] + self.rest_min[next_depth][index] > bounds.maximum:
                return False
            if bounds.minimum is not None and running[index] + self.rest_max[next_depth][index] < bounds.minimum:
                return False
        return True


def _prepare_slot(
    candidates: Sequence[Candidate], ranges: RangeValues, rng: random.Random
) -> tuple[list[Candidate], int]:
    """剔除單品就超過任一 max 者、依 food_id 正規排序；超過上限時以 rng 抽樣縮小。回傳（候選, 抽樣前數量或 0）。"""
    fits = sorted((c for c in candidates if _within_maximums(c.package, ranges)), key=_canonical_key)
    if len(fits) <= RECOMMEND_SLOT_CANDIDATE_MAX:
        return fits, 0
    sampled = rng.sample(fits, RECOMMEND_SLOT_CANDIDATE_MAX)
    return sorted(sampled, key=_canonical_key), len(fits)


def _canonical_key(candidate: Candidate) -> tuple[int, int]:
    return (candidate.food_id, candidate.quantity)


def _within_maximums(values: NutrientValues, ranges: RangeValues) -> bool:
    """營養素皆為非負，單品已超過 max 就不可能出現在任何合格搭配。"""
    return all(bounds.maximum is None or value <= bounds.maximum for _, value, bounds in _pairs(values, ranges))


def _pick_within_use_cap(
    band: Sequence[tuple[Candidate, ...]], bundle_count: int, rng: random.Random
) -> list[tuple[Candidate, ...]]:
    """候選帶隨機洗牌後依序挑選，略過會讓任一食物超過使用上限的組合。"""
    uses: Counter[int] = Counter()
    picked: list[tuple[Candidate, ...]] = []
    for combo in rng.sample(list(band), len(band)):
        if len(picked) == bundle_count:
            break
        if any(uses[c.food_id] >= RECOMMEND_MAX_FOOD_USES for c in combo):
            continue
        uses.update(c.food_id for c in combo)
        picked.append(combo)
    return picked
