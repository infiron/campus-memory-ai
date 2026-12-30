"""Use only disposable synthetic documents and the existing role fixtures."""
from dataclasses import replace
import io
import shutil
import subprocess
import zipfile

from PIL import Image, ImageDraw, ImageFont
import pytest

from app import file_import

PATH = "/api/experiences/file-import"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def submit(client, headers, content, media="text/plain"):
    return client.post(PATH, headers={**headers, "Content-Type": media}, content=content)


def word_document(xml):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def text_pdf():
    # A small valid single-page PDF with a searchable text layer.
    stream = b"BT /F1 24 Tf 60 700 Td (Synthetic course review) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(output)


def sample_image(message="Synthetic course notes"):
    image = Image.new("RGB", (1100, 250), "white")
    ImageDraw.Draw(image).text((40, 65), message, fill="black", font=ImageFont.load_default(size=56))
    return image


def image_bytes(image, fmt="PNG"):
    buf = io.BytesIO()
    image.save(buf, format=fmt)
    return buf.getvalue()


def test_import_requires_contributor_and_feature_flag(client, tokens, monkeypatch):
    assert submit(client, {}, b"private text").status_code == 401
    assert submit(client, tokens("reader_demo"), b"private text").status_code == 403
    contributor = tokens("contributor_demo")
    available = client.get(PATH, headers=contributor)
    assert available.json()["enabled"]
    monkeypatch.setattr(file_import, "settings", replace(file_import.settings, file_import_enabled=False))
    assert client.get(PATH, headers=contributor).json()["enabled"] is False
    assert submit(client, contributor, b"not extracted").status_code == 503


def test_txt_import_is_private_and_uses_existing_draft_flow(client, tokens):
    contributor = tokens("contributor_demo")
    before = client.get("/api/experiences/mine", headers=contributor).json()["results"]
    raw = "合成导入验收：我通过整理定义和例题复习离散数学。\n测试联系 example@example.org"
    response = submit(client, contributor, raw.encode())
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    result = response.json()
    assert result["text"] == raw and result["methods"] == ["text"]
    assert result["privacy_warnings"] == ["可能包含邮箱地址"]
    assert client.get("/api/experiences/mine", headers=contributor).json()["results"] == before
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "离散数学")
    corrected = raw.split("\n")[0]
    created = client.post("/api/experiences", headers=contributor, json={
        "course_id": course["id"], "term": "2026秋", "raw_text": corrected,
    })
    assert created.status_code == 200, created.text
    exp = created.json()["experience"]
    assert exp["status"] == "draft" and exp["raw_text"] == corrected
    assert created.json()["saved_original_first"]
    confirmed = client.post(f"/api/experiences/{exp['id']}/confirm", headers=contributor,
                            json={"confirm": True, "publication_authorized": True})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["experience"]["status"] == "pending_review"
    assert not any(x.get("experience_id") == exp["id"] for x in client.get(
        "/api/search", params={"course_id": course["id"], "q": "合成导入验收"}).json()["results"])
    reviewed = client.post(f"/api/experiences/{exp['id']}/review", headers=tokens("reviewer_demo"),
                           json={"action": "approve", "claim_group": "合成导入验收复习方法", "reason": "合成验收"})
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["experience"]["status"] == "published"


def test_document_text_layers(client, tokens, monkeypatch):
    auth = tokens("contributor_demo")
    # Text documents work even without the OCR engine.
    monkeypatch.setattr(file_import, "settings", replace(file_import.settings, ocr_executable="missing-tesseract"))
    word = word_document('''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body><w:p><w:r><w:t>课程经验测试</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格文字</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body>
    </w:document>''')
    result = submit(client, auth, word, DOCX)
    assert result.status_code == 200, result.text
    assert result.json()["text"] == "课程经验测试\n表格文字"
    assert result.json()["methods"] == ["docx_text"]
    result = submit(client, auth, text_pdf(), "application/pdf")
    assert result.status_code == 200, result.text
    assert result.json()["text"] == "Synthetic course review"
    assert result.json()["methods"] == ["pdf_text"]


@pytest.mark.parametrize("content,media,expected", [
    (b"", "text/plain", 422),
    (b"other", "application/zip", 415),
    (b"not an image", "image/png", 422),
    (b"not a pdf", "application/pdf", 422),
    (b"not a document", DOCX, 422),
    (b"\xff\xfe\xff", "text/plain", 422),
    (b"x" * 12001, "text/plain", 200),
    (b" ", "text/plain", 422),
])
def test_reject_invalid_files(client, tokens, content, media, expected):
    assert submit(client, tokens("contributor_demo"), content, media).status_code == expected


def test_reject_oversize_and_xml_entities(client, tokens, monkeypatch):
    auth = tokens("contributor_demo")
    monkeypatch.setattr(file_import, "MAX_BYTES", 1024)
    big = b"a" * (file_import.MAX_BYTES + 1)
    assert submit(client, auth, big).status_code == 413
    # Streaming upload without Content-Length also has a hard byte limit.
    assert submit(client, auth, iter([big[:5000000], big[5000000:]])).status_code == 413
    malicious = word_document('<!DOCTYPE foo [<!ENTITY e SYSTEM "file:///etc/passwd">]><foo>&e;</foo>')
    response = submit(client, auth, malicious, DOCX)
    assert response.status_code == 422
    assert "/etc/passwd" not in response.text


