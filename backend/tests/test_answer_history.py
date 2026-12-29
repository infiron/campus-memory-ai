from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi import HTTPException
from sqlalchemy import event, select

from app.database import SessionLocal, engine
from app.models import AnswerRecord, EvidenceLink, User


def test_history_is_private_paginated_and_excludes_guest_answers(client, tokens):
    owner, peer, admin = (tokens(name) for name in ("reader_demo", "reviewer_demo", "admin_demo"))

    def ask(question, headers=None):
        response = client.post("/api/qa", headers=headers, json={"question": question})
        assert response.status_code == 200, response.text
        return response.json()

    first = ask("历史验收甲：量子拓扑课程要准备哪些练习？", owner)
    guest = ask("访客问题乙：能查询相对论课程成绩吗？")
    other = ask("他人问题丙：数论课程怎么准备？", peer)
    second = ask("历史验收丁：新生研讨课怎么准备？", owner)
    path = f"/api/answers/{first['answer_id']}"
    assert client.get("/api/answers").status_code == 401
    assert client.get(path).status_code == 401
    missing = client.get("/api/answers/2147483647", headers=owner)
    assert missing.status_code == 404
    for outsider in (peer, admin):
        denied = client.get(path, headers=outsider)
        assert denied.status_code == 404 and denied.json() == missing.json()
        feedback = client.post("/api/feedback", headers=outsider, json={
            "target_type": "answer", "target_id": first["answer_id"], "category": "incorrect",
            "description": "不能通过反馈探测其他人的历史回答。",
        })
        assert feedback.status_code == 404
    for answer in (guest, other):
        assert client.get(f"/api/answers/{answer['answer_id']}", headers=owner).status_code == 404

    recent = client.get("/api/answers", headers=owner, params={"limit": 1})
    assert recent.headers["Cache-Control"] == "private, no-store"
    assert recent.json()["results"][0]["id"] == second["answer_id"]
    page_two = client.get("/api/answers", headers=owner, params={"limit": 1, "page": 2}).json()
    assert page_two["results"][0]["id"] == first["answer_id"]
    assert set(page_two["results"][0]) == {"id", "question", "course_name", "term", "created_at"}

    detail = client.get(path, headers=owner)
    assert detail.status_code == 200, detail.text
    assert detail.headers["Cache-Control"] == "private, no-store"
    assert detail.json()["question"] == first["question"]
    assert detail.json()["answer"] == first["answer"]
    assert detail.json()["evidence_unavailable"] is False


def test_permanent_deletion_erases_owned_history_and_citations_atomically(client, tokens):
    owner, peer, admin = (tokens(name) for name in ("reader_demo", "reviewer_demo", "admin_demo"))
    source = client.get("/api/search").json()["results"][0]
    question = "删除验收：这段私人提问应从历史记录中清除。"
    answer_text = "这是需要永久删除的历史回答内容。"
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.username == "reader_demo"))
        answer = AnswerRecord(user_id=user_id, question=question, answer_text=answer_text,
                              course_id=source["course_id"], term=source["term"], note="需清除的范围说明",
                              helpfulness="helpful", sufficiency="limited", evidence_gap=False)
        db.add(answer)
        db.flush()
        answer_id = answer.id
        db.add(EvidenceLink(answer_id=answer_id, source_id=source["id"], claim="需清除的引用快照"))
        db.commit()

    path = f"/api/answers/{answer_id}"
    payload = {"target_type": "answer", "target_id": answer_id, "category": "incorrect",
               "description": "我要保留此前单独提交的反馈说明。"}
    feedback = client.post("/api/feedback", headers=owner, json=payload)
    assert feedback.status_code == 200, feedback.text
    assert client.delete(path).status_code == 401
    assert client.delete(path, headers=peer).status_code == 404
    assert client.delete(path, headers=admin).status_code == 404
    assert client.get(path, headers=owner).json()["answer"] == answer_text
    counts_before = client.get("/api/admin/metrics", headers=admin).json()["answer_votes"]

    def fail_evidence_delete(_conn, _cursor, statement, *_args):
        if statement.startswith("DELETE FROM evidence_links"):
            raise HTTPException(503, detail="模拟引用快照删除失败")

    event.listen(engine, "before_cursor_execute", fail_evidence_delete)
    try:
        assert client.delete(path, headers=owner).status_code == 503
    finally:
        event.remove(engine, "before_cursor_execute", fail_evidence_delete)
    assert client.get(path, headers=owner).json()["answer"] == answer_text

    ready = Barrier(2)

    def remove():
        ready.wait(timeout=5)
        return client.delete(path, headers=owner)

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [executor.submit(remove), executor.submit(remove)]
        responses = [request.result(timeout=10) for request in requests]
    assert sorted(response.status_code for response in responses) == [204, 404]
    assert not next(response for response in responses if response.status_code == 204).content
    assert client.get(path, headers=owner).status_code == 404
    assert client.put(path + "/vote", headers=owner, json={"vote": "helpful"}).status_code == 404
    assert client.post("/api/feedback", headers=owner, json=payload).status_code == 404
    history = client.get("/api/answers", headers=owner).json()
    assert all(row["id"] != answer_id and row["question"] != question for row in history["results"])
    counts = client.get("/api/admin/metrics", headers=admin).json()["answer_votes"]
    assert counts == counts_before | {"helpful": counts_before["helpful"] - 1}

    with SessionLocal() as db:
        reserved = db.get(AnswerRecord, answer_id)
        assert reserved.deleted_at and reserved.user_id is None
        assert (reserved.question, reserved.answer_text, reserved.note, reserved.model_mode) == ("", "", "", "")
        assert reserved.term is None and reserved.course_id is None and reserved.helpfulness is None
        assert db.scalar(select(EvidenceLink.id).where(EvidenceLink.answer_id == answer_id)) is None
    cases = client.get("/api/feedback", headers=owner).json()["results"]
    assert any(row["id"] == feedback.json()["feedback_id"] and row["description"] == payload["description"]
               for row in cases)
    followup = client.post("/api/qa", headers=owner, json={"question": "删除后的新验收问题。"}).json()
    assert followup["answer_id"] != answer_id
