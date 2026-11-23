# DriftRow

One row per Item in a Shared setting box: the Item identity in `identity` mono, the Primary's value in a `primary-soft` cell, each Replica's value, a StatusBadge, and the actions. Changed cells are tinted `drift-soft`, and a missing value reads "Missing" in `ink-muted`. For a Conflict, Promote is disabled. The consumer provides the Item, the values per Instance and the handlers.
