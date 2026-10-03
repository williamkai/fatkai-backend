import pytest

from app.shared.sql_like import escape_like


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("plain", "plain"),
        ("100%", "100\\%"),
        ("a_b", "a\\_b"),
        ("back\\slash", "back\\\\slash"),
        ("%_\\", "\\%\\_\\\\"),
    ],
)
def test_escape_like_given_wildcards_will_prefix_escape_char(raw: str, expected: str) -> None:
    assert escape_like(raw) == expected
