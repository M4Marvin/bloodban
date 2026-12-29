# From-Scratch Replacement Plan: Own Task & Outreach Board (`todo.m4marvin.com`)

> **Goal:** Replace **Vikunja + `fizzy-ui` + `vja`** with **one tiny, coherent, self-hosted system** (SQLite + HTTP API + embedded Web UI + native CLI) built specifically for Marvin's workflows — zero Vikunja schema quirks, zero `PUT` data wipes, zero orphaned `"Maybe?"` cards, zero headless auth hangs, and 1-tap mobile/desktop outreach execution.  
> **Companion Docs:** [VIKUNJA_AUDIT_REPORT.md](VIKUNJA_AUDIT_REPORT.md) · [VIKUNJA_CLI_SPEC.md](VIKUNJA_CLI_SPEC.md)  
> **Language-Agnostic:** Designed for a single deployable binary/runtime (**Rust + Axum + SQLite**, **Go + net/http + SQLite**, or **Bun/TypeScript + SQLite** — ~1,500–2,500 LOC total).

---

## 1. Why Build From Scratch (5 Vikunja Design Flaws Eliminated Permanently)

| Vikunja Flaw (Proven in Audit) | From-Scratch Invariant |
|---|---|
| **Split Task / View / Bucket model** (`bucket_id: 0` orphans → synthetic `"Maybe?"` column) | Every card has a non-null `column_id` FK on a board. **Orphaned cards are impossible at the DB schema level.** |
| **Dual truth (`done` bool vs `done_bucket_id`)** + no Skip/Replied states | Every column has a typed **`kind`**: `active \| waiting \| replied \| parked \| done`. Moving a card IS the state transition (single source of truth). |
| **`PUT /tasks/{id}` wipes omitted fields** (destroyed `#393` description/due/priority) | **No full-replace `PUT` on cards exists.** Mutations are strictly partial `PATCH` (omitted keys untouched; explicit `null` clears). |
| **Fragile `[D-xxx]` title-regex & `updated DESC` sort inversion** | First-class **`external_key`** (`UNIQUE(board_id, external_key)`) for idempotent upsert + explicit **`rank` (REAL)** for deterministic ordering (`Slot 1` always on top, independent of edits). |
| **JWT expiry in headless cron + open public signup** | **Single-owner architecture** (no `/register` route exists) + static SHA-256-hashed **API tokens** for CLI/cron + HttpOnly session cookie for browser. |

---

## 2. System Topology (One Service, One Database, Zero Sprawl)

```
Browser / Phone (https://todo.m4marvin.com)
        │  (Cloudflare Tunnel -> 127.0.0.1:8013)
        ▼
┌──────────────────────────────────────────────────────────┐
│  Single Binary: `todod` (HTTP API + Embedded Static UI)  │
│  Listens: 127.0.0.1:8013  ·  DB: ~/data/todo/todo.db     │
│  Mode: SQLite WAL + foreign_keys=ON + FTS5 search        │
└───────────────▲──────────────────────────────────────────┘
                │  Direct localhost HTTP (zero CF, <2ms)
                │  Bearer API token (~/.config/todo/token)
┌───────────────┴──────────────────────────────────────────┐
│  CLI: `todo` (thin client or subcommand of same binary)  │
│  Used by: Marvin, outreach_daily.sh, OpenCode agents     │
└──────────────────────────────────────────────────────────┘
```

**Replaces:** `vikunja` container + `fizzy-ui` Caddy container + `vja` Python tool + `curl` bucket hacks.  
**Backup:** Daily `sqlite3 todo.db ".backup ..."` inside existing `/home/marv/bin/backup-vps.sh`.

---

## 3. Canonical SQLite Schema (7 Tables, Strict Integrity)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE owner (
  id            INTEGER PRIMARY KEY CHECK (id = 1), -- single-owner enforced by DB
  username      TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,                      -- Argon2id
  totp_secret   TEXT,                               -- optional TOTP
  created_at    TEXT NOT NULL
);

