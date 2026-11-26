# Agent notes

## Naming

The product is called **Plumb** (it was called Drift Catcher). Use the terms in `GLOSSARY.md` and avoid the words it lists under _Avoid_.

## Design system

Any UI work (web pages, HTML reports, the CLI's colours) follows `docs/design-system/`:

- Read `docs/design-system/README.md` first. It covers voice, colour meanings, type, layout and the logo rules.
- Take every colour, font, spacing and radius value from `docs/design-system/tokens.json`. Use token names (for example `drift-ink`), never new hex values. Each token's `usage` note says where it's allowed.
- Copy the patterns in `docs/design-system/components/*/` (Button, StatusBadge, StatTile, DriftRow) instead of inventing new ones.
- States have fixed colours: In step is `in-step`, Drift is `drift` and Conflict is `conflict`. Always show the word as well, never colour alone.
- Never use the Pi-hole name or raspberry logo as Plumb's branding.
- The rendered version is at https://claude.ai/artifact/T6mPY6tzc5bfZUQ7pXM8hY. If you change tokens or guidelines, update both, and treat the repo copy as the source of truth.
