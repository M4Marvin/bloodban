# Blood-Web Frontend Architecture & Implementation Plan (`todo-web`)

> **Goal:** Rebuild the `todo.m4marvin.com` ("Slat" / `fizzy-ui`) web frontend in **100% Blood (`anomalyco/blood-web`)**, served directly from `todo serve` (`packages/transport/http_app.blood`), preserving the clean dark `fizzy-ui` layout while upgrading it natively for **1 Human (`human:marvin`) + N Concurrent Agents (`agent:*`)**.  
> **Build Philosophy:** **Ship functional layout + full workflows first; visual polish later.** Zero Node/npm/React/Vite/Tailwind/TipTap bloat — one Blood workspace builds both the server/CLI binary (`bin/todo`) and the static Wasm SPA bundle (`web/dist/`).  
> **Grounded in live verification (`2026-12-29`):**
> - `anomalyco/blood-web` branch `dev` @ `3f1b2592314d5529a44578bd515bc5dcc8f164f1` — verified `blood check`, 44 tests, and `wasm32-unknown-unknown` builds pass on installed **`blood 0.0.25`**!
> - Existing layout audited from `/home/marvin/codes/fizzy-ui/web/src/` (`Linear × Vercel Geist` dark tokens + Catppuccin accents, collapsible sidebar, 316px Kanban columns, 46rem CardDialog, keyboard shortcuts).
> - Backend HTTP audited from [packages/transport/http_app.blood](../packages/transport/http_app.blood) and installed `pkg/http` (`http.serve_file`, `http.Cookie`, `http.cookie_str_opt`).

---

## 1. Research Findings & Hard Constraints (`blood-web` + `pkg/http`)

| Fact Verified Live | Architectural Implication |
|---|---|
| **`blood-web` runs cleanly on `blood 0.0.25`** (`44/44` tests green; `todo.wasm` = **46.5 KB Brotli**, `crud.wasm` = **76.1 KB Brotli**, `blood-dom.min.js` = **12.4 KB Brotli**). | No Blood toolchain downgrade needed. Pin git rev `3f1b2592314d5529a44578bd515bc5dcc8f164f1` (repo has no tags; pre-alpha warning applies — pin exact rev!). |
| **`blood-web` is pure Blood TEA** (`State`, `Msg`, `on(mut s, msg, ev, cmds)`, `draw(s) -> View<Msg>`, `IslandHost`, `bw_open/mount/resume/event/flush`). Zero user JS/TS. | Entire UI state machine + views + HTTP client + Markdown renderer are pure Blood, unit-testable natively (`blood test packages/web`) without a browser! |
| **`blood-web` `FetchReq` uses browser default `credentials: "same-origin"`** (never sets `credentials: "include"`; returns `status\ntext`). | **UI and `/api/*` MUST be served from the SAME origin (`todo serve`).** Same-origin eliminates CORS entirely and lets `HttpOnly` session cookies work automatically on every `Cmds.fetch`. |
| **Built-in DOM events cover `click`, `input`, `submit`, `change`, `keydown`/`keyup`, `focus`/`blur`, `pointer*`, `scroll`, `copy`, `select` — NO HTML5 drag/drop.** | **Skip drag-and-drop in v1.** Replace drag with faster **1-tap column actions** (`✓ Done`, `↷ Not Now`, `💬 Replied`, `Move ▾` dropdown) on cards and CardDialog — works identically on desktop & phone. Pointer drag can be added in a later polish pass if wanted. |
| **`Cmds.clipboard_write(text)` is built-in** (`navigator.clipboard.writeText`). | Gives us native **1-tap `Copy · 198c` buttons** on every `<pre>` fenced code block in CardDialog and Morning Plate! |
| **Plain CSS with `@layer` + CSS variables** (`web_build` hashes assets, rebases URLs, copies `public/`). No Tailwind/PostCSS. | Port `fizzy-ui`'s semantic dark CSS variables (`#09090B` → `#1F1F26`, Catppuccin pigments) into one clean `styles.css` with `@layer reset, tokens, layout, components`. |
| **No `SafeHtml` sanitizer in `blood-web`** (`SafeHtml.raw_trusted` bypasses escaping). | **NEVER use `raw_trusted` for card Markdown!** Parse Markdown directly to native `Vec<View<Msg>>` in pure Blood (100% auto-escaped, `SafeUrl`-checked links, AND lets every `<pre>` block mount a real Blood `on_click(Msg.CopyBlock(...))` Copy button!). |
| **`pkg/http` has production-grade `http.serve_file`** (ETag `304`, Range `206`, `nosniff`, symlink forbid, MIME sniff) and `http.Cookie` (`HttpOnly`, `SameSite=Lax`, `Secure`). | `todo serve --web-dir web/dist` serves both `/api/*` and static SPA assets from one binary — **retires the separate `fizzy-ui` Caddy container completely!** |

