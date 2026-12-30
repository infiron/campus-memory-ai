"""Offline Chromium smoke for the contributor's file-to-draft workflow.

Optional dev dependencies: playwright, its Chromium browser, and Tesseract eng.
Run from repo root; --server-python may point to a separate backend virtualenv.
"""
import argparse
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def navigate_to(page, destination):
    nav = page.locator(f'#main-nav [data-view="{destination}"]')
    if page.viewport_size["width"] <= 850 and not page.locator(".app-shell").evaluate("el => el.classList.contains('mobile-nav-open')"):
        page.locator("#sidebar-toggle").click()
    elif not nav.is_visible():
        page.locator("#sidebar-toggle").click()
    nav.click()


def assert_draft_focus(page):
    expect(page.locator("#draft-editor-title")).to_be_focused()
    page.wait_for_function("""() => {
        const draft = document.querySelector("#draft-editor");
        const header = document.querySelector(".topbar");
        const top = draft.getBoundingClientRect().top;
        return window.scrollY > 0 && top >= header.getBoundingClientRect().bottom - 2 &&
            top < window.innerHeight * .4;
    }""")
    assert page.locator('#submit-form input[type="file"]').count() == 1
    assert page.locator('#draft-editor input[type="file"]').count() == 0
    gap = page.locator("#draft-edit-form").evaluate("""element => element.getBoundingClientRect().top -
        document.querySelector("#draft-editor [data-private-attachments]").getBoundingClientRect().bottom""")
    assert gap >= 24, gap
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), "Contributor layout overflow"


