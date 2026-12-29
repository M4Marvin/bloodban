# bloodban

Blood-native single-user + multi-agent Kanban, task, and outreach engine — unified monorepo containing both the **backend** (domain core, SQLite WAL store, HTTP/REST/RPC server, CLI, MCP server) and the **`blood-web` WASM frontend** (Fizzy-style dark/light Kanban SPA with pointer-capture drag-and-drop).

## Repository structure

```text
bloodban/
├── workspace.blood          # Blood workspace unifying backend + frontend packages
├── package.lock             # Pinned package graph (incl. anomalyco/blood-web)
├── blood-lint.json          # Workspace lint config
├── packages/
│   ├── core/                # Pure domain types, transitions/contracts, DAG deps, Markdown steps, AuditedCard outreach gate, scheduling, RPC envelopes
│   ├── store/               # SQLite WAL store (bsqlite), FTS5 triggers, sealed VerifiedAuth, OCC leases, claims, handoffs, idempotency, events, undo/rollback, PolicyGuard, burst limiter
│   ├── transport/           # HTTP API (http.App), REST + /api/rpc dispatch, same-origin cookie + CSRF auth, long-poll events, static SPA serving + CSP
│   ├── app/                 # CLI (`todo`), config/env/token handling, `todo serve`, `todo mcp` (10 tools + 3 resources), `todo outreach`, `todo migrate-vikunja`
│   ├── web/                 # Pure-Blood (`caps: []`) blood-web TEA WASM SPA — Fizzy-layout Kanban board, pointer-capture + MeasureAll drag-and-drop, List/Inbox views, CardDialog, Search palette, dual Dark/Light design system
│   └── web_build/           # Build-time asset pipeline (WASM + CSS hashing, blood-dom.min.js, index.html emission into web/dist/)
├── scripts/
│   └── build-web.sh         # Builds packages/web to wasm32-unknown-unknown and emits hashed web/dist/
├── tests/
│   ├── run.sh               # Full backend build + Blood tests + lint + adversarial Python suites
│   ├── e2e_browser.py       # Real headless Chromium E2E (1440×900 dark/light, drag-and-drop, mobile 390×844, CSS guards)
│   ├── integration_adv*.py  # Adversarial backend concurrency, lease, burst, rollback & migration suites
│   └── integration_web_auth.py # Same-origin cookie, CSRF, CSP & SPA fallback tests
└── docs/                    # Architecture, frontend, design system & migration specs
```

## Build and test

Requires Blood `0.0.25` and Clang 16+.

```sh
blood pkg fetch
blood check
blood test
blood lint
BLOOD_CPU=generic blood build todo.app.main -o bin/todo --release
./scripts/build-web.sh
```

Run integration & browser E2E suites:

```sh
sh tests/run.sh                # backend build + Blood tests + lint + adversarial suites (rebuild --release afterward)
python3 tests/e2e_browser.py   # real headless Chromium: dark/light board, pointer DnD, dialog, list, inbox, mobile
```

## Quick start

```sh
# 1. Bootstrap the owner token (local interactive TTY or first token in an empty DB)
./bin/todo token create marvin --actor human --caps read,write,move,claim,comment,delete,admin

# 2. Provision a board and create cards
./bin/todo board ensure morning-plate --title "Morning Plate" --policy outreach --wip-limit 3 \
  --human-only-col done --human-only-col replied \
  --col today:Today:active:default --col follow-up:Follow-Up:waiting \
  --col replied:Replied:replied --col not-now:"Not Now":parked --col done:Done:done

./bin/todo card upsert morning-plate D-001 --title "Mollie — Senior Backend Engineer" \
  --body-file card.md --meta '{"company":"Mollie"}' --step "Sent Touch 1"

# 3. Serve the HTTP API + blood-web SPA on the same origin
./bin/todo serve --db ~/data/todo/todo.db --listen 127.0.0.1:8013 --web-dir web/dist
# Add --secure-cookies when serving over HTTPS (or behind X-Forwarded-Proto: https)
```

Tokens are read in order: `--token-file` > `TODO_TOKEN_FILE` > `TODO_TOKEN` > `~/.config/todo/token`. Browser login exchanges the human token for an `HttpOnly; SameSite=Lax` session cookie (`todo_session`) guarded by CSRF checks; `todo token revoke <name>` invalidates sessions immediately.

## Remotes

- **Primary:** Forgejo (`https://git.m4marvin.com/m4marvin/bloodban`)
- **Mirror:** GitHub (`https://github.com/M4Marvin/bloodban`)

## Planned / TODO

- [ ] Cut tagged releases simultaneously to both Forgejo and GitHub (release binaries + hashed `web/dist` bundle).
- [ ] Optional VPS cutover from Vikunja + `fizzy-ui` (`todo migrate-vikunja`, `todod.service`, Cloudflare/Caddy swap).

## Known deviations / v1 limits

- Transport RPC uses JSON envelopes (`/api/rpc` on HTTP and local direct store) instead of Unix socket `bind.Pack` framing; full REST surface is at `/api/...`. `/api/rpc` enforces auth and returns HTTP 401 when unauthenticated.
- Transport selection: `--local`, `--transport <auto|http|local>`, `TODO_TRANSPORT`, or `transport = "..."` in `config.toml` (default `auto`).
- `todo serve --listen host:port` (default `127.0.0.1:8013`) accepts IPv4 literals or `localhost`. Other hostnames and IPv6 are intentional v1 scope limits.
- Tokens use `std.Redacted<str>` in config/runtime and SHA-256 (`std.crypto`) + OS `getentropy` (`std.sys.Random`).
- `VerifiedAuth` and `AuditedCard` are sealed linear types constructed only inside `packages/store`.
- Expired leases are reaped lazily on `claim_next`; long-poll `events?wait=` is polled in the HTTP handler (capped at 60s).
- `todo outreach fetch` is a generic HTTP fetcher (HN Algolia by default); external Python tracker pipelines remain external.
- SQLite search uses escaped `LIKE` filters (`ESCAPE '\'`) while maintaining FTS5 tables/triggers.
