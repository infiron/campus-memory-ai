from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import event, select

from app import main
from app.database import SessionLocal
from app.models import FeedbackGovernanceExecution, OperationLog, SourceRecord
from test_ai_workflow import feedback_case, mock, pilot, process, workflow, workflow_token


def test_owner_replacement_requires_current_proof_and_preserves_answer(client, tokens, monkeypatch):
    owner, reviewer, outsider = (tokens(name) for name in ("reader_demo", "reviewer_demo", "contributor_demo"))
    course = next(item for item in client.get("/api/courses").json() if item["name"] == "线性代数")
    body = {"course_id": course["id"], "question": "线性代数期末如何复习？"}
    choose = 0
    real = main.answer_from_evidence

    async def answer(question, evidence):
        primary = [item for item in evidence if item["citation_use"] == "primary"]
        assert len(primary) >= 2
        return await real(question, [primary[choose]])

    monkeypatch.setattr(main, "answer_from_evidence", answer)
    first = client.post("/api/qa", headers=owner, json=body).json()
    original = f"/api/answers/{first['answer_id']}"
    saved = client.get(original, headers=owner).json()
    report = client.post("/api/feedback", headers=owner, json={"target_type":"answer",
        "target_id":first["answer_id"], "category":"incorrect", "description":"请核对合成回答引用"})
    assert report.status_code == 200, report.text
    case = report.json()["feedback_id"]
    path = f"/api/feedback/{case}"
    note = {"status": "updated", "handling_note": "已核验并关联更正回答。"}
    assert client.patch(path, headers=reviewer, json=note).status_code == 409
    assert client.post(path+"/replacement", headers=outsider, json={"answer_id":first["answer_id"]}).status_code == 404
    assert client.patch(path, headers=reviewer, json={"status":"disputed","handling_note":"存在引用争议"}).status_code == 422
    disposition = {"status":"disputed", "handling_note":"来源与结论需要复核。",
                   "dispute":{"category":"applicability","next_action":"request_review",
                              "source_id":first["citations"][0]["id"]}}
    assert client.patch(path, headers=reviewer, json=disposition).status_code == 200
    with SessionLocal() as db:
        first_decision = db.scalar(select(OperationLog).where(
            OperationLog.target_type == "feedback", OperationLog.target_id == str(case),
            OperationLog.action == "feedback.handle")).id
    choose = 1
    new = client.post("/api/qa", headers=owner, json=body).json()["answer_id"]
    proof = client.post(path+"/replacement", headers=owner, json={"answer_id":new})
    assert proof.status_code == 200, proof.text
    proof_id = proof.json()["id"]
    assert client.post(path+"/replacement", headers=owner, json={"answer_id":new}).json()["id"] == proof_id
    reopen = {"decision_id":first_decision,"proof_id":proof_id,"reason":"提交了经核验的新回答作为依据。"}
    assert client.post(path+"/reopen", headers=owner, json=reopen).status_code == 403

    def fail(db, *_):
        if any(isinstance(row, OperationLog) and row.action == "feedback.reopen" for row in db.new):
            raise RuntimeError("synthetic reopening rollback")

    event.listen(SessionLocal, "before_flush", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic reopening rollback"):
            client.post(path+"/reopen", headers=reviewer, json=reopen)
    finally:
        event.remove(SessionLocal, "before_flush", fail)
    assert client.get(path+"/history", headers=owner).json()["results"][-1]["status"] == "disputed"
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: client.post(path+"/reopen", headers=reviewer, json=reopen), range(2)))
    assert sorted(row.json()["reopened"] for row in replies) == [False, True]
    with SessionLocal() as db:
        reopening_event = db.scalar(select(OperationLog).where(OperationLog.target_type == "feedback",
            OperationLog.target_id == str(case), OperationLog.action == "feedback.reopen"))
        reopened_id = reopening_event.id
        assert not db.scalar(select(FeedbackGovernanceExecution.id).where(FeedbackGovernanceExecution.feedback_id == case))
    assert client.patch(path, headers=reviewer, json=note | {"resolution_log_id":proof_id}).status_code == 409
    closed = client.patch(path, headers=reviewer, json=note | {
        "expected_event_id":reopened_id,"resolution_log_id":proof_id})
    assert closed.status_code == 200, closed.text
    current = client.get(original, headers=owner).json()
    assert current["replacement_answer_id"] == new
    assert current["answer"] == saved["answer"] and current["citations"] == saved["citations"]
    assert client.get(original, headers=reviewer).status_code == 404
    history = client.get(path+"/history", headers=owner).json()["results"]
    assert [row["type"] for row in history] == ["review","reopen","review"]
    assert "replacement_id" not in str(client.get(path+"/resolutions?status=updated",headers=reviewer).json())
    assert client.delete(f"/api/answers/{new}",headers=owner).status_code == 204
    assert "replacement_answer_id" not in client.get(original, headers=owner).json()


