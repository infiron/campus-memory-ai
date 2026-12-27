from test_claim_review import assessment, catalog_course, change_link, create_source, detail, revise_claim


def test_foreign_advice_is_labeled_and_cannot_support_local_fact(client, tokens):
    admin, reader = tokens("admin_demo"), tokens("reader_demo")
    course = catalog_course(client)
    foreign = client.post("/api/admin/courses", headers=admin, json={
        "school": "合成外校", "name": course["name"], "code": "FI3-BR04",
        "evidence_note": "合成目录", "reason": "核查跨校建议",
    }).json()
    phrase = "线性方程组消元步骤"
    local = create_source(client, admin, course, "br04-local", assessment(), claim_group=phrase,
                          content_excerpt=phrase + "需要逐步核查。")
    advice = create_source(client, admin, foreign, "br04-advice", assessment(scope="general_advice"),
                           claim_group=phrase, term="", content_excerpt=phrase + "建议逐步记录。")
    for source in (local, advice):
        change_link(client, admin, source, "verified")
    scoped = client.post("/api/qa", headers=reader, json={
        "course_id": course["id"], "term": "2026春", "question": phrase,
    }).json()
    assert all(row["id"] != advice["id"] for row in scoped["citations"])
    general = client.post("/api/qa", headers=reader, json={"question": phrase + "如何复习"}).json()
    result = next(row for row in general["citations"] if row["id"] == advice["id"])
    assert "一般建议" in result["scope_note"]
    assert "不能证明" in result["scope_note"]


def test_official_question_excludes_student_and_old_facts(client, tokens):
    admin, reader = tokens("admin_demo"), tokens("reader_demo")
    course = catalog_course(client)
    phrase = "期末成绩占比"
    official = create_source(client, admin, course, "br05-official", assessment(), claim_group=phrase,
                             source_type="official_document", official=True, current_official_fact=True,
                             content_excerpt="本学期的期末成绩占比为60%。")
    subjective = create_source(client, admin, course, "br05-subjective", assessment(), claim_group=phrase,
                               content_excerpt="我觉得期末成绩占比让复习很困难。")
    old = create_source(client, admin, course, "br05-old", assessment(), claim_group=phrase, term="2025秋",
                        source_type="official_document", official=True, current_official_fact=True,
                        content_excerpt="旧学期期末成绩占比为40%。")
    for source in (official, subjective, old):
        change_link(client, admin, source, "verified")
    response = client.post("/api/qa", headers=reader, json={
        "course_id": course["id"], "term": "2026春", "question": "本学期官方期末成绩占比是多少？",
    })
    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["citations"]}
    assert official["id"] in ids
    assert not ids & {subjective["id"], old["id"]}


def test_conflicting_same_term_sources_keep_limits_in_answer(client, tokens):
    admin, reader = tokens("admin_demo"), tokens("reader_demo")
    course = catalog_course(client)
    group = "合成考核闭卷开卷安排"
    first = create_source(client, admin, course, "br-conflict-a", assessment(), claim_group=group,
                          content_excerpt="期末考试采用闭卷笔试。")
    second = create_source(client, admin, course, "br-conflict-b", assessment(), claim_group=group,
                           content_excerpt="期末考试采用开卷笔试。")
    for source in (first, second):
        change_link(client, admin, source, "verified")
    current = next(row for row in client.get("/api/sources", headers=admin).json()["results"]
                   if row["id"] == second["id"])
    assert revise_claim(client, admin, current, assessment(), unresolved_conflict=True).status_code == 200
    assert not detail(client, first)["most_credible"] and not detail(client, second)["most_credible"]
    response = client.post("/api/qa", headers=reader, json={
        "course_id": course["id"], "term": "2026春", "question": "期末考试采用开卷笔试还是闭卷笔试，相关说法有哪些不同？",
    })
    assert response.status_code == 200
    citations = {row["id"]: row for row in response.json()["citations"]}
    assert {first["id"], second["id"]} <= citations.keys()
    assert all(not detail(client, {"id": sid})["most_credible"] for sid in citations)




