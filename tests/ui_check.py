"""Browser-level checks (TEST 8 and UI parts of tests 1-7, 10) using Playwright + system Chrome.

Run:  python -m tests.ui_check [screenshot_dir]
Uses the fake AI/search services from tests/fake_services.py, never real credentials.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from tests import fake_services as fs  # noqa: E402

SHOTS = Path(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/shots")
SHOTS.mkdir(parents=True, exist_ok=True)
CHROME = "/usr/bin/google-chrome"
results: list[tuple[str, bool, str]] = []


def shot(page, name):
    page.wait_for_timeout(700)  # let entry animations finish so screenshots show the settled UI
    page.screenshot(path=str(SHOTS / name))


def check(name: str, ok: bool, detail: str = ""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""), flush=True)


def start_servers(live: bool):
    holder: dict = {}
    web = fs.ServerThread(fs.build_fake_web(holder)); holder["url"] = web.url; web.start()
    llm = fs.ServerThread(fs.build_fake_llm()).start()
    s = Settings(database_path=str(Path(tempfile.mkdtemp()) / "ui.db"), rate_limit_per_minute=0, research_allow_private_networks=True)
    if live:
        s.llm_provider, s.llm_api_key, s.llm_model, s.llm_base_url = "chat_completions", "k", "m", llm.url + "/v1"
        s.search_provider, s.search_api_key, s.search_base_url = "tavily", "test-search-key", web.url
    app = fs.ServerThread(create_app(s)).start()
    return app, [web, llm, app]


def new_page(browser, w, h, errors, bypass_csp=True):
    # Playwright's wait_for_function needs eval, which the app's strict CSP forbids, so the harness bypasses CSP;
    # a separate context below (bypass_csp=False) proves the real app produces zero CSP violations.
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, bypass_csp=bypass_csp)
    page = ctx.new_page()
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error",) else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e} @ {(e.stack or '')[:400]}"))
    return ctx, page


def ask(page, text, wait_feedback=True):
    before = page.locator(".feedback").count()
    page.fill("#input", text)
    page.keyboard.press("Enter")
    if wait_feedback:
        page.wait_for_function(f"document.querySelectorAll('.feedback').length > {before}", timeout=20000)
        page.wait_for_function("!document.querySelector('.cursor')", timeout=15000)


def main():
    app, servers = start_servers(live=True)
    base = app.url
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--no-sandbox", "--disable-gpu"])
        csp_errors: list[str] = []
        cctx, cpage = new_page(browser, 1100, 800, csp_errors, bypass_csp=False)
        cpage.goto(base)
        cpage.fill("#input", "Explain recursion in Python"); cpage.keyboard.press("Enter")
        expect(cpage.locator(".feedback").last).to_be_visible(timeout=15000)
        cpage.locator(".fb-btn.bad").click(); expect(cpage.locator(".improve-panel")).to_be_visible()
        cpage.goto(base + "/#/analytics"); expect(cpage.locator("canvas").first).to_be_visible(timeout=5000)
        cpage.goto(base + "/#/best"); cpage.wait_for_timeout(300)
        check("strict CSP: app works with zero violations/console errors", not csp_errors, " | ".join(csp_errors[:3]))
        cctx.close()
        # fresh server state for the main run
        for sv in servers: sv.stop()
        app, servers = start_servers(live=True)
        base = app.url
        ctx, page = new_page(browser, 1440, 900, errors)
        page.goto(base)
        expect(page.locator("#welcome h1")).to_have_text("Hello! How can I help you today?")
        check("welcome headline + subtitle", page.locator(".welcome-sub").inner_text() == "Ask anything. Explore ideas. Find better answers.")
        check("six suggested prompts", page.locator(".prompt-card").count() == 6)
        check("tagline-free brand name is Clarity", page.locator(".brand-name").inner_text() == "Clarity")
        check("dark theme default", page.evaluate("document.documentElement.dataset.theme") == "dark")
        check("no demo pill when AI is live", page.locator("#demo-pill").is_hidden())
        shot(page, "01-welcome-desktop.png")

        # TEST 1/2: normal + programming question; welcome disappears
        ask(page, "Explain recursion in Python")
        check("welcome hidden after first message", page.locator("#welcome").is_hidden())
        check("assistant answer rendered", "Here is a clear answer" in page.locator(".msg-ai .md").first.inner_text())
        check("code block with header + copy button", page.locator(".code-block .code-copy").count() >= 1 and page.locator(".code-block pre code.hljs").count() >= 1)
        check("syntax highlighting applied", page.locator(".code-block .hljs-keyword").count() > 0)
        check("feedback prompt text", page.locator(".feedback .q").first.inner_text() == "Was this answer helpful?")
        check("both feedback buttons present", page.locator(".fb-btn.good").count() == 1 and page.locator(".fb-btn.bad").count() == 1)
        check("follow-up chips shown", page.locator(".followup").count() == 2)
        check("conversation in sidebar", page.locator(".conv-item").count() == 1)
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        page.locator(".code-copy").first.click()
        check("copy code works", "def factorial" in page.evaluate("navigator.clipboard.readText()"))
        page.locator(".act", has_text="Copy answer").first.click()
        check("copy answer works", "Here is a clear answer" in page.evaluate("navigator.clipboard.readText()"))
        shot(page, "02-answer-desktop.png")

        # TEST 3: good feedback
        page.locator(".fb-btn.good").click()
        expect(page.locator(".fb-result.good")).to_contain_text("Thanks for your feedback! This answer has been saved to improve future responses.")
        check("good feedback thanks message", True)
        expect(page.locator("#best-count")).to_have_text("1")
        check("sidebar best-answers count = 1", True)
        check("saved section in sidebar", page.locator("#sec-saved").is_visible() and "recursion" in page.locator("#list-saved").inner_text().lower())

        # TEST 4: similar question uses saved example
        ask(page, "What is recursion?")
        check("learning badge on similar question", page.locator(".tag-learn").count() == 1 and "1 saved answer" in page.locator(".tag-learn").inner_text())
        check("answer generated freshly (not old text)", "what is recursion" in page.locator(".msg-ai .md").last.inner_text().lower())

        # TEST 5: bad feedback -> improved response
        page.locator(".fb-btn.bad").last.click()
        panel = page.locator(".improve-panel")
        expect(panel.locator("h4")).to_have_text("What could be improved?")
        reasons = [t.strip() for t in panel.locator(".reason").all_inner_texts()]
        check("all 7 improvement options", reasons == ["Incorrect information", "Explanation was unclear", "Not enough detail", "Missing code examples", "Did not answer my question", "Poor structure", "Other"], str(reasons))
        panel.locator(".reason", has_text="Missing code examples").click()
        panel.locator(".reason", has_text="Not enough detail").click()
        panel.locator("textarea").fill("Please include an iterative version")
        shot(page, "03-improve-panel.png")
        panel.locator(".btn-primary").click()
        expect(page.locator(".improved-title")).to_have_text("Improved Response", timeout=15000)
        page.wait_for_function("!document.querySelector('.cursor') && document.querySelectorAll('.improved-wrap .feedback').length > 0", timeout=15000)
        improved = page.locator(".improved-wrap").last
        check("improved response shown beneath original", "Improved answer" in improved.inner_text() and "iterative version" in improved.inner_text())
        check("improved response can be rated again", improved.locator(".fb-btn.good").count() == 1 and improved.locator(".fb-btn.bad").count() == 1)
        check("original shows feedback-saved note", page.locator(".fb-result.bad").count() >= 1)
        shot(page, "04-improved-desktop.png")
        improved.locator(".fb-btn.good").click()
        expect(improved.locator(".fb-result.good")).to_be_visible()
        expect(page.locator("#best-count")).to_have_text("2")
        check("improved answer saved after approval", True)

        # TEST 7: research with citations
        page.click("#research-btn")
        page.locator(".menu-item", has_text="Always research").click()
        check("research mode indicator active", page.locator("#research-btn").inner_text().strip() == "Research: On")
        page.fill("#input", "What is the latest news about the topic today?")
        page.keyboard.press("Enter")
        expect(page.locator(".progress.research").first).to_be_visible(timeout=10000)
        check("Research Mode indicator visible while researching", True)
        expect(page.locator(".panel summary", has_text="Verification")).to_be_visible(timeout=20000)
        check("sources panel with links", page.locator(".source-grid a.source").count() >= 3 and all(h.startswith("http") for h in page.locator(".source-grid a.source").evaluate_all("els => els.map(e => e.href)")))
        check("inline citation chips link to sources", page.locator("a.cite").count() >= 2 and page.locator("a.cite").first.get_attribute("href").startswith("http"))
        check("invalid citation [9] not rendered", "[9]" not in page.locator(".msg-ai .md").last.inner_text())
        check("research tag on answer", "Researched" in page.locator(".tag-research").last.inner_text())
        check("reliability labels", page.locator(".rel-high").count() >= 1 and page.locator(".rel-low").count() >= 1)
        page.locator(".panel summary", has_text="Verification").click()
        check("verification claims shown", page.locator(".verify-row").count() == 2 and "Single source" in page.locator(".msg-ai").last.inner_text())
        shot(page, "05-research-desktop.png")
        page.click("#research-btn"); page.locator(".menu-item", has_text="Auto").click()

        # Edit & regenerate (in a fresh conversation, so the first one keeps its saved answers linked)
        page.click("#new-chat")
        ask(page, "Tell me about volcanoes")
        page.locator(".msg-user").first.hover()
        page.locator(".msg-user").first.locator("button[aria-label='Edit and resend']").click()
        page.locator(".edit-box textarea").fill("Explain closures in JavaScript")
        page.locator(".edit-box .btn-primary").click()
        page.wait_for_function("document.querySelectorAll('.msg-user').length === 1 && !document.querySelector('.cursor')", timeout=15000)
        expect(page.locator(".feedback").last).to_be_visible(timeout=15000)
        check("edit & resend replaces thread", "closures" in page.locator(".msg-ai .md").first.inner_text().lower() and page.locator(".msg-user").count() == 1)
        old = page.locator(".msg-ai .md").first.inner_text()
        page.locator(".act", has_text="Regenerate").click()
        expect(page.locator(".feedback").last).to_be_visible(timeout=15000)
        check("regenerate works", page.locator(".msg-ai").count() == 1)

        # sidebar management
        page.fill("#conv-search", "closures")
        expect(page.locator("#list-results .conv-item")).to_have_count(1, timeout=5000)
        check("conversation search works", True)
        page.fill("#conv-search", "")
        page.locator(".conv-item").first.hover()
        page.locator(".conv-more").first.click()
        page.locator(".menu-item", has_text="Pin to top").click()
        expect(page.locator("#sec-pinned")).to_be_visible(timeout=5000)
        check("pin works", True)
        page.locator("#list-pinned .conv-more").first.click()
        page.locator(".menu-item", has_text="Rename").click()
        page.locator(".conv-rename").fill("Closures chat"); page.keyboard.press("Enter")
        expect(page.locator("#list-pinned .conv-title")).to_contain_text("Closures chat", timeout=5000)
        check("rename works", True)

        # TEST 6: refresh keeps everything
        url_before = page.url
        page.reload()
        expect(page.locator(".feedback").last).to_be_visible(timeout=10000)
        check("URL keeps conversation id after refresh", page.url == url_before and "#/c/" in page.url)
        check("history survives refresh", page.locator(".msg-ai").count() == 1 and "Closures chat" in page.locator("#list-pinned").inner_text())
        check("best answers survive refresh", page.locator("#best-count").inner_text() == "2")

        # Best answers page
        page.click("#nav-best")
        expect(page.locator(".ba-card")).to_have_count(2, timeout=5000)
        check("best answers page lists saved answers", True)
        check("stats shown", page.locator(".stat").count() >= 6)
        first = page.locator(".ba-card .score").first.inner_text()
        check("highest quality first", float(first) >= float(page.locator(".ba-card .score").last.inner_text()))
        shot(page, "06-best-desktop.png")
        page.fill(".toolbar input", "Explain")
        expect(page.locator(".ba-card")).to_have_count(1, timeout=5000)
        check("search saved answers", True)
        page.fill(".toolbar input", "")
        expect(page.locator(".ba-card")).to_have_count(2, timeout=5000)
        page.locator(".toolbar select").nth(0).select_option("Programming")
        expect(page.locator(".ba-card").first).to_be_visible(timeout=5000)
        check("category filter", page.locator(".ba-card").count() >= 1)
        page.locator(".toolbar select").nth(0).select_option("")
        page.locator(".ba-card .btn", has_text="View full answer").first.click()
        expect(page.locator(".modal .md")).to_be_visible()
        check("full answer modal", "original question" in page.locator(".modal").inner_text().lower())
        shot(page, "07-best-detail.png")
        page.keyboard.press("Escape")
        page.locator(".ba-card .btn", has_text="Open conversation").first.click()
        expect(page.locator(".msg-ai").first).to_be_visible(timeout=5000)
        check("open original conversation", "#/c/" in page.url)
        page.click("#nav-best")
        expect(page.locator(".ba-card")).to_have_count(2, timeout=5000)
        page.locator(".ba-card .btn", has_text="Remove").first.click()
        page.locator(".modal .btn-danger").click()
        expect(page.locator(".ba-card")).to_have_count(1, timeout=5000)
        check("remove saved answer", page.locator("#best-count").inner_text() == "1")

        # Analytics
        page.click("#nav-analytics")
        expect(page.locator("canvas").first).to_be_visible(timeout=5000)
        page.wait_for_timeout(800)
        check("analytics stats + charts", page.locator(".stat").count() >= 6 and page.locator("canvas").count() == 3)
        nums = page.locator("#view-analytics .stat .v").all_inner_texts()
        check("analytics numbers are real", nums[0] == "2" and nums[1] == "4", str(nums))
        shot(page, "08-analytics-desktop.png")

        # Theme + settings
        page.click("#theme-btn"); page.locator(".menu-item", has_text="Light").click()
        page.wait_for_timeout(400)
        check("light theme applies", page.evaluate("document.documentElement.dataset.theme") == "light")
        shot(page, "09-analytics-light.png")
        page.click("#nav-best"); shot(page, "10-best-light.png")
        page.click("#theme-btn"); page.locator(".menu-item", has_text="Dark").click()
        page.click("#settings-btn")
        expect(page.locator(".modal")).to_be_visible()
        shot(page, "11-settings.png")
        page.locator(".modal input[aria-label='Display name']").fill("Sam")
        page.locator(".modal .btn-primary").click()
        expect(page.locator("#profile-name")).to_have_text("Sam")
        check("settings save + profile name", page.locator("#avatar").inner_text() == "S")
        ctx.close()

        # TEST 8: mobile
        ctx, page = new_page(browser, 390, 844, errors)
        page.goto(base + "/#/")
        expect(page.locator("#welcome h1")).to_be_visible()
        check("mobile: sidebar hidden by default", page.locator("#sidebar").bounding_box()["x"] < -100)
        check("mobile: no horizontal overflow (welcome)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        shot(page, "12-welcome-mobile.png")
        page.click("#menu-btn")
        page.wait_for_timeout(500)
        check("mobile: sidebar opens", page.locator("#sidebar").bounding_box()["x"] >= 0)
        shot(page, "13-sidebar-mobile.png")
        page.locator(".conv-link").first.click()
        expect(page.locator(".msg-ai").first).to_be_visible(timeout=8000)
        page.wait_for_timeout(500)
        check("mobile: sidebar closes on navigation", page.locator("#sidebar").bounding_box()["x"] < -100)
        ask(page, "Explain recursion in Python")
        check("mobile: no horizontal overflow (chat)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        check("mobile: code block does not overflow", page.evaluate("[...document.querySelectorAll('.code-block')].every(b => b.getBoundingClientRect().right <= window.innerWidth + 1)"))
        shot(page, "14-chat-mobile.png")
        page.locator(".fb-btn.bad").last.click()
        shot(page, "15-improve-mobile.png")
        page.goto(base + "/#/best")
        expect(page.locator(".ba-card").first).to_be_visible(timeout=5000)
        check("mobile: no overflow (best answers)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        shot(page, "16-best-mobile.png")
        page.goto(base + "/#/analytics")
        expect(page.locator("canvas").first).to_be_visible(timeout=5000)
        page.wait_for_timeout(700)
        check("mobile: no overflow (analytics)", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        shot(page, "17-analytics-mobile.png")
        ctx.close()

        # Tablet
        ctx, page = new_page(browser, 820, 1100, errors)
        page.goto(base + "/#/")
        check("tablet: no overflow", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        shot(page, "18-welcome-tablet.png")
        ctx.close()

        # Demo mode (TEST 9 UI side) + API failure
        demo_app, demo_servers = start_servers(live=False)
        ctx, page = new_page(browser, 1280, 800, errors)
        page.goto(demo_app.url)
        expect(page.locator("#demo-pill")).to_be_visible()
        ask(page, "Tell me about Mars")
        check("demo mode clearly labelled in answer", "Demo mode" in page.locator(".msg-ai .md").first.inner_text())
        check("demo mode still offers feedback controls", page.locator(".fb-btn").count() == 2)
        page.click("#research-btn"); page.locator(".menu-item", has_text="Always research").click()
        expect(page.locator(".toast")).to_contain_text("not configured")
        check("toast explains research not configured", True)
        page.fill("#input", "What is the latest news today?"); page.keyboard.press("Enter")
        expect(page.locator(".notice").first).to_contain_text("not configured", timeout=10000)
        check("research-unavailable notice shown instead of faking research", page.locator(".source-grid").count() == 0)
        shot(page, "19-demo-mode.png")
        ctx.close()
        for sv in demo_servers: sv.stop()

        ctx, page = new_page(browser, 1280, 800, errors)
        page.goto(base)
        page.click("#new-chat")
        page.fill("#input", "hello [[HTTP500]]"); page.keyboard.press("Enter")
        expect(page.locator(".notice.error")).to_contain_text("temporarily unavailable", timeout=10000)
        check("API failure shows inline error with retry", page.locator(".notice.error .retry").count() == 1 and page.locator(".feedback").count() == 0)
        shot(page, "20-error.png")
        # stop button
        page.fill("#input", "tell me a long story [[SLOW]]"); page.keyboard.press("Enter")
        expect(page.locator("#send-btn.stop")).to_be_visible(timeout=5000)
        page.wait_for_timeout(600)
        page.click("#send-btn")
        page.wait_for_timeout(800)
        check("stop button halts generation", page.locator("#send-btn.stop").count() == 0 and "stopped" in page.locator(".msg-ai").last.inner_text().lower())
        ctx.close()
        browser.close()

    for sv in servers: sv.stop()
    real_errors = [e for e in errors if "Failed to load resource" not in e or "favicon" not in e]
    # The deliberate [[HTTP500]] request legitimately logs a failed resource only for non-SSE calls; none expected.
    check("no browser console/page errors", not real_errors, "\n".join(real_errors[:3]))
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} UI checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
