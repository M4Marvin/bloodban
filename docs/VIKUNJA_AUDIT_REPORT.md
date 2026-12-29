# Vikunja (`todo.m4marvin.com`) End-to-End Forensic Audit & Fix Blueprint

> **Date:** 2026-12-28  
> **Scope:** Vikunja v2.7.0 backend (`hetzner-vps`), custom `fizzy-ui` frontend (`/home/marv/apps/fizzy-ui`), `vja` 6.1.1 CLI, `scripts/outreach_vja.py`, `scripts/lenny_kanban.py`, and background job pipelines writing to `todo.m4marvin.com`.  
> **Method:** Live inspection of Vikunja API v2 responses, `docker logs vikunja`, deployed `fizzy-ui` JS bundles (`CardDialog-B3NlOphq.js`, `index-BZzQDrez.js`), `vja` Python package source, and VPS logs/timers. Zero guesswork.

---

## Executive Summary

Vikunja currently feels painful and untrustworthy because of **three compounding failures**:

1. **Silent Data Loss (P0):** `fizzy-ui` sends `PUT /api/v2/tasks/{id}` with 1-field partial bodies (`{"done": true}`), which **Vikunja v2.7.0 treats as a full resource replacement** — wiping `description`, `priority`, and `due_date` to blank/zero every time you mark a card Done, star it, or drag it in the browser. Proven live on task `#393` at `2026-12-28T08:01:24Z`.
2. **UI vs. Pipeline Mismatch (P1):** `vja add` leaves `bucket_id: 0`, forcing `fizzy-ui` to dump every morning card into a synthetic **`"Maybe?"`** column — and `fizzy-ui` sorts by `updated DESC` while `outreach_vja.py` pushes `Slot 1 → 2 → 3`, putting your **hardest/stretch card at the top** and your **easy warm-up card at the bottom**. Skipping a card has no 1-click path (clicking Done falsely logs `sent`!), and there is no `Replied` column to stop automated follow-up bumps once a human replies.
3. **Noise & Split-Brain Pipelines (P1):** An older daily pipeline (`lenny-jobs-daily.sh` at `03:10 UTC`) is still running and failing (`rc=1`) while `freehire` continues dumping `Fit 5/10` Saudi/Qatar jobs with **blank Apply URLs** into Project `#8` (`Applications`, now **267 cards**). Meanwhile `vja` cannot assign Kanban buckets, uses fragile title-regex tracking, and falls back to an **interactive login prompt** if its JWT refresh fails inside a headless systemd timer.

---

## Live Topology Snapshot (Verified 2026-12-28)

| Layer | Where | Live Detail |
|---|---|---|
| **Vikunja Server** | VPS Docker `vikunja` (`vikunja/vikunja:2.7.0`) | `127.0.0.1:8014 -> 3456/tcp`; API v2 (`/api/v2`); `max_items_per_page: 50`; **`registration_enabled: true`** |
| **Custom Frontend** | VPS Docker `fizzy-ui` (`caddy:2-alpine`) | `127.0.0.1:8013 -> 80/tcp`; `/home/marv/apps/fizzy-ui/public`; proxies `/api/*` → `vikunja:3456`; last deployed `2026-12-28T07:58:17Z` |
| **CLI Bridge** | VPS `/home/marv/.local/bin/vja` (`vja 6.1.1`) | Points at `https://todo.m4marvin.com/api/v2`; uses `~/.config/vja/token.json` (JWT + refresh) |
| **Project `#13`** | `Morning Plate` | Views: `List (57, pos 100)`, `Gantt (58)`, `Table (59)`, `Kanban (60, pos 400)`. Buckets: `To-Do (69)`, `Doing (70)`, `Done (71)` |
| **Project `#8`** | `Applications` (**267 tasks**) | Views: `Kanban (36, pos 0)` + List/Gantt/Table. Buckets: `Want to apply (51)`, `Unsure (54)`, `Applied (41)`, `Screening (42)`, `Interview (43)`, `Offer (44)`, `Rejected (45)`, `Completed (52)` |
| **Writers** | 3 independent jobs on VPS | (1) `outreach-daily.timer` (`03:30 UTC` / `09:00 IST`) + `outreach-weekly.timer` → `#13`; (2) `lenny-jobs-daily.sh` (`03:10 UTC`, `rc=1` today) → `#8`; (3) `gmail-tracker-daily.sh` (`02:30 UTC`) → `#8` |