---

## 2. Same-Origin Topology & Browser Auth (Zero New DB Tables, Zero `localStorage` Token XSS)

```
Browser / Phone (https://todo.m4marvin.com or http://127.0.0.1:8013)
        │  Same-Origin (Cloudflare Tunnel / Tailscale -> 127.0.0.1:8013)
        ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  `todo serve --listen 127.0.0.1:8013 --web-dir ~/apps/todo-web/dist`    │
│                                                                         │
│  1. `/api/*` routes (JSON API + 3 tiny browser session routes)          │
│     • Auth: `Authorization: Bearer <tok>` OR `Cookie: todo_session=...` │
│     • Cookie writes enforce CSRF (`Sec-Fetch-Site` / `Origin == Host`)  │
│     • Unknown `/api/*` ALWAYS returns JSON 404 (never falls through!)   │
│                                                                         │
│  2. Static SPA routes (only when `--web-dir` is set)                    │
│     • `/assets/*` -> `http.serve_file` + `immutable` 1-year cache       │
│     • `/*` (non-`/api/*`) -> `index.html` (`no-cache`) + strict CSP     │
└─────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Minimal Backend Changes Required (`packages/transport/http_app.blood` + `packages/app/cmd_serve.blood`)

1. **Three tiny browser-auth endpoints (zero schema migrations!):**
   - **`POST /api/auth/session`** — body `{"token": "todo_tok_..."}`. Validates token via existing `TodoStore.authenticate(token, .None)`. **Rejects non-human tokens** (`403`, browser UI is for `human:marvin`). Sets:
     `Set-Cookie: todo_session=<token>; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000` (adds `; Secure` when `--secure-cookies` or `X-Forwarded-Proto: https`; omits `Secure` on plain `http://127.0.0.1` so local dev works!).
   - **`POST /api/auth/logout`** — sets `todo_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0`.
   - **`GET /api/auth/me`** — checks Bearer or `todo_session` cookie; returns `200 {"actor_id":"human:marvin","is_human":true}` or `401`.
   - **Why no new session table?** Because `call_op` re-validates the cookie token against `tokens` (`WHERE revoked_at IS NULL`) on every request, revoking the web token (`todo token revoke marvin-web`) invalidates the browser immediately!
2. **Cookie auth fallback + strict CSRF check in `http_app.blood`:**
   - Extract auth token in priority order: `req.bearer()` → `http.cookie_str_opt(..., "todo_session")`.
   - Whenever a mutating request (`POST`, `PUT`, `PATCH`, `DELETE`) authenticates via **cookie** (not Bearer header), enforce CSRF check before dispatch:
     - Allow if `Sec-Fetch-Site` is `"same-origin"` or `"none"`, OR `Origin` header matches `http(s)://<Host>`.
     - Otherwise return **`403 Forbidden`** (`PolicyDenied`, `CSRF_REJECTED`).
3. **Static SPA serving (`--web-dir <path>` on `todo serve`):**
   - Add `std.sys.Fs` to `HttpApp` `needs` (already granted to `todo.app`).
   - Add `web_dir: Option<str>` + `secure_cookies: bool` to server config.
   - Route `/assets/*path` and fallback `/*path` (strictly rejecting any `/api/...` prefix!) through `http.serve_file`:
     - Hashed files under `/assets/*`: `Cache-Control: public, max-age=31536000, immutable`.
     - `index.html` SPA fallback: `Cache-Control: no-cache` + security headers:
       - `Content-Security-Policy: default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'`
       - `X-Content-Type-Options: nosniff`
       - `Referrer-Policy: no-referrer`

---

## 3. UI Layout & Feature Map (Preserving `fizzy-ui` + Adding 1-Human/N-Agents Superpowers)

Keep the exact spatial proportions and calm dark palette of `fizzy-ui` (`/home/marvin/codes/fizzy-ui/web/src/`), stripped of multi-user clutter (no Watch, no multi-user Assign picker, no TipTap) and upgraded with agent-native controls:

### 3.1 Visual Design Tokens (Ported Directly From `fizzy-ui/web/src/index.css`)
- **Surfaces:** `--surface-0: #09090B` (app bg), `--surface-1: #111114` (sidebar/header), `--surface-2: #17171C` (cards/dialog), `--surface-3: #1F1F26` (hover/chips), `--border: #27272F`.
- **Ink:** `--ink-1: #F4F4F6`, `--ink-2: #A1A1AA`, `--ink-muted: #848492`.
- **Accents & Pigments:** `--accent: #5E6AD2`, `--gold: #F59E0B` (starred golden left-border + badge), `--ok: #22C55E` (`Done`/`Replied`), `--danger: #EF4444`, plus Catppuccin tag/column pigments (`blue`, `green`, `yellow`, `mauve`, `pink`, `teal`, `peach`, `sky`).
- **CSS Structure:** One clean `packages/web/styles.css` with `@layer reset, tokens, layout, components` — responsive desktop + mobile (`@media (max-width: 768px)`).

### 3.2 Layout Shell (3 Core Views, Clean URL Routing)

1. **Lock Screen (when `GET /api/auth/me` returns `401`):**
   - Centered dark card (`max-w: 24rem`): single password-type input `"Human API Token"` + `"Unlock"` button (`POST /api/auth/session`). Shows clear error on bad/agent token. Zero signup link.
2. **Collapsible Left Sidebar (`228px` desktop / `60px` collapsed / `272px` mobile drawer):**
   - Brand header (`todo`) + collapse toggle (saved via `Cmds.storage_set("sidebar_collapsed", ...)`).
   - **Primary Nav:**
     - **`Inbox`** (`/inbox`) — with live amber counter badge (`needs_human` count!).
     - **Boards list** (`/boards/<slug>`) — every board with open card count and subtle `outreach` / `default` indicator.
   - Footer: `+ New Board` button, connection indicator, `Sign out` (`POST /api/auth/logout`).
3. **View A — Human Inbox (`/inbox`) — The 1-Human + N-Agents Cockpit:**
   - Powered by a single `GET /api/inbox?since=...` call!
   - **Section 1: `Needs You` (Agent Handoffs):**
     - Cards where `needs_human = true`. Shows board/column pill, requesting agent (`agent:opencode`), `human_prompt.ask`, clickable option pills, artifact path chips, optional note input, and 1-click **`Approve → Active`** / **`Approve → Done`** (`POST /api/cards/{id}/approve`).
   - **Section 2: `Morning Plate` (Ready Outreach Slots 1..3):**
     - Ordered by `rank ASC` (Slot 1 always first!). Each card shows role/person summary, **inline 1-tap `Copy Note · 198c`** button, and 1-tap **`✓ Done`** / **`↷ Not Now`** / **`💬 Replied`** buttons — execute daily outreach straight from Inbox on phone or laptop!
   - **Section 3: `Agent Activity & Undo`:**
     - Per-agent summary (moves, patches, handoffs, conflicts) + recent mutating events list with **1-click `Undo`** (`POST /api/events/{id}/undo`) and quick **`Rollback Agent`** modal.
4. **View B — Kanban Board & List View (`/boards/<slug>`):**
   - **Top Bar:** Board title + open count, **Board / List** toggle, search box (`/` — hits `?q=` or client filter), filter chips (`Needs You`, `Starred`, `Claimed`, `Include Done`, tag filter), `Tidy`, `Refresh`, `+ New Card` (`C`).
   - **Kanban Columns (`316px` desktop, `84vw` mobile horizontal snap scroll):**
     - Rendered strictly from `board.columns` (`Today`, `Follow-Up`, `Replied`, `Not Now`, `Done` — never a synthetic `"Maybe?"` column!).
     - `parked` (`Not Now`) and `done` (`Done`) columns are collapsible just like `fizzy-ui`.
     - Cards sorted strictly by **`starred DESC, rank ASC`** (`Slot 1` stays on top after edits!).
   - **Card Tile (`surface-2`, golden left border when `starred`):**
     - Title, `external_key` badge (`D-007`), tags, step counter (`1/2`), due badge.
     - **Agent badges:** amber `NEEDS YOU` pill, indigo `🤖 <claim_actor>` pill (with remaining minutes), muted `⊘ Blocked (N)` pill.
     - **Quick hover/tap footer actions:** `✓` (`Done`), `↷` (`Not Now`), `💬` (`Replied` on outreach boards) — 1 tap without even opening the dialog!
5. **View C — Card Dialog Modal (`/cards/<id>` overlay, `max-w: 46rem`, `94vw`, `max-h: 88dvh`):**
   - **Desktop:** 2-column layout (scrollable main body + sticky right labeled action rail). **Mobile:** scrollable body + sticky bottom action bar (fixes old audit's mobile rail bug!).
   - **Main Body (top → bottom):**
     1. **Handoff Decision Box** (shown when `needs_human = true`): displays `ask`, option buttons, artifact paths, note input, `Approve` action.
     2. **Agent Lease / Blocker Strip** (shown when claimed or blocked): shows active lease holder + TTL + `Force Release` button (human override), plus clickable `Blocked by #ID` chips.
     3. **External URL Chips** parsed from `meta_json` (`job_url` → `Role ↗`, `contact_url` → `Contact ↗`, `proof_url` → `Proof ↗`, `resume_url` → `Resume ↗` — every URL checked via `web.SafeUrl`, opens `target="_blank" rel="noopener noreferrer"`).
     4. **Markdown Body rendered directly to `Vec<View<Msg>>`** (pure Blood parser — zero `raw_trusted` HTML!):
        - Headings, paragraphs, bold/italic/inline code, bullet lists, safe links.
        - **Every `<pre>` fenced code block renders with a header bar showing language + live char count (`198 chars`) + 1-tap `Copy` button** (`Cmds.clipboard_write` → swaps to `Copied!` for 1.6s!).
     5. **Interactive Checklist (`steps`):** clicking any checkbox sends `PATCH /api/cards/{id}` with ONLY `{steps: [...]}` (never touches `body_md`!). Inline `+ Add step` input.
     6. **Edit Mode (`E`):** Clean title input + plain Markdown `<textarea>` + due date + rank + tags + `Save` (`PATCH /api/cards/{id}`) / `Cancel`. Zero TipTap/ProseMirror!
     7. **Comments & Handoff/Decision Timeline:** renders `note` / `handoff` / `decision` / `artifact` comments with actor & timestamp + quick comment form (`POST /api/cards/{id}/comments`).
   - **Action Rail (Desktop) / Sticky Bar (Mobile):**
     - `✓ Done` (`D`), `↷ Not Now` (`N`), `💬 Replied` (`R`), `Move ▾` (column selector), `★ Star` (`Shift+G`), `✎ Edit` (`E`), `🗑 Delete` (soft-delete with confirmation).
6. **Keyboard Shortcuts (Global + Dialog, disabled while typing in `input`/`textarea`/`select`):**
   - Global: `/` or `K` focus search, `C` new card modal, `I` go to Inbox, `1..9` jump to board, `R` refresh, `Esc` close dialog / clear filter.
   - Dialog: `E` edit, `D` done, `N` not now, `R` replied, `Shift+G` star, `Esc` close.

---

## 4. Workspace Architecture & Blood-Web Package Layout

Add two small packages to `/home/marvin/codes/todo-blood/workspace.blood`:
1. **`packages/web`** (`caps: []` — pure Blood, compiles BOTH to `wasm32-unknown-unknown` for the browser AND natively for `blood test packages/web`!).
2. **`packages/web_build`** (native build runner binary using `anomalyco/blood-web`'s `pkg/web_build` to assemble `web/dist/index.html`, hashed `web/dist/assets/blood-dom.<hash>.js`, `web/dist/assets/todo_web.<hash>.wasm`, and `web/dist/assets/styles.<hash>.css`).

```
todo-blood/
├── workspace.blood                  # adds packages/web, packages/web_build + pinned blood-web git rev
├── packages/
│   ├── core/                        # existing pure domain package
│   ├── store/                       # existing SQLite + PolicyGuard
│   ├── transport/
│   │   └── http_app.blood           # + /api/auth/{session,logout,me}, cookie+CSRF, --web-dir static serve_file
│   ├── app/
│   │   └── cmd_serve.blood          # + --web-dir <path>, --secure-cookies flags
│   ├── web/                         # NEW — pure Blood TEA SPA (`target: wasm32-unknown-unknown` + native tests!)
│   │   ├── package.blood            # dep: web (github:anomalyco/blood-web@3f1b259..., path="pkg/web")
│   │   ├── dto.blood                # JSON DTOs matching HTTP API (or re-using core if core is wasm32-clean!)
│   │   ├── api.blood                # FetchReq builders + status/body decoders for all UI endpoints
│   │   ├── md_view.blood            # Pure Blood Markdown -> Vec<View<Msg>> renderer w/ SafeUrl + 1-tap Copy blocks!
│   │   ├── state.blood              # AppState, Route, AuthState, Filters, DialogState, Toast, CopyFeedback
│   │   ├── reduce.blood             # TEA reducer `on(mut s, msg, ev, cmds)` + keyboard shortcut handler
│   │   ├── view_shell.blood         # Lock screen, sidebar, mobile drawer, top bar, toast banner
│   │   ├── view_inbox.blood         # Human Inbox (Needs You + Morning Plate + Agent Digest & Undo)
│   │   ├── view_board.blood         # Kanban columns + List view + card tiles w/ agent/claim/handoff badges
│   │   ├── view_dialog.blood        # CardDialog (handoff box, URL chips, Markdown, steps, edit, comments, rail)
│   │   ├── view_modals.blood        # New Card modal, New Board modal, Confirm Delete/Rollback modal
│   │   ├── main.blood               # IslandHost + bw_open/bw_mount/bw_resume/bw_event/bw_flush exports
│   │   ├── styles.css               # Ported fizzy-ui dark tokens + layout + responsive mobile rules
│   │   └── web_tests.blood          # Pure native TEA reducer + md_view XSS/copy-block + router unit tests!
│   └── web_build/                   # NEW — static dist assembler (blood run todo.web_build.main)
│       ├── package.blood            # dep: web, web_build (pinned rev 3f1b259...)
│       └── main.blood               # emits web/dist/{index.html, assets/{blood-dom,todo_web,styles}.<hash>.*}
└── scripts/
    └── build-web.sh                 # 2-step reproducible build: wasm32 cdylib -> web_build -> web/dist/
```

> **M0 Wasm32 Compatibility Check (Important!):** Before deciding whether `packages/web` imports `packages/core` directly or defines lean UI DTOs in `packages/web/dto.blood`, M0 tests `blood build packages/web ... --target wasm32-unknown-unknown --emit cdylib --opt z`. If any dep of `packages/core` (`pkg/regex`, `pkg/time`, `pkg/md`) fails freestanding `wasm32`, `packages/web` stays zero-dep (depending ONLY on `web` + `std`) with its own clean `dto.blood` and pure `md_view.blood` — keeping the Wasm bundle tiny (~60–90 KB Brotli!) and decoupling frontend builds from server-only crates!

---

## 5. Phased Implementation Plan (M0 → M4, Functional First, Polish Later)

| Milestone | Scope & Concrete Files | Done Gate (Exact Verification) |
|---|---|---|
| **M0 — `blood-web` Wiring & Wasm Hello-World** | Pin `anomalyco/blood-web@3f1b2592314d5529a44578bd515bc5dcc8f164f1` (`pkg/web` + `pkg/web_build`) in `workspace.blood`; scaffold `packages/web` + `packages/web_build` + `scripts/build-web.sh`; verify whether `packages/core` compiles on `wasm32` or use standalone `dto.blood`. | `scripts/build-web.sh` produces `web/dist/index.html` + `assets/*.wasm` + `assets/blood-dom.*.js`; `blood check && blood test` green. |
| **M1 — Backend Browser Auth, CSRF & Static Serving** | Update `packages/transport/http_app.blood` + `packages/app/cmd_serve.blood`: add `POST /api/auth/session`, `POST /api/auth/logout`, `GET /api/auth/me`; cookie fallback in `call_op`; CSRF `Sec-Fetch-Site`/`Origin` enforcement on cookie writes; `--web-dir` + `--secure-cookies` + `http.serve_file` (`/assets/*` + non-`/api/*` SPA fallback + CSP headers). | New Python integration test `tests/integration_web_auth.py` proves: human token login sets `HttpOnly` cookie, agent token rejected `403` on `/api/auth/session`, cookie-authenticated `PATCH` without `Sec-Fetch-Site`/`Origin` fails `403` CSRF, with `Origin` succeeds `200`, revoked token immediately returns `401`, `/api/does-not-exist` returns JSON `404` (not HTML), `/` returns `index.html` with CSP header. |
| **M2 — Pure Blood TEA Core (`state`, `api`, `md_view`, `reduce`)** | Implement `dto.blood`, `api.blood` (all REST calls: auth, inbox, boards, cards, patch, move, approve, handoff release, comment, undo, create card/board), `md_view.blood` (pure Markdown → `Vec<View<Msg>>` with `SafeUrl` + native `<pre>` Copy blocks + char count), `state.blood`, `reduce.blood` (including keyboard shortcuts, optimistic/error toast handling, `409 Conflict` auto-refresh prompt). | `blood test packages/web` green: unit tests prove reducer transitions (login, board switch, partial PATCH steps without wiping body, 409 conflict handling, approve, undo), `md_view` escapes `<script>`/`javascript:` URLs, and fenced code blocks emit exact char count + `Msg.CopyBlock`. |
| **M3 — Full UI Views & `fizzy-ui` Dark Layout (`styles.css` + Views)** | Port `fizzy-ui` dark CSS tokens & responsive layout into `packages/web/styles.css`; implement `view_shell.blood`, `view_inbox.blood`, `view_board.blood`, `view_dialog.blood`, `view_modals.blood`, `main.blood` (Wasm exports). Build full `web/dist/` via `scripts/build-web.sh`. | `scripts/build-web.sh` builds cleanly (log raw & Brotli sizes); `blood check && blood test && blood lint && ./tests/run.sh` all exit `0`. |
| **M4 — Live Headless Browser Verification (Desktop + Mobile)** | Launch `todo serve --listen 127.0.0.1:18080 --web-dir web/dist` against seeded DB (Inbox handoff card + Morning Plate Slot 1..3 + Dev board); verify end-to-end in real browser (`browse` / Playwright) at desktop `1440×900` and mobile `390×844`: login with human token → Inbox shows `Needs You` + `Morning Plate` → approve handoff → open card dialog → click `Copy` on `<pre>` → toggle step checkbox → reload → confirm `body_md`, `due_at`, `steps` 100% intact → click `Done` / `Not Now` / `Replied` → click `Undo` → zero console errors, zero CSP violations! | All browser E2E checks + screenshots clean; `BLOOD_CPU=generic blood build todo.app.main -o bin/todo --release` green; ready to swap onto `todo.m4marvin.com`! |

---

## 6. Explicit v1 Scope Cuts (Implement First, Polish Later)

To ship a working, daily-usable frontend fast without getting bogged down:
- **In v1 (ship now):** Exact `fizzy-ui` dark palette & responsive layout, Lock Screen (`HttpOnly` cookie), `Inbox` (`Needs You` + `Morning Plate` + `Agent Activity & Undo`), Kanban Board + List View, CardDialog (URL chips, Markdown + 1-tap `<pre>` Copy buttons + char count, interactive `steps`, plain Markdown edit, comments, 1-tap `Done`/`Not Now`/`Replied`/`Move`/`Star`/`Delete`), New Card / New Board modals, keyboard shortcuts.
- **Deferred to polish pass (not in v1):**
  - Pointer-based drag-and-drop between columns (1-tap actions + `Move ▾` cover 100% of moves cleanly).
  - Spring animations, micro-transitions, and custom theme switcher (dark mode first).
  - Live SSE/long-poll auto-push in browser (simple manual `Refresh` + focus/action refetch in v1 — `blood-web` SSE can be layered in later without changing state architecture).
  - Rich-text WYSIWYG editor (intentionally never — plain Markdown textarea forever).

---

## 7. Key Risks & Mitigations

1. **`anomalyco/blood-web` is pre-alpha (`dev` branch, no tags):** Pin exact commit `3f1b2592314d5529a44578bd515bc5dcc8f164f1` in `workspace.blood` and lockfile so upstream churn never breaks builds.
2. **CSP vs WebAssembly instantiation:** Browsers require `'wasm-unsafe-eval'` in `script-src` for `WebAssembly.instantiateStreaming`; verify zero CSP console errors in M4.
3. **Local HTTP vs HTTPS `Secure` cookie flag:** `todo serve` defaults to `secure_cookies = false` on plain loopback `127.0.0.1` and enables `; Secure` when `--secure-cookies` is set (or `X-Forwarded-Proto: https` behind Cloudflare Tunnel).
4. **Mobile viewport layout:** Verify sticky bottom action bar, `84vw` horizontal snap columns, and `272px` slide drawer at `390×844` in M4 so phone outreach sending is genuinely 1-tap.
