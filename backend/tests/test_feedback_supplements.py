from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi import HTTPException

from app import main


def create_case(client, headers):
    source = next(row for row in client.get("/api/search").json()["results"] if row["source_code"] == "M1")
    description = "需要核查本学期的课程资料是否仍然适用。"
    result = client.post("/api/feedback", headers=headers, json={
        "target_type": "source", "target_id": source["id"], "category": "outdated", "description": description,
    })
    assert result.status_code == 200, result.text
    return result.json()["feedback_id"], description


def request_evidence(client, path, reviewer, note):
    result = client.patch(path, headers=reviewer, json={"status": "needs_more_evidence", "handling_note": note})
    assert result.status_code == 200, result.text
    return result.json()["handled_at"]


def listed_case(client, headers, feedback_id):
    return next(item for item in client.get("/api/feedback", headers=headers).json()["results"]
                if item["id"] == feedback_id)


def test_supplement_requeues_original_case_with_restricted_chronological_history(client, tokens):
    owner, peer, reviewer, admin = (tokens(name) for name in (
        "reader_demo", "contributor_demo", "reviewer_demo", "admin_demo",
    ))
    feedback_id, original = create_case(client, owner)
    path = f"/api/feedback/{feedback_id}"

    assert listed_case(client, owner, feedback_id)["can_supplement"] is False
    assert client.post(f"{path}/supplements", headers=owner,
                       json={"description": "暂时没有收到补证请求", "requested_at": None}).status_code == 409
    reviewer_note = "请补充本学期公告的发布位置。"
    timestamp = request_evidence(client, path, reviewer, reviewer_note)
    before = listed_case(client, owner, feedback_id)
    assert before["can_supplement"] is True
    assert listed_case(client, reviewer, feedback_id)["can_supplement"] is False
    assert client.get(f"{path}/history", headers=peer).status_code == 404
    assert client.get(f"{path}/history").status_code == 401
    payload = {"description": "已在课程主页的教学通知区核实一份新公告。", "requested_at": timestamp}
    for unauthorized in (peer, reviewer, admin):
        assert client.post(f"{path}/supplements", headers=unauthorized, json=payload).status_code == 404
    assert client.post(f"{path}/supplements", headers=owner,
                       json=payload | {"description": "  abc  "}).status_code == 422
    assert client.post(f"{path}/supplements", headers=owner,
                       json=payload | {"description": "包含私人联系地址 person@example.org"}).status_code == 422
    assert listed_case(client, owner, feedback_id)["status"] == "needs_more_evidence"

    response = client.post(f"{path}/supplements", headers=owner, json=payload)
    assert response.status_code == 200, response.text
    assert response.json() == {"id": feedback_id, "status": "pending"}
    after = listed_case(client, owner, feedback_id)
    assert after["feedback_code"] == before["feedback_code"]
    assert after["description"] == original
    assert after["handling_note"] == reviewer_note
    assert not after["can_supplement"]
    assert listed_case(client, reviewer, feedback_id)["status"] == "pending"

    owner_history = client.get(f"{path}/history", headers=owner).json()["results"]
    assert client.get(f"{path}/history", headers=reviewer).json()["results"] == owner_history
    assert [(row["type"], row["status"], row["description"]) for row in owner_history] == [
        ("review", "needs_more_evidence", reviewer_note),
        ("supplement", "pending", payload["description"]),
    ]
    assert all(set(row) == {"type", "status", "description", "created_at"} for row in owner_history)
    closed = client.patch(path, headers=reviewer,
                          json={"status": "maintained", "handling_note": "已核验新公告，原记录仍适用。"})
    assert closed.status_code == 200
    assert client.post(f"{path}/supplements", headers=owner,
                       json=payload | {"description": "这是结案后的另一段补充说明。"}).status_code == 409
    history = client.get(f"{path}/history", headers=owner).json()["results"]
    assert history[:2] == owner_history
    assert history[-1]["status"] == "maintained"
    logs = client.get("/api/admin/logs", headers=admin,
                      params={"target_type": "feedback", "target_id": feedback_id}).json()["operation_logs"]
    assert [item["action"] for item in logs] == ["feedback.handle", "feedback.supplement", "feedback.handle"]
    assert logs[1]["details"]["requested_at"] == timestamp


def test_concurrent_reply_and_retries_create_one_event_for_the_current_request(client, tokens):
    owner, reviewer = (tokens(name) for name in ("reader_demo", "reviewer_demo"))
    feedback_id, _ = create_case(client, owner)
    path = f"/api/feedback/{feedback_id}"
    old_stamp = request_evidence(client, path, reviewer, "请补充课程说明。")
    new_stamp = request_evidence(client, path, reviewer, "请补充本学期时间和出处。")
    body = {"description": "学生手册附录记载了本学期材料的出处。", "requested_at": old_stamp}
    assert client.post(f"{path}/supplements", headers=owner, json=body).status_code == 409
    body["requested_at"] = new_stamp
    ready = Barrier(2)

    def submit():
        ready.wait(timeout=5)
        return client.post(f"{path}/supplements", headers=owner, json=body)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = (future.result(timeout=10) for future in [executor.submit(submit), executor.submit(submit)])
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == {"id": feedback_id, "status": "pending"}
    history = client.get(f"{path}/history", headers=owner).json()["results"]
    assert sum(row["type"] == "supplement" for row in history) == 1

    later_stamp = request_evidence(client, path, reviewer, "请再补充公告的版本编号。")
    replay = client.post(f"{path}/supplements", headers=owner, json=body)
    assert replay.json()["status"] == "needs_more_evidence"
    assert listed_case(client, owner, feedback_id)["handled_at"] == later_stamp
    current = client.post(f"{path}/supplements", headers=owner, json=body | {"requested_at": later_stamp})
    assert current.json()["status"] == "pending"
    history = client.get(f"{path}/history", headers=owner).json()["results"]
    assert sum(row["type"] == "supplement" for row in history) == 2


def test_failed_audit_write_rolls_back_reply_and_preserves_waiting_state(client, tokens, monkeypatch):
    owner, reviewer = (tokens(name) for name in ("reader_demo", "reviewer_demo"))
    feedback_id, _ = create_case(client, owner)
    path = f"/api/feedback/{feedback_id}"
    stamp = request_evidence(client, path, reviewer, "请提供公告编号。")
    body = {"description": "补充公告编号为演示验收附件甲。", "requested_at": stamp}

    def write_failed(*_args, **_kwargs):
        raise HTTPException(status_code=503, detail="模拟操作记录写入失败")

    with monkeypatch.context() as scoped:
        scoped.setattr(main, "_record_operation", write_failed)
        assert client.post(f"{path}/supplements", headers=owner, json=body).status_code == 503
    assert listed_case(client, owner, feedback_id)["can_supplement"] is True
    assert len(client.get(f"{path}/history", headers=owner).json()["results"]) == 1
    assert client.post(f"{path}/supplements", headers=owner, json=body).json()["status"] == "pending"