---

## Detailed Findings (Ranked by Severity)

### P0-1. `fizzy-ui` Silently Destroys Card Data on Done / Star / Drag (`PUT` vs. `PATCH`)
- **Evidence:**
  - `fizzy-ui` (`index-BZzQDrez.js @ 259040`): `updateTask: (e, t) => Ct('PUT', '/tasks/' + e, t)` with `Content-Type: application/json`.
  - Board Done button (`index-BZzQDrez.js @ 657658`): calls `B.updateTask(n.id, {done: r})`.
  - CardDialog Done (`lt`), Star/Golden Ticket (`ct`), Drag-move (`@ 268715`), and Edit (`{title, description, due_date}`) all go through `PUT /api/v2/tasks/{id}` with partial objects.
  - **Live proof from `docker logs vikunja` & API v2:**
    - Task `#393` (`[WEEKLY 2026-W52]`) was created `2026-12-27T04:30:44Z` with a 1,151-byte Markdown report, `priority: 2`, and `due_date: 2026-12-27`.
    - At `2026-12-28T08:01:24.496Z`, Chrome sent `PUT /api/v2/tasks/393` (`status=200`). Reading `/api/v2/tasks/393` afterward shows **`description: ""`**, **`priority: 0`**, **`due_date: "0001-01-01T00:00:00Z"`**.
    - By contrast, tasks `#388` (`2026-12-26T08:29:05Z`) and `#389` (`2026-12-27T04:02:31Z`) were toggled by `vja`, which sends **`PATCH /api/v2/tasks/{id}`** with **`Content-Type: application/merge-patch+json`** (`vja/adapter/apiclient.py:154`) — every field stayed intact.
- **Impact:** Marking ANY outreach card Done, starring it, or dragging it in `todo.m4marvin.com` wipes out the drafted message, contact link, job URL, and due date.
- **Fix:** In `fizzy-ui`'s API client, change `updateTask` from `PUT` + `application/json` to **`PATCH`** + **`Content-Type: application/merge-patch+json`** (RFC 7396). Also check `CardDialog` save so it never omits fields unintentionally.

### P0-2. Public Account Registration Is Enabled on `todo.m4marvin.com`
- **Evidence:** `GET https://todo.m4marvin.com/api/v1/info` returns `"auth":{"local":{"enabled":true,"registration_enabled":true}}`.
- **Impact:** Any anonymous visitor can register an account on your personal Vikunja instance.
- **Fix:** Set `VIKUNJA_SERVICE_ENABLEREGISTRATION=false` in `/home/marv/apps/docker-compose.yml` (or `/home/marv/apps/.env`) and recreate the `vikunja` container.

---

### P1-3. Every Automated Card Lands Orphaned (`bucket_id: 0`) Inside a Synthetic `"Maybe?"` Column
- **Evidence:**
  - All 7 tasks in Project `#13` (`#388–#390, #393, #396–#398`) have `"bucket_id": 0`.
  - `fizzy-ui` (`index-BZzQDrez.js @ 656877`) collects all open tasks not assigned to a bucket into `orphanOpen` and renders a synthetic **`"Maybe?"`** column (`id: "maybe-synthetic"`).
  - `vja add` (`POST /api/v2/projects/{id}/tasks`) has **no bucket parameter** (`lenny_kanban.py:113` already had to shell out to raw `curl` to work around this exact `vja` limitation).
- **Impact:** Every morning your ready-to-send cards show up in `"Maybe?"` while `"To-Do"` sits empty, making the board look broken.
- **Fix:** Place every newly created task into its intended Kanban bucket via `PUT /api/v2/projects/13/views/60/buckets/{bucket_id}/tasks` (`{"task_id": <id>}`), or bypass `vja` with a tiny stdlib Vikunja v2 REST client.

