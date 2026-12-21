# Plumb — design system

Plumb keeps several Pi-hole Instances showing the same blocking behaviour. A Check compares every Replica against the Primary, and a person reviews each Drift and resolves it with Revert or Promote. Plumb sits beside the Pi-hole admin, so it looks like a close relative: the same grey-blue content well, dark sidebar, nearly square boxes, coloured stat tiles and Source Sans. It is not Pi-hole and never uses the Pi-hole name or logo as its own.

## Voice

- Name things with the glossary words: Instance, Primary, Replica, Check, Drift, Conflict, Revert, Promote, History, Undo. Never "sync", "master/slave", "diff" or "node".
- Say what happened and where: "pihole-2 is missing 3 blocklists", not "Mismatch detected".
- Buttons name the outcome and count it: "Revert 2 Items on pihole-2", "Promote 1 Item to pihole-1". Before anything is written, a review step lists each write with its verb ("Delete ads.example.com from pihole-2"). The result repeats it in the past tense: "Reverted pihole-2".
- Errors say what failed and what to do: "pihole-3 didn't answer. Check that its API is reachable, then run the Check again."
- No exclamation marks, no emoji, sentence case everywhere except uppercase `label` text.

## Colour

States come from the Pi-hole dashboard's stat tiles, each with one fixed meaning:

| State | Fill | As text | Background tint |
| --- | --- | --- | --- |
| In step | `in-step` | `in-step-ink` | `in-step-soft` |
| Drift | `drift` (text `on-drift`) | `drift-ink` | `drift-soft` |
| Conflict | `conflict` | `conflict-ink` | `conflict-soft` |
| Unreachable | — | `unreachable-ink` | `unreachable-soft` |
| Check running | `checking` (bars only) | — | — |

- `primary` (Pi-hole blue) marks the Primary Instance and the top bar. It's a large-area colour only: white on it is 3.7:1. Buttons use `primary-strong`; links use `primary-ink`.
- `raspberry` is the brand accent. It appears only in the bob of the plumb line and the dot of the wordmark, and never means a state. On the sidebar rail, which is dark in both themes, the dot uses `bob-on-sidebar`.
- Unreachable means an Instance didn't answer, so its Drift is unknown. It has its own hue, so it never reads as a quiet grey or as a Conflict.
- White text on `in-step`, `conflict` and `primary` is for 24px+ numbers only (3.2:1, 4.1:1 and 3.7:1). Smaller labels use the `-ink` on `-soft` pair, or sit off the fill in `ink`.
- Control edges (inputs, selects, default buttons) use `line-strong`, which is 3:1 or more on both surfaces. `line` is only for box and table rules.
- Never use colour alone for a state: always pair it with the word (In step, Drift, Conflict) or a count.

## Type

Source Sans 3 for everything, Source Code Pro for Item identities (URLs, domains, IPs). Both are served by Plumb itself from `src/plumb/web/static/fonts/` (OFL), so the UI works offline. `stat` (38px bold) is only for stat-tile numbers. `box-title` heads each Shared setting box. Identities are always `identity` mono so they line up in tables.

## Layout

- Desktop: `sidebar` rail on the left, `surface` content well, Shared settings as `surface-raised` boxes with `line` borders, `radius-md` and `shadow-box`.
- The rail has three parts, so pages and Instances never read as the same kind of link:
  - Dashboard at the top, with an icon.
  - A Replicas group under an uppercase `label` heading. Each Replica shows its StatusBadge from the latest Check, and a long name wraps rather than truncating.
  - History at the foot of the rail, with an icon.

  When a newer release is out, a notice sits under History: `type-label-size` text in a box with the same 20% rule and `radius-md`, linking to the release notes.
  Rules between the parts use `on-sidebar` at 20%, because `line` is too bright on the dark rail. The current page gets a `primary-strong` fill, and hover only gets a faint `on-sidebar` tint. On phones the rail becomes rows across the top, with no rules.
- The dashboard opens with a row of stat tiles: Replicas in step, Drifts, Conflicts, last Check. An unreachable Instance gets its own notice below them.
- In a Drift table, the Primary's column is tinted `primary-soft`, and the Replica columns follow in the order set in the config.
- Phones (under 640px): Drift rows stack, each value under its own label, so Primary, Replica and State stay in view. Wider tables such as History scroll inside their box, with an edge shadow while there's more to see.
- Spacing is on a 5px base: `space-3` for box padding and gutters, `space-4` between sections.

## Iconography and logo

The logo is a plumb bob hanging through an open ring, in one green (`#5f8a66`) that matches Scout's logo. The green is for the logo only, never the UI. `scripts/build_tokens_css.py` writes it to `favicon.svg`. Set the wordmark as "plumb" in Source Sans 3 Semibold, lowercase, with a `raspberry` dot as the bob. Use line icons at 16px in `currentColor`. Don't borrow the Pi-hole raspberry mark.

## Where the values come from

The neutrals, stat-tile hues, radii and type follow the AdminLTE 2 theme the Pi-hole web interface is built on. The values are read from that theme, not taken from any official Pi-hole brand guide. Where an original colour fails contrast as text (the blue `#3c8dbc` and the green `#00a65a`), Plumb adds a darker `-strong` or `-ink` token and keeps the original for fills.