def test_appeal_reopening_preserves_existing_governance_receipts(workflow, monkeypatch):
    client, roles = workflow
    case, _, _, _ = feedback_case(workflow)
    mock(monkeypatch)
    process()
    path = f"/api/feedback/{case}"
    assert client.patch(path, headers=roles["reviewer"], json={
        "status":"maintained", "handling_note":"合成记录原有处理结论"}).status_code == 200
    decisions = client.get("/api/ai-workflow/appeals", headers=roles["reader"]).json()["decisions"]
    prior = next(item for item in decisions if item["workflow"] == "feedback" and item["target_id"] == case)
    appeal = client.post("/api/ai-workflow/appeals", headers=roles["reader"],
                         json={"decision_id":prior["id"],"reason":"请复核当前争议的合成资料"})
    assert appeal.status_code == 201
    aid = appeal.json()["id"]
    body = {"decision_id":prior["id"], "appeal_id":aid, "reason":"根据书面复核结论重新核查。"}
    assert client.post(path+"/reopen", headers=roles["reviewer"], json=body).status_code == 409
    resolved = client.patch(f"/api/ai-workflow/appeals/{aid}", headers=workflow_token(client,"super_admin"),
        json={"outcome":"revalidation_needed", "reason":"重新核验合成材料和适用范围。"})
    assert resolved.status_code == 200
    assert client.post(path+"/reopen", headers=roles["reviewer"], json=body).json()["reopened"]
    with SessionLocal() as db:
        receipts = list(db.scalars(select(FeedbackGovernanceExecution).where(
            FeedbackGovernanceExecution.feedback_id == case)))
        assert len(receipts) == 1 and receipts[0].action == "request_evidence"
        assert db.get(OperationLog, prior["id"]).details["status"] == "maintained"


def test_reopen_requires_new_current_same_scope_evidence(client, tokens):
    owner, reviewer = (tokens(name) for name in ("reader_demo", "reviewer_demo"))
    target = next(row for row in client.get("/api/search").json()["results"] if row["source_code"] == "M1")
    submitted = client.post("/api/feedback",headers=owner,json={
        "target_type":"source","target_id":target["id"],"category":"incorrect","description":"合成新依据复核测试"})
    assert submitted.status_code == 200, submitted.text
    path = "/api/feedback/" + str(submitted.json()["feedback_id"])
    assert client.patch(path,headers=reviewer,json={"status":"maintained","handling_note":"已核查原始记录"}).status_code == 200
    case = next(row for row in client.get("/api/feedback",headers=owner).json()["results"] if row["id"] == submitted.json()["feedback_id"])
    data = {"decision_id":case["event_id"],"reason":"核查结案后新增的同校同课材料"}
    assert client.post(path+"/reopen",headers=reviewer,json=data | {"evidence_source_id":target["id"]}).status_code == 409
    with SessionLocal.begin() as db:
        source = db.get(SourceRecord, target["id"])
        record = SourceRecord(source_code="P5B-NEW-EVIDENCE", title="合成结案后新依据",
                              course_id=source.course_id, school=source.school, term=source.term,
                              course_name=source.course_name, permission="link_only", status="active",
                              content_excerpt="合成补充说明，请核对材料适用范围。", demo_data=True)
        db.add(record)
        db.flush()
        source_id = record.id
    data["evidence_source_id"] = source_id
    assert client.post(path+"/reopen",headers=reviewer,json=data).status_code == 409
    with SessionLocal.begin() as db:
        db.get(SourceRecord,source_id).permission = "full_text_allowed"
    assert client.post(path+"/reopen",headers=reviewer,json=data).json()["reopened"]