### P1-4. `fizzy-ui` Sort Order Inverts Your Graded Exposure Ladder (Hardest Card Appears First)
- **Evidence:**
  - `fizzy-ui` sorts tasks inside each column by `is_favorite DESC, updated DESC` (`index-BZzQDrez.js @ 656877`).
  - `outreach_vja.py push` iterates `tracker.json` forward (`D-001` Slot 1 → `D-002` Slot 2 → `D-003` Slot 3). Because `D-003` is created last, it gets the newest `updated` timestamp and sorts to **position #1 (top of column)**, pushing Slot 1 (easy warm-up) to the bottom!
- **Impact:** You see the highest-threat / stretch card first every morning, defeating the anti-panic exposure ladder.
- **Fix:** Push fresh cards in **reverse slot order** (`Slot 3` → `Slot 2` → `Slot 1` with a 1s gap or explicit `is_favorite: true` on Slot 1) so **Slot 1 (Easy Warm-Up)** always renders at the very top.

### P1-5. No Clean 1-Click "Skip" or "Replied" Action (Clicking Done on a Bad Card Corrupts the Tracker)
- **Evidence:**
  - `outreach_vja.py sync` checks `"skip" in labels or title.startswith("SKIP")`. However, the `skip` label **does not exist on Vikunja** (only 6 labels exist: `lane:reloc`, `lane:bangalore`, `tier:sniper`, `tier:sharp`, `outreach`, `weekly`), and editing titles or creating tags in the UI is high-friction.
  - Meanwhile `fizzy-ui` already has first-class support for a **`"Not Now"`** column (`/not now/i.test(e.title)`), and dragging a card there is 1 gesture.
  - Worse: if you click **Done** to dismiss a bad card, `outreach_vja.py sync` interprets `done=true` as **Sent**, inflates your streak, and schedules Day +4 / Day +10 follow-ups.
  - There is also **no way to mark a Reply in Vikunja** — if someone replies and you don't SSH to VPS to run `outreach.py reply D-xxx`, the VPS will still push awkward `[FU1]` "quick bump in case this got buried" cards.
