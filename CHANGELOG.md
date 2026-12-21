# Changelog

All notable changes to Plumb are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and Plumb uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed

- New logo and tab icon: a plumb bob in an open ring.

## [0.2.0] - 2026-12-08

### Added

- History records Instance changes: Replicas added and removed, Make Primary, each field changed by Edit (a password only as "changed"), and Manage these in the UI.
- A History retention period (`history_retention_days`, or on the Settings page). Older rows are deleted once a day. Setting it asks first when rows would go, and History says how long it's kept. The default is still to keep everything.
- `PLUMB_MCP_READ_TOKEN`: a second MCP token that reaches only the read tools, for agents that report but must never change DNS. `PLUMB_MCP_TOKEN` is unchanged.
- **Manage these in the UI** on the Dashboard moves Instances set in `config.yml`, with their passwords, into the database, so you can edit them and switch Auto-revert on or off in the UI. Instances in both places no longer stop Plumb from starting: the ones in the database win, with a warning.
- Turn Auto-revert on or off from a Replica's page or its Dashboard card, without Edit or a connection test. Turning it on while there's Drift shows the writes it will make first, then makes them. History records who turned it on or off, and the Action filter has **Setting change**.
- Test connection and the Dashboard card say when a Pi-hole's `app_sudo` is off, because Plumb then can't write Local DNS or CNAME records there. Before, Setup said Connected and the first Revert failed.
- History filters by **Actor** (you, an agent over MCP, or Auto-revert), **Result** (Failed) and a date range. A Replica's page links to what Auto-revert changed there, and the `auto_reverted` notification links to the same view.
- A **Settings** page for the Check interval, notifications (URLs and events), the public URL and the update notice. Changes apply at once and are recorded in History with before → after. Notification URLs are stored encrypted and never shown back. Settings in `config.yml` move here with **Manage these here**.
- **Select all Drift** on a Replica's page ticks every Item a Revert can take, across all Shared settings, leaving out Conflicts. Before, you ticked **All** once per setting.
- An MCP tool, `blocklist_health`, reports each blocklist's download status, domain count and last update, so an agent can spot failing or stale lists.
- **Send a test notification** on the Settings page sends to the saved URLs and says whether Apprise delivered it.

### Changed

- Every review that includes a CNAME write (Revert, Promote, Undo, Review Drift on every Replica, turning Auto-revert on) says it restarts that Pi-hole's DNS for about 2 seconds each time. The README no longer claims "No disruption to DNS".
- A notification about several Replicas links to each one (its Drift, or what Auto-revert changed there) instead of to the Dashboard.
- A Pi-hole that rejects Plumb's app password now shows **Login failed**, not Unreachable, and the message says to check the password instead of the network. It sends a new `login_failed` notification (on by default) instead of `instance_unreachable`.
- The MCP `list_history` tool also returns setting changes (Auto-revert on or off, Settings edits), each marked `kind: setting_change`; writes are marked `kind: write`.

### Fixed

- If Plumb restarts between a Revert, Promote or Undo and its results page, the page now says the results were lost and links to History, instead of showing nothing.

## [0.1.0] - 2026-11-29

First release.

Plumb was built with AI coding agents from a spec written by its maintainer, who reads every pull request. See [How Plumb is built](README.md#how-plumb-is-built).

### Added

- Checks that compare every Replica with the Primary on a schedule, with a Drift view that shows the Primary and Replica values side by side.
- Revert and Promote for single Items, and a History of every change with Undo.
- Conflicts: when two Replicas changed the same Item differently, only Revert is offered.
- Revert on every Replica: when several Replicas share the same Drift, review and Revert it on all of them at once.
- Auto-revert, switched on per Replica, so Primary edits reach it without a click. It never writes when the Primary didn't answer, holds deletions when the Primary suddenly loses most of its Items, and stops and says so when Drift keeps coming back or a write keeps failing.
- Empty-Primary guard: a Revert that would delete more than half of a Replica's Items in a Shared setting asks for a second confirmation, and agents can't override it.
- Setup in the browser on first start, with a connection test for each Instance, and a Dashboard page to add, edit, remove or change the Primary afterwards.
- Notifications through Apprise: one per Check when Drift appears or clears, and when an Instance stops or starts answering, a gravity rebuild fails or Auto-revert changes something.
- A built-in MCP server so an AI agent can run Checks and read Drift. Writes are off unless you turn them on.
- A notice in the menu when a newer release is out (`check_for_updates`, on by default).
- Support for Pi-holes with no API password.
- Docker image and Compose example, a built-in login, and a `/healthz` endpoint.
- `plumb --check`, which loads the config, database and stored Instances as startup does, then exits with `Plumb config OK` (0) or the reason (2). The deploy script runs it in the new image before replacing the running container.
- Screenshots in the README.
- Contributing guide, security policy, changelog and issue templates.

### Changed

- The menu on the left now has Dashboard, Replicas and History.
- Browsers fetch new CSS and JS after an upgrade.
- Undo is reviewed in the page before anything is written.
- Auto-revert's Undo holds and loop counts are kept across restarts, and a Primary that restarted less than two minutes ago is left alone.
- The README describes Nebula Sync accurately.
- The `port` setting is removed. Plumb always listens on 8080, so the health check always works. To use another port, change the host side of the Docker port mapping, for example `"9090:8080"`. A `config.yml` that still has `port:` stops Plumb with a message that says so.

### Fixed

- Writes made around a gravity rebuild are no longer lost, and Plumb waits for a Pi-hole to restart after a CNAME change.
- A write that landed before a timeout is no longer recorded as failed.
- The web UI is more accessible, with fixes from a design review.
- Auto-revert no longer counts Pi-hole's own scheduled gravity run as Drift that keeps coming back, and reports a failing write with its error instead.
- Instance names can't contain `/`, `?`, `#`, `&` or `%`, which broke links and filters. Setup and the Instances page say so, and Plumb stops at startup with the fix if a saved name has one.
- A pre-release tag such as `v0.2.0-rc1` no longer also moves the `latest` Docker tag.
- A write made just after a gravity rebuild that followed a CNAME change is no longer silently dropped by Pi-hole. Plumb used to treat the rebuild as finished before Pi-hole had loaded the new lists.
- Local DNS and CNAME records stored with capitals (for example `NAS.lan`) can be Reverted and updated. Before, Pi-hole answered "not found".
- A slow or unreachable notification server no longer freezes the web UI and Checks.
- Two Instance edits saved at the same moment no longer lose one of them.
- The History page stays fast as History grows.

[0.2.0]: https://github.com/SimsJM/plumb/releases/tag/v0.2.0
[0.1.0]: https://github.com/SimsJM/plumb/releases/tag/v0.1.0
