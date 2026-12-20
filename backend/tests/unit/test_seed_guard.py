"""The demo seed must not run outside dev by accident, nor with the well-known password."""

from __future__ import annotations

import pytest

from app import seed


def test_refuses_outside_dev_without_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert seed.main([]) == 1
    assert "--allow-non-dev" in capsys.readouterr().err


def test_refuses_default_password_even_with_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    assert seed.main(["--allow-non-dev"]) == 1
    assert "DEMO_PASSWORD" in capsys.readouterr().err

    monkeypatch.setenv("DEMO_PASSWORD", seed.DEFAULT_DEMO_PASSWORD)
    assert seed.main(["--allow-non-dev"]) == 1
