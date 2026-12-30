"""Synthetic private attachment intelligence: real parsing, mocked model, authorization."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.database import SessionLocal
from app.models import ExperienceAttachmentAnalysis
from app.services import attachment_ai
from app import experience_attachments as attachments
from test_experience_attachments import create_draft, upload, confirm, review


def setup(client, owner, name="notes.txt", content="期末考试占比40%。建议提前复习。附件独有私有合成标记"):
    exp = create_draft(client, owner, "附件智能分析验收")
    base = f"/api/experiences/{exp}/attachments"
    item = upload(client, base, owner, name, content.encode() if isinstance(content, str) else content)
    assert item.status_code == 200, item.text
    file_id = item.json()["id"]
    return exp, file_id, f"{base}/{file_id}/analysis"


def edit(client, exp, owner, raw):
    response = client.patch(f"/api/experiences/{exp}", headers=owner, json={"raw_text": raw})
    assert response.status_code == 200, response.text


def test_document_analysis_review_privacy_and_publication(client, tokens):
    owner, reviewer, reader = [tokens(name) for name in ("contributor_demo", "reviewer_demo", "reader_demo")]
    exp, file_id, path = setup(client, owner)
    edit(client, exp, owner, "期末考试占比60%。建议提前复习。")
    assert client.get(path, headers=owner).json()["status"] == "not_analyzed"
    assert client.get(path, headers=reviewer).status_code == 403
    assert client.post(path, headers=reader, json={}).status_code == 403
    result = client.post(path, headers=owner, json={})
    assert result.status_code == 200, result.text
    data = result.json()
    assert result.headers["Cache-Control"] == "private, no-store"
    assert data["status"] == "ready" and data["summary_mode"] == "local-rules"
    assert "40%" in data["summary"]["assessment"]
    assert data["findings"][0]["relation"] == "possible_conflict"
    assert data["findings"][1]["relation"] == "matching"
    assert client.post(path, headers=owner, json={}).json()["updated_at"] == data["updated_at"]
    assert "附件独有私有合成标记" not in client.get(f"/api/experiences/{exp}", headers=owner).text
    other = create_draft(client, owner)
    assert client.get(f"/api/experiences/{other}/attachments/{file_id}/analysis", headers=owner).status_code == 404
    confirm(client, exp, owner)
    assert client.get(path, headers=reviewer).json()["findings"] == data["findings"]
    assert client.get(path, headers=reader).status_code == 403
    assert client.post(path, headers=reviewer, json={"use_model": True}).status_code == 403
    assert client.post(path, headers=owner, json={"use_model": True}).status_code == 403
    review(client, exp, reviewer, "approve")
    assert "附件独有私有合成标记" not in client.get("/api/search", params={"q": "附件独有私有合成标记"}).text
    assert client.get(path, headers=reader).status_code == 403
    assert "附件独有私有合成标记" in client.get(path, headers=reviewer).json()["text"]


def test_opt_in_uses_existing_model_router_and_stale_comparison(client, tokens, monkeypatch):
    owner, reviewer = [tokens(name) for name in ("contributor_demo", "reviewer_demo")]
    exp, file_id, path = setup(client, owner, content="期末有笔试。建议提前复习。")
    edit(client, exp, owner, "这门课最后采用纸面测试。")
    monkeypatch.setattr(attachment_ai, "settings", replace(attachment_ai.settings, ai_base_url="http://mock.invalid"))
    calls = []
    async def fake_chat(messages, temperature, max_tokens):
        calls.append(messages)
        assert "期末有笔试" in messages[1]["content"]
        assert "这门课最后采用纸面测试" in messages[1]["content"]
        return SimpleNamespace(value='{"summary":{"difficulty":[],"assignments":[],"assessment":[0],"advice":[1]},"findings":[{"claim":0,"source":0,"relation":"matching"}]}')
    monkeypatch.setattr(attachment_ai, "chat", fake_chat)
    assert client.post(path, headers=owner, json={}).json()["summary_mode"] == "local-rules"
    assert not calls
    response = client.post(path, headers=owner, json={"use_model": True})
    assert response.status_code == 200, response.text
    model = response.json()
    assert len(calls) == 1 and model["summary_mode"] == "configured-model"
    assert model["comparison_mode"] == "configured-model"
    assert model["findings"][0]["excerpt"] == "期末有笔试。"
    edit(client, exp, owner, "此课程最后采用实验报告。")
    stale = client.get(path, headers=owner).json()
    assert stale["comparison_stale"] and stale["comparison_mode"] == "local-rules"
    assert stale["findings"][0]["claim"] == "此课程最后采用实验报告。"
    confirm(client, exp, owner)
    assert client.get(path, headers=reviewer).json()["comparison_stale"]
    assert len(calls) == 1


def test_invalid_model_and_privacy_fallback(client, tokens, monkeypatch):
    owner = tokens("contributor_demo")
    exp, _, path = setup(client, owner)
    monkeypatch.setattr(attachment_ai, "settings", replace(attachment_ai.settings, ai_base_url="http://mock.invalid"))
    calls = []
    async def invalid(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(value='{"summary":{"difficulty":[],"assignments":[],"assessment":[999],"advice":[]},"findings":[]}')
    monkeypatch.setattr(attachment_ai, "chat", invalid)
    model = client.post(path, headers=owner, json={"use_model": True}).json()
    assert model["summary_mode"] == "local-rules" and model["model_note"] == "model-fallback"
    _, _, private_path = setup(client, owner, content="请联系 synthetic@example.invalid 核对作业")
    model = client.post(private_path, headers=owner, json={"use_model": True}).json()
    assert model["model_note"] == "privacy-warning"
    assert len(calls) == 1


def test_ocr_failure_retry_delete_and_legacy_review(client, tokens, monkeypatch):
    owner, reviewer = [tokens(name) for name in ("contributor_demo", "reviewer_demo")]
    exp, file_id, path = setup(client, owner, name="bad.png", content=b"\x89PNG\r\n\x1a\ninvalid")
    result = client.post(path, headers=owner, json={}).json()
    assert result["status"] == "needs_review" and result["extraction"]["error"]
    assert client.post(path, headers=owner, json={"refresh": True}).json()["status"] == "needs_review"
    assert client.delete(path.rsplit("/", 1)[0], headers=owner).status_code == 200
    with SessionLocal() as db:
        assert db.get(ExperienceAttachmentAnalysis, file_id) is None
    exp, file_id, path = setup(client, owner, content="上传旧文件无需再次上传。")
    confirm(client, exp, owner)
    assert client.get(path, headers=reviewer).json()["status"] == "not_analyzed"
    result = client.post(path, headers=reviewer, json={})
    assert result.status_code == 200, result.text
    assert result.json()["text"] == "上传旧文件无需再次上传。"
    monkeypatch.setattr(attachments, "settings", replace(attachments.settings, file_import_enabled=False))
    assert client.post(path, headers=reviewer, json={"refresh": True}).status_code == 503
    assert client.get(path, headers=reviewer).json()["status"] == "ready"


@pytest.mark.parametrize("name,factory,expected", [
    ("course.docx", "docx", "Assignment review"),
    ("course.pdf", "pdf", "Synthetic course review"),
    ("course.png", "image", "Synthetic course notes"),
])
def test_real_stored_formats(client, tokens, monkeypatch, name, factory, expected):
    from test_file_import import word_document, text_pdf, sample_image, image_bytes
    import shutil
    owner = tokens("contributor_demo")
    if factory == "docx":
        content = word_document('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Assignment review</w:t></w:r></w:p></w:body></w:document>')
    elif factory == "pdf":
        content = text_pdf()
    else:
        if not shutil.which("tesseract"):
            pytest.skip("Tesseract unavailable")
        from app import file_import
        monkeypatch.setattr(file_import, "settings", replace(file_import.settings, ocr_languages="eng"))
        content = image_bytes(sample_image())
    _, _, path = setup(client, owner, name=name, content=content)
    response = client.post(path, headers=owner, json={})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "ready", result
    assert result["text"]
    if expected:
        assert expected in result["text"]

def test_local_comparison_does_not_treat_negation_or_percentage_format_as_match_or_conflict():
    assert attachment_ai.local_findings("建议提前复习。", "不建议提前复习。")[0]["relation"] == "not_located"
    assert attachment_ai.local_findings("期末考试占比 40.0%。", "期末考试占比40 %。")[0]["relation"] != "possible_conflict"
    assert "Homework" in attachment_ai.rule_summary("Homework is assigned weekly.")["assignments"]


def test_detects_stored_file_integrity_failure(client, tokens):
    from app.models import ExperienceAttachment
    owner = tokens("contributor_demo")
    _, file_id, path = setup(client, owner)
    with SessionLocal.begin() as db:
        db.get(ExperienceAttachment, file_id).content = b"synthetic corrupted storage"
    response = client.post(path, headers=owner, json={})
    assert response.status_code == 409
    assert client.get(path, headers=owner).json()["status"] == "not_analyzed"
