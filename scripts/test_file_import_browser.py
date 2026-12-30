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


def exercise(browser, url, windows_ocr=False, mock_windows=False, attachments=False, fail_first_attachment=False):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    page.locator('#main-nav [data-view="submit"]').click()
    expect(page.locator("[data-experience-import]")).to_have_count(0)
    page.locator("#login-open").click()
    page.locator("#login-username").fill("contributor_demo")
    page.locator("#login-password").fill("demo123!")
    page.locator('#login-form button[type="submit"]').click()
    expect(page.locator("#login-dialog")).to_be_hidden()
    page.locator('#main-nav [data-view="submit"]').click()

    panel = page.locator("[data-experience-import]")
    expect(panel).to_be_visible()
    file_input = panel.locator('input[type="file"]')
    selector = panel.locator("#experience-ocr-language")
    if windows_ocr:
        expect(selector).to_be_visible()
        expect(selector).to_have_value("zh-Hans-CN")
        selector.select_option("en-US")
    else:
        expect(selector).to_be_hidden()
    status = panel.locator("[data-file-import-status]")
    preview = panel.locator("[data-file-import-preview]")
    raw = page.locator('#submit-form [name="raw_text"]')
    raw.fill("合成演示：这是已有的手写经验。")

    file_input.set_input_files({"name": "incorrect.png", "mimeType": "image/png", "buffer": b"wrong"})
    panel.locator("[data-extract-file]").click()
    expect(status).to_contain_text("文件无法解析")
    expect(preview).to_be_hidden()
    expect(raw).to_have_value("合成演示：这是已有的手写经验。")

    with Image.new("RGB", (1100, 250), "white") as image:
        ImageDraw.Draw(image).text((40, 65), "Synthetic course notes", fill="black",
                                  font=ImageFont.load_default(size=56))
        buf = io.BytesIO()
        image.save(buf, format="PNG")
    if mock_windows:
        def respond_with_mock_ocr(route):
            assert route.request.method == "POST"
            assert route.request.url.endswith("?ocr_language=en-US")
            assert route.request.post_data_buffer == buf.getvalue()
            route.fulfill(json={"text": "Synthetic course notes", "methods": ["ocr"],
                                "pages": 1, "warnings": [], "privacy_warnings": [],
                                "ocr_engine": "windows", "ocr_language": "en-US"})
        page.route("**/api/experiences/file-import?ocr_language=*", respond_with_mock_ocr)
    file_input.set_input_files({"name": "notes.png", "mimeType": "image/png", "buffer": buf.getvalue()})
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
    panel.locator("[data-apply-file-and-attach]" if attachments else "[data-apply-file]").click()
    expected = "合成演示：这是已有的手写经验。\n\n已核对：用例题复习课程知识。"
    expect(raw).to_have_value(expected)
    expect(preview).to_be_hidden()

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
    expect(page.locator('[name="publication_authorized"]')).not_to_be_checked()
    attachment_panel = page.locator("#draft-editor [data-private-attachments]")
    expect(attachment_panel).to_be_visible()
    if attachments:
        exp_id = result["experience"]["id"]
        if fail_first_attachment:
            expect(attachment_panel).to_contain_text("待保存的附件：notes.png")
            page.locator('[name="publication_authorized"]').check()
            page.locator('#draft-edit-form button[type="submit"]').click()
            expect(page.locator("#draft-edit-form [data-draft-status]")).to_contain_text("还有未上传的原始附件")
            attachment_panel.get_by_role("button", name="重试上传").click()
        expect(attachment_panel.locator("[data-attachment-list]")).to_contain_text("notes.png")
        expect(attachment_panel.locator("[data-attachment-list]")).to_contain_text("已保存待送审")
        # Attach a second, non-OCR file independently.
        u = attachment_panel.locator("[data-original-file]")
        u.set_input_files({"name": "补充.txt", "mimeType": "text/plain", "buffer": "原始审核补充说明".encode()})
        attachment_panel.locator("[data-add-attachment]").click()
        expect(attachment_panel).to_contain_text("补充.txt")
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
        page.locator('#main-nav [data-view="review"]').click()
        card = page.locator(f'[data-review-id="{exp_id}"]')
        expect(card).to_be_visible()
        attachments_panel = card.locator("[data-private-attachments]")
        expect(attachments_panel).to_contain_text("notes.png")
        expect(attachments_panel).to_contain_text("补充.txt")
        with page.expect_download() as downloaded:
            attachments_panel.get_by_role("button", name="下载原文件").first.click()
        assert downloaded.value.suggested_filename == "notes.png"
        assert Path(downloaded.value.path()).read_bytes() == buf.getvalue()
    else:
        expect(attachment_panel).to_contain_text("暂无原始附件")
    assert not errors, errors
    page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-python", default=sys.executable)
    parser.add_argument("--windows-ocr", action="store_true")
    parser.add_argument("--mock-windows", action="store_true", help="Exercise UI with a mocked native result on non-Windows machines")
    parser.add_argument("--attachments", action="store_true", help="Save the original and verify reviewer download")
    parser.add_argument("--fail-first-attachment", action="store_true", help="Synthetic upload error and retry; requires --attachments")
    args = parser.parse_args()
    windows_ocr = args.windows_ocr or args.mock_windows
    with tempfile.TemporaryDirectory(prefix="campus-file-import-") as temp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = os.environ | {"DATABASE_URL": "sqlite:///" + (Path(temp) / "demo.db").as_posix(),
                            "APP_ENV": "test", "SEED_DEMO_DATA": "true", "FILE_IMPORT_ENABLED": "true",
                            "OCR_ENGINE": "windows" if windows_ocr else "tesseract", "OCR_LANGUAGES": "eng", "LLM_PROVIDER": "none", "EMBEDDING_PROVIDER": "none",
                            "QA_EMBEDDING_MODEL": "", "AI_REVIEW_SHADOW": "false",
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
                        exercise(browser, url, windows_ocr, args.mock_windows, args.attachments, args.fail_first_attachment)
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
    if args.attachments:
        print("PASS: original attached to draft, second upload, confirmation, reviewer download byte-for-byte.")
    print(f"PASS: Chromium file selection, invalid upload, {kind}, preview correction, append, draft save, no auto-publication.")


if __name__ == "__main__":
    main()
