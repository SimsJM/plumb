# Roadmap

## v0.1

- YAML config, with app passwords in env vars
- Check every Replica against the Primary on a schedule, plus "Check now"
- Drift view: per-Item Revert and Promote, Conflicts can only be Reverted
- History (audit log) with Undo
- Notifications through Apprise, each event switchable on or off
- Built-in login, or `auth: none` behind a reverse proxy (localhost by default)
- Docker image
- Unit tests and an integration test against two Pi-hole containers, run in GitHub Actions

## v0.2

- Done: Auto-revert, switched on per Replica. Do this first: most Drift is a deliberate edit on the Primary, and without Auto-revert every edit needs a Revert on every Replica, where Nebula Sync needs nothing.
- Done: Auto-revert hardening (task 20b):
  - Undo holds and loop counts are kept across restarts.
  - A sudden drop in the Primary's Items holds Auto-revert's deletions, and a Primary that just restarted is left alone for that Check.
  - Failed writes are reported with their error, not as Drift that keeps coming back.
  - Pi-hole's own scheduled gravity runs don't count as loops.
- Done: tidy the repo for open-source release (task 23): contributing guide, security policy, changelog and issue templates.
- Revert on every Replica: one action that Reverts the selected Items on all Replicas at once, for when Auto-revert is off.
- Empty-Primary guard: if the Primary suddenly has far fewer Items than the last Check (for example after a reset), stop Revert, Auto-revert and agent writes from deleting them on the Replicas, and say why. Needed before Auto-revert ships.
- Done (task 42): History retention period (default: keep everything), on the Settings page.
- Setup in the UI on first install: enter the Primary and Replicas and test each connection
- Managing Instances in the UI after Setup

## Later

- Done (task 38): Settings page for the Check interval, notifications, public URL and update notice. Still in `config.yml`/`.env`: auth, bind, database, MCP and secrets.

## UI review (2026-12-08)

From screenshots of every page (desktop, dark, phone) after v0.2.0. Not started.

- **Task 45: tidy the copy and fix the Settings layout.** Shorten helper text throughout: the label says what it is, the hint is one short clause, reasons go in the README. Settings labels, inputs and hints run on one line because the stacked styles only apply inside `.setup-instance`. List notification events one per line in plain words, and make it clear which box each save button saves.
- **Task 46: layout and colour fixes.** The "Replicas in step" tile is green even at 0 of 2. Tighten the Replica page header, hide the Auto-revert History link while it's off, put Select all Drift by the buttons, give Drift tables matching column widths, check the pinned action bar doesn't cover rows, line up the History date filters, and say "Set in config.yml" once.

## Agents

v0.1 ships an MCP server at `/mcp` (bearer token, writes opt-in). Agents can run a Check,
read Drift and History, and Revert, Promote and Undo. Everything they do is recorded in
History with actor `agent`.

Next, for a long-running agent (for example a Hermes agent) that looks after the
Pi-holes:

- **Blocklist health tools:** report each blocklist's status, last update, domain count and
  download errors. Pi-hole already returns these on `/api/lists`; Plumb currently drops them.
- **Edit the Primary:** let an agent add, disable or remove a blocklist **on the Primary**.
  That's new scope: today Plumb only resolves Drift, it never originates edits. The change
  then shows up as Drift on every Replica, so the usual review and Revert flow spreads it.
  Gate it behind its own opt-in (`mcp.allow_primary_edits`), separate from `allow_writes`.
- **Find updated blocklists:** compare the Primary's blocklists with curated sources
  (for example the Hagezi and OISD release feeds), and suggest additions or replacements.
  Make it suggest-only by default, so a person approves before anything is written.
- **Scheduled agent runs:** an agent that calls `run_check` daily, Reverts plain Drift on its
  own, and only asks a person about Conflicts and Promotes.
- **Setup over MCP:** let an agent run Setup (enter Instances and test connections). v0.2 keeps
  Setup UI-only because it handles Pi-hole passwords and should have a person present.
- **Managing Instances over MCP:** let an agent add, edit and remove Instances and change the
  Primary. v0.2 keeps it UI-only for the same reason as Setup.
- **Scoped tokens:** a read-only token and a write token, so a reporting agent can't change DNS.

