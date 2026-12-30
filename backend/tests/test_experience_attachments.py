"""Private attachment lifecycle with synthetic files and real API authentication."""
from dataclasses import replace
from urllib.parse import quote

import pytest

from app import experience_attachments as attachments
from app.database import SessionLocal
from app.models import ExperienceAttachment, User
from app.security import hash_password
from test_file_import import sample_image, image_bytes, text_pdf, word_document


def create_draft(client, owner, term="附件验收"):
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "离散数学")
    result = client.post("/api/experiences", headers=owner, json={
        "course_id": course["id"], "term": term,
        "raw_text": "合成附件验收：通过例题复习课程知识与难点。"
    })
    assert result.status_code == 200, result.text
    return result.json()["experience"]["id"]


def upload(client, path, token, name, data):
    return client.post(path, headers={**token, "X-Attachment-Name": quote(name, safe="")}, content=data)


def confirm(client, exp, owner):
    response = client.post(f"/api/experiences/{exp}/confirm", headers=owner,
                           json={"confirm": True, "publication_authorized": True})
    assert response.status_code == 200, response.text


def review(client, exp, reviewer, action):
    response = client.post(f"/api/experiences/{exp}/review", headers=reviewer,
                           json={"action": action, "reason": "合成附件验收",
                                 "claim_group": "合成附件验收复习方法"})
    assert response.status_code == 200, response.text


def test_private_attachment_roundtrip_and_review(client, tokens):
    owner, reviewer, reader = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "reader_demo"))
    exp = create_draft(client, owner)
    path = f"/api/experiences/{exp}/attachments"
    original = image_bytes(sample_image())
    name = "原始课程笔记.png"
    assert client.get(path, headers=owner).json()["results"] == []
    assert client.get(path).status_code == 401
    assert client.get(path, headers=reviewer).status_code == 403
    assert upload(client, path, reviewer, name, original).status_code == 403
    result = upload(client, path, owner, name, original)
    assert result.status_code == 200, result.text
    meta = result.json()
    file_id = meta["id"]
    assert meta["filename"] == name and meta["byte_size"] == len(original) and not meta["submitted"]
    assert "content" not in meta
    assert upload(client, path, owner, name, original).json()["id"] == file_id
    assert len(client.get(path, headers=owner).json()["results"]) == 1
    download = f"{path}/{file_id}/download"
    assert client.get(download, headers=owner).content == original
    assert client.get(download, headers=reviewer).status_code == 403
    assert client.get(download, headers=reader).status_code == 403
    assert client.get(download).status_code == 401
    assert client.get(f"/api/experiences/{exp}/attachments/99999999/download", headers=owner).status_code == 404
    another = create_draft(client, owner, "附件验收隔离")
    assert client.get(f"/api/experiences/{another}/attachments/{file_id}/download", headers=owner).status_code == 404

    confirm(client, exp, owner)
    result = client.get(path, headers=reviewer)
    assert result.status_code == 200, result.text
    assert result.json()["results"][0]["submitted"]
    retrieved = client.get(download, headers=reviewer)
    assert retrieved.content == original
    assert retrieved.headers["Content-Disposition"].startswith("attachment;")
    assert quote(name, safe="") in retrieved.headers["Content-Disposition"]
    assert retrieved.headers["Cache-Control"] == "private, no-store"
    assert retrieved.headers["X-Content-Type-Options"] == "nosniff"
    assert retrieved.headers["Content-Type"] == "application/octet-stream"
    assert upload(client, path, owner, "late.txt", b"private").status_code == 409
    assert client.delete(f"{path}/{file_id}", headers=owner).status_code == 409
    assert client.delete(f"{path}/{file_id}", headers=reviewer).status_code == 403

    review(client, exp, reviewer, "return")
    assert client.get(path, headers=reviewer).status_code == 403
    assert client.delete(f"{path}/{file_id}", headers=owner).status_code == 409
    add = upload(client, path, owner, "补充.txt", "补充课程复习说明".encode())
    assert add.status_code == 200, add.text
    confirm(client, exp, owner)
    assert len(client.get(path, headers=reviewer).json()["results"]) == 2
    review(client, exp, reviewer, "approve")
    assert client.get(download, headers=reviewer).content == original
    assert client.get(download, headers=reader).status_code == 403
    assert name not in client.get("/api/search", params={"q": "原始课程笔记"}).text
    assert name not in client.get(f"/api/experiences/{exp}", headers=owner).text
    with SessionLocal() as db:
        file = db.get(ExperienceAttachment, file_id)
        assert file.content == original and file.submitted_at is not None


