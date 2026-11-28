# Task 22: Screenshots in the README

## Goal
Reviewing before anything changes is Plumb's main pitch, and the README has no pictures. SPEC §12 promised screenshots under `docs/img/`. Add them.

## Files
- `docs/img/dashboard.png`, `docs/img/drift.png`, `docs/img/history.png` (light theme, about 1280 px wide)
- `README.md`: one image under the intro, and the others in Features

## Behaviour
- Run Plumb against the integration-test Pi-hole containers (`tests/integration/docker-compose.yml`). Make some Drift: a missing blocklist, a changed domain rule and one Conflict. Use the `run` skill or Playwright to capture the pages.
- Use made-up names and private addresses only, such as `pihole-1` and `192.168.1.x`. No real hostnames, IPs or domains.
- The Drift view must show the highlighted changed fields and a Conflict badge.
- Keep each PNG under 300 KB, and give each one alt text.

## Done when
The images render on the README in GitHub's preview, in both light and dark mode.

## Not in this task
- A demo GIF or a docs site
