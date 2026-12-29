# Language-Agnostic Specification: `vk` — Vikunja v2 CLI for Humans & Agents

> **Purpose:** Replace `vja` + ad-hoc `curl` hacks with one fast, deterministic, headless-safe Vikunja **API v2** CLI that works cleanly with `vikunja >= 2.5` (tested against `v2.7.0`), `fizzy-ui` (`todo.m4marvin.com`), cron/systemd timers, and AI agents.  
> **Companion Audit:** [VIKUNJA_AUDIT_REPORT.md](VIKUNJA_AUDIT_REPORT.md)  
> **Implementation Language:** Intentionally unspecified (equally clean in **Rust**, **Go**, **TypeScript/Bun**, or **Python 3** — zero server-side dependencies, pure HTTPS + JSON).

---

## 0. Scope Boundary (What This CLI Fixes vs. What Still Needs Infra/Frontend Fixes)

| Problem from Audit | Fixed by `vk` CLI? | Notes |
|---|---|---|
| Orphaned `bucket_id: 0` cards landing in `"Maybe?"` | **Yes** | Atomic `create + bucket place` on every task add. |
| Inverted `fizzy-ui` sort order (`updated DESC`) | **Yes** | Batch/reverse push + `--star` + explicit ordering. |
| No 1-click Skip / Replied / Done bucket sync | **Yes** | First-class bucket inspection, moves, and state-machine export. |
| `vja` headless 401 interactive stdin hang | **Yes** | Non-expiring Personal API Token + strict fail-fast on non-TTY. |
| Fragile `[D-xxx]` title-regex tracking | **Yes** | Returns canonical integer `id` in `--json`; supports `--id` lookup. |
| `vja` `--due today` UTC `08:00` drift | **Yes** | Explicit timezone (`--tz` / `VK_TZ` / local TZ) + ISO-8601 output. |
| Raw terminal clutter & missing `- [ ]` steps | **Yes** | `--body-file -` + repeatable `--step` flag matching `fizzy-ui` checklist syntax. |
| Label toggle footgun & colorless labels | **Yes** | Declarative `--set-labels` (`PUT /labels/bulk`) + `label ensure --color`. |
| Unnoticed `registration_enabled: true` or orphans | **Yes** | `vk doctor` audits server security, auth, views, and orphaned cards. |
| `fizzy-ui` `PUT` wiping descriptions on browser click | **No (fix in `fizzy-ui`)** | Must patch `fizzy-ui` `updateTask` to `PATCH` + `application/merge-patch+json`. |
| `fizzy-ui` missing Copy button on `<pre>` blocks | **No (fix in `fizzy-ui`)** | Add 1-tap Copy button to `wd.pre` in `CardDialog`. |
| Public signup open / zombie `lenny-jobs-daily.sh` | **No (fix on VPS)** | Set `VIKUNJA_SERVICE_ENABLEREGISTRATION=false`; disable old cron. |

---

## 1. Core Architectural Invariants (Non-Negotiable)

1. **API v2 Only, Merge-Patch Only:**
   - Base URL MUST end in `/api/v2`. Reject `/api/v1` at startup.
   - **Partial task updates MUST ALWAYS use `PATCH /api/v2/tasks/{id}` with `Content-Type: application/merge-patch+json` (RFC 7396).** Never send `PUT /api/v2/tasks/{id}` for partial updates.
   - Treat HTTP `304 Not Modified` (empty body on no-op `PATCH`) as success and return the current task object.
2. **Headless-Safe Auth (Zero Stdin Blocking):**
   - Primary auth: **Vikunja Personal API Token** (`Authorization: Bearer <token>`), loaded in priority order:
     1. `--token-file <path>` (or `VK_TOKEN_FILE`)
     2. `VK_TOKEN` env var
     3. Config file (`$XDG_CONFIG_HOME/vk/config.toml` → `token_file`, default `~/.config/vk/token`, mode `0600`)
   - **Never prompt stdin when stdout/stdin is non-TTY or `--non-interactive` is set.** On HTTP `401`/`403`, immediately exit with code **`2`** (`AUTH_ERROR`).
   - Optional interactive `vk auth login` for humans, cleanly separated from headless token usage.
   - **Never log, echo, or serialize token values** in stdout, stderr, `--verbose`, or `--dry-run`.
