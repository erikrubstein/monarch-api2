from collections.abc import Iterable
from typing import Protocol, TypeVar

import pytest

T = TypeVar("T")


class Record(Protocol):
    id: str


R = TypeVar("R", bound=Record)


def sample(items: Iterable[T], description: str) -> T:
    for item in items:
        return item
    pytest.skip(f"No {description} in sample")


def check_records(items, model):
    assert isinstance(items, list)
    assert all(isinstance(row, model) and row.id and row.id != "None" for row in items)
    assert len({row.id for row in items}) == len(items)


def check_detail(record: R | None, model: type[R], expected_id: str) -> R:
    assert isinstance(record, model)
    assert record.id == expected_id
    return record