@pytest.mark.parametrize("name, content, expected", [
    ("../escape.txt", b"bad", 422), ("a/b.txt", b"bad", 422),
    ("CON.txt", b"bad", 422),
    ("evil.exe", b"MZ", 415), ("empty.txt", b"", 422),
    ("fake.png", b"not a png", 422), ("a.txt", b"\x00text", 422),
    ("a.docx", b"fake document", 422),
    ("a\r\n.txt", b"bad", 422),
])
def test_invalid_files(client, tokens, name, content, expected):
    owner = tokens("contributor_demo")
    path = f"/api/experiences/{create_draft(client, owner)}/attachments"
    assert upload(client, path, owner, name, content).status_code == expected


def test_limits_retry_deletion_and_feature_gate(client, tokens, monkeypatch):
    monkeypatch.setattr(attachments, "MAX_BYTES", 1024 * 1024)
    monkeypatch.setattr(attachments, "MAX_TOTAL_BYTES", 2 * 1024 * 1024)
    monkeypatch.setattr(attachments, "MAX_FILES", 3)
    owner = tokens("contributor_demo")
    path = f"/api/experiences/{create_draft(client, owner)}/attachments"
    assert upload(client, path, owner, "huge.txt", b"a" * (attachments.MAX_BYTES + 1)).status_code == 413
    response = client.post(path, headers={**owner, "X-Attachment-Name": "stream.txt"},
                           content=iter([b"a" * attachments.MAX_BYTES, b"a"]))
    assert response.status_code == 413
    for i in range(2):
        assert upload(client, path, owner, f"{i}.txt", b"a" * attachments.MAX_BYTES).status_code == 200
    assert upload(client, path, owner, "over-total.txt", b"a").status_code == 413
    file = client.get(path, headers=owner).json()["results"][0]
    assert client.delete(f"{path}/{file['id']}", headers=owner).status_code == 200
    for name, data in [("notes.pdf", text_pdf()), ("notes.docx", word_document("<test/>"))]:
        assert upload(client, path, owner, name, data).status_code == 200
    assert upload(client, path, owner, "fourth.txt", b"a").status_code == 413
    monkeypatch.setattr(attachments, "settings", replace(attachments.settings, file_import_enabled=False))
    assert not client.get(path, headers=owner).json()["can_upload"]
    assert upload(client, path, owner, "disabled.txt", b"a").status_code == 503


def test_other_contributor_and_rejected_scope(client, tokens):
    owner, reviewer, admin = (tokens(name) for name in ("contributor_demo", "reviewer_demo", "super_admin_demo"))
    with SessionLocal() as db:
        db.add(User(username="attachment_other_synthetic", display_name="附件测试其他贡献者",
                    password_hash=hash_password("demo123!"), roles=["reader", "contributor"]))
        db.commit()
    other = tokens("attachment_other_synthetic")
    exp = create_draft(client, owner)
    path = f"/api/experiences/{exp}/attachments"
    assert upload(client, path, other, "forbidden.txt", b"private").status_code == 403
    file = upload(client, path, owner, "actual.txt", b"original file").json()
    download = f"{path}/{file['id']}/download"
    confirm(client, exp, owner)
    assert client.get(path, headers=other).status_code == 403
    assert client.get(download, headers=other).status_code == 403
    assert client.delete(f"{path}/{file['id']}", headers=other).status_code == 403
    review(client, exp, reviewer, "reject")
    assert client.get(download, headers=reviewer).status_code == 403
    assert client.get(download, headers=admin).content == b"original file"
