#!/usr/bin/env python3
"""Live headless Chromium E2E checks for the todo Blood-Web frontend (M4).

Runs against the real compiled ./bin/todo serve binary and real web/dist assets.
Desktop viewport: 1440x900. Mobile viewport: 390x844.
"""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

try:
    from playwright.sync_api import sync_playwright
except ModuleNotFoundError:
    if os.environ.get("TODO_E2E_PY_REEXEC") != "1":
        os.environ["TODO_E2E_PY_REEXEC"] = "1"
        os.execvp(
            "uv",
            [
                "uv",
                "run",
                "--offline",
                "--with",
                "playwright",
                "python3",
                os.path.abspath(__file__),
                *sys.argv[1:],
            ],
        )
    raise

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "todo"
DB = ROOT / ".tmp" / "e2e_browser.db"
TMP = ROOT / ".tmp"
WEB_DIST = ROOT / "web" / "dist"
HOST = "127.0.0.1"
PORT = 18180
BASE = f"http://{HOST}:{PORT}"

SLOT1_NOTE = "Hi Priya, saw you moved to Mollie. I build Rust deploy tools and wanted to ask about your backend team's work."
SLOT2_NOTE = "Hi Lotte, saw your note about Adyen's payments platform. I work on Rust backend tooling and would like to compare notes."
SLOT3_NOTE = "Hi Tom, saw your move to Booking. I build Rust systems and would like to ask about your infrastructure team."
SLOT1_TITLE = "Mollie — Senior Backend Engineer"
SLOT2_TITLE = "Adyen — Backend Engineer"
SLOT3_TITLE = "Booking — Systems Engineer"
SLOT1_DUE_EXPR = "2026-12-31"


def clean_env(tok=None):
    env = os.environ.copy()
    for key in (
        "TODO_TOKEN",
        "TODO_TOKEN_FILE",
        "TODO_API_URL",
        "TODO_TRANSPORT",
        "TODO_DB",
        "TODO_RUN_ID",
    ):
        env.pop(key, None)
    env["TODO_API_URL"] = ""
    if tok:
        env["TODO_TOKEN"] = tok
    return env


