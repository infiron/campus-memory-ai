"""Run the local Campus Memory demo in Chromium against an isolated seeded DB."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:18765"
RAW = "【合成演示】离散数学复习时，我用蓝色卡片整理归纳证明的步骤。"
TERM = "2027冬"


def exercise(browser):
    ctx = browser.new_context(reduced_motion="reduce")
    page = ctx.new_page()
    page.set_default_timeout(6000)
    failures = []
    page.on("pageerror", lambda e: failures.append(str(e)))
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(URL, wait_until="domcontentloaded")

    def nav(view):
        page.locator(f'#main-nav [data-view="{view}"]').click()

    def login(username):
        if page.locator("#logout-button").is_visible():
            page.locator("#logout-button").click()
        page.locator("#login-open").click()
        page.locator("#login-username").fill(username)
        page.locator("#login-password").fill("demo123!")
        page.locator("#login-form button[type=submit]").click()
        expect(page.locator("#login-dialog")).to_be_hidden()

    login("contributor_demo")
    nav("submit")
    course_id = page.locator('#submit-form select option').filter(has_text="离散数学").get_attribute("value")
    page.locator('#submit-form [name="course_id"]').select_option(course_id)
    page.locator('#submit-form [name="term"]').fill(TERM)
    page.locator('#submit-form [name="raw_text"]').fill(RAW)
    with page.expect_response(lambda r: r.url.endswith("/api/experiences") and r.request.method == "POST") as request:
        page.locator('#submit-form button[type="submit"]').click()
    new_exp = request.value.json()["experience"]["id"]

    def current_record():
        return page.locator("#page-content article").filter(has_text=RAW)

    nav("mine")
    expect(current_record().get_by_text("草稿", exact=True)).to_be_visible()
    expect(current_record().get_by_text("保存草稿 · 进行中", exact=True)).to_be_visible()
    current_record().locator("[data-edit-exp]").click()
    page.locator('[name="publication_authorized"]').check()
    page.locator('#draft-edit-form button[type=submit]').click()
    expect(page.locator("#toast")).to_contain_text("已送审")
    nav("mine")
    expect(current_record().get_by_text("待审核", exact=True)).to_be_visible()

    login("reviewer_demo")
    nav("review")
    card = page.locator(f'.review-card[data-review-id="{new_exp}"]')
    card.locator(".review-reason").fill("请补充具体步骤")
    card.locator('[data-review-action="return"]').click()
    expect(card).to_have_count(0)
    login("contributor_demo")
    nav("mine")
    expect(current_record().get_by_text("退回修改", exact=True)).to_be_visible()
    expect(current_record()).to_contain_text("请补充具体步骤")
    current_record().locator("[data-edit-exp]").click()
    page.locator('[name="publication_authorized"]').check()
    page.locator('#draft-edit-form button[type=submit]').click()
    expect(page.locator("#toast")).to_contain_text("已送审")

    login("reviewer_demo")
    nav("review")
    card.locator(".review-claim").fill("离散数学归纳证明复习")
    with page.expect_response(lambda r: r.url.endswith(f"/{new_exp}/review") and r.request.method == "POST") as decision:
        card.locator('[data-review-action="approve"]').click()
    source_id = decision.value.json()["experience"]["source_id"]
    expect(card).to_have_count(0)

    login("contributor_demo")
    nav("mine")
    expect(current_record().locator(".experience-progress-stage.is-complete")).to_have_count(3)
    def search_demo():
        nav("search")
        page.locator("#search-course").select_option(course_id)
        page.locator("#search-query").fill("蓝色卡片")
        page.locator('#search-form button[type=submit]').click()

    search_demo()
    expect(page.locator("#search-term option").filter(has_text=TERM)).to_have_count(1)
    expect(page.get_by_text(RAW, exact=True)).to_be_visible()
    page.locator(f'[data-source-details="{source_id}"]').click()
    expect(page.locator("#detail-dialog")).to_be_visible()
    expect(page.locator("#detail-dialog")).to_contain_text(RAW)
    page.locator("#detail-dialog").get_by_role("button", name="关闭", exact=True).click()
    nav("qa")
    page.locator("#qa-course").select_option(course_id)
    page.locator("#qa-term").select_option(TERM)
    page.locator("#qa-question").fill("用蓝色卡片整理归纳证明的步骤怎么复习？")
    page.locator('#qa-form button[type=submit]').click()
    citation = page.locator(".citation-item").filter(has=page.locator(f'[data-cite-detail="{source_id}"]'))
    citation.locator("[data-report-citation]").click()
    expect(page.locator('#feedback-form [name="target_id"]')).to_have_value(str(source_id))
    page.locator('#feedback-form [name="description"]').fill("演示反馈：请确认此引用的适用学期。")
    page.locator('#feedback-form button[type=submit]').click()
    expect(page.get_by_text("演示反馈：请确认此引用的适用学期。", exact=False)).to_be_visible()
    login("reviewer_demo")
    nav("review")
    page.get_by_role("button", name="已发布管理", exact=True).click()
    card.locator(".review-reason").fill("演示下架：资料需复核")
    card.locator('[data-review-action="unpublish"]').click()
    expect(card).to_have_count(0)
    login("contributor_demo")
    nav("mine")
    expect(current_record().get_by_text("已下架", exact=True)).to_be_visible()
    expect(current_record()).to_contain_text("演示下架：资料需复核")
    search_demo()
    expect(page.locator("#search-results")).to_contain_text("没有找到匹配资料")
    expect(page.locator("#search-term option").filter(has_text=TERM)).to_have_count(0)
    expect(page.locator("#search-results").get_by_text(RAW, exact=True)).to_have_count(0)

    nav("submit")
    page.locator('#submit-form select[name=course_id]').select_option(course_id)
    page.locator('#submit-form [name="term"]').fill(TERM)
    page.locator('#submit-form [name="raw_text"]').fill("【合成演示】这个案例用于测试拒绝状态和原因展示。")
    with page.expect_response(lambda r: r.url.endswith("/api/experiences") and r.request.method == "POST") as request:
        page.locator('#submit-form button[type="submit"]').click()
    reject_id = request.value.json()["experience"]["id"]
    page.locator('[name="publication_authorized"]').check()
    page.locator('#draft-edit-form button[type=submit]').click()
    expect(page.locator("#toast")).to_contain_text("已送审")
    login("reviewer_demo")
    nav("review")
    page.get_by_role("button", name="待审核", exact=True).click()
    reject = page.locator(f'.review-card[data-review-id="{reject_id}"]')
    reject.locator(".review-reason").fill("演示拒绝")
    reject.locator('[data-review-action="reject"]').click()
    expect(reject).to_have_count(0)
    login("contributor_demo")
    nav("mine")
    expect(page.get_by_text("已拒绝", exact=True)).to_be_visible()
    assert not failures, failures
    ctx.close()


def main():
    with tempfile.TemporaryDirectory(prefix="campus-demo-") as temp:
        env = os.environ | {"DATABASE_URL": "sqlite:///" + (Path(temp) / "demo.db").as_posix(),
                            "APP_ENV": "local-demo", "SEED_DEMO_DATA": "true", "LLM_PROVIDER": "none",
                            "QA_EMBEDDING_MODEL": "", "EMBEDDING_PROVIDER": "none"}
        server_code = """
import sys
from threading import Thread

import uvicorn

server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=18765, log_level="warning"))

def shutdown_on_input():
    sys.stdin.readline()
    server.should_exit = True

Thread(target=shutdown_on_input, daemon=True).start()
server.run()
"""
        with subprocess.Popen([sys.executable, "-c", server_code], cwd=ROOT / "backend",
                              env=env, stdin=subprocess.PIPE, text=True) as server:
            try:
                for _ in range(100):
                    try:
                        with urlopen(URL + "/api/health", timeout=1) as reply:
                            assert reply.status == 200
                        break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("Local demo server did not start.")
                        time.sleep(.1)
                else:
                    raise RuntimeError("Local demo server is not ready.")
                with sync_playwright() as playwright:
                    executable_path = os.getenv("CHROMIUM_EXECUTABLE")
                    browser = playwright.chromium.launch(executable_path=executable_path)
                    try:
                        exercise(browser)
                    finally:
                        browser.close()
            finally:
                try:
                    server.communicate(input="\n", timeout=10)
                except subprocess.TimeoutExpired:
                    server.terminate()
                    raise
    print("PASS: Chromium demo, six review states, dynamic semester filters, citation feedback, and withdrawal.")


if __name__ == "__main__":
    main()