3. **Full Pagination Everywhere:**
   - Vikunja defaults to `max_items_per_page = 50`. Every list endpoint MUST loop `page=1..total_pages` (with a hard safety cap, e.g. `max_pages = 200`, failing loudly if hit instead of silently truncating).
4. **Canonical Bucket Awareness (Solving Vikunja's Split Task/Bucket Model):**
   - Vikunja's `/projects/{pid}/tasks` returns `bucket_id: 0` even when tasks live in Kanban buckets; actual bucket membership lives on `/projects/{pid}/views/{vid}/buckets/tasks`.
   - `vk` MUST join both endpoints internally so every returned `Task` object carries authoritative `bucket_id` and `bucket_title` (and `is_orphaned: true` when open and in no bucket!).
5. **Deterministic Machine Output & Stable Exit Codes:**
   - `--json` supported on **every** command. When `--json` is set, **stdout is strictly valid JSON** (single object or array); human diagnostics/warnings go strictly to **stderr**.
   - `--dry-run` supported on **every mutating command**: prints exact `{method, url, headers (auth redacted), body}` without sending write requests.
   - **Exit codes:**
     - `0` — Success
     - `1` — General / unexpected error
     - `2` — Authentication / permission error (`401`, `403`, missing token)
     - `3` — Resource not found (`404`, unknown project/bucket/task/label)
     - `4` — Validation / conflict error (invalid args, duplicate without `--allow-duplicate`, ambiguous name)
     - `5` — Network / transient server error (`timeout`, DNS, `5xx`)

---

## 2. Configuration & Dual-Endpoint Support

File: `$XDG_CONFIG_HOME/vk/config.toml` (or `~/.config/vk/config.toml`). Env vars override file; CLI flags override env vars.

```toml
# On VPS: hit localhost directly to bypass Cloudflare (zero CF 1010, <5ms latency).
# On Beast/MacBook: use https://todo.m4marvin.com/api/v2.
api_url = "https://todo.m4marvin.com/api/v2"
frontend_url = "https://todo.m4marvin.com"
token_file = "~/.config/vk/token"
timezone = "Asia/Kolkata"          # Used for relative dates ("today", "tomorrow", "+4d")
default_project = "Morning Plate"
timeout_seconds = 20
retries = 2                        # Retry idempotent GETs on 5xx / timeout with backoff
```

Env overrides: `VK_API_URL`, `VK_TOKEN`, `VK_TOKEN_FILE`, `VK_TZ`, `VK_PROJECT`, `VK_NON_INTERACTIVE=1`.

---

## 3. Vikunja v2 HTTP Endpoint Map (Verified Against `v2.7.0`)

| Operation | Method & Path | Content-Type / Notes |
|---|---|---|
| Server info | `GET /api/v1/info` *(or `/api/v2/info` if present)* | Used by `vk doctor` (`version`, `registration_enabled`, `max_items_per_page`). |
| Current user | `GET /api/v2/user` | Verifies token validity. |
| List projects | `GET /api/v2/projects?per_page=50&page=N` | Returns projects + embedded `views[]`. |
| Create project | `POST /api/v2/projects` | `{"title": "..."}` |
| List views | `GET /api/v2/projects/{pid}/views` | Find `view_kind == "kanban"`. |
| Update view | `PATCH /api/v2/projects/{pid}/views/{vid}` | `application/merge-patch+json` (`position`, `default_bucket_id`, `done_bucket_id`). |
| List buckets | `GET /api/v2/projects/{pid}/views/{vid}/buckets` | Returns bucket IDs, titles, positions. |
| Buckets + tasks | `GET /api/v2/projects/{pid}/views/{vid}/buckets/tasks` | Authoritative mapping `bucket_id -> tasks[]`. |
| Create bucket | `POST /api/v2/projects/{pid}/views/{vid}/buckets` | `{"title": "..."}` |
| Update bucket | `PUT /api/v2/projects/{pid}/views/{vid}/buckets/{bid}` | `{"title": "...", "position": N, "limit": 0}` |
| Delete bucket | `DELETE /api/v2/projects/{pid}/views/{vid}/buckets/{bid}` | Moves tasks out first or fails cleanly. |
| **Place task in bucket** | `PUT /api/v2/projects/{pid}/views/{vid}/buckets/{bid}/tasks` | `{"task_id": 123}` — **required after task creation!** |
| List project tasks | `GET /api/v2/projects/{pid}/tasks?per_page=50&page=N` | Supports `sort_by`, `order_by`, `filter`. |
| Get single task | `GET /api/v2/tasks/{tid}` | Full task detail. |
| Create task | `POST /api/v2/projects/{pid}/tasks` | `{"title", "description", "due_date", "priority", "is_favorite"}`. |
| **Partial update task** | **`PATCH /api/v2/tasks/{tid}`** | **`application/merge-patch+json`** — NEVER `PUT`! Handle `304`. |
| Delete task | `DELETE /api/v2/tasks/{tid}` | Permanent delete. |
| List labels | `GET /api/v2/labels?per_page=50&page=N` | All labels + `hex_color`. |
| Create label | `POST /api/v2/labels` | `{"title": "...", "hex_color": "3b82f6"}` (no leading `#`). |
| Update label | `PUT /api/v2/labels/{lid}` | Update `title` / `hex_color`. |
| **Set task labels (atomic)** | `PUT /api/v2/tasks/{tid}/labels/bulk` | `{"label_ids": [1, 5]}` — declarative, never toggle! |
| List/add comments | `GET/POST /api/v2/tasks/{tid}/comments` | `{"comment": "..."}` |

> **HTTP Transport Note:** Always send an explicit non-default `User-Agent: vk-cli/<version>` header (Python's default `urllib` UA triggers Cloudflare Error `1010` on `todo.m4marvin.com`).

---

## 4. Canonical Internal Data Model

Every `--json` task response returns a normalized envelope so downstream scripts/agents never parse Vikunja quirks:

```json
{
  "id": 388,
  "project_id": 13,
  "project_title": "Morning Plate",
  "title": "[D-001] Mollie — Senior Backend Engineer (NL)",
  "description": "...",
  "done": false,
  "done_at": null,
  "due_date": "2026-12-29T18:00:00+05:30",
  "priority": 3,
  "is_favorite": false,
  "bucket_id": 69,
  "bucket_title": "Today",
  "is_orphaned": false,
  "labels": [{"id": 5, "title": "outreach", "hex_color": "3b82f6"}],
  "steps": [
    {"text": "Sent Touch 1 connect note", "done": false},
    {"text": "Filled 2-min career form (after reply)", "done": false}
  ],
  "url": "https://todo.m4marvin.com/tasks/388",
  "created": "2026-12-29T03:30:00Z",
  "updated": "2026-12-29T03:30:01Z"
}
```

**Checklist (`steps`) contract (compatible with `fizzy-ui`):**
- `fizzy-ui` extracts interactive steps from `description` via `/^\s*[-*+]\s*\[( |x|X)\]/`.
- `vk` parses these lines into `steps[]` on read, and `--step "<text>"` appends `- [ ] <text>` lines cleanly at the end of `description` on write (preserving existing description when editing via `vk task step-add` / `vk task step-toggle`).

---

## 5. Complete CLI Command Surface

Global flags (valid before or after subcommand): `--json`, `--dry-run`, `--non-interactive`, `--api-url`, `--token-file`, `--tz`, `--quiet`, `--verbose`.

### 5.1 Health & Auth (`vk doctor`, `vk auth`)
- `vk doctor [--project <name>] [--fix-orphans]`
  - Verifies: (1) API reachability & latency, (2) Vikunja version `>= 2.5.0`, (3) token auth & user identity, (4) **`registration_enabled == false`** (emits loud security warning if `true`!), (5) project Kanban view exists + `default_bucket_id` / `done_bucket_id` set, (6) counts orphaned tasks (`bucket_id == 0` while `done == false`) — with `--fix-orphans`, moves them into `default_bucket_id`!
  - Exit `0` if clean, `1` if warnings/issues found.
- `vk auth status` — prints authenticated username, endpoint, token source (never token value).
- `vk auth check` — headless token smoke test (exit `0` or `2`).

### 5.2 Declarative Board & Bucket Management (`vk board`, `vk bucket`)
- `vk board ls` — list projects with task counts, Kanban view ID, default/done buckets.
- `vk board ensure <title> --buckets "Today,Follow-Up,Replied,Not Now,Done" --default "Today" --done "Done" [--kanban-first]`
  - **Idempotent provisioning:** creates project if missing; finds Kanban view; creates any missing buckets in exact position order (`100, 200, 300...`); sets `default_bucket_id` and `done_bucket_id` via `PATCH /views/{vid}`; if `--kanban-first`, sets Kanban `position: 0` so Kanban is the default view.
- `vk board show <project>` — prints bucket columns and task counts (plus `Orphaned` count if `> 0`).
- `vk board tidy <project> --older-than <duration> [--from-bucket <name>] [--to-bucket "Not Now"]`
  - Mirrors `fizzy-ui`'s Tidy action from CLI/cron (moves stale open cards to `Not Now`).
- `vk bucket ls <project>` / `vk bucket add <project> <title>` / `vk bucket rename <project> <old> <new>`

### 5.3 Labels (`vk label`)
- `vk label ls`
- `vk label ensure <title> [--color <hex>]`
  - Idempotent: creates label if absent; updates `hex_color` if changed. Accepts `#3b82f6` or `3b82f6` (strips `#` before sending to Vikunja).

### 5.4 Tasks (`vk task`)
- `vk task ls [--project <id|name>] [--bucket <id|name>] [--label <name>] [--orphaned] [--done|--open|--all] [--search <substr>] [--sort <field>]`
  - Always joins Kanban bucket membership when `--project` is given (so `bucket_id` and `bucket_title` are accurate). Default `--open`; `--all` includes completed.
- `vk task show <id>` — full normalized task including bucket, labels, steps, comments (`--with-comments`).
- `vk task add <title> --project <id|name> [options]`
  - `--bucket <id|name>` — **defaults to the project's Kanban `default_bucket_id`** (eliminates orphaned `"Maybe?"` cards by default!).
  - `--body <text>` | `--body-file <path|->` (`-` reads stdin — zero shell escaping bugs with backticks/quotes/Markdown!).
  - `--step <text>` (repeatable) — appends `- [ ] <text>` checklist items for `fizzy-ui`.
  - `--label <name>` (repeatable) — auto-resolves or creates with `--ensure-labels`; assigns atomically via `/labels/bulk`.
  - `--due <expr>` — accepts ISO date (`2026-12-29`), `today`, `tomorrow`, `+4d`, or RFC 3339; resolves in configured timezone (`Asia/Kolkata`, default `18:00` local time, NOT `08:00 UTC`).
  - `--priority <0..5>` · `--star` (`is_favorite: true`).
  - `--dedupe-regex <pattern>` or `--dedupe-key <tag>` — checks existing tasks (open + completed) before creating; if matched, returns the existing task with `"created": false` instead of creating a duplicate!
- `vk task edit <id> [options]`
  - Uses **`PATCH /api/v2/tasks/{id}` (`application/merge-patch+json`) ONLY**!
  - Only sends fields explicitly passed (`--title`, `--body` / `--body-file`, `--body-append`, `--due`, `--clear-due`, `--priority`, `--star` / `--no-star`, `--done` / `--reopen`).
  - `--set-labels <a,b>` (atomic bulk replace), `--add-label <name>`, `--remove-label <name>` (never ambiguous toggle!).
- `vk task move <id...> --bucket <id|name> [--project <id|name>]`
  - Atomically moves task(s) to target bucket (`PUT .../buckets/{bid}/tasks`).
  - **Semantic sync with `done`:** if target bucket is the view's `done_bucket_id` (or titled `Done`/`Completed`), ALSO `PATCH {"done": true}`; if moving OUT of Done to an open bucket (`Today`, `Follow-Up`, `Replied`, `Not Now`), ALSO `PATCH {"done": false}`.
  - *(Special rule for `Not Now` / Skip: keeps `done: false` so `Not Now` and `Done` are 100% unambiguous states!)*
- `vk task done <id...>` / `vk task reopen <id...>`
  - `done`: `PATCH {"done": true}` AND places task into `done_bucket_id` if Kanban view has one.
  - `reopen`: `PATCH {"done": false}` AND places task into `--bucket` or `default_bucket_id`.
- `vk task delete <id...> [--yes]`
- `vk task comment <id> --body <text>` | `--body-file -`

### 5.5 Batch Push & Ordered Ingestion (`vk batch`) — Built Specifically for `Morning Plate` & Automation
- `vk batch push --project <name> --file <items.json|-> [--preserve-order]`
  - Accepts a JSON array of task specs (each with `external_id`, `title`, `bucket`, `body`, `steps`, `labels`, `due`, `star`).
  - **Idempotent:** skips any item whose `external_id` matches an existing `vikunja_task_id` or dedupe key.
  - **`--preserve-order` (fixes `fizzy-ui`'s `updated DESC` inversion!):** pushes items in **reverse order** with deterministic spacing (or sets `position` + subtle timestamp ordering) so item #0 (`Slot 1 — Easy Warm-Up`) ALWAYS appears at the **top** of the column in `fizzy-ui`!
  - Outputs JSON mapping `[{"external_id": "D-007", "task_id": 401, "action": "created|exists", "bucket": "Today"}]` so callers immediately save `vikunja_task_id` into `tracker.json`!
- `vk batch state --project <name> [--ids 388,389,401]`
  - Returns one compact JSON snapshot of every task's authoritative state: `{id, title, done, bucket_title, labels, updated, is_orphaned}` — replacing multi-call `vja` polling in `outreach_vja.py sync` with **1 command**!

### 5.6 Optional Agent Protocol (`vk mcp`)
- `vk mcp` — exposes the exact same service layer over stdio MCP (`doctor`, `board_show`, `task_list`, `task_get`, `task_create`, `task_patch`, `task_move`, `task_comment`) — strictly read/patch/move safe, zero `PUT` full-replace endpoints exposed.

---

## 6. Clean State-Machine Contract for `Morning Plate` (`outreach_vja.py` Integration)

Once `vk` replaces `vja` in `scripts/outreach_vja.py`, the entire two-way sync collapses to a crystal-clear, 100% unambiguous state machine:

### Board Setup (Run Once via `vk board ensure`)
```sh
vk board ensure "Morning Plate" \
  --buckets "Today,Follow-Up,Replied,Not Now,Done" \
  --default "Today" \
  --done "Done" \
  --kanban-first

vk label ensure "outreach" --color "#3b82f6"
vk label ensure "followup" --color "#f97316"
vk label ensure "weekly"   --color "#94a3b8"
```

### Bidirectional State Mapping (`vk batch state` → `07_Outreach/tracker.json`)

| User Gesture in `todo.m4marvin.com` (`fizzy-ui`) | Observed via `vk batch state` | Action on `tracker.json` |
|---|---|---|
| **Click Done** (or drag to `Done`) on fresh card | `done == true` OR `bucket == "Done"` | `status -> "sent"`, increment streak, compute business-day `FU1`/`FU2` |
| **Click Done** on `[FU1]` / `[FU2]` card | `done == true` OR `bucket == "Done"` | `status -> "followup1_sent"` / `"followup2_sent"` |
| **Drag card to `Not Now`** (1 gesture!) or add `skip` label | `bucket == "Not Now"` OR `"skip" in labels` | `status -> "skipped"` (zero streak, zero follow-ups!) |
| **Drag card to `Replied`** (1 gesture!) | `bucket == "Replied"` | `status -> "replied"` (immediately halts future `[FU1]`/`[FU2]` bumps!) |
| **Leaves card in `Today` / `Follow-Up`** | `bucket in ("Today", "Follow-Up") && !done` | Unchanged (counts toward 3-card backlog cap) |

### Clean Card Body Format (Tailored for `fizzy-ui` — Zero CLI Boilerplate)
```markdown
**Role:** [Senior Backend Engineer — Mollie](https://jobs.m4marvin.example) (NL · midsize · Slot 1)  
**Person:** [Priya Sharma, Senior Backend Engineer (Relocated Peer)](https://linkedin.com/in/...)  
**Why this person:** Relocated peer referral angle on payments backend  
**Resume (on reply):** [resume.m4marvin.com](https://resume.m4marvin.com) · **Proof:** [swapdock.m4marvin.com](https://swapdock.m4marvin.com)

#### LinkedIn Connect Note (paste now · 198 chars)
```text
Hi Priya, saw you made the move to Amsterdam at Mollie. I'm a backend engineer looking at the Senior Backend role (built 50-host trading infra + Rust tools). Mind if I ask one quick question?
```

#### After-Accept DM (use once accepted)
```text
Thanks for connecting Priya. Eyeing the Senior Backend seat on Payments. Built event-driven RAG pipelines and a Rust blue/green deploy engine (https://swapdock.m4marvin.com). Waste of time to apply via referral, or already wrapped up?
```

- [ ] Sent Touch 1 connect note
- [ ] Filled 2-min career form (only after reply)
```

---

## 7. Internal Module Structure (Language-Agnostic)

Keep the codebase tiny (~800–1,200 LOC total across 6 modules, zero framework bloat):

1. `config` — Loads `config.toml` + env + CLI flags; validates `/api/v2`; enforces token file permissions warning; resolves timezone.
2. `http_client` — Thin HTTPS/JSON wrapper: injects `Authorization: Bearer`, `User-Agent`, `application/merge-patch+json` on `PATCH`; handles `304`, full `page=1..total_pages` pagination, `GET` retry with backoff, and strict exit-code error typing (`AuthError=2`, `NotFound=3`, `Validation=4`, `Network=5`). **Zero interactive stdin calls.**
3. `domain` — Normalized types (`Project`, `View`, `Bucket`, `Task`, `Label`, `Step`), Markdown checklist parser/appender, relative date + TZ parser (`today`, `tomorrow`, `+Nd`).
4. `service` — High-level atomic workflows:
   - `ensure_board` (project + Kanban view + ordered buckets + default/done IDs)
   - `list_tasks_with_buckets` (joins `/projects/{pid}/tasks` + `/buckets/tasks`, flags `is_orphaned`)
   - `create_task_in_bucket` (dedupe → `POST /tasks` → `PUT /buckets/{bid}/tasks` → `PUT /labels/bulk`)
   - `patch_task` (strict RFC 7396 merge-patch)
   - `move_task_bucket` (bucket place + synchronized `done` flag)
   - `batch_push_ordered` (reverse order for `fizzy-ui` `updated DESC` display)
   - `doctor` (security + version + auth + orphan audit)
5. `cli` — Argument parsing, `--json` / human table formatters, `--dry-run` interceptor, stdin `--body-file -` reader.
6. `mcp` *(optional Phase 2)* — Thin stdio MCP adapter calling `service` directly.

---

## 8. Mandatory Verification & Test Matrix (Contract Tests Against Mock Vikunja v2 Server)

Every implementation MUST pass these automated tests against a local mock HTTP server simulating Vikunja `v2.7.0` (including strict `PUT` = wipe, `PATCH` + `application/merge-patch+json` = partial update, `max_items_per_page = 50`, `304` on no-op `PATCH`, `401` on bad token):

1. **No-Wipe Guarantee:** `vk task edit 1 --done` and `vk task done 1` MUST send `PATCH /api/v2/tasks/1` with `Content-Type: application/merge-patch+json` and MUST NEVER send `PUT /api/v2/tasks/1`; mock asserts `description`, `priority`, `due_date` remain intact.
2. **Zero-Orphan Guarantee:** `vk task add "X" --project "Morning Plate"` MUST invoke `POST /projects/13/tasks` followed by `PUT /projects/13/views/60/buckets/69/tasks` (`{"task_id": ...}`); resulting `vk task ls` reports `bucket_title == "Today"` and `is_orphaned == false`.
3. **Pagination Guarantee:** Mock serves 135 tasks across 3 pages (`per_page=50`); `vk task ls --all --json` returns all 135 tasks with zero drops.
4. **Headless 401 Fail-Fast:** With invalid token and closed stdin (`DEVNULL`), CLI MUST exit `2` in `< 1s` without hanging or leaking token bytes to stdout/stderr.
5. **Bucket Move Semantics:**
   - Moving to `Done` sets `done=true` AND places in `done_bucket_id`.
   - Moving from `Done` to `Today` sets `done=false` AND places in `Today`.
   - Moving to `Not Now` keeps `done=false` AND places in `Not Now`.
6. **Ordering Guarantee (`--preserve-order`):** `vk batch push` with `[Slot1, Slot2, Slot3]` creates `Slot3` first and `Slot1` last so `updated DESC` places `Slot1` at index 0.
7. **Idempotent Dedupe:** Re-running `vk batch push` with the same `external_id` / `--dedupe-key` creates `0` new tasks and returns existing IDs.
8. **Checklist Round-Trip:** Adding `--step "A" --step "B"` appends `- [ ] A\n- [ ] B` and parses back cleanly into `steps[]` without clobbering prose or fenced code blocks.
9. **Doctor Security Catch:** Mock returns `registration_enabled: true` + 2 orphaned tasks → `vk doctor --json` flags both and exits non-zero; `vk doctor --fix-orphans` moves the 2 orphans into `default_bucket_id`.
10. **Dry-Run Purity:** Every mutating command with `--dry-run` issues zero `POST`/`PUT`/`PATCH`/`DELETE` requests to the mock server.

---

## 9. Phased Rollout Plan

1. **Step 0 (10 min — Prerequisites Outside `vk`):**
   - Patch `fizzy-ui`'s `updateTask` (`PUT` → `PATCH` + `application/merge-patch+json`) + add Copy button on `<pre>` in `CardDialog` + redeploy.
   - Set `VIKUNJA_SERVICE_ENABLEREGISTRATION=false` on VPS and restart `vikunja`.
   - Disable `/home/marv/bin/lenny-jobs-daily.sh`.
2. **Step 1 (MVP `vk` Core):** Implement `config`, `http_client`, `domain`, `service`, `cli` (`doctor`, `auth`, `board ensure/show`, `label ensure`, `task ls/show/add/edit/move/done/reopen/delete/comment`, `batch push/state`) + all 10 mock-server contract tests.
3. **Step 2 (Cut Over `Career` Automation):** Mint scoped Vikunja API token on VPS (`~/.config/vk/token`), run `vk board ensure "Morning Plate" ...`, point `VK_API_URL=http://127.0.0.1:8014/api/v2` on VPS, update `scripts/outreach_vja.py` to call `vk batch state` + `vk batch push --preserve-order` and persist `vikunja_task_id` in `tracker.json`.
4. **Step 3 (Optional):** Add `vk mcp` stdio mode and retire `vja` completely from Beast & VPS.
