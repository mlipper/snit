from pathlib import Path

import pytest

from snit.csv_requests import read_requests


@pytest.mark.parametrize(
    "content, message",
    [
        ("houseNumber\n001\n", "include case_id"),
        ("case_id,street,street\none,A,B\n", "unique"),
        ("case_id,street\none,A\none,B\n", "duplicate case_id"),
        ("case_id,street\none,A,extra\n", "expected 2"),
        ("case_id,street\n", "no request cases"),
    ],
)
def test_malformed_request_csv_reports_its_path(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "requests.csv"
    path.write_text(content)
    with pytest.raises(pytest.UsageError, match=message) as error:
        read_requests(path)
    assert str(path) in str(error.value)


def test_missing_request_csv_is_an_explicit_error(tmp_path: Path) -> None:
    path = tmp_path / "missing.csv"
    with pytest.raises(pytest.UsageError, match="missing.csv"):
        read_requests(path)
