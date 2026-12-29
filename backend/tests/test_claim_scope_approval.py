import pytest

from test_claim_review import catalog_course, detail


@pytest.mark.parametrize("term", ["未知", " 未注明学期 ", "学期未知", "不限"])
def test_unknown_term_requires_explicit_reviewed_scope(client, tokens, term):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    course = catalog_course(client)
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": course["id"], "term": term, "raw_text": "合成材料：期末考试采用闭卷笔试。",
    })
    assert created.status_code == 200
    path = f"/api/experiences/{created.json()['experience']['id']}"
    assert client.post(path + "/confirm", headers=owner, json={
        "confirm": True, "publication_authorized": True,
    }).status_code == 200
    assert client.post(path + "/review", headers=reviewer, json={
        "action": "approve", "claim_group": "期末考试形式",
    }).status_code == 422
    pending = client.get(path, headers=owner).json()
    assert pending["status"] == "pending_review" and pending["source_id"] is None


def test_explicit_general_advice_can_be_approved_without_term(client, tokens):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    course = catalog_course(client)
    created = client.post("/api/experiences", headers=owner, json={
        "course_id": course["id"], "term": "未知", "raw_text": "我建议复习时逐步核对消元过程。",
    })
    path = f"/api/experiences/{created.json()['experience']['id']}"
    assert client.post(path + "/confirm", headers=owner, json={
        "confirm": True, "publication_authorized": True,
    }).status_code == 200
    result = client.post(path + "/review", headers=reviewer, json={
        "action": "approve", "claim_group": "消元复习建议",
        "claim_review": {"scope": "general_advice", "origin": "unverified", "basis": "已核查为一般复习建议"},
    })
    assert result.status_code == 200, result.text
    source = detail(client, {"id": result.json()["experience"]["source_id"]})
    assert source["agreement"]["scope"] == "general_advice"
