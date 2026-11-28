"""Generate tokens.css and favicon.svg in src/plumb/web/static/ from docs/design-system/tokens.json.

Run after changing tokens.json:  uv run python scripts/build_tokens_css.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "docs" / "design-system" / "tokens.json"
STATIC = ROOT / "src" / "plumb" / "web" / "static"
OUT = STATIC / "tokens.css"
FAVICON = STATIC / "favicon.svg"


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


def favicon(tokens: dict) -> str:
    """The mark from the cover art: a plumb line with a raspberry bob, on the sidebar block.

    A favicon can't read CSS variables, so the token values are written in. The bob uses the
    dark-theme raspberry because it sits on the dark sidebar fill.
    """
    color = {t["name"]: t["value"] for t in tokens["color"]["tokens"]}
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="8" fill="{color["sidebar"]["light"]}"/>'
        f'<rect x="30" y="0" width="4" height="34" fill="{color["on-sidebar"]["light"]}"/>'
        f'<circle cx="32" cy="43" r="12" fill="{color["raspberry"]["dark"]}"/>'
        "</svg>\n"
    )


def main() -> int:
    tokens = json.loads(TOKENS.read_text())
    outputs = {OUT: render(tokens), FAVICON: favicon(tokens)}
    if "--check" in sys.argv:
        return 0 if all(p.exists() and p.read_text() == c for p, c in outputs.items()) else 1
    for path, content in outputs.items():
        path.write_text(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
