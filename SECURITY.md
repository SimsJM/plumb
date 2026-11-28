# Security policy

## Report a vulnerability

Report security problems privately, not in a public issue. Use GitHub's private vulnerability reporting: open the repository's **Security** tab and choose **Report a vulnerability** (or go to <https://github.com/SimsJM/plumb/security/advisories/new>).

Say what you found, how to reproduce it and which version it affects. You'll get a reply, and we'll agree a fix and a disclosure date with you.

## In scope

Plumb holds Pi-hole app passwords with write access to DNS, so these matter most:

- Pi-hole passwords: anything that logs, shows, leaks or weakens how they're stored (they're encrypted with a key derived from `PLUMB_SECRET_KEY`).
- The secret key and session cookies: leaks, forgery or fixation.
- MCP: writes when `mcp.allow_writes` is off, or access to `/mcp` without the token.
- Authentication: bypassing the login, CSRF protection, or `auth: builtin` generally.
- Anything that lets one request change Pi-hole settings you didn't select.

Out of scope: problems that need `auth: none` without an authenticating proxy, access to the host or container, or vulnerabilities in Pi-hole itself.

## Supported versions

Only the latest release gets security fixes.