CREATE TABLE api_tokens (
  id           INTEGER PRIMARY KEY,
  name         TEXT NOT NULL UNIQUE,                -- e.g. "vps-outreach", "beast-cli"
  token_hash   TEXT NOT NULL UNIQUE,                -- SHA-256 hex of raw bearer token
  scope        TEXT NOT NULL DEFAULT 'rw',          -- 'ro' | 'rw'
  created_at   TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at   TEXT
);

CREATE TABLE boards (
  id         INTEGER PRIMARY KEY,
  slug       TEXT NOT NULL UNIQUE,                  -- e.g. "morning-plate", "infra", "health"
  title      TEXT NOT NULL,
  position   REAL NOT NULL DEFAULT 1000.0,
  archived   INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE columns (
  id         INTEGER PRIMARY KEY,
  board_id   INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  slug       TEXT NOT NULL,                         -- e.g. "today", "follow-up", "replied", "not-now", "done"
  title      TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN ('active', 'waiting', 'replied', 'parked', 'done')),
  is_default INTEGER NOT NULL DEFAULT 0,            -- new cards default here
  position   REAL NOT NULL DEFAULT 1000.0,
  UNIQUE(board_id, slug)
);

CREATE TABLE cards (
  id           INTEGER PRIMARY KEY,
  board_id     INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  column_id    INTEGER NOT NULL REFERENCES columns(id), -- NEVER NULL -> zero orphans
  external_key TEXT,                                -- e.g. "D-007", "FU1:D-001", "WEEKLY:2026-W52"
  title        TEXT NOT NULL,
  body_md      TEXT NOT NULL DEFAULT '',
  steps_json   TEXT NOT NULL DEFAULT '[]',          -- [{"id":"s1","text":"...","done":false}]
  tags_json    TEXT NOT NULL DEFAULT '[]',          -- [{"name":"outreach","color":"#3b82f6"}]
  meta_json    TEXT NOT NULL DEFAULT '{}',          -- arbitrary structured metadata (company, region, contact_url)
  starred      INTEGER NOT NULL DEFAULT 0,
  due_at       TEXT,                                -- RFC 3339 with TZ or NULL
  rank         REAL NOT NULL DEFAULT 1000.0,        -- lower = higher in column (Slot 1=100, Slot 2=200, Slot 3=300)
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  closed_at    TEXT,                                -- auto-set when column.kind='done', cleared otherwise
  UNIQUE(board_id, external_key)
);

CREATE INDEX idx_cards_board_col_rank ON cards(board_id, column_id, rank);