def exercise(browser, url, windows_ocr=False, mock_windows=False, attachments=False, fail_first_attachment=False,
             mobile=False, screenshot_dir=None, model_opt_in=False, public_attachments=False, public_originals=False):
    page = browser.new_page(viewport={"width": 390, "height": 844} if mobile else {"width": 1440, "height": 1000},
                            reduced_motion="reduce")
    page.on("dialog", lambda dialog: dialog.accept())
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    model_requests = []
    if model_opt_in:
        # Advertise a configured model only in the test UI. The server still has
        # no provider configured, and must return its real safe local fallback.
        def advertise_model(route):
            if route.request.method != "GET":
                route.continue_()
                return
            response = route.fetch()
            route.fulfill(response=response, json=response.json() | {"model_configured": True})
        page.route("**/api/experiences/file-import", advertise_model)
        def track_analysis(request):
            if request.method == "POST" and request.url.endswith("/analysis"):
                model_requests.append(request.post_data_json)
        page.on("request", track_analysis)

    page.goto(url)
    navigate_to(page, "submit")
    expect(page.locator("[data-experience-import]")).to_have_count(0)
    page.locator("#login-open").click()
    page.locator("#login-username").fill("contributor_demo")
    page.locator("#login-password").fill("demo123!")
    page.locator('#login-form button[type="submit"]').click()
    expect(page.locator("#login-dialog")).to_be_hidden()
    navigate_to(page, "submit")

    panel = page.locator("[data-experience-import]")
    expect(panel).to_be_visible()
    file_input = panel.locator('input[type="file"]')
    expect(file_input).to_be_enabled()
    assert file_input.count() == 1
    selector = panel.locator("#experience-ocr-language")
    status = panel.locator("[data-file-import-status]")
    preview = panel.locator("[data-file-import-preview]")
    raw = page.locator('#submit-form [name="raw_text"]')
    raw.fill("合成演示：这是已有的手写经验。")
    if screenshot_dir and not mobile:
        page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
        page.screenshot(path=str(screenshot_dir / "desktop-form.png"))

    file_input.set_input_files({"name": "incorrect.png", "mimeType": "image/png", "buffer": b"wrong"})
    if windows_ocr:
        expect(selector).to_be_visible()
        expect(selector).to_have_value("zh-Hans-CN")
        selector.select_option("en-US")
    else:
        expect(selector).to_be_hidden()
    panel.locator("[data-extract-file]").click()
    expect(status).to_contain_text("文件无法解析")
    expect(preview).to_be_hidden()
    expect(raw).to_have_value("合成演示：这是已有的手写经验。")
    panel.locator("[data-staged-files]").get_by_role("button", name="移除", exact=True).click()
    expect(panel.locator("[data-staged-files] .experience-file-row")).to_have_count(0)

    with Image.new("RGB", (1100, 250), "white") as image:
        ImageDraw.Draw(image).text((40, 65), "Synthetic course notes", fill="black",
                                  font=ImageFont.load_default(size=56))
        buf = io.BytesIO()
        image.save(buf, format="JPEG" if public_originals else "PNG")
    if mock_windows:
        def respond_with_mock_ocr(route):
            assert route.request.method == "POST"
            assert route.request.url.endswith("?ocr_language=en-US")
            assert route.request.post_data_buffer == buf.getvalue()
            route.fulfill(json={"text": "Synthetic course notes", "methods": ["ocr"],
                                "pages": 1, "warnings": [], "privacy_warnings": [],
                                "ocr_engine": "windows", "ocr_language": "en-US"})
        page.route("**/api/experiences/file-import?ocr_language=*", respond_with_mock_ocr)
    image_name = "notes.jpg" if public_originals else "notes.png"
    image_file = {"name": image_name, "mimeType": "image/jpeg" if public_originals else "image/png", "buffer": buf.getvalue()}
    if attachments:
        if model_opt_in:
            expect(panel.locator("[data-analysis-opt-in]")).to_be_enabled()
            panel.locator("[data-analysis-opt-in]").check()
        # Multi-file selection, then select one queued file for optional OCR.
        file_input.set_input_files([image_file, {"name": "补充.txt", "mimeType": "text/plain", "buffer": "原始审核补充说明".encode()}])
        expect(panel.locator("[data-staged-files] .experience-file-row")).to_have_count(2)
        panel.locator("[data-staged-files] .experience-file-row").filter(has_text=image_name).get_by_role("button", name="文字识别", exact=True).click()
    else:
        panel.locator('input[value="text"]').check()
        file_input.set_input_files(image_file)
    panel.locator("[data-extract-file]").click()
    expect(status).to_contain_text("OCR")
    expect(preview).to_be_visible()
    expect(preview.locator("textarea")).to_have_value("Synthetic course notes")
    if windows_ocr:
        expect(status).to_contain_text("Windows OCR")
        selector.select_option("zh-Hans-CN")
        expect(preview).to_be_hidden()
        selector.select_option("en-US")
        panel.locator("[data-extract-file]").click()
        expect(preview).to_be_visible()
        expect(preview.locator("textarea")).to_have_value("Synthetic course notes")
    expect(raw).to_have_value("合成演示：这是已有的手写经验。")
    preview.locator("textarea").fill("已核对：用例题复习课程知识。")
    # Do not lose the editable OCR preview if the user tries to save too early.
    page.locator('#submit-form [name="term"]').fill("2026秋")
    page.locator('#submit-form button[type="submit"]').click()
    expect(status).to_contain_text("识别结果尚未追加")
    expect(preview).to_be_visible()
    if screenshot_dir:
        panel.evaluate("(el) => el.scrollIntoView({block:'start',behavior:'instant'})")
        page.screenshot(path=str(screenshot_dir / ("mobile-upload.png" if mobile else "desktop-upload.png")))
    panel.locator("[data-apply-file]").click()
    expected = "合成演示：这是已有的手写经验。\n\n已核对：用例题复习课程知识。"
    expect(raw).to_have_value(expected)
    expect(preview).to_be_hidden()

    if attachments:
        # The second file was selected at the same time, with no OCR.
        expect(panel.locator("[data-staged-files] .experience-file-row")).to_have_count(2)
        expect(panel.locator("[data-staged-files]")).to_contain_text("补充.txt")
    else:
        expect(panel.locator("[data-staged-files] .experience-file-row")).to_have_count(0)

    if fail_first_attachment:
        def fail_once(route):
            if route.request.method == "POST":
                page.unroute("**/api/experiences/*/attachments", fail_once)
                route.fulfill(status=503, content_type="application/json", body='{"detail":"Synthetic retry"}')
            else:
                route.continue_()
        page.route("**/api/experiences/*/attachments", fail_once)
    page.locator('#submit-form [name="term"]').fill("2026秋")
    with page.expect_response(lambda r: r.url.endswith("/api/experiences") and r.request.method == "POST") as saved:
        page.locator('#submit-form button[type="submit"]').click()
    result = saved.value.json()
    assert saved.value.status == 200 and result["experience"]["raw_text"] == expected, result
    assert result["experience"]["status"] == "draft"
    expect(page.locator("#draft-editor")).to_be_visible()
    assert_draft_focus(page)
    expect(page.locator('[name="publication_authorized"]')).not_to_be_checked()
    attachment_panel = page.locator("#draft-editor [data-private-attachments]")
    expect(attachment_panel).to_be_visible()
    if attachments:
        exp_id = result["experience"]["id"]
        if fail_first_attachment:
            expect(attachment_panel.locator("[data-pending-attachment]")).to_contain_text(image_name)
            page.locator('[name="publication_authorized"]').check()
            page.locator('#draft-edit-form button[type="submit"]').click()
            expect(page.locator("#draft-edit-form [data-draft-status]")).to_contain_text("还有未上传的原始附件")
            attachment_panel.get_by_role("button", name="重试上传").click()
        expect(attachment_panel.locator("[data-attachment-list]")).to_contain_text(image_name)
        expect(attachment_panel.locator("[data-attachment-list]")).to_contain_text("已保存待送审")
        expect(attachment_panel.locator("[data-attachment-list]")).to_contain_text("补充.txt")
        expect(attachment_panel.locator("[data-attachment-list] .experience-file-row")).to_have_count(2)
        if screenshot_dir:
            page.locator("#draft-editor").evaluate("(el) => el.scrollIntoView({block:'start',behavior:'instant'})")
            page.screenshot(path=str(screenshot_dir / ("mobile-draft.png" if mobile else "desktop-draft.png")))
        # The original-only TXT is analyzed automatically. The contributor can
        # intentionally promote checked text into the normal AI draft workflow.
        supplemental = attachment_panel.locator(".experience-file-row").filter(has_text="补充.txt")
        expect(supplemental.get_by_role("button", name="已分析 · 智能分析")).to_be_visible(timeout=20000)
        supplemental.get_by_role("button", name="已分析 · 智能分析").click()
        analysis = attachment_panel.locator("[data-attachment-analysis]:visible")
        expect(analysis.locator(".experience-analysis-text")).to_have_value("原始审核补充说明")
        expect(analysis).to_contain_text("与经验原文比对")
        if model_opt_in:
            assert len(model_requests) >= 2 and all(req.get("use_model") is True for req in model_requests[:2])
            expect(analysis).to_contain_text("未配置模型，已使用本地规则")
        if screenshot_dir:
            analysis.evaluate("(el) => el.scrollIntoView({block:'start',behavior:'instant'})")
            page.screenshot(path=str(screenshot_dir / ("mobile-analysis.png" if mobile else "desktop-analysis.png")))
        analysis.locator("[data-analysis-append]").click()
        expect(raw).to_have_value(expected + "\n\n原始审核补充说明")
        # The same uploader remains the only file selection surface.
        # Adding files to an existing draft goes back to the SAME uploader (never a second picker).
        attachment_panel.locator("[data-edit-attachments]").click()
        panel.locator("[data-file-picker]").evaluate("""el => {
            const transfer = new DataTransfer();
            transfer.items.add(new File(["紫晶轨迹符号用于路径验证。"], "第三份.txt", {type:"text/plain"}));
            el.dispatchEvent(new DragEvent("drop", {bubbles:true, cancelable:true, dataTransfer:transfer}));
        }""")
        expect(panel.locator("[data-staged-files]")).to_contain_text("第三份.txt")
        file_input.set_input_files({"name": "too-many.txt", "mimeType": "text/plain", "buffer": b"fourth"})
        expect(status).to_contain_text("每条经验最多")
        expect(panel.locator("[data-staged-files] .experience-file-row")).to_have_count(1)
        with page.expect_response(lambda r: r.url.endswith(f"/api/experiences/{exp_id}") and r.request.method == "PATCH") as revised:
            page.locator('#submit-form button[type="submit"]').click()
        assert revised.value.status == 200
        assert_draft_focus(page)
        expect(attachment_panel.locator("[data-attachment-list]")).to_contain_text("第三份.txt")
        expect(attachment_panel.locator("[data-attachment-list] .experience-file-row")).to_have_count(3)
        page.locator('#draft-edit-form [name="difficulty"]').fill("合成核对：定义与证明步骤")
        page.locator("#save-draft").click()
        assert_draft_focus(page)
        expect(page.locator('#draft-edit-form [name="difficulty"]')).to_have_value("合成核对：定义与证明步骤")
        if public_attachments:
            third = attachment_panel.locator(".experience-file-row").filter(has_text="第三份.txt")
            expect(third.get_by_role("button", name="已分析 · 智能分析")).to_be_visible(timeout=20000)
            third.get_by_role("button", name="已分析 · 智能分析").click()
            publication = attachment_panel.locator("[data-attachment-analysis]:visible .experience-publication-panel")
            expect(publication.locator("[data-publication-authorize]")).to_be_enabled()
            publication.locator("[data-publication-consent]").check()
            publication.locator("[data-publication-authorize]").click()
            expect(third.locator("[data-publication-status]")).to_have_text("已授权 · 待审核")
            expect(publication.locator(".experience-publication-text")).to_have_text("紫晶轨迹符号用于路径验证。")
            if screenshot_dir:
                publication.evaluate("(el) => el.scrollIntoView({block:'center',behavior:'instant'})")
                page.screenshot(path=str(screenshot_dir / ("mobile-publication.png" if mobile else "desktop-publication.png")))
            if public_originals:
                image_row = attachment_panel.locator(".experience-file-row").filter(has_text=image_name)
                image_row.get_by_role("button", name="已分析 · 智能分析").click()
                image_analysis = image_row.locator("xpath=following-sibling::*[1]")
                image_analysis.locator("[data-publication-consent]").check()
                image_analysis.locator("[data-publication-authorize]").click()
                expect(image_analysis.locator("[data-original-publication-consent]")).to_be_visible()
                image_analysis.locator("[data-original-publication-consent]").check()
                image_analysis.locator("[data-original-publication-authorize]").click()
                expect(image_analysis.locator(".experience-original-publication")).to_contain_text("已授权 · 待审核")
                if screenshot_dir:
                    image_analysis.locator(".experience-original-publication").evaluate("(el) => el.scrollIntoView({block:'center',behavior:'instant'})")
                    page.screenshot(path=str(screenshot_dir / ("mobile-original-consent.png" if mobile else "desktop-original-consent.png")))

        page.locator('[name="publication_authorized"]').check()
        with page.expect_response(lambda r: r.url.endswith(f"/api/experiences/{exp_id}/confirm") and r.request.method == "POST") as confirmed:
            page.locator('#draft-edit-form button[type="submit"]').click()
        assert confirmed.value.status == 200, confirmed.value.text()
        expect(page.locator("#draft-editor")).to_have_count(0)
        page.locator("#logout-button").click()
        expect(page.locator("#login-open")).to_be_visible()
        page.locator("#login-open").click()
        page.locator("#login-username").fill("reviewer_demo")
        page.locator("#login-password").fill("demo123!")
        page.locator('#login-form button[type="submit"]').click()
        expect(page.locator("#login-dialog")).to_be_hidden()
        navigate_to(page, "review")
        card = page.locator(f'[data-review-id="{exp_id}"]')
        expect(card).to_be_visible()
        attachments_panel = card.locator("[data-private-attachments]")
        expect(attachments_panel).to_contain_text(image_name)
        expect(attachments_panel).to_contain_text("补充.txt")
        expect(attachments_panel).to_contain_text("第三份.txt")
        supplemental = attachments_panel.locator(".experience-file-row").filter(has_text="补充.txt")
        supplemental.get_by_role("button", name="已分析 · 智能分析").click()
        reviewer_analysis = attachments_panel.locator("[data-attachment-analysis]:visible")
        expect(reviewer_analysis.locator(".experience-analysis-text")).to_have_value("原始审核补充说明")
        expect(reviewer_analysis.locator(".experience-analysis-text")).not_to_be_editable()
        expect(reviewer_analysis).to_contain_text("可能一致")
        expect(reviewer_analysis.locator("[data-analysis-model]")).to_have_count(0)
        with page.expect_download() as downloaded:
            attachments_panel.get_by_role("button", name="下载原文件").first.click()
        assert downloaded.value.suggested_filename == image_name
        assert Path(downloaded.value.path()).read_bytes() == buf.getvalue()
        if public_attachments:
            # The reviewer explicitly selects only the authorized attachment.
            third = attachments_panel.locator(".experience-file-row").filter(has_text="第三份.txt")
            expect(third.locator("[data-publication-status]")).to_have_text("已授权 · 待审核")
            third.get_by_role("button", name="已分析 · 智能分析").click()
            review_checkbox = attachments_panel.locator("[data-review-publication]")
            expect(review_checkbox).to_have_count(1)
            review_checkbox.check()
            expect(attachments_panel.locator(".experience-publication-text")).to_have_text("紫晶轨迹符号用于路径验证。")
            if public_originals:
                image_row = attachments_panel.locator(".experience-file-row").filter(has_text=image_name)
                image_row.get_by_role("button", name="已分析 · 智能分析").click()
                image_analysis = image_row.locator("xpath=following-sibling::*[1]")
                image_analysis.locator("[data-review-original-publication]").check()
                expect(image_analysis.locator("[data-review-publication]")).to_be_checked()
            card.locator(".review-claim").fill("合成路径验证学习方法")
            with page.expect_response(lambda r: r.url.endswith(f"/api/experiences/{exp_id}/review") and r.request.method == "POST") as approved:
                card.locator('[data-review-action="approve"]').click()
            assert approved.value.status == 200, approved.value.text()
            assert approved.value.json()["experience"]["status"] == "published"
            expect(card).to_have_count(0)
            expect(page.locator("body")).not_to_contain_text("refreshShared is not defined")
            navigate_to(page, "search")
            page.locator("#search-query").fill("紫晶轨迹")
            page.locator('#search-form button[type="submit"]').click()
            found = page.locator("#search-results .result-item").filter(has_text="第三份.txt")
            expect(found).to_be_visible()
            expect(found).to_contain_text("紫晶轨迹符号用于路径验证")
            if public_originals:
                expect(found).to_contain_text(image_name)
                public_image = found.locator(".public-original-card img")
                expect(public_image).to_be_visible()
                public_image.scroll_into_view_if_needed()
                page.wait_for_function("(img) => img.complete && img.naturalWidth > 0", arg=public_image.element_handle())
                with page.expect_download() as public_download:
                    found.get_by_role("link", name="下载原文件", exact=True).click()
                assert public_download.value.suggested_filename == image_name
                assert Path(public_download.value.path()).read_bytes() == buf.getvalue()
            else:
                expect(found).not_to_contain_text(image_name)
            if screenshot_dir:
                found.evaluate("(el) => el.scrollIntoView({block:'center',behavior:'instant'})")
                page.screenshot(path=str(screenshot_dir / ("mobile-search.png" if mobile else "desktop-search.png")))
            found.get_by_role("button", name="查看详情").click()
            detail = page.locator("#detail-dialog .source-attachment-detail")
            expect(detail).to_have_count(2 if public_originals else 1)
            third_detail = detail.filter(has_text="第三份.txt")
            third_detail.locator("summary").click()
            expect(third_detail.locator(".source-attachment-text")).to_have_text("紫晶轨迹符号用于路径验证。")
            if public_originals:
                expect(page.locator("#detail-dialog .public-original-card")).to_have_count(1)
            page.locator("#detail-dialog [data-close-detail]").first.click()
            navigate_to(page, "qa")
            page.locator("#qa-question").fill("紫晶轨迹符号怎么使用？")
            page.locator('#qa-form button[type="submit"]').click()
            expect(page.locator("#qa-result")).to_contain_text("紫晶轨迹符号用于路径验证")
            expect(page.locator("#qa-result .citation-attachment-name")).to_contain_text("第三份.txt")
            # Course-name-only browsing must show the new approved material
            # without requiring the user to choose a course or type an exact phrase.
            course_name = result["experience"]["course_name"]
            course_id = result["experience"]["course_id"]
            page.locator("#qa-question").fill(course_name)
            page.locator('#qa-form button[type="submit"]').click()
            expect(page.locator("#qa-result")).to_contain_text("课程资料概览")
            expect(page.locator("#qa-result [data-qa-browse-course]")).to_be_visible()
            if screenshot_dir:
                page.locator("#qa-result").evaluate("(el) => el.scrollIntoView({block:'start',behavior:'instant'})")
                page.screenshot(path=str(screenshot_dir / ("mobile-qa-overview.png" if mobile else "desktop-qa-overview.png")))
            page.locator("#qa-question").fill(course_name + "火星着陆器燃料系统参数")
            page.locator('#qa-form button[type="submit"]').click()
            expect(page.locator("#qa-result .qa-related-materials")).to_be_visible()
            expect(page.locator("#qa-result .citation-item")).to_have_count(0)
            page.locator("#qa-result [data-qa-browse-course]").click()
            expect(page.locator("#search-course")).to_have_value(str(course_id))
            expect(page.locator("#search-results")).to_contain_text("第三份.txt")

    else:
        expect(attachment_panel).to_contain_text("暂无原始附件")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), "Unexpected horizontal overflow"
    assert not errors, errors
    page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-python", default=sys.executable)
    parser.add_argument("--windows-ocr", action="store_true")
    parser.add_argument("--mock-windows", action="store_true", help="Exercise UI with a mocked native result on non-Windows machines")
    parser.add_argument("--attachments", action="store_true", help="Save the original and verify reviewer download")
    parser.add_argument("--fail-first-attachment", action="store_true", help="Synthetic upload error and retry; requires --attachments")
    parser.add_argument("--mobile", action="store_true")
    parser.add_argument("--public-attachments", action="store_true", help="Verify consent, reviewer selection, search detail and cited document QA")
    parser.add_argument("--public-originals", action="store_true", help="Also verify JPG consent, review, public image preview and byte-identical download")
    parser.add_argument("--model-opt-in", action="store_true", help="Mock configured capability, verify explicit model choice and local fallback")
    parser.add_argument("--screenshot-dir", type=Path)
    args = parser.parse_args()
    if args.public_originals and (not args.attachments or not args.public_attachments or args.mock_windows):
        parser.error("--public-originals requires --attachments --public-attachments and a real OCR engine")
    if args.screenshot_dir:
        args.screenshot_dir.mkdir(parents=True, exist_ok=True)
    windows_ocr = args.windows_ocr or args.mock_windows
    with tempfile.TemporaryDirectory(prefix="campus-file-import-") as temp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = os.environ | {"DATABASE_URL": "sqlite:///" + (Path(temp) / "demo.db").as_posix(),
                            "APP_ENV": "test", "SEED_DEMO_DATA": "true", "FILE_IMPORT_ENABLED": "true",
                            "OCR_ENGINE": "windows" if windows_ocr else "tesseract", "OCR_LANGUAGES": "eng", "LLM_PROVIDER": "none", "EMBEDDING_PROVIDER": "none",
                            "QA_EMBEDDING_MODEL": "", "AI_REVIEW_SHADOW": "false", "ATTACHMENT_MAX_FILES": "3",
                            "AI_WORKFLOW_ORCHESTRATION": "false"}
        with subprocess.Popen([str(Path(args.server_python).absolute()), "-m", "uvicorn", "app.main:app",
                               "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                              cwd=ROOT / "backend", env=env) as server:
            try:
                for _ in range(100):
                    try:
                        with urlopen(url + "/api/health", timeout=1) as reply:
                            assert reply.status == 200
                        break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("Server did not start.")
                        time.sleep(.1)
                else:
                    raise RuntimeError("Server not ready.")
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE"))
                    try:
                        exercise(browser, url, windows_ocr, args.mock_windows, args.attachments, args.fail_first_attachment, args.mobile, args.screenshot_dir, args.model_opt_in, args.public_attachments, args.public_originals)
                    finally:
                        browser.close()
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
    kind = "mocked Windows OCR UI" if args.mock_windows else "real Windows OCR" if windows_ocr else "real Tesseract OCR"
    if args.public_originals:
        print("PASS: separate original JPG consent/review, public thumbnail and byte-identical download.")
    if args.public_attachments:
        print("PASS: owner consent, reviewer selection, search detail, attachment citations, broad course Q&A and safe related-material navigation.")
    if args.attachments:
        print("PASS: single picker, original attachments, automatic document analysis, checked text promotion, reviewer comparison, draft scroll/focus, quota, revision, confirmation, reviewer download byte-for-byte.")
    print(f"PASS: Chromium file selection, invalid upload, {kind}, preview correction, append, draft save, no auto-publication.")


if __name__ == "__main__":
    main()
