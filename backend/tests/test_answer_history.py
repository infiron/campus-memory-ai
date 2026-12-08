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