CREATE TABLE comments (
  id         INTEGER PRIMARY KEY,
  card_id    INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  body_md    TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE events (
  id           INTEGER PRIMARY KEY,
  board_id     INTEGER NOT NULL,
  card_id      INTEGER,
  external_key TEXT,
  kind         TEXT NOT NULL,                       -- 'created'|'patched'|'moved'|'step_toggled'|'deleted'|'tidied'
  from_col     TEXT,                                -- column slug
  to_col       TEXT,                                -- column slug
  to_kind      TEXT,                                -- column kind ('done'|'parked'|'replied'...)
  actor        TEXT NOT NULL,                       -- 'web' | 'token:<name>'
  created_at   TEXT NOT NULL
);

-- Optional FTS5 virtual table for instant cross-board search (<2ms)
CREATE VIRTUAL TABLE cards_fts USING fts5(title, body_md, content='cards', content_rowid='id');
```

**Why this schema is rock-solid:**
- **`id = 1` on `owner`:** Literally impossible for a second account to be registered even by bug.
- **`column_id NOT NULL` + `columns.kind`:** Every card lives in a real column with unambiguous machine semantics (`done`, `parked`, `replied`, `waiting`, `active`).
- **`UNIQUE(board_id, external_key)`:** Idempotent upsert (`D-007`, `FU1:D-001`) works even if you rename the card title in the UI!
- **`rank REAL`:** Reordering or pushing `Slot 1 (100) → Slot 2 (200) → Slot 3 (300)` is deterministic forever — editing a card NEVER scrambles column order!
- **`events` table:** Gives you free undo history, funnel analytics, and cursor-based incremental sync (`GET /api/boards/morning-plate/events?since_id=42`).

---

## 4. Minimal HTTP API Contract (~14 Endpoints, Strict JSON)

Every response is JSON; auth is either HttpOnly session cookie (`__Host-todo_session`, SameSite=Lax, Secure) OR `Authorization: Bearer <token>`. CSRF origin check enforced on cookie-authenticated writes; Bearer tokens bypass CSRF.

| Method & Path | Purpose & Key Semantics |
|---|---|
| `GET /api/health` | `{ok: true, version, db_ok: true}` (unauthenticated, for healthchecks/Caddy). |
| `POST /api/auth/login` | `{username, password, totp?}` → sets HttpOnly session cookie (rate-limited: 5 tries/15 min). |
| `POST /api/auth/logout` | Clears session cookie. |
| `GET /api/auth/me` | `{username, actor}` (verifies cookie or bearer token). |
| `GET /api/boards` | List boards with columns and per-column open card counts. |
| `POST /api/boards` | Create board (`{slug, title, columns?: [...]}`). |
| `PUT /api/boards/{slug}/columns` | Declarative column setup (creates/updates/orders columns by `slug`; safe & idempotent). |
| `GET /api/boards/{slug}/cards` | Single-shot board load (`?column=&tag=&q=&include_done=false`) — returns `{board, columns, cards[]}` sorted by `starred DESC, rank ASC`. **Zero pagination cliffs for normal boards.** |
| `POST /api/boards/{slug}/cards` | Create card (defaults to board's `is_default=1` column; auto-computes `rank`). |
| `PUT /api/boards/{slug}/cards/by-key/{key}` | **Idempotent upsert by `external_key`** — creates if absent, or updates specified fields if present (never duplicates!). |
| **`PATCH /api/cards/{id}`** | **Strict partial update** (`title`, `body_md`, `steps`, `tags`, `meta`, `starred`, `due_at`, `rank`). Omitted fields NEVER touched! |
| `POST /api/cards/{id}/move` | `{column: "<slug|id>", board?: "<slug>", rank?: <num>}` — atomically updates `column_id`, `rank`, sets/clears `closed_at` from `column.kind`, appends `events` row. |
| `DELETE /api/cards/{id}` | Delete card + append `deleted` event. |
| `POST /api/cards/{id}/comments` | Append comment `{body_md}`. |
| `POST /api/boards/{slug}/tidy` | `{older_than_days: 14, from_kinds: ["active"]}` → moves stale cards to board's `parked` (`Not Now`) column. |
| `GET /api/boards/{slug}/events` | `?since_id=N` → incremental event feed for `outreach_sync` / webhooks. |

---

## 5. Web UI Design (Keep What You Love About `fizzy-ui`, Fix What Hurt)

Keep the fast, calm Catppuccin dark aesthetic and keyboard shortcuts from `fizzy-ui` — only ~800–1,200 lines of clean TypeScript/React (or Solid/Preact/vanilla) with **zero TipTap/ProseMirror bloat**:

1. **Kanban Board View:**
   - Renders columns strictly from `board.columns` (`Today`, `Follow-Up`, `Replied`, `Not Now`, `Done`) — never a synthetic `"Maybe?"` column.
   - Cards sorted by **`starred DESC, rank ASC`** (Slot 1 stays on top even after you open/edit it).
   - **One-tap card actions right on the card & dialog:**
     - `✓ Done` (moves to `done` column → logs `sent`)
     - `↷ Not Now` (moves to `parked` column → logs `skipped`, **zero guilt, zero streak pollution**)
     - `💬 Replied` (moves to `replied` column → stops automated follow-ups immediately!)
2. **Card Dialog Built for Outreach Ergonomics:**
   - Safe Markdown renderer (DOMPurify + `target="_blank" rel="noopener noreferrer"` on links).
   - **1-Tap Copy Button on EVERY `<pre>` fenced code block** with live character/word badge (e.g., `Copy · 198 chars`) + `Copied!` toast — turns LinkedIn/email sending on phone or laptop into 1 tap!
   - **First-class interactive `steps` checkboxes** (`PATCH /api/cards/{id}` updates `steps` without touching `body_md`).
   - Quick-open external URL chips at the top of the card (`Role ↗`, `Contact ↗`, `Proof ↗`, `Resume ↗`) read cleanly from `meta_json`!
   - Keyboard shortcuts preserved: `e` edit, `d` done, `n` not now, `r` replied, `s` star, `/` search, `Esc` close.
3. **Security Headers (keep your existing hardened CSP):**
   - `Content-Security-Policy` same-origin scripts, `X-Content-Type-Options: nosniff`, `frame-ancestors 'none'`, **HttpOnly cookie** instead of `localStorage` bearer token (eliminating XSS token theft!).

---

## 6. Native CLI (`todo`) & Agent Ergonomics

Every command supports `--json`, `--dry-run`, `--api-url`, `--token-file`, and deterministic exit codes (`0` ok, `1` error, `2` auth, `3` not found, `4` validation, `5` network). **Never prompts stdin when non-TTY.**

```sh
# Server admin (VPS)
todod serve --listen 127.0.0.1:8013 --db ~/data/todo/todo.db
todod init-owner --username marvin                      # interactive once; creates owner id=1
todod token create vps-outreach --scope rw              # prints raw token once, stores SHA-256

# Declarative board provisioning
todo board ensure morning-plate --title "Morning Plate" \
  --col today:Today:active:default \
  --col follow-up:Follow-Up:waiting \
  --col replied:Replied:replied \
  --col not-now:"Not Now":parked \
  --col done:Done:done

# Daily automation (idempotent upsert + guaranteed Slot 1..3 order)
todo card upsert morning-plate D-007 \
  --column today --rank 100 \
  --title "Mollie — Senior Backend Engineer (NL)" \
  --tag "outreach:#3b82f6" \
  --step "Sent Touch 1 connect note" \
  --step "Filled 2-min career form (after reply)" \
  --meta '{"company":"Mollie","role":"Senior Backend Engineer","contact_url":"...","job_url":"...","proof_url":"..."}' \
  --body-file - < card.md

# Single-call sync state for outreach_daily.sh
todo board cards morning-plate --include-done --json
# or incremental:
todo events morning-plate --since-id 42 --json

# Fast human actions
todo card ls morning-plate
todo card move 14 --to not-now
todo card done 12
todo card reply 12
todo doctor                                             # checks health, auth, WAL, FKs, disk
```

**Bonus:** Because `meta_json` holds `company`, `contact_url`, `job_url`, `proof_url`, and `external_key` holds `D-007`, **`scripts/outreach_vja.py` drops from 500 lines to ~60 lines** (and `outreach_daily.sh` never needs title regex parsing again!).

---

## 7. Non-Goals (Explicit Anti-Bloat Guardrails — Never Build These)

Keep this app **small, fast, and maintainable for 5 years**. Explicitly **DO NOT build**:
- ❌ Multi-user teams, orgs, permissions, public registration, or OAuth providers.
- ❌ Gantt charts, CalDAV, recurring-task CRON engines, email notifications, or file attachments (link URLs instead).
- ❌ Rich-text WYSIWYG editors (TipTap/ProseMirror) — plain Markdown textarea + clean preview beats buggy rich-text every time.
- ❌ Real-time WebSockets / CRDT sync — simple `fetch` + TanStack Query / invalidate-on-focus is instant for 1 user.
- ❌ Custom migration frameworks or ORMs — plain versioned `.sql` files (`PRAGMA user_version`) + parameterized SQL.

---

## 8. Build Order: 6 Clean Milestones (`git init` → Live Cutover)

| Milestone | Scope | Done Criteria |
|---|---|---|
| **M1 — Core DB + API Server** | SQLite schema + `owner`/`api_tokens` auth + all 14 HTTP endpoints + strict `PATCH`-only semantics + `events` log. | 12 automated API contract tests green (partial `PATCH` never wipes, `external_key` upsert idempotent, `column_id NOT NULL`, `move` syncs `closed_at`, `401` on bad token, single-owner enforced, FTS5 search). |
| **M2 — Native `todo` CLI** | Thin CLI (`board ensure`, `card ls/show/upsert/patch/move/done`, `events`, `doctor`) with `--json`, `--dry-run`, stdin `--body-file -`, non-TTY fail-fast exit `2`. | CLI integration tests green against live test server; zero token leaks in logs/dry-run. |
| **M3 — Clean Web UI (`fizzy-ui` successor)** | Board view (`starred DESC, rank ASC`), Card Dialog with **1-tap `<pre>` Copy buttons + char count**, URL chips from `meta_json`, interactive `steps`, 1-click `Done` / `Not Now` / `Replied`, mobile-responsive, embedded in binary. | Desktop (`1440×900`) + mobile (`390×844`) verified via `browse`: click `Done` → reload → confirm `body_md`, `steps`, `due_at` 100% intact; click Copy → clipboard matches exact text. |
| **M4 — One-Shot Vikunja Importer** | `todo migrate-from-vikunja --vikunja-url http://127.0.0.1:8014/api/v2 --token-file ~/.config/vja/token.json` — imports active boards (`Inbox`, `Job`, `Learning`, `Socials`, `Infra`, `Health`, `Morning Plate`, optionally archiving `#8 Applications`), preserving buckets, descriptions, labels, comments, and `done` status. | Dry-run count matches live Vikunja counts; live import verified idempotent on re-run. |
| **M5 — VPS Deploy & Cutover** | Deploy `todod` as systemd user service (`127.0.0.1:8013`), swap Cloudflare Tunnel / Caddy route for `todo.m4marvin.com`, keep Vikunja container stopped (not deleted) for 30 days as instant rollback. | `https://todo.m4marvin.com` loads clean UI; `todo doctor` exits `0`; `/api/auth/register` returns `404`. |
| **M6 — Cut Over `Career` Outreach Sync** | Update `scripts/outreach_vja.py` (or replace with `scripts/outreach_todo.py`) to call `todo card upsert` + `todo board cards --json`; remove `vja` dependency; disable `lenny-jobs-daily.sh`. | End-to-end test: `outreach_daily.sh --force` → Slot 1 at top of `Today` → click `Not Now` → next sync marks `skipped`; click `Replied` → pauses follow-ups; click `Done` → increments streak + schedules Tue–Thu bumps. |

---

## 9. Recommended Tech Stack (If Picking Today)

Since Marvin is actively building flagship Rust systems (`omamic`, `swapdock`):
- **Option A (Fastest to ship — 1 weekend):** **Bun + TypeScript** (`bun:sqlite` built-in, zero build toolchain for backend, Vite/React or Preact UI, compiles to single binary with `bun build --compile`).
- **Option B (Portfolio flagship — fits your Rust story):** **Rust (`axum` + `rusqlite` bundled SQLite + `rust-embed` static UI + `clap` CLI in one binary)** — ~15 MB static binary, <10 MB RAM on VPS, doubles as another real self-hosted Rust proof!
- **Option C (Boring & rock-solid):** **Go (`net/http` + `modernc.org/sqlite` + `embed.FS`)** — zero CGO, single static binary, compiles in 1 second.

> **Counselor Timing Note (Important):** Do **not** build this *instead of* sending your 15-minute `Morning Plate` cards during the **Jan 1–10, 2027 HN / `r/rust` hiring wave**. Ship the 10-minute `fizzy-ui` `PUT → PATCH` fix + disable Vikunja registration first, send your daily 1–3 outreach messages, and use building this replacement as your guilt-free **evening/weekend reward after your sends are logged**.
