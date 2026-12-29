# Blood-Web Design System & UI Polish Architecture (`todo-web` v2)

> **Goal:** Elevate `todo-web` from a working functional MVP into a craft-grade, single-user + multi-agent workspace built on a **proper layered Design System** (`packages/web/ds.blood` + strict `@layer` CSS tokens) and all 25 core UX/design-engineering principles.  
> **Grounded in:** Live gap audit vs `/home/marvin/codes/fizzy-ui/web/src/`, verified `anomalyco/blood-web@3f1b2592` APIs, and Emil Kowalski design engineering craft rules.

---

## 1. Design System Architecture (`packages/web/ds.blood` + `styles.css`)

### 1.1 Strict CSS Layer Cascade
`@layer reset, tokens, primitives, layout, components, utilities;`

1. **8pt Spacing Scale (`tokens`):** `--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-5: 20px`, `--space-6: 24px`, `--space-8: 32px`, `--space-10: 40px`, `--space-12: 48px`.
2. **Real WCAG AA/AAA Dual Theme (`dark` default + `:root[data-theme="light"]`):**
   - **Dark:** `--surface-0: #09090B`, `--surface-1: #111114`, `--surface-2: #17171C`, `--surface-3: #202028`, `--border-subtle: #262630`, `--border-strong: #383846`, `--ink-1: #F4F4F6` (17:1), `--ink-2: #B8B8C4` (9.2:1), `--ink-muted: #9898A8` (6.1:1 — passes WCAG AA/AAA even at 12px!).
   - **Light:** `--surface-0: #F8F8FA`, `--surface-1: #FFFFFF`, `--surface-2: #F1F1F5`, `--surface-3: #E6E6EE`, `--border-subtle: #DFDFE8`, `--border-strong: #C2C2D0`, `--ink-1: #111114` (18:1), `--ink-2: #42424E` (9.0:1), `--ink-muted: #5A5A6A` (6.2:1).
   - **Semantic Tones (`>= 4.5:1` in both themes):** `--accent`, `--ok`, `--warn`/`--gold`, `--danger`, Catppuccin pigments, golden-ticket gradient (`--gold-grad`).
3. **Typography, Measures & Optical Alignment:**
   - Scale: `12px`, `13px`, `14px`, `16px`, `20px`, `24px`; `font-variant-numeric: tabular-nums` on all counts, timers, char counts, and dates.
   - Measures: `--measure-prose: 68ch`, `--measure-cockpit: 960px`.
   - Optical alignment: flex-centered inline items, baseline-matched `<kbd>` badges.
4. **Fitts's Law Hit Targets:** `--tap-min: 36px` desktop, `--tap-min: 44px` on mobile/coarse pointers.
5. **Emil Kowalski Motion System:**
   - `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`, `--ease-in-out: cubic-bezier(0.77, 0, 0.175, 1)`, `--dur-press: 120ms`, `--dur-fast: 160ms`, `--dur-modal: 200ms`.
   - Explicit transition properties ONLY (never `transition: all`).
   - Pressable `:active { transform: scale(0.97); }`.
   - `@starting-style` enter states (`scale(0.96)` + `opacity: 0` on dialogs/modals; `translateY(100%)` on toasts — never `scale(0)`).
   - **0ms animation** on keyboard-initiated Command Palette (`Cmd/Ctrl+K`) and shortcut triggers.
   - Hover effects gated inside `@media (hover: hover) and (pointer: fine)`.
   - `@media (prefers-reduced-motion: reduce)` strips transform/translate motion while keeping subtle opacity/color cues.

### 1.2 Typed Blood UI Primitives (`packages/web/ds.blood`)
- `ds_btn(variant: BtnVariant, size: BtnSize, label, kbd, msg, mut v)` (`Primary | Secondary | Ghost | Success | Danger`, `Sm | Md`)
- `ds_badge(tone: Tone, text, mut v)` (`Neutral | Accent | Ok | Warn | Danger | Gold | Agent`)
- `ds_pill(label, active: bool, count: Option<u64>, msg, mut v)`
- `ds_kbd(key: str, mut v)` (auto-hidden on coarse/mobile touch devices)
- `ds_progress(done: u64, total: u64, warn_at_cap: bool, mut v)` (diegetic step & WIP progress meter)
- `ds_empty_state(title, guidance, action_label, action_kbd, action_msg, mut v)` (empty states that teach)
- `ds_skeleton_inbox` / `ds_skeleton_board` / `ds_skeleton_dialog` (expectation-setting shimmer loaders)
- `ds_section_head(title, count, subtitle, mut v)` (visual hierarchy + proximity grouping)
- `ds_toast(toast, mut v)` (supports 1-click **Undo** action button)

### 1.3 Pure Human Date/Time Module (`packages/web/time_fmt.blood`)
- Relative time (`"just now"`, `"4m ago"`, `"2h ago"`, `"3d ago"`) using `s.now_ms`.
- Due-date semantics (`"Overdue 2d"` Danger, `"Due today"` Warn, `"Due tomorrow"` Accent, `"Dec 31"` Neutral).
- Live agent lease countdown (`"9m 42s left"`, `"<1m left"`).

---

## 2. Principle-to-Feature Mapping (All 25 UX Principles Covered)

