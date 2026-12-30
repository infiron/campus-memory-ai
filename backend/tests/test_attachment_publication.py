"""End-to-end public attachment policy and retrieval, using synthetic records only."""
import hashlib

from sqlalchemy import select

from app.database import SessionLocal
from app.models import ExperienceAttachmentAnalysis, EvidenceLink, SourceRecord
from test_experience_attachments import create_draft, upload, confirm


TERM = "2026秋"
PUBLIC_TEXT = ("早期练习段落仅供普通复习。\n" * 125) + "紫晶轨迹符号用于路径验证。"
PRIVATE_TEXT = "隐秘蓝鲸校验标记只供审核。"


def setup(client, owner, *, term=TERM):
    exp = create_draft(client, owner, term)
    path = f"/api/experiences/{exp}/attachments"
    public = upload(client, path, owner, "紫晶路径讲义.txt", PUBLIC_TEXT.encode()).json()
    private = upload(client, path, owner, "蓝鲸审核附件.txt", PRIVATE_TEXT.encode()).json()
    for item in (public, private):
        r = client.post(f"{path}/{item['id']}/analysis", headers=owner, json={})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "ready"
    return exp, path, public["id"], private["id"]


def authorize(client, path, file_id, owner, text=PUBLIC_TEXT):
    r = client.put(f"{path}/{file_id}/publication", headers=owner,
                   json={"authorize": True, "expected_text_sha256": hashlib.sha256(text.encode()).hexdigest()})
    assert r.status_code == 200, r.text
    assert r.json()["publication"]["authorized_text"] == text
    return r


def approve(client, exp, reviewer, ids):
    return client.post(f"/api/experiences/{exp}/review", headers=reviewer,
                       json={"action": "approve", "claim_group": "合成附件路径验证学习方法", "reason": "已核对合成公开许可",
                             "public_attachment_ids": ids})


def search(client, query, exp):
    response = client.get("/api/search", params={"q": query, "limit": 100})
    assert response.status_code == 200, response.text
    return next((row for row in response.json()["results"] if row["experience_id"] == exp), None)


def ask(client, exp, user, question="紫晶轨迹符号怎么使用？", term=TERM):
    with SessionLocal() as db:
        source = db.scalar(select(SourceRecord).where(SourceRecord.experience_id == exp))
        course_id = source.course_id
    response = client.post("/api/qa", headers=user, json={"question": question, "course_id": course_id, "term": term})
    assert response.status_code == 200, response.text
    return response.json()


def test_authorized_approved_attachment_search_qa_and_history(client, tokens):
    owner, admin, reader = [tokens(name) for name in ("contributor_demo", "admin_demo", "reader_demo")]
    exp, path, public, private = setup(client, owner)
    assert client.put(f"{path}/{public}/publication", headers=reader, json={"authorize": True}).status_code == 403
    assert client.put(f"{path}/{public}/publication", headers=owner,
                      json={"authorize": True, "expected_text_sha256": "0" * 64}).status_code == 409
    authorize(client, path, public, owner)
    assert search(client, "紫晶轨迹", exp) is None
    assert client.get(f"{path}/{public}/analysis", headers=admin).status_code == 403
    confirm(client, exp, owner)
    assert client.get(f"{path}/{public}/analysis", headers=admin).json()["publication"]["can_review"]
    assert client.get(f"{path}/{private}/analysis", headers=admin).json()["publication"]["status"] == "private"
    # Unauthorized or foreign attachment cannot be published; entire approval rolls back.
    bad = approve(client, exp, admin, [public, private])
    assert bad.status_code == 409, bad.text
    assert search(client, "紫晶轨迹", exp) is None
    approved = approve(client, exp, admin, [public])
    assert approved.status_code == 200, approved.text
    assert approved.json()["experience"]["status"] == "published"
    result = search(client, "紫晶轨迹", exp)
    assert result and result["public_attachment_count"] == 1
    assert "紫晶轨迹符号" in result["matched_attachments"][0]["excerpt"]
    assert search(client, "紫晶路径讲义.txt", exp)["id"] == result["id"]
    assert search(client, result["source_code"], exp)["id"] == result["id"]
    assert search(client, "隐秘蓝鲸", exp) is None
    detail = client.get(f"/api/sources/{result['id']}").json()
    assert detail["published_attachments"] == [{"attachment_id": public, "filename": "紫晶路径讲义.txt", "text": PUBLIC_TEXT}]
    assert "紫晶轨迹符号" not in detail["raw_text"]
    assert client.get(f"{path}/{public}/download", headers=reader).status_code == 403
    assert client.get(f"{path}/{public}/analysis", headers=reader).status_code == 403

    response = ask(client, exp, reader)
    cite = next(c for c in response["citations"] if c["id"] == result["id"])
    assert cite["attachment_filename"] == "紫晶路径讲义.txt"
    assert cite["quote"] == "紫晶轨迹符号用于路径验证。"
    assert response["sufficiency"] != "supported"
    assert "隐秘蓝鲸" not in response["answer"]
    assert not any(c["id"] == result["id"] and c.get("attachment_filename")
                   for c in ask(client, exp, reader, term="2025秋")["citations"])
    with SessionLocal() as db:
        link = db.get(EvidenceLink, cite["evidence_link_id"])
        pointer = link.citation_snapshot["attachment"]
        assert PUBLIC_TEXT[pointer["start"]:pointer["end"]] == link.claim
        assert link.citation_snapshot["source_excerpt_span"] is None
        assert len(db.scalars(select(SourceRecord).where(SourceRecord.experience_id == exp)).all()) == 1
    history = client.get(f"/api/answers/{response['answer_id']}", headers=reader).json()
    assert not history["evidence_unavailable"]
    assert any(c.get("attachment_filename") == "紫晶路径讲义.txt" for c in history["citations"])

    # Withdrawal from the owner hides only the attachment and invalidates old citations.
    r = client.put(f"{path}/{public}/publication", headers=owner, json={"authorize": False})
    assert r.status_code == 200, r.text
    assert search(client, "紫晶轨迹", exp) is None
    assert client.get(f"/api/sources/{result['id']}").json()["published_attachments"] == []
    assert client.get(f"/api/answers/{response['answer_id']}", headers=reader).json()["evidence_unavailable"]
    assert not any(c["id"] == result["id"] and c.get("attachment_filename") for c in ask(client, exp, reader)["citations"])
    assert client.get(f"{path}/{public}/download", headers=owner).content == PUBLIC_TEXT.encode()


