# app/core/types.py
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass
class PaginationResult[T]:
    items: Sequence[T]
    total: int
    page: int
    per_page: int
    total_pages: int
