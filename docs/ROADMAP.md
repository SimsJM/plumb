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

- Auto-revert, switched on per Replica
- History retention period (default: keep everything)
- Managing Instances in the UI

## Later

- Settings page in the UI
