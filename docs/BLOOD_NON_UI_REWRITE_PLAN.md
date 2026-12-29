# Blood-Native Master Architecture & Implementation Plan (`v0.0.25`): `todo` — Single-User + Multi-Agent Task & Outreach Engine

> **Purpose:** Comprehensive, from-scratch engineering blueprint to replace **Vikunja + `fizzy-ui` + `vja` + Python outreach scripts + `lenny-jobs-daily.sh`** with **one native Blood binary (`todo`)** built specifically for **1 Human (`human:marvin`) + N Concurrent AI Agents (`agent:*`)**.  
> **Scope:** Non-UI only (**zero web UI, zero TUI**). Single binary providing: single-writer SQLite WAL daemon (`todo serve`), Human & Agent CLI (`todo <cmd>`), outreach engine (`todo outreach`), stdio MCP server (`todo mcp`), and one-shot Vikunja v2 migrator (`todo migrate-vikunja`).  
> **Target Audience:** Both Marvin (architecture sign-off) and implementing coding agents (spoon-fed schemas, types, invariants, wire formats, SQL predicates, file tree, and named tests — zero guesswork).  
> **Companion Docs:** [VIKUNJA_AUDIT_REPORT.md](VIKUNJA_AUDIT_REPORT.md) · [VIKUNJA_CLI_SPEC.md](VIKUNJA_CLI_SPEC.md) · [TODO_FROM_SCRATCH_PLAN.md](TODO_FROM_SCRATCH_PLAN.md)  
> **Blood Baseline:** `v0.0.25` (`/home/marvin/Downloads/blood_skills` & `~/.gemini/config/skills/blood`).

---

## Table of Contents