| Principle | Concrete Implementation in `todo-web` |
|---|---|
| **Visual hierarchy & Scan patterns (F/Z)** | `960px` Inbox cockpit (`Needs You` → `Morning Plate` → `Activity`), 2-zone Board header, F-pattern card tiles, clear `ds_section_head` typography. |
| **Progressive disclosure & Hick's law** | Calm card tiles hide 4-button clutter until hover/focus (desktop) or CardDialog (mobile); secondary board filters grouped cleanly; collapsed `Not Now`/`Done` narrow vertical rail (`48px` with rotated title + count). |
| **One primary action** | One filled primary CTA per surface (`Unlock`, `Approve`, `Copy Note` → `Done`, `+ New Card`, Dialog primary action). |
| **Information scent & Recognition over recall** | Human dates (`Due tomorrow`), relative times (`4m ago`), `3/3 WIP` badge, Morning Plate inline 2-line connect-note preview + char count, visual color-preserving Tag chips, Due presets (`Today`, `Tomorrow`, `+4d`, `Clear`), `?` Shortcuts modal, `Cmd/Ctrl+K` Command Palette. |
| **Fitts's law & Optical alignment** | `36px` desktop / `44px` mobile hit targets, full-card click target, baseline-aligned icons/badges/tabular numbers. |
| **Doherty threshold + Optimistic UI + Perceived performance** | Instant optimistic local state updates on `StepToggle`, `Star`, `Done`/`Not Now`/`Replied`/`Move`, `Approve`, and `Delete` (rollback on server error/409); expectation-setting skeleton loaders instead of `"Loading..."` flashes. |
| **Undo over confirmation & Error prevention** | Immediate optimistic soft-delete + 6s Toast with 1-click **`Undo`** (plus Undo toast on `Done`/`Not Now`/`Replied`); inline validation & sensible defaults (`New Card` default column, `New Board` policy, `Assignee` toggle). |
| **Diegetic UI** | Golden-ticket card gradient + dialog top bar when starred; pulsing status dot + live ticking countdown on active agent claims (`1-click Release`); diegetic WIP fill bar (`3/3`) & step progress bar; `Copy · 110c` → `Copied ✓` button morph. |
| **Deep linking & Live Sync** | `push_state` / `popstate` / `location` (`/inbox`, `/boards/<slug>`, `/cards/<id>`) + `set_title`; auto-refresh on `subscribe("visibility")` + 15s re-armed `timeout` (paused while editing/modal open). |
| **1-Human + N-Agents Completeness** | Dependencies add/remove UI (`POST /api/cards/{id}/deps`), `Assignee` segmented toggle (`Any | Human | Agent`), inline column quick-add, `↑`/`↓` card rank reordering, `Cmd/Ctrl+Enter` edit save, `focus_sel` focus management. |

---

## 3. Phased Polish & Adversarial Review Waves (P1 → P4)

| Wave | Scope | Adversarial Gate |
|---|---|---|
| **P1 — Design System Foundation** | `packages/web/ds.blood`, `packages/web/time_fmt.blood`, layered WCAG dual-theme `packages/web/styles.css` (8pt scale, Emil Kowalski motion, reduced motion, skeletons, vertical collapsed rail, golden gradient, custom scrollbars) + unit tests. | `p1-adv-review`: contrast audit, CSS layer/motion compliance (zero `transition: all`, zero `scale(0)`, `hover: hover` gating), `time_fmt` edge cases, `blood check/test/lint` + `build-web.sh`. |
| **P2 — Instant UX & Features Core** | `state.blood`, `api.blood`, `dto.blood`, `reduce.blood`: URL history (`location`/`push_state`/`popstate`/`set_title`), optimistic UI w/ rollback, Undo-over-confirmation Toast (`ToastAction` + deferred delete / reverse move), auto-refresh (`visibility` + 15s `timeout`), live claim countdown ticks, theme toggle (`data-theme` + `match_media`), `deps` add/remove, `assignee_kind` edit/create, inline column quick-add, `↑`/`↓` rank reorder, Morning Plate detail pre-fetch, Command Palette (`Cmd/Ctrl+K`), `?` Shortcuts modal, `focus_sel`, `Cmd/Ctrl+Enter` edit save + unit tests. | `p2-adv-review`: optimistic rollback correctness on 409/500, URL routing edge cases, no refresh race while typing/editing, `deps` & `assignee_kind` wire parity with `http_app.blood`, zero leaked timers. |
| **P3 — Design-System View Redesign** | Refactor `view_shell`, `view_inbox`, `view_board`, `view_dialog`, `view_modals` onto `ds.blood` primitives: progressive disclosure card tiles, collapsed vertical column rails, WIP meter, golden-ticket visuals, human dates/relative times, inline Morning Plate code preview + char count, visual color-preserving Tag chips, due presets, `deps` picker, `assignee_kind` toggle, teaching empty states, expectation-setting skeletons, Command Palette + `?` Shortcuts modals. | `p3-adv-review`: audit every single view against all 25 UX principles, button types, `SafeUrl`, zero `raw_trusted`, zero `<a href>` SPA anchors, mobile `44px` hit targets. |
| **P4 — Live Browser E2E (Dark + Light + Mobile) & Visual Sign-Off** | Expand `tests/e2e_browser.py` covering deep-link reload + Back/Forward, dark/light theme toggle, optimistic delete + Toast Undo, inline column quick-add, `Ctrl+K` palette, `?` shortcuts, due presets, color-preserving tags, `deps` add/remove, `assignee_kind`, Morning Plate inline preview, collapsed rail, release build + visual inspection of desktop dark, desktop light, dialog, palette, and mobile screenshots. | `p4-adv-review`: full from-scratch build/test/E2E gate + zero console/CSP errors + visual review. |
