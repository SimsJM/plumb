"""Generate src/plumb/web/static/tokens.css from docs/design-system/tokens.json.

Run after changing tokens.json:  uv run python scripts/build_tokens_css.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "docs" / "design-system" / "tokens.json"
OUT = ROOT / "src" / "plumb" / "web" / "static" / "tokens.css"


def render(tokens: dict) -> str:
    light, dark = [], []
    for t in tokens["color"]["tokens"]:
        light.append(f"  --{t['name']}: {t['value']['light']};")
        dark.append(f"  --{t['name']}: {t['value']['dark']};")
    for t in tokens["shadow"]["tokens"]:
        light.append(f"  --{t['name']}: {t['value']['light']};")
        dark.append(f"  --{t['name']}: {t['value']['dark']};")
    fixed = [f"  --font-{k}: {v};" for k, v in tokens["type"]["families"].items()]
    fixed += [f"  --{t['name']}: {t['value']};" for t in tokens["spacing"]["tokens"]]
    fixed += [f"  --{t['name']}: {t['value']};" for t in tokens["radius"]["tokens"]]
    for group in tokens["type"]["groups"]:
        for s in group["styles"]:
            fixed.append(f"  --type-{s['name']}-size: {s['fontSize']};")
            fixed.append(f"  --type-{s['name']}-line: {s['lineHeight']};")
            fixed.append(f"  --type-{s['name']}-weight: {s['fontWeight']};")
    return (
        "/* Generated from docs/design-system/tokens.json by scripts/build_tokens_css.py."
        " Do not edit. */\n"
        ":root {\n  color-scheme: light dark;\n" + "\n".join(fixed + light) + "\n}\n"
        "@media (prefers-color-scheme: dark) {\n  :root {\n"
        + "\n".join("  " + line for line in dark)
        + "\n  }\n}\n"
    )


def main() -> int:
    css = render(json.loads(TOKENS.read_text()))
    if "--check" in sys.argv:
        return 0 if OUT.exists() and OUT.read_text() == css else 1
    OUT.write_text(css)
    return 0


if __name__ == "__main__":
    sys.exit(main())
