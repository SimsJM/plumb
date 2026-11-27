# StatTile

The coloured count tiles across the top of the dashboard, in the Pi-hole style. The big `stat` number sits on the state's fill. The one-line `body` caption sits below the fill on `surface-raised` in `ink`, so it passes 4.5:1. The tile has a `line` border, `radius-sm` and `shadow-box`. Always show four, in this order: Replicas in step (`in-step`), Drifts (`drift` with `on-drift`), Conflicts (`conflict`), last Check (`primary`).

A Drifts or Conflicts tile whose count is zero is muted: its number turns `ink-muted` on `surface`. Zero is the calm case there, so a red zero never shouts louder than a real problem. Replicas in step keeps its colour even at zero, because none in step is the worst case, not the calm one. It and last Check are muted only before the first Check. The caption keeps the word, so the tile is still labelled. The Drifts and Conflicts tiles link to the first Replica that has some. When a Replica is unreachable, the in-step caption adds "· 1 unreachable".
