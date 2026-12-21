"""Generate tokens.css (from docs/design-system/tokens.json) and favicon.svg, both in
src/plumb/web/static/.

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


def favicon() -> str:
    """The logo: a plumb bob hanging through an open ring.

    Its green is shared with Scout's logo. It isn't a Plumb UI colour, so it isn't a token.
    """
    green = "#5f8a66"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<path d="M21.0 47.1A22 22 0 1 1 43.0 47.1" fill="none"'
        f' stroke="{green}" stroke-width="8"/>'
        f'<path d="M29 8H35V25H40V39L32 61L24 39V25H29Z" fill="{green}"/>'
        "</svg>\n"
    )


def main() -> int:
    tokens = json.loads(TOKENS.read_text())
    outputs = {OUT: render(tokens), FAVICON: favicon()}
    if "--check" in sys.argv:
        return 0 if all(p.exists() and p.read_text() == c for p, c in outputs.items()) else 1
    for path, content in outputs.items():
        path.write_text(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
