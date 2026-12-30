"""Original downloads and image preview must require two independent consents."""
import hashlib

from sqlalchemy import select

from app.database import SessionLocal
from app.models import ExperienceAttachmentAnalysis, SourceRecord
from test_experience_attachments import create_draft, upload, confirm
from test_file_import import image_bytes, sample_image
from test_attachment_publication import authorize, search, ask, TERM, PUBLIC_TEXT


def original_consent(client, path, owner, data, text, yes=True):
    return client.put(path + "/original-publication", headers=owner, json={
        "authorize": yes, "expected_file_sha256": hashlib.sha256(data).hexdigest(),
        "expected_text_sha256": hashlib.sha256(text.encode()).hexdigest()})


def approve(client, exp, reviewer, text_ids, original_ids):
    return client.post(f"/api/experiences/{exp}/review", headers=reviewer, json={
        "action": "approve", "claim_group": "合成原文件公开验证", "reason": "人工核对合成原件",
        "public_attachment_ids": text_ids, "public_original_attachment_ids": original_ids})


def create_file(client, exp, owner, name, data, text):
    path = f"/api/experiences/{exp}/attachments"
    r = upload(client, path, owner, name, data)
    assert r.status_code == 200, r.text
    file_id = r.json()["id"]
    # Isolated synthetic OCR snapshot. Actual image OCR is covered in the browser smoke.
    with SessionLocal.begin() as db:
        db.add(ExperienceAttachmentAnalysis(attachment_id=file_id, file_sha256=hashlib.sha256(data).hexdigest(),
                                            text=text, extraction={"methods": ["ocr"]}))
    return path, file_id, f"{path}/{file_id}"


def test_jpg_original_authorization_review_download_preview_and_withdrawal(client, tokens):
    owner, reviewer, reader = [tokens(n) for n in ("contributor_demo", "reviewer_demo", "reader_demo")]
    exp = create_draft(client, owner, TERM)
    photo = image_bytes(sample_image("Original JPG document"), "JPEG")
    file_text = "紫晶轨迹符号用于路径验证。"
    path, file_id, item = create_file(client, exp, owner, "原图.jpg", photo, file_text)
    assert original_consent(client, item, owner, photo, file_text).status_code == 409
    authorize(client, path, file_id, owner, file_text)
    assert original_consent(client, item, reader, photo, file_text).status_code == 403
    assert original_consent(client, item, owner, b"wrong", file_text).status_code == 409
    r = original_consent(client, item, owner, photo, file_text)
    assert r.status_code == 200, r.text
    assert r.json()["publication"]["original"]["status"] == "authorized"
    assert search(client, "原图.jpg", exp) is None
    confirm(client, exp, owner)
    assert client.get(item + "/analysis", headers=reviewer).json()["publication"]["original"]["can_review"]
    assert approve(client, exp, reviewer, [], [file_id]).status_code == 422
    assert approve(client, exp, reviewer, [file_id], [file_id]).status_code == 200
    found = search(client, "原图.jpg", exp)
    source_id = found["id"]
    assert found["public_originals"] == [{"attachment_id": file_id, "filename": "原图.jpg",
        "original": {"media_type": "image/jpeg", "byte_size": len(photo), "previewable": True}}]
    assert search(client, "合成附件验收", exp)["public_originals"] == found["public_originals"]
    url = f"/api/sources/{source_id}/attachments/{file_id}/original"
    r = client.get(url, headers=reader)
    assert r.status_code == 200 and r.content == photo
    assert r.headers["Content-Type"] == "application/octet-stream"
    assert r.headers["Content-Disposition"].startswith("attachment;") and "UTF-8''" in r.headers["Content-Disposition"]
    assert r.headers["Cache-Control"] == "no-store" and r.headers["X-Content-Type-Options"] == "nosniff"
    r = client.get(url, params={"preview": True})
    assert r.status_code == 200 and r.content == photo and r.headers["Content-Type"] == "image/jpeg"
    assert r.headers["Content-Disposition"].startswith("inline;")
    assert client.get(f"/api/sources/{source_id+1}/attachments/{file_id}/original").status_code == 404
    assert client.get(item + "/download", headers=reader).status_code == 403
    assert client.get(f"/api/sources/{source_id}").json()["published_attachments"][0]["original"]["previewable"]
    answer = ask(client, exp, reader)
    assert any(c["id"] == source_id and c.get("attachment_filename") == "原图.jpg" for c in answer["citations"])
    assert original_consent(client, item, owner, photo, file_text, False).status_code == 200
    assert client.get(url).status_code == 404 and client.get(url + "?preview=true").status_code == 404
    assert search(client, "原图.jpg", exp)["public_originals"] == []
    assert client.get(f"/api/sources/{source_id}").json()["published_attachments"][0]["text"] == file_text
    assert client.get(item + "/download", headers=owner).content == photo
    assert not client.get(f"/api/answers/{answer['answer_id']}", headers=reader).json()["evidence_unavailable"]


def test_legacy_text_only_denied_and_original_requires_fresh_selection(client, tokens):
    owner, reviewer, admin = [tokens(n) for n in ("contributor_demo", "reviewer_demo", "admin_demo")]
    exp = create_draft(client, owner, TERM)
    data = PUBLIC_TEXT.encode()
    path, file_id, item = create_file(client, exp, owner, "原件测试.txt", data, PUBLIC_TEXT)
    authorize(client, path, file_id, owner)
    confirm(client, exp, owner)
    assert approve(client, exp, reviewer, [file_id], [file_id]).status_code == 409
    assert approve(client, exp, reviewer, [file_id], []).status_code == 200
    found = search(client, "原件测试.txt", exp)
    url = f"/api/sources/{found['id']}/attachments/{file_id}/original"
    assert client.get(url).status_code == 404
    assert client.post(f"/api/experiences/{exp}/revise", headers=owner).status_code == 200
    assert original_consent(client, item, owner, data, PUBLIC_TEXT).status_code == 200
    confirm(client, exp, owner)
    assert approve(client, exp, reviewer, [file_id], [file_id]).status_code == 200
    assert client.get(url).content == data
    assert client.get(url + "?preview=true").status_code == 404
    # Revisions immediately hide originals and require fresh explicit approval.
    assert client.post(f"/api/experiences/{exp}/revise", headers=owner).status_code == 200
    assert client.get(url).status_code == 404
    confirm(client, exp, owner)
    assert approve(client, exp, reviewer, [file_id], []).status_code == 200
    assert client.get(url).status_code == 404
    assert client.post(f"/api/experiences/{exp}/revise", headers=owner).status_code == 200
    confirm(client, exp, owner)
    assert approve(client, exp, reviewer, [file_id], [file_id]).status_code == 200
    assert client.get(url).content == data
    r = client.put(f"/api/sources/{found['id']}/permission", headers=admin,
                   json={"permission": "prohibited", "reason": "合成权限撤回验证"})
    assert r.status_code == 200, r.text
    assert client.get(url).status_code == 404