def test_blank_pdf_and_image_pixel_limits(client, tokens, monkeypatch):
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract unavailable")
    monkeypatch.setattr(file_import, "settings", replace(file_import.settings, ocr_languages="eng", ocr_engine="tesseract"))
    auth = tokens("contributor_demo")
    with Image.new("RGB", (20, 20), "white") as img:
        buf = io.BytesIO()
        img.save(buf, format="PDF")
        assert submit(client, auth, buf.getvalue(), "application/pdf").status_code == 422
    with Image.new("RGB", (6001, 10), "white") as img:
        assert submit(client, auth, image_bytes(img), "image/png").status_code == 422


def test_missing_engine_and_language_are_clear_errors(client, tokens, monkeypatch):
    auth = tokens("contributor_demo")
    with sample_image() as image:
        content = image_bytes(image)
    monkeypatch.setattr(file_import, "settings",
                        replace(file_import.settings, ocr_executable="missing-campus-tesseract"))
    assert submit(client, auth, content, "image/png").status_code == 503
    if shutil.which("tesseract"):
        monkeypatch.setattr(file_import, "settings",
                            replace(file_import.settings, ocr_executable="tesseract", ocr_languages="not_a_language"))
        assert submit(client, auth, content, "image/png").status_code == 503


def test_real_ocr_image_and_scanned_pdf(client, tokens, monkeypatch):
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract executable not installed")
    langs = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=True).stdout
    if "eng" not in langs.splitlines():
        pytest.skip("Tesseract English language data not installed")
    monkeypatch.setattr(file_import, "settings",
                        replace(file_import.settings, ocr_executable="tesseract", ocr_languages="eng"))
    auth = tokens("contributor_demo")
    with sample_image() as img:
        for fmt, media in [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp"), ("PDF", "application/pdf")]:
            response = submit(client, auth, image_bytes(img, fmt), media)
            assert response.status_code == 200, (fmt, response.text)
            assert "Synthetic course notes" in response.json()["text"], response.json()
            assert response.json()["methods"] == ["ocr"]
    with sample_image("Course notes page one") as first, sample_image("Course notes page two") as second:
        buf = io.BytesIO()
        first.save(buf, format="PDF", save_all=True, append_images=[second])
        response = submit(client, auth, buf.getvalue(), "application/pdf")
        assert response.status_code == 200, response.text
        assert response.json()["pages"] == 2
        text = response.json()["text"]
        assert "page one" in text and "page two" in text and text.index("page one") < text.index("page two")


def test_worker_timeout_releases_slot(client, tokens, monkeypatch):
    auth = tokens("contributor_demo")
    original = file_import.subprocess.run

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("worker", 75)

    monkeypatch.setattr(file_import.subprocess, "run", timeout)
    assert submit(client, auth, b"timeout").status_code == 504
    monkeypatch.setattr(file_import.subprocess, "run", original)
    assert submit(client, auth, b"works again").status_code == 200


def test_real_chinese_ocr(client, tokens, monkeypatch):
    """Optional real bilingual engine smoke; point at a CJK font on the test machine."""
    import os
    font_path = os.getenv("CAMPUS_TEST_CJK_FONT")
    if not font_path or not shutil.which("tesseract"):
        pytest.skip("Set CAMPUS_TEST_CJK_FONT and install Chinese Tesseract data")
    langs = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=True).stdout
    if not {"eng", "chi_sim"}.issubset(langs.splitlines()):
        pytest.skip("Chinese/English Tesseract language data not installed")
    monkeypatch.setattr(file_import, "settings",
                        replace(file_import.settings, ocr_executable="tesseract", ocr_languages="chi_sim+eng"))
    with Image.new("RGB", (1500, 350), "white") as image:
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(font_path, 68)
        draw.text((45, 50), "课程经验：复习离散数学", font=font, fill="black")
        draw.text((45, 175), "Course review notes", font=font, fill="black")
        response = submit(client, tokens("contributor_demo"), image_bytes(image), "image/png")
    assert response.status_code == 200, response.text
    result = response.json()["text"]
    assert "课程经验" in "".join(result.split()), result
    assert "Course review notes" in result, result