def test_snapshot_unchanged_on_reanalysis_and_permission_change(client, tokens):
    owner, reviewer, admin, reader = [tokens(n) for n in ("contributor_demo", "reviewer_demo", "admin_demo", "reader_demo")]
    exp, path, public, private = setup(client, owner)
    authorize(client, path, public, owner)
    # Simulate a different OCR language result; the frozen consent snapshot is independent.
    with SessionLocal.begin() as db:
        row = db.get(ExperienceAttachmentAnalysis, public)
        row.text = "仅重新识别的银杏新文本，不应公开。"
    confirm(client, exp, owner)
    data = client.get(f"{path}/{public}/analysis", headers=reviewer).json()
    assert data["text"].startswith("仅重新识别")
    assert data["publication"]["authorized_text"] == PUBLIC_TEXT
    assert approve(client, exp, reviewer, [public]).status_code == 200
    result = search(client, "紫晶轨迹", exp)
    assert result
    assert search(client, "银杏新文本", exp) is None
    # Parent permission controls document visibility, including existing history.
    answer = ask(client, exp, reader)
    assert any(c.get("attachment_filename") == "紫晶路径讲义.txt" and c["id"] == result["id"] for c in answer["citations"])
    r = client.put(f"/api/sources/{result['id']}/permission", headers=admin,
                   json={"permission": "prohibited", "reason": "合成许可撤回测试"})
    assert r.status_code == 200, r.text
    assert search(client, "紫晶路径讲义.txt", exp) is None
    assert client.get(f"{path}/{public}/analysis", headers=owner).json()["publication"]["status"] == "restricted"
    assert client.get(f"/api/sources/{result['id']}").status_code == 404
    assert client.get(f"/api/answers/{answer['answer_id']}", headers=reader).json()["evidence_unavailable"]


def test_unselected_and_legacy_attachments_remain_private(client, tokens):
    owner, reviewer = [tokens(n) for n in ("contributor_demo", "reviewer_demo")]
    exp, path, public, private = setup(client, owner)
    authorize(client, path, public, owner)
    confirm(client, exp, owner)
    # Omitted IDs are private even when the experience or another attachment is approved.
    assert approve(client, exp, reviewer, []).status_code == 200
    assert search(client, "紫晶轨迹", exp) is None
    assert client.put(f"{path}/{private}/publication", headers=owner,
                      json={"authorize": True, "expected_text_sha256": hashlib.sha256(PRIVATE_TEXT.encode()).hexdigest()}).status_code == 409


def test_withdraw_pending_and_privacy_guard(client, tokens):
    owner, reviewer = [tokens(n) for n in ("contributor_demo", "reviewer_demo")]
    exp, path, public, private = setup(client, owner)
    authorize(client, path, public, owner)
    contact = "合成测试联系 synthetic@example.invalid"
    file_id = upload(client, path, owner, "contact.txt", contact.encode()).json()["id"]
    r = client.post(f"{path}/{file_id}/analysis", headers=owner, json={})
    assert r.status_code == 200
    assert not r.json()["publication"]["can_authorize"]
    assert client.put(f"{path}/{file_id}/publication", headers=owner,
                      json={"authorize": True, "expected_text_sha256": hashlib.sha256(contact.encode()).hexdigest()}).status_code == 422
    confirm(client, exp, owner)
    assert client.put(f"{path}/{public}/publication", headers=owner, json={"authorize": False}).status_code == 200
    assert approve(client, exp, reviewer, [public]).status_code == 409
    assert search(client, "紫晶轨迹", exp) is None

def test_revision_requires_fresh_review_selection(client, tokens):
    owner, reviewer = [tokens(n) for n in ("contributor_demo", "reviewer_demo")]
    exp, path, public, private = setup(client, owner)
    authorize(client, path, public, owner)
    confirm(client, exp, owner)
    assert approve(client, exp, reviewer, [public]).status_code == 200
    assert search(client, "紫晶轨迹", exp)
    r = client.post(f"/api/experiences/{exp}/revise", headers=owner)
    assert r.status_code == 200, r.text
    assert search(client, "紫晶轨迹", exp) is None
    confirm(client, exp, owner)
    assert approve(client, exp, reviewer, []).status_code == 200
    assert search(client, "紫晶轨迹", exp) is None
    assert client.get(f"{path}/{public}/download", headers=owner).content == PUBLIC_TEXT.encode()
