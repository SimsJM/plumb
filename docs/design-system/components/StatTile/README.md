# StatTile

The coloured count tiles across the top of the dashboard, in the Pi-hole style: a big `stat` number and a one-line caption, on the state's fill with `radius-sm` and `shadow-box`. Always show four, in this order: Replicas in step (`in-step`), Drifts (`drift` with `on-drift`), Conflicts (`conflict`), last Check (`primary`). A zero count still shows its colour, because the colour labels the tile.

Contrast note: the 16px caption in `on-fill` on `in-step` (3.2:1) and `conflict` (4.1:1) keeps the Pi-hole look but falls short of 4.5:1. If you need strict AA, repeat the caption as text below the tile.
