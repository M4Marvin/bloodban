# todo-blood

Blood-native single-user + multi-agent task and outreach engine implementing the
non-UI plan in [`docs/BLOOD_NON_UI_REWRITE_PLAN.md`](docs/BLOOD_NON_UI_REWRITE_PLAN.md).

## Build and test

Requires Blood `0.0.25` and Clang 16+.

```sh
blood pkg fetch
blood check
blood test
blood lint
blood build todo.app.main -o bin/todo --release
sh tests/run.sh          # builds + Blood tests + lint + 3 adversarial integration scripts
```

## Blood-Web frontend

Build the Blood SPA into `web/dist/`, then serve it from the same `todo serve` process:

```sh
./scripts/build-web.sh
todo serve --db ~/data/todo/todo.db --listen 127.0.0.1:8013 --web-dir web/dist
# add --secure-cookies when serving over HTTPS (or behind X-Forwarded-Proto: https)
python3 tests/e2e_browser.py   # real headless Chromium: desktop 1440x900 + mobile 390x844
```

`todo serve --web-dir web/dist` serves `/` (SPA + CSP), `/assets/*`, and all
`/api/*` routes on the same origin. Browser login uses the human token and sets an
`HttpOnly` `todo_session` cookie; `todo token revoke marvin-web` invalidates it immediately.

## Layout

- `packages/core` — pure domain types, transitions with contracts, markdown
  checklist/code-block parsing, outreach quality gate (`AuditedCard` sealed linear proof),
  scheduling, RPC envelopes and the `TodoStore` / `BurstTracker` service definitions.
- `packages/store` — SQLite WAL store (`bsqlite`), schema + FTS5 triggers, token
  hashing/authentication (`VerifiedAuth` sealed linear proof), OCC leases, claims,
  handoff/approve, dependencies, comments, idempotency, events, undo/rollback,
  `PolicyGuard` forwarding layer and `BurstTracker.Memory`.
- `packages/transport` — JSON RPC dispatch, HTTP API (`http.App` layer, 24 routes
  including the 16 documented endpoints), auth/status-code mapping, long-poll events,
  outage-safe error envelopes, and the Tailscale/HTTP RPC client.
- `packages/app` — CLI (`todo`), config/env/token loading, `todo serve`, `todo mcp`
  (10 tools + 3 resources over stdio), `todo outreach`, `todo migrate-vikunja`.

## Quick start

```sh
# bootstrap the owner token (local interactive TTY or first token in an empty DB)
todo token create marvin --actor human --caps read,write,move,claim,comment,delete,admin

# provision a board and create cards
todo board ensure morning-plate --title "Morning Plate" --policy outreach --wip-limit 3 \
  --human-only-col done --human-only-col replied \
  --col today:Today:active:default --col follow-up:Follow-Up:waiting \
  --col replied:Replied:replied --col not-now:"Not Now":parked --col done:Done:done

todo card upsert morning-plate D-001 --title "Mollie — Senior Backend Engineer" \
  --body-file card.md --meta '{"company":"Mollie", ...}' --step "Sent Touch 1"

# serve the HTTP API for agents (loopback by default; bind Tailscale IP explicitly)
todo serve --db ~/data/todo/todo.db --listen 127.0.0.1:8013
```

Tokens are read in this order: `--token-file` > `TODO_TOKEN_FILE` > `TODO_TOKEN` >
`~/.config/todo/token`. JSON output (`--json`) is always one JSON document; errors map to
exit codes `0..6`.

## Known deviations / limits from the blueprint

- Transport RPC uses JSON envelopes (`/api/rpc` on HTTP and the local direct store path)
  instead of a Unix socket with `bind.Pack` framing. The full documented REST surface is
  also present at `/api/...`. `/api/rpc` now requires auth and returns HTTP 401 (it no
  longer returns HTTP 200 with an auth error envelope).
- Transport selection: `--local`, `--transport <auto|http|local>`, `TODO_TRANSPORT`, or
  `transport = "..."` in `config.toml` (default `auto`). `local` ignores API URLs and uses
  the local DB; `http` requires a non-empty `api_url` and fails Validation (exit 4) when
  missing; `auto` uses HTTP when an API URL is configured, else local.
- `todo serve --listen host:port` (default `127.0.0.1:8013`) accepts IPv4 literals (for
  example `0.0.0.0`, `127.0.0.1`, a Tailscale `100.x.y.z`) or `localhost` (normalized to
  `127.0.0.1`). Invalid hosts, octets, or ports outside `0..65535` fail Validation (exit 4).
  Other hostnames and IPv6 are intentional v1 scope limits.
- Tokens are carried in `std.Redacted<str>` in config/runtime and exposed only when passed
  to transport/auth; `--dry-run` and logs never print raw tokens.
- `VerifiedAuth` and `AuditedCard` are sealed linear types constructed only inside
  `packages/store` (`auth_from_parts`/`auth_from_token`/`local_human_auth` are private);
  the only local-human path is the CLI's `authenticate_local` after a real TTY check.
  HTTP and MCP always require a token.
- Token hashing uses `std.crypto` SHA-256 and `std.sys.Random` (OS `getentropy`), because
  Blood 0.0.25 ships no `pkg/crypto.openssl`.
- Lease expiry is enforced uniformly on write, claim, move, and delete; expired leases
  are reaped lazily on the next `claim_next` (no separate 60s maintenance fiber).
  Long-poll `events?wait=` is polled in the HTTP handler (capped at 60s).
- Migration and input errors are loud: `migrate-vikunja` exits non-zero on any page
  fetch/auth/non-2xx/JSON failure and never silently truncates pagination; `--body-file`
  and stdin read failures, and invalid `--since`/`--wait` durations, fail Validation
  (exit 4) instead of silently defaulting.
- `todo outreach fetch` is a generic HTTP fetcher (HN Algolia by default); the full
  tracker-driven outreach pipeline from the external Python scripts is not ported.
- SQLite search uses `LIKE` filters with escaped wildcards (`ESCAPE '\'`) while an FTS5
  table/triggers are maintained.
