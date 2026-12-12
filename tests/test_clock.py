from datetime import date

import pytest

from bestbill import clock


def test_today_honours_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # conftest patches clock.today; restore the real one for this test.
    monkeypatch.undo()
    monkeypatch.setenv("BESTBILL_TODAY", "2026-09-28")
    assert clock.today() == date(2026, 9, 28)


def test_today_rejects_garbage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    monkeypatch.setenv("BESTBILL_TODAY", "not-a-date")
    with pytest.raises(ValueError, match="BESTBILL_TODAY"):
        clock.today()


def test_today_defaults_to_system_date(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    monkeypatch.delenv("BESTBILL_TODAY", raising=False)
    assert clock.today() == date.today()
