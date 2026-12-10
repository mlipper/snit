import pytest

from snit.expectations import build_checks, check_response

DOCUMENT = {
    "status": "OK",
    "code": "00",
    "padded": "   7  ",
    "empty": "",
    "latitude": 40.708546,
    "flag": True,
    "results": [
        {"response": {"borough": "1", "name": "MANHATTAN"}},
        {"response": {"borough": "3", "name": "BROOKLYN"}},
        {"response": {"borough": "3", "name": "BROOKLYN"}},
    ],
    "files": [{"tag": "GEO", "release": "2610"}, {"tag": "GRD2", "release": "26A"}],
}


def failures(expect: dict[str, str], where: dict[str, str] | None = None) -> list[str]:
    return check_response(DOCUMENT, build_checks(expect, where or {}))


@pytest.mark.parametrize(
    "path, cell",
    [
        ("code", "00"),
        ("padded", "   7  "),
        ("padded", r"re:\s{3}7\s{2}"),
        ("code", "re:0[01]"),
        ("status", "*"),
        ("empty", "<empty>"),
        ("missing", "<empty>"),
        ("latitude", "40.708546"),
        ("flag", "true"),
        ("results[0].response.name", "MANHATTAN"),
        ("code", "lit:00"),
    ],
)
def test_matching_values_pass(path: str, cell: str) -> None:
    assert failures({path: cell}) == []


@pytest.mark.parametrize(
    "path, cell",
    [
        ("padded", "7"),
        ("padded", r"re:\s\s7\s"),
        ("code", "re:0"),
        ("empty", "*"),
        ("missing", "*"),
        ("code", "<empty>"),
        ("results[9].response.name", "*"),
        ("results[0].response", "*"),
        ("status", "lit:*"),
    ],
)
def test_mismatching_values_fail(path: str, cell: str) -> None:
    assert len(failures({path: cell})) == 1


def test_where_selects_the_array_item_by_value() -> None:
    where = {"files[].tag": "GRD2"}
    assert failures({"files.release": "26A"}, where) == []
    assert failures({"files.release": "2610"}, where) == [
        'files[tag=GRD2].release: expected == "2610" but was "26A"'
    ]


def test_where_can_use_a_nested_field_and_a_regex() -> None:
    assert failures({"results.response.name": "MANHATTAN"}, {"results[].response.borough": "1"}) == []
    assert failures({"files.release": "26A"}, {"files[].tag": "re:GRD."}) == []


@pytest.mark.parametrize(
    "expect, where, message",
    [
        ({"files.release": "26A"}, {"files[].tag": "NONE"}, "had 0 items"),
        ({"results.response.name": "*"}, {"results[].response.borough": "3"}, "had 2 items"),
        ({"files.release": "26A"}, {}, "use an index or a where column"),
    ],
)
def test_ambiguous_array_selection_is_reported(
    expect: dict[str, str], where: dict[str, str], message: str
) -> None:
    (failure,) = failures(expect, where)
    assert message in failure


@pytest.mark.parametrize(
    "expect, where, message",
    [
        ({"a.b": "x"}, {"files[].tag": "GEO"}, "not used by any expect column"),
        ({"a..b": "x"}, {}, "invalid path"),
        ({"a": "re:("}, {}, "invalid regex"),
        ({"a": "x"}, {"files.tag": "GEO"}, "expected where"),
    ],
)
def test_invalid_expectations_are_rejected(
    expect: dict[str, str], where: dict[str, str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        build_checks(expect, where)