def test_windows_language_selection_is_private_and_validated(client, tokens, monkeypatch):
    monkeypatch.setattr(file_import, "settings", replace(file_import.settings, ocr_engine="windows"))
    auth = tokens("contributor_demo")
    limits = client.get(PATH, headers=auth).json()
    assert limits["ocr_engine"] == "windows"
    assert limits["ocr_languages"] == ["zh-Hans-CN", "en-US"]
    calls = []

    def fake_extract(data, media, engine, language):
        calls.append((data, media, engine, language))
        return {"text": "Synthetic course notes"}

    monkeypatch.setattr(file_import, "_extract", fake_extract)
    content = b"synthetic upload"
    assert client.post(PATH + "?ocr_language=en-US", headers={"Content-Type": "image/png"}, content=content).status_code == 401
    assert client.post(PATH + "?ocr_language=bad-value", headers={**auth, "Content-Type": "image/png"},
                       content=content).status_code == 422
    assert submit(client, auth, content, "image/png").status_code == 200
    assert client.post(PATH + "?ocr_language=en-US", headers={**auth, "Content-Type": "image/png"},
                       content=content).status_code == 200
    assert calls == [(content, "image/png", "windows", "zh-Hans-CN"),
                     (content, "image/png", "windows", "en-US")]


def test_windows_worker_passes_png_and_language_without_shell(monkeypatch):
    import base64
    from app.services import file_import_worker as worker
    mocked_text = "课程经验\r\nSynthetic course notes"
    calls = []

    def fake_process(command, **kwargs):
        calls.append(command)
        assert command[0] == "mock-powershell.exe"
        assert "-EncodedCommand" in command and "-NonInteractive" in command
        script = base64.b64decode(command[-1]).decode("utf-16-le")
        assert "RecognizeAsync" in script
        assert "AsRandomAccessStream" in script
        assert kwargs["env"]["CAMPUS_OCR_LANGUAGE"] == "zh-Hans-CN"
        assert not kwargs.get("shell") and kwargs["timeout"] == 20
        with Image.open(io.BytesIO(kwargs["input"])) as normalized:
            assert normalized.format == "PNG"
            assert max(normalized.size) <= 4096
        return subprocess.CompletedProcess(command, 0, mocked_text.encode("utf-8"), b"")

    monkeypatch.setattr(worker, "windows_powershell", lambda: "mock-powershell.exe")
    monkeypatch.setattr(worker.subprocess, "run", fake_process)
    with Image.new("RGB", (5000, 100), "white") as image:
        result = worker.extract(image_bytes(image), "image/png", "unused", "unused", "windows", "zh-Hans-CN")
    assert result["text"] == mocked_text.replace("\r\n", "\n")
    assert result["ocr_engine"] == "windows" and result["ocr_language"] == "zh-Hans-CN"
    assert result["methods"] == ["ocr"] and len(calls) == 1


@pytest.mark.parametrize("code,status", [(10,503), (12,422), (13,503)])
def test_windows_worker_does_not_expose_native_errors(monkeypatch, code, status):
    from app.services import file_import_worker as worker
    monkeypatch.setattr(worker, "windows_powershell", lambda: "mock-powershell.exe")
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args[0], code, b"private stdout", b"private stderr"))
    with pytest.raises(worker.ImportFailure) as exc:
        worker.windows_ocr(b"synthetic", "en-US")
    assert exc.value.status == status
    assert "private" not in exc.value.message


def test_windows_engine_receives_scanned_pdf_pages(monkeypatch):
    from app.services import file_import_worker as worker
    calls = []

    def fake_windows_ocr(png, language):
        with Image.open(io.BytesIO(png)) as image:
            assert image.format == "PNG"
        calls.append(language)
        return "Course page " + str(len(calls))

    monkeypatch.setattr(worker, "windows_ocr", fake_windows_ocr)
    with sample_image() as first, sample_image() as second:
        buf = io.BytesIO()
        first.save(buf, format="PDF", save_all=True, append_images=[second])
        result = worker.extract(buf.getvalue(), "application/pdf", "unused", "unused", "windows", "en-US")
    assert calls == ["en-US", "en-US"]
    assert result["pages"] == 2 and result["text"] == "Course page 1\n\nCourse page 2"
    assert result["ocr_language"] == "en-US"


@pytest.mark.parametrize("language", ["en-US", "zh-Hans-CN"])
def test_native_windows_ocr(client, tokens, monkeypatch, language):
    """Run the real WinRT recognition path only on a Windows test machine."""
    import os
    import sys
    from pathlib import Path
    if sys.platform != "win32":
        pytest.skip("Native Windows OCR requires Windows")
    monkeypatch.setattr(file_import, "settings", replace(file_import.settings, ocr_engine="windows"))
    auth = tokens("contributor_demo")
    expected = "Synthetic course notes" if language == "en-US" else "课程经验"
    if language == "en-US":
        image = sample_image(expected)
    else:
        font_path = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts" / "msyh.ttc"
        if not font_path.is_file():
            pytest.skip("Microsoft YaHei CJK font not present")
        image = Image.new("RGB", (1000, 240), "white")
        ImageDraw.Draw(image).text((45, 50), "课程经验：复习离散数学",
                                   font=ImageFont.truetype(str(font_path), 65), fill="black")
    with image:
        response = client.post(PATH + "?ocr_language=" + language,
                               headers={**auth, "Content-Type": "image/png"}, content=image_bytes(image))
    assert response.status_code == 200, response.text
    result = response.json()
    assert expected.replace(" ", "").lower() in "".join(result["text"].split()).lower(), result
    assert result["ocr_engine"] == "windows" and result["ocr_language"] == language
