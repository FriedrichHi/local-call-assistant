import tomllib
from pathlib import Path

import pytest

from local_call_assistant import version

ROOT = Path(__file__).resolve().parents[1]


def test_the_program_and_the_package_have_the_same_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert version.VERSION == project["version"]


@pytest.mark.parametrize(("number", "words"), [
    ("0.2.0b10", "0.2.0 beta 10"), ("0.2.0a12", "0.2.0 alpha 12"),
    ("0.2.0rc2", "0.2.0 release candidate 2"), ("0.2.0", "0.2.0"), ("odd", "odd"),
])
def test_a_test_version_says_that_it_is_one(number: str, words: str) -> None:
    assert version.in_words(number) == words


def test_settings_shows_the_version() -> None:
    static = ROOT / "src/local_call_assistant/web/static"
    assert 'id="settings-version"' in (static / "page.html").read_text(encoding="utf-8")
    assert '"Version " + answer.version' in (static / "controls.js").read_text(encoding="utf-8")


def test_own_window_beta_is_named_and_described():
    changes = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert version.VERSION == "0.2.0b10"
    assert f"## Unreleased ({version.VERSION})" in changes
    assert "WebView2" in changes and "synced" in changes
    for text in [changes, *((ROOT / "docs" / file).read_text(encoding="utf-8")
                            for file in ("launcher.md", "page.md", "privacy-and-consent.md"))]:
        assert "opens in an Edge window" not in text and "gets the plain local address" not in text
