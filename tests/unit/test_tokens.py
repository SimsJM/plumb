import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_tokens_css_matches_tokens_json():
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "build_tokens_css.py"), "--check"], check=False
    )
    assert result.returncode == 0, "run: uv run python scripts/build_tokens_css.py"


def test_style_css_uses_only_tokens():
    css = (ROOT / "src" / "plumb" / "web" / "static" / "style.css").read_text()
    assert "#" not in css.replace("#instances", ""), "style.css must use token names, not hex"