1. [Mental Model Shift: Designing for 1 Human + N Agents](#1-mental-model-shift-designing-for-1-human--n-agents)
2. [System Topology, Trust Boundaries & Identity Resolution](#2-system-topology-trust-boundaries--identity-resolution)
3. [Canonical SQLite Schema (Copy-Paste Ready DDL)](#3-canonical-sqlite-schema-copy-paste-ready-ddl)
4. [Blood Domain Types, Sealed Linear Proofs & Executable Contracts](#4-blood-domain-types-sealed-linear-proofs--executable-contracts)
5. [Algebraic Service Stack, Layer Ordering & Execution Topologies](#5-algebraic-service-stack-layer-ordering--execution-topologies)
6. [Multi-Agent Coordination Protocols (OCC, Leases, Handoffs, Undo)](#6-multi-agent-coordination-protocols-occ-leases-handoffs-undo)
7. [Complete Wire Protocols (Unix Binary RPC & Tailscale HTTP API)](#7-complete-wire-protocols-unix-binary-rpc--tailscale-http-api)
8. [Complete CLI (`todo`) & 10-Tool MCP (`todo mcp`) Specification](#8-complete-cli-todo--10-tool-mcp-todo-mcp-specification)
9. [Outreach Domain Module (`BoardPolicy.Outreach` & `todo outreach`)](#9-outreach-domain-module-boardpolicyoutreach--todo-outreach)
10. [One-Shot Vikunja v2 Importer (`todo migrate-vikunja`)](#10-one-shot-vikunja-v2-importer-todo-migrate-vikunja)
11. [Daemon Concurrency, Memory Budgets & Blood Hygiene Rules](#11-daemon-concurrency-memory-budgets--blood-hygiene-rules)
12. [Exact Workspace File Tree & Phased Build Plan (M0–M5)](#12-exact-workspace-file-tree--phased-build-plan-m0m5)
13. [7-Layer Verification Matrix (Exact Named Test Cases)](#13-7-layer-verification-matrix-exact-named-test-cases)
14. [Explicit Non-Goals & Agent Reference Index](#14-explicit-non-goals--agent-reference-index)

---

## 1. Mental Model Shift: Designing for 1 Human + N Agents

Most task tools fail when paired with AI agents because they are **multi-user web apps** shoehorned into agent scripts. In a **single-user + agents** setup running privately on a VPS + Tailscale mesh with zero public UI:

- **What disappears permanently:** `owner` password hashes, Argon2id, TOTP, login endpoints, `/register`, HttpOnly cookies, CSRF checks, web login brute-force rate-limiters, multi-tenant orgs, RBAC role-join tables, and TipTap/rich-text editors.
- **What becomes first-class:**
  1. **Actor Duality (`Human` vs. scoped `Agent`):** One human owner (`human:marvin`) has full authority (human-only columns, approve, undo, rollback, token admin, purge). Every agent (`agent:opencode`, `agent:antigravity`, `agent:outreach-cron`, `agent:fleet-exec`) is a named, board-scoped, capability-limited, burst-capped identity.
  2. **Race Safety Between Human & Parallel Agents:** Multiple OpenCode/Fleet workers, cron timers, and Marvin's own terminal hit the same board concurrently. Optimistic concurrency (`version`) stops stale agents from clobbering human edits; atomic TTL-leased claiming (`claim_next`) stops parallel agents from duplicating work; single-writer daemon serialization eliminates `SQLITE_BUSY` storms.
  3. **Asynchronous Human-in-the-Loop Handoff:** Agents run autonomously until they hit judgment, approval, send-confirmation, or auth, then execute `card handoff` (releasing their lease and surfacing a crisp prompt + options + artifact link in `todo inbox`). Marvin clears blockers in 2 minutes via `todo approve`, and agents resume automatically.
  4. **Blast-Radius Containment & Instant Undo:** Agents cannot hard-delete cards, cannot cross board boundaries, cannot forge human sends/replies, and cannot loop-spam writes. Every mutation records `before_json` / `after_json` snapshots so Marvin can reverse a single event (`todo undo <id>`) or an entire buggy agent run (`todo rollback --actor agent:foo --since 15m`) in one command.
  5. **Token-Lean Agent Reads & Self-Correcting Errors:** Compact list projections drop multi-KB `body_md` by default (saving 80%+ prompt tokens), `next --claim` fetches and claims in 1 round-trip, `events --since-id --wait` avoids polling spam, and every failure returns a uniform JSON envelope (`code`, `retryable`, `hint`, `details`) + deterministic exit code (`0..6`).

### Real Failure Modes Converted Into Blood Compile-Time / Runtime Guarantees

| Real Failure Mode (Audit + Multi-Agent) | Ordinary Language Fix | **Blood-Native Guarantee (`v0.0.25`)** |
|---|---|---|
| **Agent overwrites human edit** with stale 30s-old context | Last-write-wins (silent corruption) | Mandatory `expect_version` for `Actor.Agent` checked inside `WriteTx` + `fails { Conflict }` (HTTP `409`, CLI exit `6`) returning `current_version` & `last_actor`. |
| **Two parallel Fleet/OpenCode agents grab the same task** | Prompt prayer | Atomic `claim_next` inside `WriteTx` + `type LeaseSecs = u64 where self >= 30 && self <= 3600` (crashed agent leases auto-expire; zero permanent deadlocks). |
| **Agent touches wrong board, purges cards, or closes human-only outreach** | Prompt instructions | **Sealed `linear struct VerifiedAuth`** `(Actor, ScopeBoards, CapSet, burst_limit)` + outermost forwarding layer **`TodoStore.PolicyGuard`** (`..`) — unbypassable across CLI, HTTP, Unix RPC, and MCP. |
| **Looping agent spams 500 writes/min** | Notice hours later | Per-agent sliding-window **`BurstTracker`** inside `PolicyGuard` (`max_writes_per_min` → `BurstExceeded`, HTTP `429`, exit `4`). |
| **Agent retries timed-out write → duplicate card/comment** | Ad-hoc dedupe | **`idempotency_key`** (`UNIQUE(actor, idempotency_key)` in `events`) + **`external_key`** (`UNIQUE(board_id, external_key)`) verified inside `WriteTx`. |
| **Weak LLM pushes bad outreach card** (`Staff SWE`, large-co `CTO`, >280c note) | Hope bash script ran | **Sealed `linear struct AuditedCard`** (only `todo.gate.audit_draft` can construct it) required by `TodoStore.upsert_outreach` whenever `board.policy == .Outreach`. |
| **`PUT` wipes omitted fields** (proven Vikunja `#393` bug) | Code review | **No full-replace type exists.** `CardPatch` uses `Option<T>` / `PatchOpt<T>` + `ensures` contract on `apply_patch` proving omitted fields stay bit-identical. |
| **Vikunja `bucket_id: 0` orphans & `done` vs bucket drift** | Workaround scripts | `column_id NOT NULL` FK in SQLite + `apply_move` `ensures` contract enforcing `(dest_col.kind is .Done) == out.closed_at.is_some()`. |
| **Uncommitted SQLite tx or leaked FD on error path** | `try/finally` | **Sealed `linear struct WriteTx`** (`errdefer todo.store.rollback(move tx)`) + linear `std.os.Fd` (`defer std.sys.Fs.close_quiet(move fd)`). |
| **Silent heap clones / slow parses / flaky concurrency tests** | Manual profiling + sleeps | `std.mem.Arena` per request + `std.json.Cursor` + `@budget(max_heap_allocs: 0)` test wrappers + `Tasks.Deterministic` + `SimNet` + `SimClock` + `pkg/verify`. |

---

## 2. System Topology, Trust Boundaries & Identity Resolution

### 2.1 Live Deployment Topology

```
┌────────────────────────────────────────────────────────────────────────────┐
│  Beast / MacBook (Marvin's workstations + OpenCode / Antigravity agents)   │
│                                                                            │
│  [Marvin TTY CLI: `todo inbox`, `todo approve`, `todo card show --copy`]   │
│     └─ Authorization: Bearer <human:marvin token>                          │
│  [OpenCode / Antigravity MCP: `todo mcp` (stdio)]                          │
│     └─ TODO_TOKEN_FILE=~/.config/todo/tokens/agent-opencode.tok            │
│                               │                                            │
│                               │  Tailscale WireGuard (encrypted L3)        │
│                               │  HTTP/1.1+2 JSON -> http://hetzner-vps:8013│
└───────────────────────────────┼────────────────────────────────────────────┘
                                ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  Hetzner VPS (`marv`, systemd user service `todod.service`)                │
│                                                                            │
│  ┌──────────────────────────────────────────────────────────────────────┐  │
│  │  Single Binary: `todo serve`                                         │  │
│  │   • HTTP listener: 127.0.0.1:8013 (and/or Tailscale IP:8013)         │  │
│  │   • Unix socket:   /run/user/$UID/todo.sock (mode 0600, bind.Pack)   │  │
│  │   • Single-writer SQLite WAL pool: ~/data/todo/todo.db               │  │
│  │   • Maintenance fiber: WAL checkpoint + expired-lease reaper         │  │
│  └────────────▲──────────────────────────────▲──────────────────────────┘  │
│               │ Unix RPC (<0.5ms)            │ Unix RPC (<0.5ms)           │
│  [VPS SSH Human TTY]                [VPS Agents & Systemd Timers]          │
│   `todo inbox` (no token ->          `outreach-daily.timer` / local MCP    │
│    local UID `human:marvin`)          TODO_TOKEN_FILE=.../outreach.tok     │
│                                       (explicit scoped `agent:*` token!)   │
└────────────────────────────────────────────────────────────────────────────┘
```

### 2.2 Security & Crypto Rules (Mandatory per `blood_skills/SKILL.md`)
1. **NEVER use unaudited pure-Blood crypto or TLS** (`std.crypto`, `std.hash` BLAKE3, `pkg/bls`, `pkg/jwt`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`, `pkg/tls`, `pkg/http/tls`) in production.
2. **Token generation, hashing, and verification** MUST use **`pkg/crypto.openssl`** (OpenSSL 3 CSPRNG for 32-byte random tokens encoded as `todo_tok_<64-hex>`, SHA-256 hashing before DB storage, constant-time digest comparison).
3. **Zero secret leaks:** Wrap raw tokens in **`std.Redacted<str>`** across config, CLI, RPC envelopes, HTTP headers, and logs. Never print raw tokens in `--dry-run`, `--verbose`, `Stdio.eprintln`, or `std.Log`.
4. **Transport encryption:** Never expose `8013` to the public internet. Local VPS traffic stays on Unix domain socket (`0600`) or `127.0.0.1`; remote Beast/MacBook traffic rides **Tailscale WireGuard** (binding to `127.0.0.1:8013` + `tailscale serve` or binding directly to the VPS Tailscale `100.x.y.z:8013` interface).
5. **HashDoS safety:** Parse untrusted HTTP headers, query params, and JSON maps into **`std.SecureMap`** (keyed SipHash-1-3), never unseeded `std.Map`.

### 2.3 Exact Authentication & Identity Precedence (Zero Ambiguity)

On every request, the server resolves `VerifiedAuth` using this exact deterministic ladder:

| Entry Path | Token Present? | TTY / Peer Condition | Resolved `VerifiedAuth` | If Fails |
|---|---|---|---|---|
| **HTTP (`pkg/http`)** | Required (`Authorization: Bearer <tok>`) | Any | Token's `(actor_kind, actor_id, allowed_boards, caps, burst_limit)` from `tokens` table where `revoked_at IS NULL` | `401 Unauthorized` (CLI exit `2`) |
| **Unix Socket (`todo.sock`, `0600`)** | **Yes** (in `RpcEnvelope.token`) | Any | Token's exact scoped `(actor_kind, actor_id, ...)` — **even on VPS, agents MUST pass their token** | `AuthFailed` (CLI exit `2`) |
| **Unix Socket (`todo.sock`, `0600`)** | **No** | Owner UID (`0600` socket + `SO_PEERCRED` when available) AND `is_tty == true` (or explicit `--as-human` flag on local TTY) | Implicit `Actor.Human("marvin")`, `ScopeBoards.All`, `CapSet.all()`, `burst_limit = 0` | Non-TTY without token fails closed with `AuthFailed` (exit `2`)! |
| **`todo mcp` (stdio)** | **Mandatory** (`TODO_TOKEN_FILE` or `TODO_TOKEN`) | Must resolve to `actor_kind == 'agent'` (unless explicit `--allow-human-mcp` override, never default) | Scoped `Actor.Agent` | Refuses startup, exits `2` immediately! |
| **Emergency `--local` direct DB** | Optional `--token-file` | Direct file access to `todo.db` | Token's scope if passed; else `Actor.Human("marvin")` on interactive TTY | Refuses non-TTY without token unless `--as-human` |

> **Why this rule matters:** On the VPS, Marvin's interactive shell, cron jobs (`outreach_daily.sh`), and local OpenCode workers all run as Linux user `marv`. Requiring **non-TTY callers and `todo mcp` to supply an explicit token** guarantees local agents NEVER silently inherit `human:marvin` admin rights just because they share the same Linux UID!

### 2.4 Configuration File & Environment Precedence

Precedence (highest wins): **CLI flags > Environment variables > `$XDG_CONFIG_HOME/todo/config.toml` (default `~/.config/todo/config.toml`) > Built-in defaults**.

```toml
# ~/.config/todo/config.toml
# Transport mode: "auto" (use unix socket if present, else http), "unix", "http", or "local"
transport = "auto"
socket_path = "/run/user/1000/todo.sock"
api_url = "http://hetzner-vps:8013"
db_path = "~/data/todo/todo.db"

# Token loading priority: --token-file > TODO_TOKEN_FILE > TODO_TOKEN > token_file below
# Humans on VPS interactive TTY can leave token_file unset (uses local Unix socket).
# Agents and remote machines ALWAYS point to a chmod 0600 token file.
token_file = "~/.config/todo/token"

timezone = "Asia/Kolkata"
default_board = "inbox"
timeout_secs = 15
retries = 2                    # Retries idempotent reads & idempotency-keyed writes on 5xx/timeout
```

Environment variables: `TODO_TRANSPORT`, `TODO_SOCK`, `TODO_API_URL`, `TODO_DB`, `TODO_TOKEN`, `TODO_TOKEN_FILE`, `TODO_TZ`, `TODO_BOARD`, `TODO_RUN_ID`, `TODO_NON_INTERACTIVE=1`.

---

## 3. Canonical SQLite Schema (Copy-Paste Ready DDL)

Initialize every SQLite connection with:
```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
PRAGMA synchronous = NORMAL;
```
Track schema migrations via `PRAGMA user_version` (`1` for initial schema; plain versioned SQL strings in `packages/store/migrations.blood`, zero ORM).

### 3.1 Exact 7 Tables + Indexes + FTS5 Sync Triggers

```sql
-- 1. Scoped identities (1 human owner + N named agents)
CREATE TABLE tokens (
  id                  INTEGER PRIMARY KEY,
  name                TEXT NOT NULL UNIQUE,           -- "marvin-beast", "agent-opencode", "agent-outreach-cron"
  actor_kind          TEXT NOT NULL CHECK (actor_kind IN ('human', 'agent')),
  actor_id            TEXT NOT NULL UNIQUE,           -- "human:marvin" | "agent:opencode" | "agent:outreach-cron"
  token_hash          TEXT NOT NULL UNIQUE,           -- OpenSSL SHA-256 hex (64 lowercase hex chars)
  allowed_boards_json TEXT NOT NULL DEFAULT '"*"',    -- '"*"' or '["morning-plate","dev"]'
  caps_mask           INTEGER NOT NULL,               -- bitmask (see §3.2)
  max_writes_per_min  INTEGER NOT NULL DEFAULT 60,    -- 0 = unlimited (human default)
  created_at          TEXT NOT NULL,                  -- RFC 3339 UTC
  last_used_at        TEXT,
  revoked_at          TEXT
);

-- 2. Policy-driven boards
CREATE TABLE boards (
  id                   INTEGER PRIMARY KEY,
  slug                 TEXT NOT NULL UNIQUE,          -- lowercase [a-z0-9-], e.g. "morning-plate", "dev", "inbox"
  title                TEXT NOT NULL,
  policy               TEXT NOT NULL DEFAULT 'default' CHECK (policy IN ('default', 'outreach')),
  wip_limit            INTEGER CHECK (wip_limit IS NULL OR wip_limit >= 1),
  human_only_cols_json TEXT NOT NULL DEFAULT '[]',    -- e.g. '["done","replied"]'
  position             REAL NOT NULL DEFAULT 1000.0,
  archived             INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  created_at           TEXT NOT NULL
);

-- 3. Typed columns (eliminates Vikunja's split View/Bucket model permanently)
CREATE TABLE columns (
  id         INTEGER PRIMARY KEY,
  board_id   INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  slug       TEXT NOT NULL,                           -- "today", "in-progress", "needs-human", "follow-up", "replied", "not-now", "done"
  title      TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN ('active', 'in_progress', 'waiting_human', 'waiting', 'replied', 'parked', 'done')),
  is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
  position   REAL NOT NULL DEFAULT 1000.0,
  UNIQUE(board_id, slug)
);
CREATE INDEX idx_columns_board_pos ON columns(board_id, position, id);

-- 4. Cards (zero orphans, OCC version, TTL claims, human handoff, soft-delete)
CREATE TABLE cards (
  id               INTEGER PRIMARY KEY,
  board_id         INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  column_id        INTEGER NOT NULL REFERENCES columns(id), -- NEVER NULL -> orphans impossible
  external_key     TEXT,                              -- e.g. "D-007", "FU1:D-001", "GH:42", "VIKUNJA:388"
  title            TEXT NOT NULL,
  body_md          TEXT NOT NULL DEFAULT '',
  steps_json       TEXT NOT NULL DEFAULT '[]',        -- [{"id":"s1","text":"...","done":false}]
  tags_json        TEXT NOT NULL DEFAULT '[]',        -- [{"name":"outreach","color":"#3b82f6"}]
  meta_json        TEXT NOT NULL DEFAULT '{}',        -- arbitrary structured metadata (urls, repo, artifacts, company)
  starred          INTEGER NOT NULL DEFAULT 0 CHECK (starred IN (0, 1)),
  due_at           TEXT,                              -- RFC 3339 with explicit TZ or NULL
  rank             REAL NOT NULL DEFAULT 1000.0,      -- lower = higher in column (Slot 1=100, Slot 2=200, Slot 3=300)
  version          INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1), -- OCC counter
  assignee_kind    TEXT NOT NULL DEFAULT 'any' CHECK (assignee_kind IN ('any', 'human', 'agent')),
  needs_human      INTEGER NOT NULL DEFAULT 0 CHECK (needs_human IN (0, 1)),
  human_prompt_json TEXT NOT NULL DEFAULT '',         -- '' or {"ask":"...","options":[...],"artifacts":[...],"kind":"decision|auth|review|send"}
  claim_actor      TEXT,                              -- NULL or actor_id ("agent:opencode")
  claim_run_id     TEXT,                              -- NULL or worker/session run id
  claim_expires_at INTEGER,                           -- Unix epoch seconds UTC (fast indexed integer compare!)
  created_by       TEXT NOT NULL,                     -- actor_id
  updated_by       TEXT NOT NULL,                     -- actor_id
  created_at       TEXT NOT NULL,                     -- RFC 3339 UTC
  updated_at       TEXT NOT NULL,                     -- RFC 3339 UTC
  closed_at        TEXT,                              -- RFC 3339 UTC iff column.kind='done', else NULL
  deleted_at       TEXT,                              -- NULL = live; RFC 3339 UTC = soft-deleted
  UNIQUE(board_id, external_key)
);

CREATE INDEX idx_cards_board_col_rank ON cards(board_id, column_id, starred DESC, rank ASC, id ASC)
  WHERE deleted_at IS NULL;
CREATE INDEX idx_cards_inbox ON cards(needs_human, updated_at DESC)
  WHERE deleted_at IS NULL AND needs_human = 1;
CREATE INDEX idx_cards_active_claims ON cards(claim_expires_at)
  WHERE deleted_at IS NULL AND claim_actor IS NOT NULL;

-- 5. Lightweight blocking dependencies (DAG enforced in WriteTx; lets `claim_next` skip blocked cards)
CREATE TABLE card_deps (
  card_id       INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  blocked_by_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  PRIMARY KEY (card_id, blocked_by_id),
  CHECK (card_id != blocked_by_id)
);
CREATE INDEX idx_card_deps_blocker ON card_deps(blocked_by_id);

-- 6. Typed comments (regular notes, agent handoffs, human decisions, artifact links)
CREATE TABLE comments (
  id         INTEGER PRIMARY KEY,
  card_id    INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  actor      TEXT NOT NULL,
  kind       TEXT NOT NULL DEFAULT 'note' CHECK (kind IN ('note', 'handoff', 'decision', 'artifact')),
  body_md    TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_comments_card ON comments(card_id, id);

-- 7. Full audit log + idempotency ledger + event-sourced undo/rollback snapshots
CREATE TABLE events (
  id              INTEGER PRIMARY KEY,
  board_id        INTEGER NOT NULL,
  card_id         INTEGER,
  external_key    TEXT,
  kind            TEXT NOT NULL CHECK (kind IN (
                    'board_ensured','created','patched','moved','claimed','renewed',
                    'released','lease_expired','lease_overridden','handoff','approved',
                    'commented','dep_added','dep_removed','soft_deleted','purged',
                    'tidied','undone'
                  )),
  actor           TEXT NOT NULL,
  run_id          TEXT,
  reason          TEXT NOT NULL DEFAULT '',
  idempotency_key TEXT,
  from_col        TEXT,
  to_col          TEXT,
  to_kind         TEXT,
  before_version  INTEGER,
  after_version   INTEGER,
  before_json     TEXT,                               -- full serialized Card before write (NULL for create)
  after_json      TEXT,                               -- full serialized Card after write (NULL for purge)
  created_at      TEXT NOT NULL
);

CREATE UNIQUE INDEX idx_events_idempotency ON events(actor, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX idx_events_board_cursor ON events(board_id, id);
CREATE INDEX idx_events_actor_time ON events(actor, created_at DESC);
CREATE INDEX idx_events_card ON events(card_id, id DESC);

-- 8. FTS5 search index kept in sync via triggers
CREATE VIRTUAL TABLE cards_fts USING fts5(
  title,
  body_md,
  content='cards',
  content_rowid='id'
);

CREATE TRIGGER cards_ai AFTER INSERT ON cards BEGIN
  INSERT INTO cards_fts(rowid, title, body_md) VALUES (new.id, new.title, new.body_md);
END;

CREATE TRIGGER cards_ad AFTER DELETE ON cards BEGIN
  INSERT INTO cards_fts(cards_fts, rowid, title, body_md) VALUES ('delete', old.id, old.title, old.body_md);
END;

CREATE TRIGGER cards_au AFTER UPDATE OF title, body_md, deleted_at ON cards BEGIN
  INSERT INTO cards_fts(cards_fts, rowid, title, body_md) VALUES ('delete', old.id, old.title, old.body_md);
  INSERT INTO cards_fts(rowid, title, body_md)
    SELECT new.id, new.title, new.body_md WHERE new.deleted_at IS NULL;
END;
```

### 3.2 Capability Bitmask & Preset Roles

| Bit | Constant | Allows |
|---:|---|---|
| `1 << 0` (`1`) | `CAP_READ` | `list_boards`, `board_cards`, `get_card`, `events_since`, `human_inbox` (human only unless granted) |
| `1 << 1` (`2`) | `CAP_WRITE` | `upsert_by_key`, `patch_card`, `add/remove dep` |
| `1 << 2` (`4`) | `CAP_MOVE` | `move_card`, `handoff_to_human`, `tidy_board` |
| `1 << 3` (`8`) | `CAP_CLAIM` | `claim_next`, `claim_card`, `renew_claim`, `release_claim` |
| `1 << 4` (`16`) | `CAP_COMMENT` | `add_comment` |
| `1 << 5` (`32`) | `CAP_DELETE` | `delete_card` (soft-delete only for agents; hard `--purge` always requires `Actor.Human`) |
| `1 << 6` (`64`) | `CAP_ADMIN` | `ensure_board`, `token` CRUD, `approve_card`, `undo_event`, `rollback` (only assignable to `Actor.Human`) |

**Recommended Token Presets (M5 provisioning):**
- `marvin-beast` / `marvin-mac`: `actor_kind=human`, `boards=*`, `caps=127` (all), `max_writes_per_min=0`.
- `agent-outreach-cron`: `actor_kind=agent`, `boards=["morning-plate"]`, `caps=read|write|comment` (`19`), `max_writes_per_min=30`.
- `agent-opencode`: `actor_kind=agent`, `boards=["inbox","dev","infra"]`, `caps=read|write|move|claim|comment` (`31`), `max_writes_per_min=60`.
- `agent-antigravity`: `actor_kind=agent`, `boards=["inbox","dev","infra","learning"]`, `caps=read|write|move|claim|comment` (`31`), `max_writes_per_min=60`.
- `agent-readonly`: `actor_kind=agent`, `boards=*`, `caps=read` (`1`), `max_writes_per_min=0`.

---

## 4. Blood Domain Types, Sealed Linear Proofs & Executable Contracts

All snippets below follow exact Blood `v0.0.25` syntax (`references/language.md`: explicit `pub`/`priv`, no `let mut`, no trailing `;`, Rule P′ `.Some(x)`/`.None`, brace closures `{ x => ... }`, contracts only on free functions).

### 4.1 Pure Core Types (`packages/core/model.blood`)

```blood
namespace todo.core

// Refinement types (enforced at construction & proven across guarded unsigned paths)
pub type CardVersion    = u64 where self >= 1
pub type LeaseSecs      = u64 where self >= 30 && self <= 3600
pub type ConnectNoteLen = u64 where self <= 280
pub type PlateCount     = u64 where self >= 1 && self <= 3
pub type StretchCount   = u64 where self <= 1

@derive(Copy, Eq, Hash, Show, std.Json)
pub struct CardId { pub raw: u64 }

@derive(Copy, Eq, Hash, Show, std.Json)
pub struct BoardId { pub raw: u64 }

@derive(Copy, Eq, Hash, Show, std.Json)
pub struct ColumnId { pub raw: u64 }

@derive(Copy, Eq, Show, std.Json)
pub enum ActorKind { Human, Agent }

@derive(Eq, Clone, Show, std.Json)
pub enum Actor {
    Human { id: str }
    Agent { id: str, run_id: Option<str> }
}

@derive(Eq, Clone, Show, std.Json)
pub enum ScopeBoards {
    All
    Allow(Vec<str>)
}

@derive(Copy, Eq, Show, std.Json)
pub struct CapSet { pub bits: u64 }

@derive(Copy, Eq, Show, std.Json)
pub enum BoardPolicy { Default, Outreach }

@derive(Copy, Eq, Show, std.Json)
pub enum ColumnKind {
    Active
    InProgress
    WaitingHuman
    Waiting
    Replied
    Parked
    Done
}

@derive(Copy, Eq, Show, std.Json)
pub enum AssigneeKind { Any, Human, Agent }

@derive(Copy, Eq, Show, std.Json)
pub enum CommentKind { Note, Handoff, Decision, Artifact }

/// Tri-state patch field for nullable attributes (`due_at`, `external_key`).
/// Eliminates ambiguity between "omitted" (Keep) and "explicitly clear" (Clear).
@derive(Eq, Clone, Show, std.Json)
pub enum PatchOpt<T> {
    Keep
    Clear
    Set(T)
}

@derive(Eq, Clone, Show, std.Json)
pub struct Step {
    pub id: str
    pub text: str
    pub done: bool = false
}

@derive(Eq, Clone, Show, std.Json)
pub struct Tag {
    pub name: str
    pub color: str = ""
}

@derive(Eq, Clone, Show, std.Json)
pub struct HandoffPrompt {
    pub ask: str
    pub kind: str = "decision"       // "decision" | "auth" | "review" | "send"
    pub options: Vec<str> = []
    pub artifacts: Vec<str> = []
}

@derive(Eq, Clone, Show, std.Json)
pub struct ClaimInfo {
    pub actor: str
    pub run_id: Option<str>
    pub expires_unix: i64
}

/// Token-lean card projection returned by `card ls --compact` & MCP `card_list` (drops `body_md`).
@derive(Eq, Clone, Show, std.Json)
pub struct CardSummary {
    pub id: CardId
    pub board_slug: str
    pub column_slug: str
    pub column_kind: ColumnKind
    pub external_key: Option<str>
    pub title: str
    pub tags: Vec<Tag>
    pub starred: bool
    pub due_at: Option<str>
    pub rank: f64
    pub version: u64
    pub assignee_kind: AssigneeKind
    pub needs_human: bool
    pub claim: Option<ClaimInfo>
    pub blocked_by: Vec<CardId>
    pub steps_done: u64
    pub steps_total: u64
    pub updated_by: str
    pub updated_at: str
}

/// Strict partial patch. No full-replace `CardReplace` type exists anywhere in the codebase.
@derive(Eq, Clone, Show, std.Json)
pub struct CardPatch {
    pub expect_version: Option<u64> = .None     // REQUIRED for Actor.Agent (enforced in PolicyGuard)
    pub idempotency_key: Option<str> = .None
    pub reason: str = ""
    pub title: Option<str> = .None
    pub body_md: Option<str> = .None
    pub steps: Option<Vec<Step>> = .None
    pub tags: Option<Vec<Tag>> = .None
    pub meta_json: Option<str> = .None
    pub starred: Option<bool> = .None
    pub due_at: PatchOpt<str> = .Keep
    pub rank: Option<f64> = .None
    pub assignee_kind: Option<AssigneeKind> = .None
}
```

### 4.2 Uniform Error Types & Exit Codes (`packages/core/errors.blood`)

Every failure type is `Discard` (required by Blood's `fails { E }` rule) and converts losslessly into a machine-actionable `ErrorEnvelope` and CLI `u8` exit code:

```blood
namespace todo.core

@derive(Copy, Eq, Show, std.Json)
pub enum ErrorCode {
    Internal
    AuthFailed
    PolicyDenied
    NotFound
    Validation
    GateRejected
    BurstExceeded
    CycleDetected
    NetworkError
    Conflict
    LeaseHeld
}

@derive(Eq, Clone, Show, std.Json)
pub struct ErrorEnvelope {
    pub code: ErrorCode
    pub message: str
    pub retryable: bool
    pub hint: str
    pub details_json: str = "{}"
}

pub struct AuthFailed { pub message: str, pub hint: str }
pub struct PolicyDenied { pub code: str, pub message: str, pub hint: str }
pub struct Validation { pub message: str, pub hint: str }
pub struct GateRejected { pub rule: str, pub message: str, pub hint: str }
pub struct BurstExceeded { pub actor: str, pub limit_per_min: u64, pub retry_after_secs: u64 }
pub struct Conflict { pub card_id: u64, pub expected_version: u64, pub current_version: u64, pub last_actor: str }
pub struct LeaseHeld { pub card_id: u64, pub holder: str, pub expires_in_secs: i64 }
pub struct StoreError { pub message: str }

pub fn exit_code_for(c: ErrorCode) -> u8 {
    match c {
        .Internal => 1
        .AuthFailed | .PolicyDenied => 2
        .NotFound => 3
        .Validation | .GateRejected | .BurstExceeded | .CycleDetected => 4
        .NetworkError => 5
        .Conflict | .LeaseHeld => 6
    }
}
```

### 4.3 Three Unforgeable Sealed Linear Proofs

In Blood, `linear struct` is **sealed whole** outside its defining `(package, namespace)` (`references/language.md:126`): no caller outside can construct, destructure, clone, or drop it silently.

1. **`pub linear struct VerifiedAuth`** (`packages/store/auth.blood`, `namespace todo.auth`):
   - Fields (private): `actor: Actor`, `boards: ScopeBoards`, `caps: CapSet`, `burst_limit: u64`.
   - **Constructors (only two in the entire system):**
     - `pub fn verify_bearer(raw: std.Redacted<str>, run_id: Option<str>) -> VerifiedAuth needs { TokenLookup, crypto.Crypto } fails { AuthFailed }`
     - `pub fn verify_local_human(is_tty: bool, as_human: bool) -> VerifiedAuth fails { AuthFailed }` (callable only from Unix socket `0600` handler or `--local` CLI).
   - **Read-only accessors (borrow):** `.actor_id() -> view str`, `.is_agent() -> bool`, `.is_human() -> bool`, `.require_board(slug: str) fails { PolicyDenied }`, `.require_cap(bit: u64) fails { PolicyDenied }`, `.require_human() fails { PolicyDenied }`, `.burst_limit() -> u64`.
   - **Consumers:** Consumed by `TodoStore` write ops (extracting `AuthStamp { actor_id, run_id, is_agent }` via `pub fn consume(move a: VerifiedAuth) -> AuthStamp`), or explicitly released by read ops (`pub fn finish_read(move a: VerifiedAuth)`).
   - **Compile-time guarantee:** It is literally impossible to write an HTTP route, Unix RPC handler, CLI command, or MCP tool that forgets authentication!

2. **`pub linear struct AuditedCard`** (`packages/core/gate.blood`, `namespace todo.gate`):
   - Fields (private): `draft: CardDraft`, `slot: PlateCount`, `channel: OutreachChannel`, `connect_note_len: Option<ConnectNoteLen>`.
   - **Constructor:** `pub fn audit_draft(draft: CardDraft) -> AuditedCard fails { GateRejected }`.
   - **Consumer:** `pub fn into_draft(move a: AuditedCard) -> CardDraft` (called only by `TodoStore.upsert_outreach` and tests).
   - **Compile-time guarantee:** No code path can persist an outreach card without passing every role, persona, `<=280`-char, AI-slop, and archive §11 rule.

3. **`pub linear struct WriteTx`** (`packages/store/tx.blood`, `namespace todo.store`):
   - Opened by `db.begin_write() -> WriteTx fails { StoreError }`.
   - Always paired immediately with `errdefer rollback_quiet(move tx)` (single direct non-generic call, per `references/language.md:285`!) and ended with `commit(move tx)?`.
   - **Compile-time guarantee:** Compiler rejects any path that drops a transaction without committing or rolling back.

### 4.4 Pure Executable Contracts (`packages/core/transitions.blood`)

Remember Blood's rule (`references/language.md:173`): `requires` / `ensures` live on **pure free functions**, not service/layer methods. So every state transition is implemented as a pure free function in `packages/core` and called inside `TodoStore.Sqlite` and `TodoStore.Memory` alike:

```blood
namespace todo.core

/// Strict partial patch: increments version by 1; omitted fields proven bit-identical.
pub fn apply_patch(orig: Card, p: CardPatch, actor: str, now_iso: str) -> Card
    requires (p.expect_version is .None) || (p.expect_version == .Some(orig.version))
    ensures { out =>
        out.id == orig.id
        && out.board_id == orig.board_id
        && out.column_id == orig.column_id
        && out.version == orig.version + 1
        && (p.body_md is .None -> out.body_md == orig.body_md)
        && (p.title is .None -> out.title == orig.title)
        && (p.starred is .None -> out.starred == orig.starred)
        && (p.due_at is .Keep -> out.due_at == orig.due_at)
        && out.updated_by == actor
    }
{
    let next_due = match p.due_at {
        .Keep => orig.due_at.clone()
        .Clear => .None
        .Set(v) => .Some(v)
    }
    Card {
        title: p.title ?? orig.title.clone(),
        body_md: p.body_md ?? orig.body_md.clone(),
        steps: p.steps ?? orig.steps.clone(),
        tags: p.tags ?? orig.tags.clone(),
        meta_json: p.meta_json ?? orig.meta_json.clone(),
        starred: p.starred ?? orig.starred,
        due_at: next_due,
        rank: p.rank ?? orig.rank,
        assignee_kind: p.assignee_kind ?? orig.assignee_kind,
        version: orig.version + 1,
        updated_by: actor,
        updated_at: now_iso,
        ..orig
    }
}

/// Atomic column move: `closed_at` is `.Some` iff destination kind is `.Done`; body untouched.
pub fn apply_move(orig: Card, dest_col: Column, rank: f64, actor: str, now_iso: str) -> Card
    requires dest_col.board_id == orig.board_id
    ensures { out =>
        out.column_id == dest_col.id
        && out.version == orig.version + 1
        && ((dest_col.kind is .Done) == out.closed_at.is_some())
        && out.body_md == orig.body_md
        && out.due_at == orig.due_at
    }
{
    let next_closed = if dest_col.kind is .Done { .Some(now_iso.clone()) } else { .None }
    Card {
        column_id: dest_col.id,
        rank,
        closed_at: next_closed,
        version: orig.version + 1,
        updated_by: actor,
        updated_at: now_iso,
        ..orig
    }
}

/// Atomic lease acquisition: only succeeds if unclaimed or expired (`prev_expires <= now_unix`).
pub fn apply_claim(orig: Card, actor: str, run_id: Option<str>, now_unix: i64, ttl: LeaseSecs, now_iso: str) -> Card
    requires (orig.claim is .None) || (orig.claim_expires_or_zero() <= now_unix)
    ensures { out =>
        out.claim.is_some()
        && out.version == orig.version + 1
        && out.body_md == orig.body_md
    }
{
    Card {
        claim: .Some(ClaimInfo { actor: actor.clone(), run_id, expires_unix: now_unix + ttl.to_i64() }),
        version: orig.version + 1,
        updated_by: actor,
        updated_at: now_iso,
        ..orig
    }
}

/// Agent handoff to human: sets `needs_human=true`, clears agent lease, stores prompt.
pub fn apply_handoff(orig: Card, dest_col: Option<Column>, prompt: HandoffPrompt, actor: str, now_iso: str) -> Card
    ensures { out =>
        out.needs_human
        && out.claim.is_none()
        && out.version == orig.version + 1
        && out.body_md == orig.body_md
    }
{
    let next_col = match dest_col {
        .Some(c) => c.id
        .None => orig.column_id
    }
    Card {
        column_id: next_col,
        needs_human: true,
        human_prompt: .Some(prompt),
        claim: .None,
        version: orig.version + 1,
        updated_by: actor,
        updated_at: now_iso,
        ..orig
    }
}
```

---

## 5. Algebraic Service Stack, Layer Ordering & Execution Topologies

### 5.1 Core Services

```blood
namespace todo.core

pub service TodoStore {
    // --- Reads ---
    fn list_boards(move auth: VerifiedAuth) -> Vec<BoardSummary> fails { StoreError }
    fn board_cards(move auth: VerifiedAuth, slug: str, q: CardQuery) -> BoardSnapshot fails { NotFound, PolicyDenied, StoreError }
    fn get_card(move auth: VerifiedAuth, id: CardId) -> CardDetail fails { NotFound, PolicyDenied, StoreError }
    fn human_inbox(move auth: VerifiedAuth, since_iso: Option<str>) -> InboxBriefing fails { PolicyDenied, StoreError }
    fn events_since(move auth: VerifiedAuth, slug: str, since_id: u64, limit: u64) -> Vec<Event> fails { NotFound, PolicyDenied, StoreError }

    // --- Policy Metadata Lookups (internal helpers used by PolicyGuard) ---
    fn board_meta(slug: str) -> BoardMeta fails { NotFound, StoreError }
    fn card_meta(id: CardId) -> CardPolicyMeta fails { NotFound, StoreError }

    // --- Agent Coordination & Handoff ---
    fn claim_next(move auth: VerifiedAuth, req: ClaimNextReq) -> Option<ClaimedCard> fails { NotFound, PolicyDenied, BurstExceeded, StoreError }
    fn claim_card(move auth: VerifiedAuth, id: CardId, req: ClaimReq) -> ClaimReceipt fails { NotFound, PolicyDenied, LeaseHeld, BurstExceeded, StoreError }
    fn renew_claim(move auth: VerifiedAuth, id: CardId, ttl: LeaseSecs) -> ClaimReceipt fails { NotFound, PolicyDenied, LeaseHeld, StoreError }
    fn release_claim(move auth: VerifiedAuth, id: CardId) -> Card fails { NotFound, PolicyDenied, LeaseHeld, StoreError }
    fn handoff_to_human(move auth: VerifiedAuth, id: CardId, req: HandoffReq) -> Card fails { NotFound, PolicyDenied, Conflict, LeaseHeld, Validation, BurstExceeded, StoreError }
    fn approve_card(move auth: VerifiedAuth, id: CardId, req: ApproveReq) -> Card fails { NotFound, PolicyDenied, Conflict, StoreError }

    // --- CRUD, Dependencies & Recovery ---
    fn ensure_board(move auth: VerifiedAuth, spec: BoardSpec) -> Board fails { PolicyDenied, Validation, StoreError }
    fn upsert_by_key(move auth: VerifiedAuth, slug: str, key: str, draft: CardDraft, idem: Option<str>) -> UpsertOutcome fails { NotFound, PolicyDenied, Validation, GateRejected, Conflict, BurstExceeded, StoreError }
    fn upsert_outreach(move auth: VerifiedAuth, slug: str, key: str, move card: AuditedCard, idem: Option<str>) -> UpsertOutcome fails { NotFound, PolicyDenied, Conflict, BurstExceeded, StoreError }
    fn patch_card(move auth: VerifiedAuth, id: CardId, patch: CardPatch) -> Card fails { NotFound, PolicyDenied, Conflict, LeaseHeld, Validation, GateRejected, BurstExceeded, StoreError }
    fn move_card(move auth: VerifiedAuth, id: CardId, dest: MoveReq) -> Card fails { NotFound, PolicyDenied, Conflict, LeaseHeld, Validation, BurstExceeded, StoreError }
    fn set_dep(move auth: VerifiedAuth, card_id: CardId, blocked_by: CardId, remove: bool) -> () fails { NotFound, PolicyDenied, Validation, StoreError }
    fn delete_card(move auth: VerifiedAuth, id: CardId, purge: bool, reason: str) -> () fails { NotFound, PolicyDenied, BurstExceeded, StoreError }
    fn add_comment(move auth: VerifiedAuth, id: CardId, req: CommentReq) -> Comment fails { NotFound, PolicyDenied, Validation, BurstExceeded, StoreError }
    fn tidy_board(move auth: VerifiedAuth, slug: str, older_than_secs: u64) -> TidyReport fails { NotFound, PolicyDenied, BurstExceeded, StoreError }
    fn undo_event(move auth: VerifiedAuth, event_id: u64) -> UndoReport fails { NotFound, PolicyDenied, Conflict, StoreError }
    fn rollback_actor(move auth: VerifiedAuth, target_actor: str, since_iso: str, dry_run: bool) -> RollbackReport fails { PolicyDenied, StoreError }
}

pub service BurstTracker {
    fn check_and_tick(actor_id: str, limit_per_min: u64) fails { BurstExceeded }
}
```

### 5.2 CRITICAL Blood Layer-Chaining Order (`references/language.md:253`)

In Blood, same-service wrapping layers (`layer S.Wrap: S needs { S }`) chain **left-to-right above the non-wrapping base**, meaning the **rightmost layer sits closest to the caller**!

```blood
// EXACT production wiring inside `todo serve`:
// Call flow: Caller -> PolicyGuard -> LogWrites -> Sqlite
provide {
    TodoStore.Sqlite(move db),      // base storage layer
    TodoStore.LogWrites,            // logs only authorized operations that passed PolicyGuard
    TodoStore.PolicyGuard,          // OUTERMOST security & policy gate!
    BurstTracker.Memory,
    std.Log.Stderr,
} { ... }
```

> **Never reverse `LogWrites` and `PolicyGuard` accidentally** unless you explicitly want unauthorized attempts logged by `LogWrites`. With `PolicyGuard` rightmost, every unauthorized/out-of-scope/burst-exceeded/gate-rejected call fails fast at the outer boundary before touching `LogWrites` or SQLite!

### 5.3 What `TodoStore.PolicyGuard` Enforces on Every Call (Exact Checklist)

Using Blood's trailing `..` forwarding syntax (`layer TodoStore.PolicyGuard: TodoStore needs { TodoStore, BurstTracker } { ... .. }`):

1. **`board_cards` / `events_since`:** `auth.require_board(slug)?`, `auth.require_cap(CAP_READ)?`.
2. **`get_card`:** loads `card_meta(id)?`, checks `auth.require_board(meta.board_slug)?`, `auth.require_cap(CAP_READ)?`.
3. **`human_inbox`:** `auth.require_cap(CAP_READ)?` (human gets all boards; agent gets only boards in `auth.boards`!).
4. **`upsert_by_key`:**
   - `auth.require_board(slug)?`, `auth.require_cap(CAP_WRITE)?`, `BurstTracker.check_and_tick(...)`
   - If `board_meta(slug)?.policy is .Outreach`: calls `todo.gate.audit_draft(draft)?` to mint `linear struct AuditedCard`, then calls `TodoStore.upsert_outreach(move auth, slug, key, move audited, idem)?`.
5. **`patch_card`:**
   - Loads `card_meta(id)?`, checks `auth.require_board(meta.board_slug)?`, `auth.require_cap(CAP_WRITE)?`, `BurstTracker.check_and_tick(...)`.
   - **Mandatory OCC for agents:** if `auth.is_agent() && patch.expect_version.is_none()` → fail `Validation { message: "Agents must pass expect_version on patch_card", hint: "Read card_get first and pass expect_version=<card.version>" }`.
   - If `meta.board_policy is .Outreach` and `patch.body_md is .Some(body)`: calls `todo.gate.check_body_safe(body)?`.
6. **`move_card`:**
   - Checks board scope, `CAP_MOVE`, burst limit, mandatory `expect_version` for agents.
   - **Human-only column guard:** if `auth.is_agent() && meta.human_only_cols.contains(dest.column)` → fail `PolicyDenied { code: "HUMAN_ONLY_COLUMN", hint: "Agents cannot move cards to '${dest.column}'; call card_handoff instead." }`.
7. **`claim_next` / `claim_card` / `renew_claim` / `release_claim`:** checks board scope, `CAP_CLAIM`, burst limit (for `claim_next`/`claim_card`).
8. **`handoff_to_human`:** checks board scope, `CAP_MOVE`, burst limit, mandatory `expect_version` for agents.
9. **`delete_card`:** checks board scope, `CAP_DELETE`, burst limit; if `purge && auth.is_agent()` → fail `PolicyDenied { code: "HUMAN_ONLY_PURGE" }`.
10. **`ensure_board` / `approve_card` / `undo_event` / `rollback_actor`:** checks `auth.require_human()?` AND `auth.require_cap(CAP_ADMIN)?`.

### 5.4 Six Execution Topologies From One Binary

| Mode | Flat `provide { ... }` Stack | Purpose |
|---|---|---|
| **1. VPS Daemon (`todo serve`)** | `TodoStore.Sqlite(move db), TodoStore.LogWrites, TodoStore.PolicyGuard, BurstTracker.Memory, std.Log.Stderr` | Production single-writer daemon (`127.0.0.1:8013` + `/run/user/$UID/todo.sock`). |
| **2. VPS Local Human CLI** | `TodoStore.Unix(sock_path)` (no token, `is_tty = true`) | `<0.5ms` binary RPC, zero token file ceremony, full `human:marvin` rights. |
| **3. VPS Local Agent CLI / Cron / MCP** | `TodoStore.Unix(sock_path)` (explicit `TODO_TOKEN_FILE`) | `<0.5ms` binary RPC, strict scoped `Actor.Agent`. |
| **4. Remote Beast / MacBook CLI & MCP** | `TodoStore.Http(cfg), TodoStore.Retry(retry_cfg)` | Tailscale WireGuard HTTP with scoped Bearer token + backoff retries on 5xx/timeout. |
| **5. Emergency Offline CLI (`--local`)** | `TodoStore.Sqlite(move db), TodoStore.PolicyGuard, BurstTracker.Memory` | Direct SQLite access if daemon is stopped (same `PolicyGuard`!). |
| **6. Deterministic Test Suite** | `TestBundle` (`TodoStore.Memory`, `TodoStore.PolicyGuard`, `BurstTracker.Memory`, `MemFs`, `Clock.Test`, `Stdio.Capture`, `Env.Test`, `Tasks.Deterministic`) | Millisecond in-memory multi-agent contention & workflow tests with `--seeds 1:50`. |

---

## 6. Multi-Agent Coordination Protocols (Exact Mechanics)

### 6.1 Protocol 1 — Optimistic Concurrency Control (OCC)
- Every card starts at `version = 1` and increments `version = version + 1` on every state change (`patch`, `move`, `claim`, `release`, `handoff`, `approve`, `undo`).
- **Agents MUST pass `expect_version`** on `patch`, `move`, and `handoff`. (Humans may omit `expect_version` in interactive CLI for ergonomic speed, or pass it explicitly.)
- Inside `WriteTx`:
  ```sql
  SELECT version, updated_by, column_id FROM cards WHERE id = ?1 AND deleted_at IS NULL;
  ```
  If `expect_version` is `.Some(v)` and `v != current_version`, rollback immediately and fail `Conflict { card_id, expected_version: v, current_version, last_actor }` (HTTP `409`, CLI exit `6`).
- **Human-always-wins rule:** If Marvin edits/moves a card while an agent holds a lease, Marvin's write succeeds, increments `version`, clears the agent's lease (logging `lease_overridden`), and when the agent later attempts to write using its old `version`, the agent cleanly receives `Conflict` and must re-read Marvin's update!

### 6.2 Protocol 2 — Atomic TTL-Leased Claiming (`claim_next`, `claim`, `renew`, `release`)
- **Eligibility SQL for `claim_next(board_slug, column_filter, ttl_secs)` inside ONE `WriteTx`:**
  ```sql
  SELECT c.id
  FROM cards c
  JOIN columns col ON col.id = c.column_id
  WHERE c.board_id = ?1
    AND c.deleted_at IS NULL
    AND c.needs_human = 0
    AND c.assignee_kind IN ('any', 'agent')
    AND col.kind IN ('active', 'in_progress')
    AND (?2 IS NULL OR col.slug = ?2)
    AND (c.claim_actor IS NULL OR c.claim_expires_at <= ?3)
    AND NOT EXISTS (
      SELECT 1
      FROM card_deps d
      JOIN cards blocker ON blocker.id = d.blocked_by_id
      JOIN columns bcol ON bcol.id = blocker.column_id
      WHERE d.card_id = c.id
        AND blocker.deleted_at IS NULL
        AND bcol.kind != 'done'
    )
  ORDER BY c.starred DESC, c.rank ASC, c.id ASC
  LIMIT 1;
  ```
- When a row is found (still inside the same `WriteTx`):
  1. Set `claim_actor = auth.actor_id`, `claim_run_id = req.run_id`, `claim_expires_at = now_unix + ttl`, `version = version + 1`.
  2. If `req.auto_start == true` and current column is `active` and board has an `in_progress` column, move card to that `in_progress` column atomically.
  3. Insert `claimed` row into `events` with `before_json` / `after_json`.
  4. Commit and return full `CardDetail` + `lease_expires_at` in ONE round-trip!
- **Lease enforcement on writes:** If card has an active lease (`claim_actor != NULL && claim_expires_at > now_unix`) held by actor `B != auth.actor_id`:
  - Another **Agent** attempting `patch`/`move`/`claim`/`renew`/`release` fails with `LeaseHeld { card_id, holder: B, expires_in_secs }` (HTTP `409`, CLI exit `6`).
  - **Human (`human:marvin`)** always succeeds (overrides lease, logs `lease_overridden`).
- **Lease renewal:** Holder calls `renew_claim(id, ttl)` → extends `claim_expires_at = now_unix + ttl` (does NOT require bumping `version` if you want low-noise heartbeats, OR bumps only `claim_expires_at` + logs `renewed`).
- **Crash recovery (Lease Reaper):** Every 60s, the daemon's maintenance fiber runs:
  ```sql
  UPDATE cards
  SET claim_actor = NULL, claim_run_id = NULL, claim_expires_at = NULL
  WHERE deleted_at IS NULL AND claim_actor IS NOT NULL AND claim_expires_at <= ?1
  RETURNING id, board_id, claim_actor;
  ```
  and logs a `lease_expired` event per reclaimed card. Even before the reaper fires, `claim_next` and `claim_card` check `claim_expires_at <= now_unix`, so stale leases never block work for even 1 second!

### 6.3 Protocol 3 — Human-in-the-Loop Handoff (`handoff` → `inbox` → `approve`)
1. **Agent blocks:** Agent calls `todo card handoff <id> --expect-version N --ask "..." --options "A|B" --artifact /path/to/doc --kind decision`.
   - Inside `WriteTx`: verifies OCC + lease, sets `needs_human = 1`, writes `human_prompt_json`, clears `claim_*`, moves card to board's first `waiting_human` column (if the board defines one; otherwise stays in place with `needs_human = 1`), appends a `handoff` comment, increments `version`, writes `handoff` event.
2. **Human triages:** Marvin runs `todo inbox` (1-screen cockpit):
   ```text
   === NEEDS YOU (2) ===
   #42 [dev / needs-human] (v5 · from agent:opencode 14m ago)
       Ask: Approve production cutover window?
       Options: [1] Tonight 22:00  [2] Tomorrow 09:00
       Artifact: /home/marvin/codes/todo-blood/docs/cutover.md
       -> todo approve 42 --note "Tonight 22:00" --to active

   === MORNING PLATE (3 ready) ===
   #101 [Slot 1 · Today] Mollie — Senior Backend Engineer (NL) [198c]
        -> todo card show 101 --copy-block 0 | wl-copy  &&  todo card done 101
   #102 [Slot 2 · Today] ...
   #103 [Slot 3 · Today] ...

   === AGENT DIGEST (last 12h) ===
   agent:opencode        3 moved, 2 handoffs, 7 patches (0 conflicts, 0 burst trips)
   agent:outreach-cron   3 upserts on morning-plate (0 gate rejections)
   ```
3. **Human resolves:** Marvin runs `todo approve 42 --note "Go with Tonight 22:00" --to active` (or `--to done`).
   - Inside `WriteTx`: requires `Actor.Human`, sets `needs_human = 0`, clears `human_prompt_json`, moves card to `--to` column (default: board's `is_default = 1` `active` column), appends a `decision` comment containing Marvin's exact note, increments `version`, writes `approved` event.
   - Any waiting orchestrator/agent watching `events --wait` wakes immediately, reads the `decision` comment via `card_get`, and claims the card again!

### 6.4 Protocol 4 — Idempotent Retries, Burst Breaker & One-Command Undo/Rollback
- **Idempotency (`idempotency_key`):** On `upsert_by_key`, `patch_card`, `move_card`, `add_comment`, `handoff_to_human`: inside `WriteTx`, first check:
  ```sql
  SELECT id, after_json FROM events WHERE actor = ?1 AND idempotency_key = ?2;
  ```
  If present, return the previously persisted result immediately (`idempotent_replay: true`) without executing a second write!
- **Runaway-Agent Circuit Breaker (`BurstTracker`):** In-memory fixed-size ring buffer per `actor_id` storing timestamps of writes in the last 60s (`max_writes_per_min` from `VerifiedAuth`; `0` = disabled for human). Exceeding the limit returns `BurstExceeded` (`HTTP 429`, CLI exit `4`) with `retry_after_secs`.
- **Single-Event Undo (`todo undo <event_id>`):** Human-only. Loads `events.before_json` for `event_id`; verifies card exists (or restores soft-deleted card by setting `deleted_at = NULL`), writes `before_json` fields back into `cards`, increments `version`, appends `undone` event with `reason = "undo event #<id>"`.
- **Bulk Agent Rollback (`todo rollback --actor agent:opencode --since 15m [--dry-run]`):** Human-only. Lists all mutating events by `target_actor` since timestamp in reverse `id DESC` order. With `--dry-run`, prints exact cards & fields to be restored. Without `--dry-run`, restores every affected card to its earliest `before_json` in the window (or soft-deletes cards created during the window) inside **one atomic `WriteTx`**!

---

## 7. Complete Wire Protocols (Unix Binary RPC & Tailscale HTTP API)

### 7.1 Unix Domain Socket Binary RPC (`std.sys.Unix` + `@derive(bind.Pack)`)

- **Socket path:** `/run/user/$UID/todo.sock` (created inside `0700` dir, `chmod 0600`).
- **Frame format:** `[4-byte u32_le length (max 4_194_304 bytes)] [bind.Pack-encoded RpcReq / RpcResp]`.
- **Why `bind.Pack`:** Single Blood enum shared by `packages/transport` server and client — zero JSON serialization cost, zero schema drift, `<0.5ms` round-trip.
- **Peer authentication note:** On Linux, `0600` socket permissions already restrict connections strictly to `$UID`. Check `blood map --sig 'std.sys.Unix.*'` in M0: if `peer_cred` is exposed, also assert `peer.uid == current_uid`; otherwise `0600` directory + socket permissions enforce kernel UID isolation. Explicit `RpcEnvelope.token` overrides to scoped `Actor.Agent`; omitting `token` is permitted **only** when `RpcEnvelope.is_tty == true` (or `--as-human` flag).

```blood
namespace todo.core

@derive(bind.Pack)
pub struct RpcEnvelope {
    pub proto_ver: u16 = 1
    pub req_id: u64
    pub token: Option<str>         // wrapped into std.Redacted immediately on server receipt!
    pub run_id: Option<str>
    pub is_tty: bool = false
    pub as_human: bool = false
    pub op: RpcOp
}

@derive(bind.Pack)
pub enum RpcOp {
    Health
    ListBoards
    BoardCards { slug: str, q: CardQuery }
    GetCard { id: CardId }
    HumanInbox { since_iso: Option<str> }
    EventsSince { slug: str, since_id: u64, limit: u64, wait_secs: u64 }
    ClaimNext { req: ClaimNextReq }
    ClaimCard { id: CardId, req: ClaimReq }
    RenewClaim { id: CardId, ttl_secs: u64 }
    ReleaseClaim { id: CardId }
    Handoff { id: CardId, req: HandoffReq }
    Approve { id: CardId, req: ApproveReq }
    EnsureBoard { spec: BoardSpec }
    UpsertByKey { slug: str, key: str, draft: CardDraft, idem: Option<str> }
    PatchCard { id: CardId, patch: CardPatch }
    MoveCard { id: CardId, dest: MoveReq }
    SetDep { card_id: CardId, blocked_by: CardId, remove: bool }
    DeleteCard { id: CardId, purge: bool, reason: str }
    AddComment { id: CardId, req: CommentReq }
    TidyBoard { slug: str, older_than_secs: u64 }
    UndoEvent { event_id: u64 }
    RollbackActor { target_actor: str, since_iso: str, dry_run: bool }
}
```

### 7.2 Loopback / Tailscale HTTP JSON API (`pkg/http`, 16 Endpoints)

- **Headers:**
  - `Authorization: Bearer <token>` (required on all routes except `/api/health`)
  - `If-Match: "<version>"` (optional alternative to body `expect_version`; if both provided they must match)
  - `Idempotency-Key: <key>` (optional alternative to body `idempotency_key`)
  - `X-Agent-Run-Id: <run_id>` (optional; stamped onto `events.run_id` and `cards.claim_run_id`)
- **Strict method guards:**
  - `PUT /api/cards/{id}` → **`405 Method Not Allowed`** (`Allow: GET, PATCH, DELETE`) — full-replace card updates are permanently forbidden!
  - `/api/auth/login`, `/api/auth/register` → **`404 Not Found`** (do not exist).

| # | Method & Path | Purpose & Key Semantics | Status Codes |
|---:|---|---|---|
| 1 | `GET /api/health` | Unauthenticated `{ok: true, version, db_ok: true, uptime_secs}`. | `200`, `503` |
| 2 | `GET /api/inbox` | `?since=<rfc3339>` → `InboxBriefing` (`needs_human[]`, `morning_plate[]`, `agent_digest[]`). | `200`, `401` |
| 3 | `GET /api/boards` | Boards visible to caller's `ScopeBoards` with columns, policies, open counts. | `200`, `401` |
| 4 | `POST /api/boards` | Human-only declarative `ensure_board` (creates/updates board, policy, ordered columns). | `200`, `403`, `422` |
| 5 | `GET /api/boards/{slug}/cards` | `?view=compact\|full&column=&tag=&q=&unclaimed=false&needs_human=false&include_done=false`. **Defaults to `view=compact`!** | `200`, `403`, `404` |
| 6 | `POST /api/boards/{slug}/next` | Atomic `claim_next` (`{column?, ttl_secs: 600, run_id?, auto_start?: true}`). Returns `200` w/ `ClaimedCard` or `204 No Content` if queue empty. | `200`, `204`, `403`, `429` |
| 7 | `PUT /api/boards/{slug}/cards/by-key/{key}` | Idempotent upsert by `external_key`; runs `PolicyGuard` (`AuditedCard` on `Outreach` boards). | `200`, `201`, `403`, `409`, `422`, `429` |
| 8 | `POST /api/boards/{slug}/tidy` | `{older_than_days: 14}` → moves stale `active` cards to board's `parked` column. | `200`, `403`, `404` |
| 9 | `GET /api/boards/{slug}/events` | `?since_id=N&limit=100&wait=0..60`. If `wait > 0` and no events `> since_id`, parks on wake channel until event arrives or timeout (`200 []`). | `200`, `403`, `404` |
| 10 | `GET /api/cards/{id}` | Full `CardDetail` (`body_md`, `steps`, `tags`, `meta`, `comments`, `blocked_by`, `blocks`, `claim`, `version`). | `200`, `403`, `404` |
| 11 | `PATCH /api/cards/{id}` | Strict partial update (`CardPatch`). Agents MUST pass `expect_version` / `If-Match`. | `200`, `403`, `404`, `409`, `422`, `429` |
| 12 | `DELETE /api/cards/{id}` | `?purge=false&reason=...`. Soft-delete by default; `purge=true` is human-only (`403` for agents). | `200`, `403`, `404` |
| 13 | `POST /api/cards/{id}/move` | `{column, rank?, expect_version?, reason?}` (`human_only_cols` enforced for agents). | `200`, `403`, `404`, `409`, `422` |
| 14 | `POST /api/cards/{id}/{claim,renew,release}` | Explicit lease lifecycle (`{ttl_secs, run_id?}`). | `200`, `403`, `404`, `409`, `422` |
| 15 | `POST /api/cards/{id}/{handoff,approve,comments,deps}` | Agent handoff (`ask`, `options`, `artifacts`), human approve (`note`, `to_col`), typed comment, add/remove `blocked_by_id`. | `200`, `201`, `403`, `404`, `409`, `422` |
| 16 | `POST /api/events/{id}/undo` & `POST /api/rollback` | Human-only recovery (`{actor, since, dry_run}` on `/api/rollback`). | `200`, `403`, `404`, `409` |

---

## 8. Complete CLI (`todo`) & 10-Tool MCP (`todo mcp`) Specification

### 8.1 Global CLI Contract (`@derive(cli.Command)`)
- **Global flags:** `--json`, `--dry-run`, `--transport auto|unix|http|local`, `--api-url <url>`, `--sock <path>`, `--db <path>`, `--token-file <path>`, `--tz <iana>`, `--run-id <id>`, `--non-interactive`, `--quiet`.
- **Stdout/Stderr discipline:** With `--json`, stdout is **strictly one valid JSON document**; diagnostics go strictly to `std.sys.Stdio.eprintln`.
- **Zero stdin hangs:** Never prompts stdin unless `--body-file -` is explicitly requested.
- **Deterministic exit codes (`pub fn main() -> u8`):** `0` ok, `1` internal, `2` auth/policy denied, `3` not found, `4` validation/gate/burst/cycle, `5` network/transport, `6` OCC `Conflict` or `LeaseHeld`.

### 8.2 Complete CLI Command Table

| Command | Operator | Key Flags & Behavior |
|---|---|---|
| `todo inbox` | Human | `[--since 12h]` — 1-screen cockpit: `NEEDS YOU` handoffs, `MORNING PLATE` slots 1..3, `AGENT DIGEST`. |
| `todo approve <id>` | Human | `[--to <col_slug>] [--note "..."] [--choice "..."]` — clears `needs_human`, logs `decision` comment, moves card. |
| `todo undo <event_id>` | Human | Restores card from `events.before_json`. |
| `todo rollback` | Human | `--actor <agent_id> --since <15m\|rfc3339> [--dry-run]` — atomic multi-card rollback. |
| `todo token create <name>` | Human | `--actor human\|agent --boards <*\|a,b> --caps <csv> [--max-writes-per-min N]` — prints raw token once! |
| `todo token ls \| revoke <name>` | Human | Lists token metadata (never hashes/raw values) or sets `revoked_at`. |
| `todo board ensure <slug>` | Human | `--title T [--policy default\|outreach] [--wip-limit N] [--human-only-col slug]... --col slug:Title:kind[:default]...` |
| `todo board ls \| show <slug> \| tidy <slug>` | Both | `tidy --older-than 14d` moves stale `active` cards to `parked`. |
| `todo next --board <slug>` | Agent | `[--column <slug>] [--claim 600] [--no-auto-start] [--run-id <id>]` — atomic pick + lease + return full `CardDetail`! Exits `0` with `null` (or message) when queue empty. |
| `todo claim <id> \| renew <id> \| release <id>` | Agent | `--ttl 600 [--run-id <id>]` — explicit lease control (`30..=3600`). |
| `todo card ls <board>` | Both | `[--compact\|--full] [--column S] [--tag T] [--unclaimed] [--needs-human] [--include-done] [-q query]`. **Defaults to `--compact` when `--json` is set!** |
| `todo card show <id>` | Both | `[--copy-block <n>]` — extracts fenced code block `#n` via `pkg/md` and writes verbatim bytes to stdout (`todo card show 101 --copy-block 0 \| wl-copy`). |
| `todo card upsert <board> <key>` | Both | `--title T [--column S] [--rank R] [--body-file -\|path] [--step S]... [--tag name[:color]]... [--meta JSON] [--due expr] [--star] [--assignee any\|human\|agent] [--idempotency-key K]` |
| `todo card patch <id>` | Both | `[--expect-version N] [--idempotency-key K] [--reason R] [--title T] [--body-file -\|path] [--step-add S] [--step-done id] [--due expr\|--clear-due] [--star\|--unstar] [--rank R] [--meta JSON]` |
| `todo card move <id>` | Both | `--to <col_slug> [--rank R] [--expect-version N] [--reason R]` |
| `todo card done\|park\|reply <id>` | Human | Shorthand moves to board's `done` / `parked` / `replied` column. |
| `todo card handoff <id>` | Agent | `--expect-version N --ask "..." [--options "A\|B"] [--artifact path]... [--kind decision\|auth\|review\|send] [--to <col>]` |
| `todo card dep <id>` | Both | `--blocked-by <other_id> \| --unblock <other_id>` (cycle-checked!). |
| `todo card comment <id>` | Both | `--body "..." \| --body-file - [--kind note\|handoff\|decision\|artifact] [--idempotency-key K]` |
| `todo card delete <id>` | Both | `--reason "..." [--purge]` (soft-delete default; `--purge` human-only). |
| `todo events <board>` | Both | `[--since-id N] [--limit 100] [--wait 30s]` — incremental cursor stream. |
| `todo outreach <subcmd>` | Both | `fetch \| gate <file> \| sync \| push \| status \| due` (see §9). |
| `todo serve` | Ops | `[--listen 127.0.0.1:8013] [--sock /run/user/$UID/todo.sock] [--db ~/data/todo/todo.db]` |
| `todo doctor` | Ops | Checks daemon/DB reachability, WAL mode, `foreign_keys=ON`, token validity, expired claims, zero orphans, disk space. |
| `todo migrate-vikunja` | Ops | `--from http://127.0.0.1:8014/api/v2 --token-file ~/.config/vja/token.json [--exclude-project 8] [--dry-run]` |
| `todo mcp` | Agent | Stdio MCP server (`pkg/mcp` + `pkg/mcp.stdio`). Requires explicit `Actor.Agent` token! |

### 8.3 Tight 10-Tool MCP Server (`todo mcp`)

Designed to keep agent tool-schema context under ~1,200 tokens while supporting complete autonomous workflows. All calls pass through `TodoStore.PolicyGuard` using the agent's scoped `VerifiedAuth`.

| # | Tool Name | Input Parameters | Output / Safety Notes |
|---:|---|---|---|
| 1 | `board_list` | `{}` | Boards permitted by token scope (`slug`, `title`, `policy`, `wip_limit`, `human_only_cols`, `columns[]` with counts). |
| 2 | `card_list` | `{board, column?, tag?, q?, unclaimed_only?, needs_human?, include_done?, full?: false}` | **Compact `CardSummary[]` by default** (no `body_md`). |
| 3 | `card_get` | `{id}` | Full `CardDetail` (includes `version`, `claim`, `steps`, `comments`, `blocked_by`, `body_md`). |
| 4 | `card_next_claim` | `{board, column?, ttl_secs?: 600, auto_start?: true}` | Atomically claims next unblocked actionable card; returns `ClaimedCard` or `{empty: true}`. |
| 5 | `card_upsert` | `{board, external_key, title, column?, rank?, body_md?, steps?, tags?, meta?, due_at?, starred?, assignee_kind?, idempotency_key?}` | Idempotent create/update; runs `AuditedCard` gate on `Outreach` boards. |
| 6 | `card_patch` | `{id, expect_version, reason, idempotency_key?, title?, body_md?, steps?, tags?, meta?, due_at?, clear_due?, starred?, rank?, assignee_kind?}` | Strict partial update; `expect_version` **required** in schema! |
| 7 | `card_move` | `{id, column, expect_version, reason, rank?}` | Enforces `human_only_cols`; rejects with hint pointing to `card_handoff`. |
| 8 | `card_claim_ctl` | `{id, action: "claim"\|"renew"\|"release", ttl_secs?: 600}` | Explicit lease control (`30..=3600`). |
| 9 | `card_handoff` | `{id, expect_version, ask, kind?, options?, artifacts?, to_column?}` | Escalates to human, releases lease, surfaces card in `todo inbox`. |
| 10 | `events_poll` | `{board, since_id, limit?: 50, wait_secs?: 0}` | Incremental delta feed (`wait_secs` capped at `30` in MCP). |

**MCP Resources (read-only):**
- `todo://inbox` — scoped attention queue (`needs_human` items + recent digest)
- `todo://board/{slug}/compact` — compact board snapshot
- `todo://card/{id}` — full card markdown + metadata

**Drop-in OpenCode / Antigravity MCP Configuration (M5):**
```json
{
  "mcpServers": {
    "todo": {
      "command": "/home/marvin/.local/bin/todo",
      "args": ["mcp"],
      "env": {
        "TODO_API_URL": "http://hetzner-vps:8013",
        "TODO_TOKEN_FILE": "/home/marvin/.config/todo/tokens/agent-opencode.tok"
      }
    }
  }
}
```

---

## 9. Outreach Domain Module (`BoardPolicy.Outreach` & `todo outreach`)

Outreach is NOT hardcoded via `if slug == "morning-plate"` in core storage. Instead, any board configured with `--policy outreach --wip-limit 3 --human-only-col done --human-only-col replied` activates `packages/core/gate.blood` inside `PolicyGuard`.

### 9.1 Exact `todo.gate.audit_draft` Rules (Ported From `scripts/outreach_gate.py`)
`audit_draft(draft: CardDraft) -> AuditedCard fails { GateRejected }` rejects with exact rule name + remediation hint if ANY rule fails:
1. **Role Title Filter:** Rejects `Staff`, `Principal`, `Distinguished`, `VP`, `Director`, `Head of`, `Intern`, `Student`, and non-engineering titles unless explicitly matched to Marvin's backend/systems/Rust/AI target roles.
2. **Org-Chart Persona / Size-Band Rule:** Rejects emailing `CTO` / `CEO` at large companies (`size_band == "large"` or `>500` employees); requires peer/EM/Staff-IC/Recruiter persona on large orgs and founder/CTO/EM on startup/midsize orgs.
3. **LinkedIn Connect Note Constraints (`ConnectNoteLen = u64 where self <= 280`):**
   - Extracts the fenced `LinkedIn Connect Note` block via `pkg/md`.
   - Character count MUST be `<= 280` (verified in Unicode scalar chars via `.chars()`).
   - MUST contain zero URLs (`http://`, `https://`, `.com/`), zero visa/relocation asks (`visa`, `sponsorship`, `relocate`), and zero hard resume pitch in Touch 1.
4. **AI-Slop Banlist:** Rejects banned cliché phrases (`delve`, `tapestry`, `thrilled to`, `I hope this finds you well`, `passionate about`, `leverage my`, `synergy`, em-dash spam, etc. — exact list ported verbatim from `scripts/outreach_gate.py`).
5. **Hard Truth & Archive §11 Forbidden Terms:** Ported verbatim from `00_Profile/info-archive.md` §11 (never fabricates degrees, fake employers, exaggerated years, or unverified metrics).
6. **Plate Cap & Exposure Ladder (`PlateCount 1..=3`, `StretchCount <= 1`):** Enforced by `todo outreach push` / `todo outreach gate`: at most 3 pending cards on `Morning Plate`, at most 1 stretch card, pushed with deterministic ranks (`Slot 1 = 100.0` easy warm-up on top, `Slot 2 = 200.0`, `Slot 3 = 300.0`).

### 9.2 Scheduling Rules (`packages/core/schedule.blood`, using `pkg/time`)
- Primary timezone: `Asia/Kolkata` (`IST`, UTC+05:30).
- **EU/UK Holiday & Tue–Thu Rule:** Dec 24 – Jan 4 rolls forward to **Tue Jan 5**; follow-up bumps (`FU1` = Day +4, `FU2` = Day +10) roll onto Tue–Thu send windows for EU/UK targets.
- **UAE / Gulf Rule:** Fri–Sat weekend rolls forward to **Monday**.

### 9.3 Clean State Machine (`Morning Plate` + Human-Only Send Truth)
- `Morning Plate` columns: `today` (`active`, default), `follow-up` (`waiting`), `replied` (`replied`, **human-only**), `not-now` (`parked`), `done` (`done`, **human-only**).
- Because `done` and `replied` are in `human_only_cols`, `agent:outreach-cron` can push fresh `today` cards and `[FU1]`/`[FU2]` `follow-up` cards, and can read `events_since` to update streak/schedule state, **but can NEVER falsely mark a card `done` (sent) or `replied`!**
- **Concurrent Harvester (`todo outreach fetch`):** Runs HN Algolia fetch, curated midsize-first loader, and `TodoStore.events_since` concurrently via `std.tasks` `all` + `race_ok`, writing exports atomically via `std.sys.Fs.write_atomic`.

---

## 10. One-Shot Vikunja v2 Importer (`todo migrate-vikunja`)

Lives in `packages/transport/vikunja.blood` + `packages/app/cmd_migrate.blood`. Pure loopback HTTP client talking directly to `http://127.0.0.1:8014/api/v2` (skips Cloudflare, `<5ms`).

### Exact Import Algorithm (Idempotent on Re-Run)
1. **Authenticate** using `--token-file` (supports both raw API token file and `vja`'s `token.json` `{token: ...}` format; fails fast exit `2` on `401`, never prompts stdin).
2. **Fetch Projects:** `GET /api/v2/projects?per_page=50&page=N` looping `1..total_pages` (hard cap `200` pages). Skip project IDs passed via `--exclude-project` (e.g., `--exclude-project 8` if archiving noisy `#8 Applications`).
3. **Fetch Labels & Views:**
   - `GET /api/v2/labels?per_page=50&page=N` → build `label_id -> (title, hex_color)`.
   - For each project, find Kanban view (`view_kind == "kanban"`); fetch `/projects/{pid}/views/{vid}/buckets` and `/projects/{pid}/views/{vid}/buckets/tasks`.
4. **Provision Target Board:** Slugify project title (`Morning Plate` → `morning-plate`), map Vikunja buckets to typed `ColumnKind` (`Done`/`Completed` → `done`, `Not Now`/`Unsure` → `parked`, `Replied` → `replied`, `Follow-Up` → `waiting`, `Doing` → `in_progress`, first/default → `active` + `is_default=1`). Ensure `Morning Plate` gets `policy = Outreach`, `wip_limit = 3`, `human_only_cols = ["done", "replied"]`.
5. **Import Tasks (Zero Orphans):**
   - Paginate `GET /api/v2/projects/{pid}/tasks?per_page=50&page=N`.
   - Join authoritative bucket from `/buckets/tasks`; if `bucket_id == 0` and `!done`, place into board's default column and increment `orphans_repaired` counter (if `done`, place into `done` column!).
   - Derive stable `external_key`: extract `[D-xxx]` / `[FU1:D-xxx]` / `[WEEKLY ...]` prefix if present on `Morning Plate`, otherwise `"VIKUNJA:${task.id}"`.
   - Parse `- [ ]` / `- [x]` lines from `description` into `steps_json` via `md_steps`.
   - Import comments (`GET /api/v2/tasks/{tid}/comments`) with idempotency keys `"vikunja-comment:${cid}"`.
6. **Dry-Run Report:** `--dry-run` prints exact counts (`boards`, `columns`, `cards`, `orphans_repaired`, `comments`, `skipped_projects`) without touching `todo.db`. Re-running live updates/skips cleanly via `external_key` + `idempotency_key` (zero duplicates!).

---

## 11. Daemon Concurrency, Memory Budgets & Blood Hygiene Rules

### 11.1 `todo serve` Structured Supervision (`std.tasks` + `std.sys.Signals`)
Run all 4 subsystems inside ONE lexical `scope` bound to `std.tasks.scope_token()` (`CancelToken`), sharing SQLite via `Shared<Mutex<SqlPool>>` (cleaned up on scope exit via `Shared.release_mutex_with` — never leaked!):

1. **Fiber 1 — HTTP Server (`pkg/http` on `127.0.0.1:8013`):**
   - Each request runs inside `provide { std.mem.Arena }` for O(1) bulk scratch deallocation.
   - Parses JSON with zero-copy `std.json.Cursor` (`as_str_raw()` where unescaped, `Value.get_view`).
   - Supports long-poll `GET /api/boards/{slug}/events?wait=N` by subscribing to an in-memory board event notifier (`std.sync` wake signal, raced against `CancelToken` + timer — zero SQLite polling!).
2. **Fiber 2 — Unix Socket Server (`std.sys.Unix` + `std.sys.Poll`):**
   - Non-blocking event loop following `/home/marvin/Downloads/blood_skills/examples/kqueue_server.blood`: per-connection reusable `std.bytes.Bytes` inbox/outbox + `send_from` for partial writes + max 4 MiB frame cap.
3. **Fiber 3 — Maintenance & Lease-Reaper Fiber (`pkg/schedule` + `std.sys.Clock`):**
   - Every 60s: reaps expired `claim_expires_at <= now_unix` leases and logs `lease_expired` events.
   - Every 15m: runs `PRAGMA wal_checkpoint(PASSIVE)` (and `TRUNCATE` on clean shutdown).
4. **Fiber 4 — Signal Handler (`std.sys.Signals`):**
   - Catches `SIGINT` / `SIGTERM` → cancels `CancelToken` → stops accepting new sockets/HTTP → waits for in-flight `WriteTx` to finish → runs `PRAGMA wal_checkpoint(TRUNCATE)` → unlinks Unix socket → exits `0`.

### 11.2 Mandatory Blood `v0.0.25` Hygiene Checklist (Zero Compiler Surprises)
- **Upgrade toolchain first:** `blood update` to `v0.0.25` (confirm with `blood --version` in M0; if on `v0.0.24`, run `blood guide` & `blood map --sig` against installed version before coding).
- **Packages & Grants:** Always add deps with `blood pkg add <pkg>` and apply printed `Grant`s in `workspace.blood` first. Only `packages/store` gets FFI grant (strictly for `pkg/crypto.openssl` and `pkg/bsqlite`).
- **Visibility:** Explicit `pub` / `priv` on every item and struct field (zero bare `fn` → avoids `unwired_export`). Cross-file internal helpers are free `priv fn`, never `priv fn Type.method`.
- **Keep `packages/core` 100% `Pure`:** Never call `str.clear()` in `packages/core` (taints `Pure` tests to `HostEffectful`); reuse `std.bytes.Bytes` (`b.clear()`) or bind a fresh `let s: str = ""`.
- **Zero-clone discipline:** Always prefer `.get_view(i)`, `Map.get_view(k)`, `Value.get_view(k)`, explicit `: view str` slices, `std.json.Cursor`, `Vec.append_move`, `std.mem.take`/`replace`.
- **Allocation budgets:** Place `@budget(max_heap_allocs: 0)` ONLY on private test wrapper functions around pure parsers/scanners (never on exported hot leaves, per `traps.md:94`).
- **`defer` / `errdefer`:** Must each be a single direct non-generic function call (no blocks, no nested calls; `errdefer` cannot fail).
- **Test naming:** Name cross-file assertion helpers `assert_*` / `check_*` / `verify_*` (avoids `assertless_test`).
- **No `dbg` in release:** Use `std.Log` (`warning[dbg_in_release]`).
- **Lexicon lint:** Include `blood-lint.json` with `{ "lexicon": true }`.

---

## 12. Exact Workspace File Tree & Phased Build Plan (M0–M5)

### 12.1 Exact Repository Layout (`todo-blood/`)

```
todo-blood/
├── workspace.blood
├── blood-lint.json                      # { "lexicon": true }
├── docs/
│   ├── BLOOD_NON_UI_REWRITE_PLAN.md     # this blueprint
│   ├── TODO_FROM_SCRATCH_PLAN.md
│   ├── VIKUNJA_AUDIT_REPORT.md
│   └── VIKUNJA_CLI_SPEC.md
└── packages/
    ├── core/                            # PURE (`needs {}`) — zero Fs/Net/FFI!
    │   ├── package.blood
    │   ├── model.blood                  # Actor, ScopeBoards, CapSet, Card, CardSummary, CardPatch, PatchOpt
    │   ├── errors.blood                 # ErrorCode, ErrorEnvelope, failure structs, exit_code_for
    │   ├── transitions.blood            # Pure apply_patch/move/claim/handoff/approve w/ requires/ensures
    │   ├── deps.blood                   # Pure DAG cycle check for card_deps
    │   ├── md_steps.blood               # Zero-alloc `- [ ]` step parser & fenced code-block extractor (`pkg/md`)
    │   ├── gate.blood                   # Sealed `linear struct AuditedCard`, outreach quality gate (`pkg/regex`, `pkg/md`)
    │   ├── schedule.blood               # Asia/Kolkata, EU holiday/Tue-Thu, UAE Mon roll-forward (`pkg/time`)
    │   ├── rpc.blood                    # `@derive(bind.Pack)` RpcEnvelope, RpcOp, RpcResp
    │   ├── service.blood                # `service TodoStore`, `service BurstTracker`
    │   └── core_tests.blood             # Pure unit + contract + @budget(max_heap_allocs: 0) + fuzz tests
    │
    ├── store/                           # `bsqlite`, `sql`, `sql.sqlite`, `crypto.openssl`, `verify`
    │   ├── package.blood
    │   ├── migrations.blood             # Versioned SQLite DDL (§3.1) + PRAGMA setup
    │   ├── auth.blood                   # Sealed `linear struct VerifiedAuth`, OpenSSL SHA-256 token store, `std.Redacted`
    │   ├── tx.blood                     # Sealed `linear struct WriteTx` + commit / rollback_quiet
    │   ├── burst.blood                  # `BurstTracker.Memory` sliding 60s per-actor write limiter
    │   ├── policy_guard.blood           # Forwarding `layer TodoStore.PolicyGuard` (`..`)
    │   ├── log_writes.blood             # Forwarding `layer TodoStore.LogWrites` (`..`)
    │   ├── sqlite_store.blood           # `TodoStore.Sqlite` (WAL, OCC, claim_next, idempotency, undo, rollback, FTS5)
    │   ├── memory_store.blood           # `TodoStore.Memory` (reference model for tests & differential checking)
    │   ├── test_bundle.blood            # `pub bundle TestBundle = { ... }`
    │   └── store_tests.blood            # Differential `pkg/verify` + `Tasks.Deterministic` multi-agent race suite
    │
    ├── transport/                       # `http`, `schedule`, `log`, `metrics`
    │   ├── package.blood
    │   ├── notify.blood                 # Per-board event wake notifier for long-poll `events?wait=`
    │   ├── http_server.blood            # 16-endpoint `pkg/http` router, `std.SecureMap`, `Arena`, `PUT -> 405`
    │   ├── http_client.blood            # `TodoStore.Http` + `TodoStore.Retry` (`pkg/schedule`)
    │   ├── unix_server.blood            # Non-blocking `std.sys.Unix` + `std.sys.Poll` framed `bind.Pack` server
    │   ├── unix_client.blood            # `TodoStore.Unix` framed `bind.Pack` client
    │   ├── vikunja.blood                # Loopback Vikunja v2 paginated reader (for `migrate-vikunja`)
    │   └── transport_tests.blood        # SimNet HTTP + Unix RPC + 405/409/429 + Vikunja mock tests
    │
    └── app/                             # Single `todo` binary (`cli`, `config`, `toml`, `mcp`, `mcp.stdio`)
        ├── package.blood
        ├── config.blood                 # `config.toml` + env + CLI flag resolution
        ├── format.blood                 # Human tables, `todo inbox` cockpit renderer, `--json` & `--dry-run`
        ├── daemon.blood                 # `todo serve` 4-fiber `scope` + `CancelToken` + lease reaper + `Signals`
        ├── cmd_human.blood              # `inbox`, `approve`, `undo`, `rollback`, `token`, `board`, `doctor`
        ├── cmd_agent.blood              # `next`, `claim`, `renew`, `release`, `card *`, `events`
        ├── cmd_outreach.blood           # `outreach fetch|gate|sync|push|status|due` (`all`/`race_ok`, `write_atomic`)
        ├── cmd_migrate.blood            # `migrate-vikunja`
        ├── mcp_server.blood             # `todo mcp` (10 tools + 3 resources, mandatory agent token guard)
        ├── main.blood                   # `@derive(cli.Command)` root dispatch -> `pub fn main() -> u8`
        └── app_tests.blood              # End-to-end CLI `Stdio.Capture` + MCP + daemon `SIGTERM` tests
```

### 12.2 Phased Milestones & Exact Done Criteria

| Milestone | Concrete Deliverables | Done Gate (Must Pass Before Next Milestone) |
|---|---|---|
| **M0 — Toolchain & Skeleton** | Check `blood --version` (update to `0.0.25` if available); run `blood map --sig` on `bsqlite`, `http`, `crypto.openssl`, `mcp`, `md`, `regex`, `time`, `schedule`, `verify`, `std.sys.Unix`; create `workspace.blood`, `blood-lint.json`, and 4 package manifests with minimal `Grant`s. | `blood check` exits `0` on empty 4-package workspace; exact installed package API signatures recorded in `.fleet/TASKS.md`. |
| **M1 — `packages/core`** | Implement `model`, `errors`, `transitions` (`requires`/`ensures`), `deps`, `md_steps`, `gate` (`linear struct AuditedCard` porting all rules from `outreach_gate.py`), `schedule` (EU/UAE/IST), `rpc` (`@derive(bind.Pack)`), `service`. | `blood test packages/core` green (all tests `Pure`!); `@budget(max_heap_allocs: 0)` parser/gate tests pass; 100% of outreach gate positive/negative cases green. |
| **M2 — `packages/store`** | Implement `migrations`, `auth` (`VerifiedAuth` + OpenSSL SHA-256 + `Redacted`), `tx` (`WriteTx`), `burst`, `policy_guard`, `log_writes`, `sqlite_store`, `memory_store`, `test_bundle`. | `blood test packages/store` green: `pkg/verify` SQLite-vs-Memory differential suite passes; all 5 `Tasks.Deterministic` multi-agent contention tests pass across `--seeds 1:50`; real `TempDir` WAL reopen passes. |
| **M3 — `packages/transport`** | Implement `notify`, `http_server` (16 endpoints, `PUT -> 405`, `If-Match`, `wait=` long-poll), `http_client` + retry, `unix_server` + `unix_client` (`bind.Pack`), `vikunja` loopback reader. | `blood test packages/transport` green: HTTP + Unix RPC parity tests pass; `PUT /api/cards/{id}` returns `405`; stale `If-Match` returns `409`; burst overflow returns `429`; mock Vikunja pagination & orphan-join tests pass. |
| **M4 — `packages/app`** | Implement `config`, `format`, `daemon` (4-fiber `scope` + lease reaper + `Signals`), `cmd_human`, `cmd_agent`, `cmd_outreach`, `cmd_migrate`, `mcp_server` (10 tools + 3 resources), `main`. | `blood test` (entire workspace) + `blood test --fuzz 30s` + `blood check && blood lint && BLOOD_CPU=generic blood build --release` all exit `0` with zero warnings! |
| **M5 — VPS Cutover & Agent Wiring** | 1. Copy release `todo` binary to `/home/marv/.local/bin/todo` (VPS) and `/home/marvin/.local/bin/todo` (Beast).<br>2. Run `todo migrate-vikunja --from http://127.0.0.1:8014/api/v2 --token-file ~/.config/vja/token.json --exclude-project 8 --dry-run`, verify counts, then run live.<br>3. Mint scoped tokens (`marvin-beast`, `agent-outreach-cron`, `agent-opencode`, `agent-antigravity`) with `chmod 0600`.<br>4. Install & start `todod.service` (`~/.config/systemd/user/todod.service`).<br>5. Add `sqlite3 ~/data/todo/todo.db ".backup ..."` to `/home/marv/bin/backup-vps.sh`.<br>6. Wire `todo mcp` into OpenCode & Antigravity.<br>7. Swap `outreach_daily.sh` to `todo outreach sync/push`; retire `vja` & disable `lenny-jobs-daily.sh`.<br>8. Stop Vikunja container (keep data volume 30 days for instant rollback). | `todo doctor --json` exits `0` from both VPS and Beast; `todo inbox` shows migrated boards; `todo mcp` rejects missing token and serves scoped agent tools; `outreach_daily.sh --force` produces Slot 1..3 in rank order; clicking/marking `done` leaves `body_md` 100% intact. |

### 12.3 Ready-to-Drop VPS `todod.service` (`~/.config/systemd/user/todod.service`)

```ini
[Unit]
Description=todo single-user + multi-agent task daemon
After=network-online.target

[Service]
Type=simple
ExecStart=/home/marv/.local/bin/todo serve --listen 127.0.0.1:8013 --sock %t/todo.sock --db /home/marv/data/todo/todo.db
Restart=on-failure
RestartSec=2
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/home/marv/data/todo %t

[Install]
WantedBy=default.target
```

---

## 13. 7-Layer Verification Matrix (Exact Named Test Cases)

Every test below MUST exist and pass before M5 cutover (covering both happy paths AND negative/boundary states):

| Layer | Mechanism | Exact Named Test Cases to Implement |
|---|---|---|
| **1. Pure Core & Contracts** | `blood test packages/core` (`Pure`) | `test_patch_preserves_omitted_fields`, `test_patch_clear_vs_keep_due_at`, `test_move_syncs_closed_at_invariant`, `test_claim_rejects_active_lease`, `test_claim_allows_expired_lease`, `test_handoff_clears_lease_and_sets_needs_human`, `test_deps_reject_direct_and_transitive_cycles`, `test_gate_rejects_staff_and_large_cto`, `test_gate_rejects_connect_note_over_280_chars`, `test_gate_rejects_url_visa_slop_and_sec11`, `test_schedule_eu_holiday_and_uae_weekend`, `test_md_copy_block_extraction_exact_bytes`. |
| **2. Zero-Alloc Proofs** | `@budget(max_heap_allocs: 0)` private wrappers | `test_zero_alloc_json_cursor_patch`, `test_zero_alloc_md_step_scan`, `test_zero_alloc_gate_connect_note_scan`. |
| **3. Differential Model Check** | `pkg/verify` (`Sqlite` vs `Memory`) | `test_diff_sqlite_vs_memory_random_ops` (drives randomized sequences of `EnsureBoard`, `UpsertByKey`, `ClaimNext`, `Patch`, `Move`, `Handoff`, `Approve`, `SoftDelete`, `Undo` and asserts identical board/card/event states + zero orphans). |
| **4. Multi-Agent Contention Sim** | `TestBundle` + `Tasks.Deterministic` + `SimClock` (`--seeds 1:50`) | 1. `test_race_five_agents_claim_next_three_cards` (each card claimed by at most 1 agent; 2 agents get `.None`).<br>2. `test_race_crashed_agent_lease_expires_and_reclaimed` (advance `SimClock` past `ttl` → agent B cleanly acquires).<br>3. `test_race_human_edit_beats_stale_agent_patch` (human writes v2 while agent holds v1 → agent patch fails `Conflict` exit `6`, human edit untouched).<br>4. `test_race_blocked_card_skipped_until_prereq_done` (`claim_next` skips card B while A open; claims B immediately after A moves to `done`).<br>5. `test_idempotency_key_replays_without_duplicate` (retried `upsert`/`comment`/`patch` with same key creates 0 duplicates). |
| **5. Security & Blast-Radius** | `PolicyGuard` + `Auth.OpenSsl` | `test_agent_denied_out_of_scope_board`, `test_agent_denied_human_only_column_with_handoff_hint`, `test_agent_denied_hard_purge_and_undo`, `test_agent_burst_limit_returns_429_exit_4`, `test_agent_patch_without_expect_version_rejected`, `test_mcp_refuses_startup_without_agent_token`, `test_non_tty_unix_without_token_fails_exit_2`, `test_redacted_token_never_in_logs_or_dry_run`, `test_undo_and_bulk_rollback_restore_exact_snapshot`. |
| **6. Fuzzing & Real Persistence** | `--fuzz 30s` + `TempDir` + `bsqlite` + `crypto.openssl` | `fuzz_card_patch_json`, `fuzz_rpc_bind_pack_frame`, `fuzz_md_block_parser`, `fuzz_outreach_gate`; `test_sqlite_wal_reopen_persistence`, `test_openssl_sha256_constant_time_auth`, `test_daemon_sigterm_drains_tx_and_checkpoints_wal`. |
| **7. Finish Gate** | CLI gate | `blood check && blood lint && BLOOD_CPU=generic blood build --release` exits `0` with zero warnings. |

---

## 14. Explicit Non-Goals & Agent Reference Index

### 14.1 Explicit Non-Goals (Never Build These)
- ❌ Web UI, TUI, HTML rendering, CSS, or browser assets.
- ❌ User passwords, Argon2id, TOTP, login pages, `/register`, session cookies, CSRF, or OAuth.
- ❌ Multi-user orgs, teams, or RBAC role tables — strictly **1 Human + N flat scoped Agent tokens**.
- ❌ Gantt charts, CalDAV, recurring-task CRON engines, email notifications, or binary file attachments (store paths/URLs in `meta_json` or `artifact` comments).
- ❌ Distributed DB / CRDT / multi-master sync — one single-writer SQLite WAL daemon on the VPS serves every device and agent cleanly.

> **Counselor Timing Boundary:** Keep this Blood build strictly as your **after-outreach reward** — never before logging your daily 1–3 `Morning Plate` sends during the Jan 1–10 HN / `r/rust` hiring wave.

### 14.2 Implementation Agent Reference Index (Read Before Guessing!)

#### Blood `v0.0.25` Language, Packages & Examples
*(Primary: `/home/marvin/Downloads/blood_skills/`; local skill copy: `~/.gemini/config/skills/blood/`)*

| Need | Exact File / Command |
|---|---|
| Core syntax cheat sheet, `std` signatures, pre-alpha crypto warnings | `/home/marvin/Downloads/blood_skills/SKILL.md` (or `~/.gemini/config/skills/blood/SKILL.md`) |
| Namespaces, `pub`/`priv`, `linear struct` sealing, `where`, `requires`/`ensures`, `service`/`layer`/`..` forwarding, `provide` ordering | `/home/marvin/Downloads/blood_skills/references/language.md` |
| First-party packages (`bsqlite`, `sql.sqlite`, `http`, `crypto.openssl`, `config`, `toml`, `time`, `schedule`, `regex`, `md`, `log`, `metrics`, `mcp.stdio`, `verify`) | `/home/marvin/Downloads/blood_skills/references/packages.md` |
| Diagnostic code decoding & runtime traps (`get_view`, `str.clear()`, `send_from`, `SecureMap`, `@budget`) | `/home/marvin/Downloads/blood_skills/references/{errors,traps}.md` |
| Working examples (`cli`, `concurrency`, `kqueue_server`, `defer`, `memfs`, `idioms`, `tour`, `bytes`) | `/home/marvin/Downloads/blood_skills/examples/` |
| Offline compiler guides & live signatures (run after `blood pkg add` in M0!) | `blood guide packages\|effects\|concurrency\|testing\|bytes\|ffi\|naming` and `blood map --sig '<pkg>.*'` |

#### Companion Domain & Porting Specs
- Live Vikunja v2 audit, endpoints & CLI contract: [VIKUNJA_AUDIT_REPORT.md](VIKUNJA_AUDIT_REPORT.md) · [VIKUNJA_CLI_SPEC.md](VIKUNJA_CLI_SPEC.md) · [TODO_FROM_SCRATCH_PLAN.md](TODO_FROM_SCRATCH_PLAN.md)
- Exact outreach gate rules, tracker state machine, fetcher & 180 tests to port:
  - `/home/marvin/Documents/Career/scripts/outreach_gate.py`
  - `/home/marvin/Documents/Career/tests/test_outreach.py`
  - `/home/marvin/Documents/Career/scripts/outreach.py`
  - `/home/marvin/Documents/Career/scripts/outreach_fetch_direct.py`
  - `/home/marvin/Documents/Career/07_Outreach/sources.json`
  - `/home/marvin/Documents/Career/scripts/outreach_vja.py`
  - `/home/marvin/Documents/Career/scripts/outreach_daily.sh`
  - `/home/marvin/Documents/Career/00_Profile/info-archive.md` (§11)
