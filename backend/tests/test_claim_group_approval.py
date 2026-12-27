import pytest


@pytest.mark.parametrize("group", ["", " \t ", "未知", " UNKNOWN ", "不详", "未注明", "未指定", "n/a", "general_course_experience"])
def test_approval_requires_a_specific_claim(client, tokens, group):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    course = client.get("/api/courses").json()[0]
    created = client.post("/api/experiences", headers=owner, json={"course_id": course["id"], "term": "2026春",
        "raw_text": "合成验收材料：线性方程的消元练习需要逐步核对。"}).json()["experience"]["id"]
    path = f"/api/experiences/{created}"
    assert client.post(path + "/confirm", headers=owner, json={"confirm": True, "publication_authorized": True}).status_code == 200
    rejected = client.post(path + "/review", headers=reviewer, json={"action": "approve", "claim_group": group})
    assert rejected.status_code == 422
    pending = client.get(path, headers=owner).json()
    assert pending["status"] == "pending_review" and pending["source_id"] is None
    assert client.post(path + "/review", headers=owner, json={"action": "approve", "claim_group": "线性方程消元步骤"}).status_code == 403
    approved = client.post(path + "/review", headers=reviewer, json={"action": "approve", "claim_group": " 线性方程消元步骤 "})
    assert approved.status_code == 200
    assert client.get(f"/api/sources/{approved.json()['experience']['source_id']}").json()["claim_group"] == "线性方程消元步骤"
