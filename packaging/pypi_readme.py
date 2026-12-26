"""Makes the links in README.md work on PyPI, which only shows that one file.

Relative links point to files that PyPI does not have, so they become addresses on GitHub, at exactly
the version that is published. The publishing workflow runs it on its own copy:
python packaging/pypi_readme.py README.md COMMIT"""
from pathlib import Path
import re
import sys

REPOSITORY = "FriedrichHi/local-call-assistant"
PICTURES = (".png", ".svg", ".jpg", ".gif")
LINK = re.compile(r'(\]\(|\b(?:src|srcset|href)=")(?!https?://|#|mailto:)([^)"\s]+)')


def absolute(match: re.Match[str], version: str) -> str:
    before, target = match.groups()
    if target.split("#")[0].lower().endswith(PICTURES):
        return f"{before}https://raw.githubusercontent.com/{REPOSITORY}/{version}/{target}"
    return f"{before}https://github.com/{REPOSITORY}/blob/{version}/{target}"


if __name__ == "__main__":
    readme, version = Path(sys.argv[1]), sys.argv[2]
    text = LINK.sub(lambda match: absolute(match, version), readme.read_text(encoding="utf-8"))
    readme.write_text(text, encoding="utf-8")