def cli(args, tok=None, expect=0):
    p = subprocess.run(
        [str(BIN), *args, "--db", str(DB), "--json"],
        cwd=str(ROOT),
        env=clean_env(tok),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if p.returncode != expect:
        raise AssertionError(
            f"cli failed rc={p.returncode} expect={expect} args={args}\nout={p.stdout[:2000]}\nerr={p.stderr[:1000]}"
        )
    try:
        return json.loads(p.stdout)
    except Exception as exc:
        raise AssertionError(f"cli non-json args={args} rc={p.returncode} out={p.stdout[:2000]} err={p.stderr[:1000]}") from exc


def upsert_card(tok, board, key, title, body, column, meta=None, due=None, rank=None, steps=()):
    args = ["card", "upsert", board, key, "--title", title, "--body", body, "--column", column]
    if meta is not None:
        args += ["--meta", json.dumps(meta, ensure_ascii=False)]
    if due:
        args += ["--due", due]
    if rank is not None:
        args += ["--rank", str(rank)]
    for step in steps:
        args += ["--step", step]
    return cli(args, tok=tok)


def seed_database():
    TMP.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(str(DB) + suffix)
        except FileNotFoundError:
            pass

    human = cli(["token", "create", "marvin-web", "--actor", "human", "--caps", "read,write,move,claim,comment,delete,admin"])
    htok = human["token"]
    assert human["actor_id"] == "human:marvin", human

    agent = cli(
        [
            "token", "create", "opencode", "--actor", "agent",
            "--boards", "morning-plate,dev",
            "--caps", "read,write,move,claim,comment",
            "--max-writes-per-min", "300",
        ],
        tok=htok,
    )
    atok = agent["token"]
    assert agent["actor_id"] == "agent:opencode", agent

    cli(
        [
            "board", "ensure", "morning-plate", "--title", "Morning Plate",
            "--policy", "outreach", "--wip-limit", "3",
            "--human-only-col", "done", "--human-only-col", "replied",
            "--col", "today:Today:active:default",
            "--col", "follow-up:Follow-Up:waiting",
            "--col", "replied:Replied:replied",
            "--col", "not-now:Not Now:parked",
            "--col", "done:Done:done",
        ],
        tok=htok,
    )
    cli(
        [
            "board", "ensure", "dev", "--title", "Dev", "--policy", "default",
            "--col", "backlog:Backlog:active:default",
            "--col", "doing:Doing:in_progress",
            "--col", "needs-human:Needs Human:waiting_human",
            "--col", "not-now:Not Now:parked",
            "--col", "done:Done:done",
        ],
        tok=htok,
    )

    meta1 = {
        "company": "Mollie",
        "role": "Senior Backend Engineer",
        "contact_name": "Priya Sharma",
        "contact_url": "https://www.linkedin.com/in/priya-sharma",
        "contact_email": "",
        "size_band": "midsize",
        "employees": 200,
        "channel": "eu_direct",
        "region": "EU",
        "job_url": "https://jobs.example.com/mollie/senior-backend-engineer",
        "proof_url": "https://example.com/proof/mollie-slot-1",
    }
    meta2 = {
        "company": "Adyen",
        "role": "Backend Engineer",
        "contact_name": "Lotte van Dijk",
        "contact_url": "https://www.linkedin.com/in/lotte-van-dijk",
        "contact_email": "",
        "size_band": "midsize",
        "employees": 200,
        "channel": "eu_direct",
        "region": "EU",
    }
    meta3 = {
        "company": "Booking",
        "role": "Systems Engineer",
        "contact_name": "Tom de Vries",
        "contact_url": "https://www.linkedin.com/in/tom-de-vries",
        "contact_email": "",
        "size_band": "midsize",
        "employees": 200,
        "channel": "eu_direct",
        "region": "EU",
    }

    slot1_body = f"#### LinkedIn Connect Note\n```text\n{SLOT1_NOTE}\n```\n"
    slot2_body = f"#### LinkedIn Connect Note\n```text\n{SLOT2_NOTE}\n```\n"
    slot3_body = f"#### LinkedIn Connect Note\n```text\n{SLOT3_NOTE}\n```\n"

    r1 = upsert_card(atok, "morning-plate", "D-001", SLOT1_TITLE, slot1_body, "today", meta=meta1, due=SLOT1_DUE_EXPR, rank=100, steps=("Sent Touch 1", "Sent Touch 2"))
    r2 = upsert_card(atok, "morning-plate", "D-002", SLOT2_TITLE, slot2_body, "today", meta=meta2, rank=200, steps=("Sent Touch 1", "Sent Touch 2"))
    r3 = upsert_card(atok, "morning-plate", "D-003", SLOT3_TITLE, slot3_body, "today", meta=meta3, rank=300, steps=("Sent Touch 1", "Sent Touch 2"))
    slot1 = r1["card"]["card"]
    assert slot1["title"] == SLOT1_TITLE
    assert slot1["due_at"], slot1
    assert len(slot1["steps"]) == 2, slot1["steps"]
    assert slot1["rank"] == 100.0, slot1["rank"]
    assert r2["card"]["card"]["rank"] == 200.0
    assert r3["card"]["card"]["rank"] == 300.0
    slot1_id = slot1["id"]
    slot2_id = r2["card"]["card"]["id"]

    # Dev: handoff card by agent:opencode.
    cut = upsert_card(atok, "dev", "CUT-1", "Cutover plan", "Review the cutover checklist.", "doing")
    cut_card = cut["card"]["card"]
    cli(
        [
            "card", "handoff", str(cut_card["id"]),
            "--expect-version", str(cut_card["version"]),
            "--ask", "Approve cutover window?",
            "--kind", "decision",
            "--options", "Tonight 22:00|Tomorrow 09:00",
            "--artifact", "docs/cutover.md",
        ],
        tok=atok,
    )

    # Dev: card actively claimed by agent:opencode.
    active = upsert_card(atok, "dev", "CLM-1", "Active agent work", "Agent is working on this now.", "doing")
    cli(["claim", str(active["card"]["card"]["id"]), "--ttl", "600"], tok=atok)

    # Dev: blocked card via card_deps.
    blocked = upsert_card(atok, "dev", "BLK-1", "Blocked migration", "Waiting on prerequisite.", "backlog")
    blocker = upsert_card(atok, "dev", "BLK-2", "Prereq migration", "Finish this first.", "backlog")
    cli(["card", "dep", str(blocked["card"]["card"]["id"]), "--blocked-by", str(blocker["card"]["card"]["id"])], tok=atok)


    return {
        "htok": htok,
        "atok": atok,
        "slot1": slot1,
        "slot1_id": slot1_id,
        "slot2_id": slot2_id,
    }


def start_server():
    TMP.mkdir(parents=True, exist_ok=True)
    log_path = TMP / "e2e_browser_server.log"
    logf = open(log_path, "w")
    srv = subprocess.Popen(
        [str(BIN), "serve", "--listen", f"{HOST}:{PORT}", "--db", str(DB), "--web-dir", "web/dist"],
        cwd=str(ROOT),
        stdout=logf,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.time() + 12
    while time.time() < deadline:
        if srv.poll() is not None:
            logf.close()
            raise AssertionError(f"server exited early rc={srv.returncode}: {log_path.read_text(errors='replace')}")
        try:
            with socket.create_connection((HOST, PORT), timeout=0.25):
                return srv, logf, log_path
        except OSError:
            time.sleep(0.1)
    srv.kill()
    logf.close()
    raise AssertionError(f"server did not become ready: {log_path.read_text(errors='replace')}")


def find_chromium():
    candidates = [
        "/usr/sbin/chromium",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    cache = Path.home() / ".cache" / "ms-playwright"
    for pat in ("chromium-*/chrome-linux64/chrome", "chromium-*/chrome-linux/chrome", "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"):
        found = sorted(cache.glob(pat))
        if found:
            return str(found[-1])
    raise RuntimeError("No real Chromium binary found (refusing to silently skip)")


def attach_errors(page, bucket, label):
    def on_console(msg):
        if msg.type == "error":
            loc = msg.location or {}
            bucket["console"].append({"page": label, "text": msg.text, "url": loc.get("url", "")})

    def on_pageerror(err):
        bucket["pageerror"].append({"page": label, "text": str(err)})

    def on_response(resp):
        if resp.status >= 400:
            bucket["bad_responses"].append(
                {
                    "page": label,
                    "status": resp.status,
                    "method": resp.request.method,
                    "url": resp.url,
                }
            )

    def on_requestfailed(req):
        bucket["requestfailed"].append(
            {"page": label, "method": req.method, "url": req.url, "failure": req.failure}
        )

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)
    page.on("requestfailed", on_requestfailed)


def is_expected_bad_response(rec):
    path = urlparse(rec["url"]).path
    if rec["method"] == "GET" and path == "/api/auth/me" and rec["status"] == 401:
        return True
    if rec["method"] == "POST" and path == "/api/auth/session" and rec["status"] == 403:
        return True
    return False


def is_expected_console_error(rec):
    text = rec["text"]
    # Chromium logs failed HTTP resource fetches to the console. Only the initial
    # unauthenticated /api/auth/me 401 and the intentional agent-token login 403
    # are expected; every other console error (including CSP) must be zero.
    if text == "Failed to load resource: the server responded with a status of 401 (Unauthorized)":
        return True
    if text == "Failed to load resource: the server responded with a status of 403 (Forbidden)":
        return True
    return False


def is_csp_error(rec):
    t = rec["text"]
    return "Content Security Policy" in t or "CSP" in t or "violates the following" in t


def rail_button(dialog, label):
    if label == "Close":
        return dialog.locator(".dialog__close").first
    return dialog.locator(".dialog__footer button").filter(has_text=re.compile("^" + re.escape(label))).first


def assert_no_horizontal_overflow(page, label=""):
    overflow = page.evaluate(
        """() => ({
            doc: document.documentElement.scrollWidth,
            body: document.body.scrollWidth,
            inner: window.innerWidth,
        })"""
    )
    assert overflow["doc"] <= overflow["inner"] + 1, (label, overflow)
    assert overflow["body"] <= overflow["inner"] + 1, (label, overflow)


def assert_signout_fits(page, viewport_height, label=""):
    btn = page.locator('.sidebar button[aria-label="Sign out"]').first
    btn.wait_for(state="visible")
    box = btn.bounding_box()
    assert box is not None, (label, "Sign out has no box")
    assert box["x"] >= 0 and box["x"] + box["width"] <= 1440, (label, box)
    assert box["y"] >= 0, (label, box)
    assert box["y"] + box["height"] <= viewport_height, (label, box)


def drag_card_to(page, source_card, target_col, tx, ty, steps=12):
    source_card.scroll_into_view_if_needed()
    handle = source_card.locator(".card__title").first
    sbox = handle.bounding_box()
    assert sbox is not None, "source card title missing"
    sx = sbox["x"] + sbox["width"] / 2.0
    sy = sbox["y"] + sbox["height"] / 2.0
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.wait_for_timeout(150)
    page.mouse.move(tx, ty, steps=steps)
    page.wait_for_timeout(120)


def api_get(page, path):
    return page.evaluate(
        """async (path) => {
            const r = await fetch(path, { credentials: 'same-origin' });
            const text = await r.text();
            let body = null;
            try { body = JSON.parse(text); } catch (e) {}
            return { status: r.status, body, text };
        }""",
        path,
    )


def wait_card_column(page, card_id, column_slug, timeout=10):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        res = api_get(page, f"/api/cards/{card_id}")
        last = res
        if res["status"] == 200 and res["body"] and res["body"].get("column_slug") == column_slug:
            return res["body"]
        time.sleep(0.15)
    raise AssertionError(f"card {card_id} did not reach column {column_slug!r}; last={last}")



def main():
    TMP.mkdir(parents=True, exist_ok=True)
    assert BIN.exists(), f"missing binary {BIN}; build bin/todo first"
    assert (WEB_DIST / "index.html").exists(), f"missing {WEB_DIST / 'index.html'}; run ./scripts/build-web.sh"

    seed = seed_database()
    htok = seed["htok"]
    atok = seed["atok"]
    slot1_id = seed["slot1_id"]

    srv, logf, log_path = start_server()
    errors = {"console": [], "pageerror": [], "bad_responses": [], "requestfailed": []}
    screenshots = []
    try:
        chromium = find_chromium()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                executable_path=chromium,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                device_scale_factor=1,
                color_scheme="dark",
            )
            page = context.new_page()
            attach_errors(page, errors, "desktop")
            page.set_default_timeout(15000)

            # ── Login: agent token rejected, human token unlocks ─────────────
            page.goto(BASE + "/", wait_until="networkidle")
            page.locator(".lock").wait_for(state="visible")
            page.locator(".lock input[name=token]").fill(atok)
            page.locator(".lock").get_by_role("button", name="Unlock").click()
            page.locator(".lock .error").wait_for(state="visible")
            assert "agent" in page.locator(".lock .error").inner_text().lower()
            page.locator(".lock input[name=token]").fill(htok)
            page.locator(".lock").get_by_role("button", name="Unlock").click()
            page.locator(".shell").wait_for(state="visible")
            page.get_by_role("heading", name="Inbox").wait_for(state="visible")
            page.wait_for_function("() => document.documentElement.getAttribute('data-theme') === 'dark'")
            time.sleep(0.3)

            # ── Sidebar fits cleanly inside 1440x900, zero overflow clipping ─
            assert_signout_fits(page, 900, "f3-dark")
            sb = page.locator(".sidebar").bounding_box()
            assert sb is not None and sb["x"] >= 0 and sb["y"] >= 0, sb
            assert sb["x"] + sb["width"] <= 1440.5 and sb["y"] + sb["height"] <= 900.5, sb
            assert_no_horizontal_overflow(page, "f3-inbox")
            shot = TMP / "f3_desktop_dark_inbox.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))

            # ── Board dark: header single row, card height, tile isolation ───
            page.locator(".sidebar").locator("button.nav__link", has_text="Morning Plate").click()
            page.locator(".kanban-scroll .column").first.wait_for(state="visible")
            page.wait_for_function("() => document.querySelectorAll('.kanban-scroll .column .card').length >= 3")
            topbar_box = page.locator(".board-topbar").bounding_box()
            assert topbar_box is not None and topbar_box["height"] <= 72, topbar_box
            cards = page.locator(".kanban-scroll .card")
            assert cards.count() >= 3, cards.count()
            f4_today_col = page.locator(".kanban-scroll .column").filter(
                has=page.locator(".column__title", has_text="Today")
            ).first
            f4_head_box = f4_today_col.locator(".column__head").bounding_box()
            assert f4_head_box is not None and f4_head_box["height"] <= 56, ("column header stacked", f4_head_box)
            f4_add_bg = f4_today_col.locator(".column__addcard").evaluate(
                "el => getComputedStyle(el).backgroundColor"
            )
            assert f4_add_bg != "rgb(239, 239, 239)", ("column add card default button", f4_add_bg)
            for ci in range(cards.count()):
                cbox = cards.nth(ci).bounding_box()
                assert cbox is not None and cbox["height"] <= 125, ("card too tall", ci, cbox)
            assert_no_horizontal_overflow(page, "f3-dark-board")
            shot = TMP / "f3_desktop_dark_board.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))

            # Star toggle isolation (no dialog opens).
            today_col = page.locator(".kanban-scroll .column").filter(
                has=page.locator(".column__title", has_text="Today")
            ).first
            star_card = today_col.locator(".card").filter(has_text="D-002").first
            star_btn = star_card.locator(".card__iconbtn--star")
            star_before = star_btn.get_attribute("class") or ""
            with page.expect_response(
                lambda r: r.request.method == "PATCH" and "/api/cards/" in r.url
            ) as ri:
                star_btn.click()
            assert ri.value.status == 200, ri.value.status
            page.wait_for_function(
                """(want) => {
                    const card = [...document.querySelectorAll('.kanban-scroll .card')].find(c => c.textContent.includes('D-002'));
                    return card && (card.querySelector('.card__iconbtn--star').className.includes('is-on') === want);
                }""",
                arg=("is-on" not in star_before),
            )
            assert page.locator(".dialog").count() == 0, "star opened dialog"
            star_btn = today_col.locator(".card").filter(has_text="D-002").first.locator(".card__iconbtn--star")
            with page.expect_response(
                lambda r: r.request.method == "PATCH" and "/api/cards/" in r.url
            ) as ri:
                star_btn.click()
            assert ri.value.status == 200, ri.value.status
            page.wait_for_function(
                """(want) => {
                    const card = [...document.querySelectorAll('.kanban-scroll .card')].find(c => c.textContent.includes('D-002'));
                    return card && (card.querySelector('.card__iconbtn--star').className.includes('is-on') === want);
                }""",
                arg=("is-on" in star_before),
            )
            assert page.locator(".dialog").count() == 0, "unstar opened dialog"

            # Done toggle isolation + toast (then Undo restores card).
            done_card = today_col.locator(".card").filter(has_text="D-003").first
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/move" in r.url
            ) as ri:
                done_card.locator(".card__iconbtn--done").click()
            assert ri.value.status in (200, 201), ri.value.status
            assert page.locator(".dialog").count() == 0, "done opened dialog"
            toast = page.locator(".toast")
            toast.wait_for(state="visible")
            assert "Moved to Done" in toast.inner_text(), toast.inner_text()
            tstyle = toast.evaluate(
                """el => { const s = getComputedStyle(el); const r = el.getBoundingClientRect();
                    return { bottom: r.bottom, winH: window.innerHeight, radius: s.borderRadius, bg: s.backgroundColor }; }"""
            )
            assert tstyle["winH"] - tstyle["bottom"] >= 55, tstyle
            assert tstyle["radius"] == "10px", tstyle
            undo_btn = toast.get_by_role("button", name="Undo", exact=True)
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/move" in r.url
            ) as ri:
                undo_btn.click()
            assert ri.value.status in (200, 201), ri.value.status
            page.wait_for_function(
                """() => [...document.querySelectorAll('.kanban-scroll .column')].some(col => (col.querySelector('.column__title')?.textContent || '').trim() === 'Today' && [...col.querySelectorAll('.card')].some(c => c.textContent.includes('D-003')))"""
            )

            # ── Pointer drag: cross-column on Dev ────────────────────────────
            page.locator(".sidebar").locator("button.nav__link", has_text=re.compile(r"^Dev")).first.click()
            page.get_by_role("heading", name="Dev").wait_for(state="visible")
            page.locator(".kanban-scroll .column").first.wait_for(state="visible")
            page.wait_for_function("() => document.querySelectorAll('.kanban-scroll .column .card').length >= 4")
            backlog_col = page.locator(".kanban-scroll .column").filter(
                has=page.locator(".column__title", has_text="Backlog")
            ).first
            doing_col = page.locator(".kanban-scroll .column").filter(
                has=page.locator(".column__title", has_text="Doing")
            ).first
            source = backlog_col.locator(".card").filter(has_text="BLK-1").first
            source_id = int((source.get_attribute("id") or "card-0").split("-")[-1])
            tbox = doing_col.bounding_box()
            assert tbox is not None, "Doing column box missing"
            tx = tbox["x"] + tbox["width"] / 2.0
            ty = tbox["y"] + tbox["height"] * 0.55
            drag_card_to(page, source, doing_col, tx, ty, steps=14)
            page.locator(".card--drag-ghost").first.wait_for(state="visible")
            assert page.locator(".card--dragging-origin").count() >= 1
            assert page.locator(".column--drop-target").count() >= 1
            shot = TMP / "f3_desktop_dragging.png"
            page.screenshot(path=str(shot), full_page=True)
            screenshots.append(str(shot))
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/move" in r.url
            ) as ri:
                page.mouse.up()
            assert ri.value.status in (200, 201), ri.value.status
            assert page.locator(".dialog").count() == 0, "drag opened dialog"
            page.wait_for_function(
                """() => {
                    const col = [...document.querySelectorAll('.kanban-scroll .column')].find(c => (c.querySelector('.column__title')?.textContent || '').trim() === 'Doing');
                    return col && [...col.querySelectorAll('.card')].some(c => c.textContent.includes('BLK-1'));
                }"""
            )
            wait_card_column(page, source_id, "doing")
            page.reload(wait_until="networkidle")
            page.locator(".shell").wait_for(state="visible")
            page.get_by_role("heading", name="Dev").wait_for(state="visible")
            page.locator(".kanban-scroll .column").first.wait_for(state="visible")
            page.wait_for_function(
                """() => {
                    const col = [...document.querySelectorAll('.kanban-scroll .column')].find(c => (c.querySelector('.column__title')?.textContent || '').trim() === 'Doing');
                    return col && [...col.querySelectorAll('.card')].some(c => c.textContent.includes('BLK-1'));
                }"""
            )

            # ── Intra-column reorder on Morning Plate Today, persist reload ──
            page.locator(".sidebar").locator("button.nav__link", has_text="Morning Plate").click()
            page.locator(".kanban-scroll .column").first.wait_for(state="visible")
            page.wait_for_function("() => document.querySelectorAll('.kanban-scroll .column .card').length >= 3")
            today_col = page.locator(".kanban-scroll .column").filter(
                has=page.locator(".column__title", has_text="Today")
            ).first
            today_cards = today_col.locator(".card")
            assert today_cards.count() >= 3, today_cards.count()
            ids_before = [today_cards.nth(i).get_attribute("id") for i in range(today_cards.count())]
            last_box = today_cards.nth(today_cards.count() - 1).bounding_box()
            assert last_box is not None
            rx = last_box["x"] + last_box["width"] / 2.0
            ry = last_box["y"] + last_box["height"] - 3
            drag_card_to(page, today_cards.nth(0), today_col, rx, ry, steps=12)
            page.locator(".card--drag-ghost").first.wait_for(state="visible")
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/move" in r.url
            ) as ri:
                page.mouse.up()
            assert ri.value.status in (200, 201), ri.value.status
            expected_order = ids_before[1:] + ids_before[:1]
            order_js = """(expected) => {
                const col = [...document.querySelectorAll('.kanban-scroll .column')].find(c => (c.querySelector('.column__title')?.textContent || '').trim() === 'Today');
                if (!col) return false;
                const ids = [...col.querySelectorAll('.card')].map(c => c.id);
                return JSON.stringify(ids) === JSON.stringify(expected);
            }"""
            page.wait_for_function(order_js, arg=expected_order)
            page.reload(wait_until="networkidle")
            page.locator(".shell").wait_for(state="visible")
            page.get_by_role("heading", name="Morning Plate").wait_for(state="visible")
            page.locator(".kanban-scroll .column").first.wait_for(state="visible")
            page.wait_for_function(order_js, arg=expected_order)

            # ── Board List view screenshot ───────────────────────────────────
            page.get_by_role("button", name="List", exact=True).click()
            page.locator(".list-wrap").wait_for(state="visible")
            assert page.locator(".list-row").count() >= 3
            f4_row_bg = page.locator(".list-row__title").first.evaluate(
                "el => getComputedStyle(el).backgroundColor"
            )
            assert f4_row_bg == "rgba(0, 0, 0, 0)", ("list row title unstyled button", f4_row_bg)
            shot = TMP / "f3_desktop_dark_list.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))
            page.get_by_role("button", name="Board", exact=True).click()
            page.locator(".kanban-scroll").wait_for(state="visible")

            # ── Card dialog invariants + Move-to-column + Escape ─────────────
            page.locator(".kanban-scroll .card").filter(has_text="D-001").first.locator(".card__title").click()
            dialog = page.locator(".dialog")
            dialog.wait_for(state="visible")
            dialog.locator(".dialog__title", has_text=SLOT1_TITLE).wait_for(state="visible")
            assert dialog.locator(".dialog__header").evaluate("el => el.parentElement.className").find("dialog__body") >= 0
            assert dialog.locator(".dialog__header").evaluate("el => getComputedStyle(el).borderBottomWidth") == "0px"
            bar_h = dialog.locator(".dialog__accent-bar").evaluate("el => parseFloat(getComputedStyle(el).height)")
            assert abs(bar_h - 6.0) < 0.6, bar_h
            close_box = dialog.locator(".dialog__close").bounding_box()
            assert close_box is not None and abs(close_box["width"] - 36) < 1 and abs(close_box["height"] - 36) < 1, close_box
            assert dialog.locator(".dialog__close").evaluate("el => getComputedStyle(el).position") == "absolute"
            title_style = dialog.locator(".dialog__title").evaluate(
                "el => { const s = getComputedStyle(el); return { fs: s.fontSize, fw: s.fontWeight }; }"
            )
            assert title_style["fs"] == "24px" and title_style["fw"] in ("800", "700"), title_style
            desc_frame = dialog.locator(".description-frame")
            assert desc_frame.count() == 1
            df_style = desc_frame.evaluate(
                "el => { const s = getComputedStyle(el); return { r: s.borderRadius, b: s.borderTopWidth, bg: s.backgroundColor }; }"
            )
            assert df_style["r"] == "14px" and df_style["b"] == "1px", df_style
            move_rows = dialog.locator(".dialog__move-row")
            assert move_rows.count() >= 2, move_rows.count()
            for mi in range(move_rows.count()):
                mb = move_rows.nth(mi).bounding_box()
                assert mb is not None and mb["height"] >= 43.5, mb
            assert dialog.locator(".dialog__move-row.is-current").count() == 1
            # Composer posts a comment, then the bubble renders with Fizzy radius.
            cta = dialog.locator(".comment__textarea")
            cta.wait_for(state="visible")
            cta.fill("F3 comment check")
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/comments" in r.url
            ) as ri:
                dialog.locator(".comment-composer").get_by_role("button", name="Add comment", exact=True).click()
            assert ri.value.status in (200, 201), ri.value.status
            page.wait_for_function(
                "() => [...document.querySelectorAll('.dialog .comment__body')].some(el => el.textContent.includes('F3 comment check'))"
            )
            assert dialog.locator(".comment__bubble").count() >= 1
            bubble_radius = dialog.locator(".comment__bubble").first.evaluate("el => getComputedStyle(el).borderTopLeftRadius")
            assert bubble_radius == "4px", bubble_radius
            footer_btn = dialog.locator(".dialog__footer .abtn").first
            fb_box = footer_btn.bounding_box()
            assert fb_box is not None and fb_box["height"] >= 43.5, fb_box
            assert dialog.locator(".dialog__footer").evaluate("el => getComputedStyle(el).display") != "none"
            assert_no_horizontal_overflow(page, "f3-dialog")
            dialog.locator(".dialog__body").evaluate("el => { el.scrollTop = 0; }")
            page.wait_for_timeout(80)
            shot = TMP / "f3_desktop_dark_dialog.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))

            # Move-to-column click -> Doing, verify API, then back Today.
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/move" in r.url
            ) as ri:
                dialog.locator(".dialog__move-row").filter(has_text="Follow-Up").click()
            assert ri.value.status in (200, 201), ri.value.status
            wait_card_column(page, slot1_id, "follow-up")
            with page.expect_response(
                lambda r: r.request.method == "POST" and "/move" in r.url
            ) as ri:
                dialog.locator(".dialog__move-row").filter(has_text="Today").click()
            assert ri.value.status in (200, 201), ri.value.status
            wait_card_column(page, slot1_id, "today")
            page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
            page.keyboard.press("Escape")
            dialog.wait_for(state="hidden")

            # ── Add-card modal + Search palette ─────────────────────────────
            page.locator(".board-newbtn").click()
            modal = page.locator(".modal")
            modal.wait_for(state="visible")
            mbox = modal.bounding_box()
            assert mbox is not None and mbox["width"] <= 448.5, mbox
            mstyle = modal.evaluate(
                "el => { const s = getComputedStyle(el); return { pad: s.paddingTop, r: s.borderRadius }; }"
            )
            assert mstyle["pad"] == "24px" and mstyle["r"] == "14px", mstyle
            mclose = modal.locator(".modal__close").bounding_box()
            assert mclose is not None and abs(mclose["width"] - 36) < 1 and abs(mclose["height"] - 36) < 1, mclose
            shot = TMP / "f3_desktop_dark_newcard.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))
            modal.locator(".modal__close").click()
            modal.wait_for(state="hidden")

            page.keyboard.press("Control+k")
            cmdk = page.locator(".cmdk")
            cmdk.wait_for(state="visible")
            cbox = cmdk.bounding_box()
            assert cbox is not None and cbox["width"] <= 576.5, cbox
            irow_h = cmdk.locator(".cmdk__inputrow").evaluate("el => el.getBoundingClientRect().height")
            assert abs(irow_h - 48) < 1, irow_h
            assert cmdk.locator(".cmdk__footer").count() == 1
            assert "esc close" in cmdk.locator(".cmdk__footer").inner_text()
            shot = TMP / "f3_desktop_dark_search.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))
            page.keyboard.press("Escape")
            cmdk.wait_for(state="hidden")

            # ── Light theme board screenshot ─────────────────────────────────
            page.locator(".sidebar").get_by_role("button", name="Light", exact=True).click()
            page.wait_for_function("() => document.documentElement.getAttribute('data-theme') === 'light'")
            page.wait_for_function("() => window.localStorage.getItem('theme') === 'light'")
            page.wait_for_timeout(150)
            assert_no_horizontal_overflow(page, "f3-light-board")
            shot = TMP / "f3_desktop_light_board.png"
            page.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))
            page.locator(".sidebar").get_by_role("button", name="Dark", exact=True).click()
            page.wait_for_function("() => document.documentElement.getAttribute('data-theme') === 'dark'")

            # ── Mobile 390x844: header + switcher, board, fullscreen dialog ──
            cookies = context.cookies(BASE)
            mctx = browser.new_context(
                viewport={"width": 390, "height": 844},
                device_scale_factor=1,
                color_scheme="dark",
                is_mobile=True,
                has_touch=True,
            )
            mctx.add_cookies(cookies)
            mpage = mctx.new_page()
            attach_errors(mpage, errors, "mobile")
            mpage.set_default_timeout(15000)
            mpage.goto(BASE + "/", wait_until="networkidle")
            mpage.locator(".shell").wait_for(state="visible")
            mpage.get_by_role("heading", name="Inbox").wait_for(state="visible")
            mhead = mpage.locator(".mobile-head")
            mhead.wait_for(state="visible")
            mhb = mhead.bounding_box()
            assert mhb is not None and mhb["y"] <= 2 and mhb["width"] >= 389, mhb
            assert mpage.locator(".switcher__btn").is_visible()
            assert mpage.locator(".switcher__btn").get_attribute("aria-expanded") == "false"
            mpage.locator(".switcher__btn").click()
            mpage.locator(".switcher__menu").wait_for(state="visible")
            assert mpage.locator(".switcher__btn").get_attribute("aria-expanded") == "true"
            mpage.locator(".switcher__item", has_text="Morning Plate").click()
            mpage.locator(".kanban-scroll .column").first.wait_for(state="visible")
            mpage.wait_for_function("() => document.querySelectorAll('.kanban-scroll .column').length === 5")
            mpage.wait_for_function("() => document.querySelectorAll('.kanban-scroll .column .card').length >= 3")
            m_ov = mpage.evaluate(
                "() => ({ doc: document.documentElement.scrollWidth, body: document.body.scrollWidth, inner: window.innerWidth })"
            )
            assert m_ov["doc"] <= m_ov["inner"] + 1 and m_ov["body"] <= m_ov["inner"] + 1, m_ov
            shot = TMP / "f3_mobile_board.png"
            mpage.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))

            mpage.locator(".kanban-scroll .card").filter(has_text="D-001").first.locator(".card__title").click()
            mdialog = mpage.locator(".dialog")
            mdialog.wait_for(state="visible")
            mdialog.locator(".dialog__title", has_text=SLOT1_TITLE).wait_for(state="visible")
            mpage.wait_for_timeout(200)
            dbox = mdialog.bounding_box()
            assert dbox is not None, "mobile dialog box missing"
            assert abs(dbox["x"]) < 1 and abs(dbox["y"]) < 1, dbox
            assert abs(dbox["width"] - 390) < 1.5 and abs(dbox["height"] - 844) < 1.5, dbox
            dstyle = mdialog.evaluate(
                "el => { const s = getComputedStyle(el); return { r: s.borderRadius, b: s.borderTopWidth }; }"
            )
            assert dstyle["r"] == "0px" and dstyle["b"] == "0px", dstyle
            assert mdialog.locator(".dialog__footer").evaluate("el => getComputedStyle(el).display") == "none"
            mfoot_display = mdialog.locator(".dialog__mfooter").evaluate("el => getComputedStyle(el).display")
            assert mfoot_display == "grid", mfoot_display
            assert mdialog.locator(".dialog__mfooter .mfoot-btn").count() == 4
            assert_no_horizontal_overflow(mpage, "f3-mobile-dialog")
            shot = TMP / "f3_mobile_dialog.png"
            mpage.screenshot(path=str(shot), full_page=False)
            screenshots.append(str(shot))

            browser.close()
    finally:
        srv.send_signal(signal.SIGTERM)
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()
        logf.close()

    # ── Zero unexpected console/page/network/CSP errors ──────────────────
    csp_errors = [r for r in errors["console"] if is_csp_error(r)]
    unexpected_console = [r for r in errors["console"] if not is_expected_console_error(r) and not is_csp_error(r)]
    unexpected_bad = [r for r in errors["bad_responses"] if not is_expected_bad_response(r)]
    unexpected_failed = [r for r in errors["requestfailed"] if "ERR_ABORTED" not in (r.get("failure") or "")]

    print("E2E screenshots:")
    for s in screenshots:
        print(" ", s)
    print("E2E server log:", log_path)
    print("Expected auth challenge console lines:", len([r for r in errors["console"] if is_expected_console_error(r)]))
    print("Expected auth challenge responses:", len([r for r in errors["bad_responses"] if is_expected_bad_response(r)]))

    failures = []
    if errors["pageerror"]:
        failures.append(f"pageerrors: {errors['pageerror']}")
    if csp_errors:
        failures.append(f"CSP violations: {csp_errors}")
    if unexpected_console:
        failures.append(f"console errors: {unexpected_console}")
    if unexpected_bad:
        failures.append(f"unexpected >=400 responses: {unexpected_bad}")
    if unexpected_failed:
        failures.append(f"unexpected failed requests: {unexpected_failed}")
    if failures:
        raise AssertionError("; ".join(failures))

    print("ALL F3 E2E BROWSER CHECKS PASSED (desktop 1440x900 + mobile 390x844, zero CSP/JS/unexpected network errors)")


if __name__ == "__main__":
    main()
