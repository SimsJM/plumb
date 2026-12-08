# Store Instances set up in the UI in the database, with encrypted passwords

Plumb can be set up from the UI on first install, so the Primary and Replicas a person enters there need somewhere writable to live. We store them in the SQLite database under `/data`, with each Pi-hole password encrypted using a key derived from `PLUMB_SECRET_KEY`. We considered writing `config.yml` or a second YAML file in `/data`, but both would put secrets in YAML, which the config rules forbid, and `config.yml` is mounted read-only. The cost is that rotating `PLUMB_SECRET_KEY` makes the stored passwords unreadable, so they must be entered again.

Update, task 29: Instances in both `config.yml` and the database no longer stop Plumb from starting. The database wins, with a warning, because the Dashboard's **Manage these in the UI** copies `config.yml`'s Instances into the database and can't remove them from the read-only `config.yml`.

Update, task 38: the Settings page stores its settings the same way, in a `settings` table, with the same rule (the database wins over `config.yml`). Apprise notification URLs often contain tokens, so they're encrypted with the same key and never shown back on the page.
