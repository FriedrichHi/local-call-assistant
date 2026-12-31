"""The version of the program, as Settings shows it.

The installed program is copied without the records Python keeps about packages, so it
could not look its version up. pyproject.toml has the same number (a test checks).
"""

import re

VERSION = "0.2.0b10"
_KINDS = {"a": "alpha", "b": "beta", "rc": "release candidate"}


def in_words(version: str = VERSION) -> str:
    """"0.2.0b4" as "0.2.0 beta 4"."""
    found = re.fullmatch(r"(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?", version)
    if found is None or found[2] is None:
        return version
    return f"{found[1]} {_KINDS[found[2]]} {found[3]}"