- **Impact:** High friction to reject bad cards; risk of automated follow-up reminders on active conversations.
- **Fix:** Configure Project `#13` (`Morning Plate`, Kanban view `#60`) with **5 purpose-built buckets** that match `fizzy-ui` natively:
  1. **`Today`** (default bucket — fresh Slot 1–3 cards)
  2. **`Follow-Up`** (`[FU1]` / `[FU2]` bumps due today)
  3. **`Replied`** (drag here when a human replies → `sync` marks `status = "replied"`, stops automated bumps!)
  4. **`Not Now`** (drag here to skip any card → `sync` marks `status = "skipped"`, zero follow-ups, works with `fizzy-ui`'s built-in Tidy button!)
  5. **`Done`** (`done_bucket_id` — click Done or drag here → `sync` marks `sent` / `followup1_sent` / `followup2_sent`)

### P1-6. Card Descriptions Contain Raw Terminal Boilerplate & Lack 1-Tap Copy in `fizzy-ui`
- **Evidence:**
  - Live descriptions on `#388–#398` start with duplicate `### [ ] D-001 — ...` headings and end with `- **After sending:** \`python3 scripts/outreach.py sent D-001\`` and `*Once you log 1–3 sends, close this file.*` — clutter that makes zero sense on a phone/browser card.
  - `CardDialog-B3NlOphq.js` renders full Markdown (`remark` + clickable `target="_blank"` links + `<pre>` code blocks) AND natively turns `- [ ]` lines into **interactive checklist steps** (`Id = /^\s*[-*+]\s*\[( |x|X)\]/`), yet `outreach_vja.py` sends zero `- [ ]` steps.
  - `CardDialog-B3NlOphq.js` has **`clipboard_copy: False`** — there is **no Copy button** on `<pre>` code blocks, forcing manual text selection on phone/desktop to copy each LinkedIn note or email.
- **Impact:** Extra friction on every single send (especially on phone, where selecting inside a `<pre>` scroll box is annoying).
- **Fix:**
  1. Strip duplicate headings, `---`, CLI commands, and plate footers in `outreach_vja.py`; push clean card bodies with clickable links at top, clean fenced copy blocks (`LinkedIn Connect Note` + `After-Accept DM` or `Direct Email`), and 2 native `- [ ]` steps (`- [ ] Sent Touch 1`, `- [ ] Filled 2-min form (after reply)`).
  2. Add a small **Copy** button to `<pre>` code blocks in `fizzy-ui`'s `CardDialog` (`wd.pre` component).

### P1-7. Zombie Pipeline (`lenny-jobs-daily.sh`) Still Floods `#8 Applications` With Broken Cards
- **Evidence:**
  - `/home/marv/logs/lenny-jobs.log` shows `lenny-jobs-daily.sh` ran **today (`2026-12-28T03:11 UTC`)**, failed (`rc=1` on stale `lenny` cookies), and pushed 2 `freehire` cards into Project `#8` (`Applications`, now **267 tasks**):
    - `#394`: `Employment — Data Engineer Snowflake - Qatar` (`Fit 5/10`, `Apply: ` **empty**)
    - `#395`: `emdad by elm — Full Stack Developer` (`Saudi Arabia`, `Fit 5/10`, `Apply: ` **empty**)
  - Neither `marv`'s crontab nor `marv`'s systemd user timers listed it directly — check `sudo crontab -l` or Beast/another host triggering it (or anacron/user cron on another host) to confirm where `03:10 UTC` is scheduled. *(Verified it is NOT in `marv`'s user crontab or `marv`'s systemd user timers!)*
- **Impact:** Project `#8` silently grows every day with irrelevant 5/10 Gulf portal jobs missing Apply URLs, creating visual bloat right next to `Morning Plate`.
- **Fix:** Disable `lenny-jobs-daily.sh` (or archive Project `#8` once no longer needed) so `todo.m4marvin.com` stays clean and focused on `Morning Plate`.

---

### P2-8. `vja` Is a Leaky Middleman With a Headless Auth Hang Trap & Fragile Title-Regex Tracking
- **Evidence:**
  - **Headless 401 hang trap (`vja/adapter/apiclient.py:41–56`):** If `token.json`'s JWT expires and `refresh_access_token()` fails, `vja` calls `client.authenticate(force_login=True)` which prompts interactively on stdin — hanging headless `outreach-daily.service` until timeout.
  - **No `vikunja_task_id` stored in `tracker.json`:** `outreach_vja.py` matches tasks strictly by `[D-xxx]` regex in the title. Editing a title breaks sync and triggers duplicate cards on the next `push`.
  - **Timezone drift on `--due today`:** `vja/parse.py:13` hardcodes `DEFAULT_DATE_HOUR = 8` in VPS local time (`UTC`), so `--due today` becomes `08:00 UTC` = `13:30 IST`.
  - **Split tooling:** `lenny_kanban.py` already mixes `vja` + raw `curl` because `vja` cannot assign buckets, and `outreach_vja.py` spawns 5–10 `vja` subprocesses per run.
  - **Redundant label color/visibility:** `outreach` and `weekly` labels have empty `hex_color: ""`.
- **Fix:**
  1. Mint a non-expiring **Vikunja Personal API Token** (stored at `~/.config/vikunja/api_token`, `chmod 600`) — never expires, never prompts interactively.
  2. Replace `vja` subprocess calls in `scripts/outreach_vja.py` with a single ~100-line Python 3 stdlib HTTP client talking directly to `http://127.0.0.1:8014/api/v2` (on VPS, skipping Cloudflare completely — zero CF 1010 blocks, <5 ms latency!) or `https://todo.m4marvin.com/api/v2` (remote fallback).
  3. Store `vikunja_task_id` (and `vikunja_fu1_task_id` / `vikunja_fu2_task_id`) inside `07_Outreach/tracker.json` so sync & dedupe work by integer ID even if titles are edited.

### P2-9. Project `#13` (`Morning Plate`) Has Default Generic Views Instead of Outreach Kanban First
- **Evidence:**
  - Project `#13` has `List (pos 100)` first and `Kanban (pos 400)` last, with generic `To-Do / Doing / Done` buckets — unlike Project `#8` which has `Kanban (pos 0)` first.
  - Also `fizzy-ui` (`CardDialog`) doesn't render `priority` (`priority_ui: False`), so `--priority 3` vs `--priority 4` passed by `outreach_vja.py` is invisible in the UI; visual distinction should come from **Bucket** (`Today` vs `Follow-Up`) + **Colored Labels** (`outreach` blue, `followup` orange, `weekly` gray).

---

## Target Clean Communication Architecture

```
VPS outreach_daily.sh
  1. Direct HTTP -> http://127.0.0.1:8014/api/v2 (scoped API token, zero vja, zero CF)
  2. SYNC by vikunja_task_id + Kanban bucket membership:
       - Done bucket OR done=true       -> sent / followup1_sent / followup2_sent
       - Not Now bucket OR skip label   -> skipped (no streak, no followups)
       - Replied bucket                 -> replied (stops automated followups!)
  3. Backlog cap: NEEDED = max(0, 3 - pending)
  4. Fetch + OpenCode draft + outreach_gate.py check-plate (hard gate)
  5. PUSH in reverse slot order (Slot 3 -> 2 -> 1) so Slot 1 sits on TOP:
       - POST /projects/13/tasks (clean fizzy-ui body + native `- [ ]` steps, no CLI noise)
       - PUT  /projects/13/views/60/buckets/<Today|Follow-Up>/tasks (never bucket_id=0!)
       - Save vikunja_task_id into 07_Outreach/tracker.json

Browser / Phone (todo.m4marvin.com / fizzy-ui)
  - PATCH /api/v2/tasks/{id} (application/merge-patch+json) -> zero data wipe!
  - 1-tap Copy button on <pre> code blocks
  - 1-click actions: [Done] = Sent | Drag to [Not Now] = Skip | Drag to [Replied] = Pause bumps
```

---

## Prioritized Fix Roadmap (Ready for Next Session / Agent)

| Phase | Target | Concrete Changes | Risk if Skipped |
|---|---|---|---|
| **Phase A (Immediate — 10 min)** | `fizzy-ui` + VPS `docker-compose.yml` | (1) Fix `updateTask` in `fizzy-ui` source to `PATCH /tasks/${id}` with `Content-Type: application/merge-patch+json` and rebuild/deploy; (2) Add 1-tap Copy button to `wd.pre` in `CardDialog`; (3) Set `VIKUNJA_SERVICE_ENABLEREGISTRATION=false` and recreate `vikunja` container. | **Every browser click on Done/Star/Drag keeps wiping card descriptions.** Public signup stays open. |
| **Phase B (Core — 30 min)** | `scripts/outreach_vja.py` + Project `#13` buckets | (1) Create `Today`, `Follow-Up`, `Replied`, `Not Now`, `Done` buckets on `#13` view `60` and move Kanban to `position: 0`; (2) Mint scoped Vikunja API token; (3) Replace `vja` CLI calls with direct `/api/v2` client (preferring `http://127.0.0.1:8014/api/v2` on VPS), store `vikunja_task_id` in `tracker.json`, place cards into buckets, push in reverse order (`Slot 3→2→1`), strip CLI boilerplate, add `- [ ]` steps, and sync `Not Now` → `skipped` + `Replied` → `replied`. | Cards keep landing in `"Maybe?"`, hardest card stays on top, skipping stays clunky, and `vja` can hang on JWT expiry. |
| **Phase C (Cleanup — 5 min)** | VPS cron / `#8 Applications` | Locate what invokes `/home/marv/bin/lenny-jobs-daily.sh` at `03:10 UTC` (check `root` crontab or MacBook/Beast SSH cron) and disable it so `#8` stops accumulating 5/10 blank-URL portal cards. | Project `#8` keeps growing past 267 noisy cards every morning. |
