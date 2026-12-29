from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import CourseApplication, Experience, OperationLog, ReviewLog, SourceRecord
from test_course_management import add_contributor_role, application, course_fields
from test_experience_timeliness import confirm, create_draft


def test_protected_writes_recheck_owner_session_role_and_state(client, tokens):
    owner = tokens("contributor_demo")
    reader = tokens("reader_demo")
    reviewer = tokens("reviewer_demo")
    fields = course_fields(code="PHASE6A-AUTH-WRITE")
    course = application(client, owner, fields)
    exp = create_draft(client, owner)
    course_url = f"/api/course-applications/{course['id']}"
    exp_url = f"/api/experiences/{exp['id']}"
    raw_change = {"raw_text": "用于验收：整理同一课程的不同复习笔记。"}

    def snapshot():
        with SessionLocal() as db:
            rows = [db.get(CourseApplication, course["id"]), db.get(Experience, exp["id"])]
            state = tuple(tuple(getattr(row, col.key) for col in row.__table__.columns) for row in rows)
            totals = tuple(db.scalar(select(func.count()).select_from(model))
                           for model in (OperationLog, ReviewLog, SourceRecord))
            return state, totals

    course_edit = fields | {"version": course["version"], "evidence_note": "补充核对大纲的合成证明。"}
    for headers, status in ((None, 401), (reviewer, 403)):
        before = snapshot()
        assert client.patch(course_url, headers=headers, json=course_edit).status_code == status
        assert client.patch(exp_url, headers=headers, json=raw_change).status_code == status
        assert snapshot() == before

    before = snapshot()
    assert client.patch(course_url, headers=reader, json=course_edit).status_code == 404
    assert client.patch(exp_url, headers=reader, json=raw_change).status_code == 403
    assert snapshot() == before

    with add_contributor_role("reviewer_demo"):
        before = snapshot()
        assert client.patch(course_url, headers=reviewer, json=course_edit).status_code == 404
        assert client.patch(exp_url, headers=reviewer, json=raw_change).status_code == 403
        assert snapshot() == before

    assert client.patch(exp_url, headers=owner, json=raw_change).status_code == 200
    changed = client.patch(course_url, headers=owner, json=course_edit)
    assert changed.status_code == 200
    version = changed.json()["version"]
    assert confirm(client, owner, exp["id"]).status_code == 200
    assert client.post(f"{course_url}/submit", headers=owner, json={"version": version}).status_code == 200

    before = snapshot()
    review = {"action": "return", "reason": "补充比较不同学期的课程内容。"}
    assert client.patch(course_url, headers=owner, json=course_edit).status_code == 409
    assert client.patch(exp_url, headers=owner, json=raw_change).status_code == 409
    assert client.post(f"{exp_url}/review", headers=reader, json=review).status_code == 403
    assert snapshot() == before
    assert client.post("/api/auth/logout", headers=reviewer).status_code == 204
    before = snapshot()
    assert client.post(f"{exp_url}/review", headers=reviewer, json=review).status_code == 401
    assert snapshot() == before

    fresh_reviewer = tokens("reviewer_demo")
    returned = client.post(f"{exp_url}/review", headers=fresh_reviewer, json=review)
    assert returned.status_code == 200
    with SessionLocal() as db:
        assert db.get(Experience, exp["id"]).status == "returned"
    before = snapshot()
    assert client.post(f"{exp_url}/review", headers=fresh_reviewer, json=review).status_code == 409
    assert snapshot() == before



def test_source_registration_rejects_invalid_metadata_atomically(client, tokens):
    from app.models import SourcePermissionEvidence
    from test_permission_records import BASIS, PAYLOAD

    admin, reader = (tokens(role) for role in ("admin_demo", "reader_demo"))
    endpoint = "/api/sources"
    body = PAYLOAD | BASIS | {"title": "合成元数据校验来源", "term": "2026春"}

    def counts():
        with SessionLocal() as db:
            return tuple(db.scalar(select(func.count()).select_from(model))
                         for model in (SourceRecord, SourcePermissionEvidence, OperationLog))

    original = client.post(endpoint, headers=admin, json=body)
    assert original.status_code == 200, original.text
    first = original.json()["source"]
    before = counts()
    invalid = (
        ({"url": "invalid-uri"}, 422),
        ({"experience_date": "2026-02-30"}, 422),
        ({"published_at": "not-a-date"}, 422),
        ({"claim_group": " "}, 422),
        ({"confirm_reviewed": False}, 400),
        ({"content_excerpt": ""}, 422),
        ({"duplicate_of_id": 2**63 - 1}, 404),
        ({"duplicate_of_id": first["id"], "term": "2025秋"}, 422),
    )
    for changes, status in invalid:
        response = client.post(endpoint, headers=admin, json=body | changes)
        assert response.status_code == status, (changes, response.text)
        assert counts() == before

    assert client.post(endpoint, headers=reader, json=body).status_code == 403
    assert counts() == before
    second = client.post(endpoint, headers=admin, json=body | {"title": "合成补充来源"})
    assert second.status_code == 200, second.text
    new_source = second.json()["source"]
    assert new_source["id"] != first["id"]
    assert new_source["source_code"] != first["source_code"]


def test_source_eligibility_transitions_match_all_public_surfaces(client, tokens):
    from test_claim_review import TERM, assessment, catalog_course, change_link, create_source

    admin = tokens("admin_demo")
    course = catalog_course(client)
    source = create_source(client, admin, course, "phase6a-current-surface", assessment(),
                           content_excerpt="合成材料：用琥珀折页标记推导关键步骤，逐个核对公式。")
    change_link(client, admin, source, "verified")
    source_id = source["id"]
    url = f"/api/sources/{source_id}"
    query = {"course_id": course["id"], "term": TERM}

    def verify(eligible):
        operations = (
            (client.get("/api/search", params=query | {"q": "琥珀折页"}), "results", "id"),
            (client.get("/api/credibility", params={"course_id": course["id"]}), "results", "source_id"),
            (client.post("/api/qa", json=query | {"question": "如何用琥珀折页标记推导关键步骤？"}),
             "citations", "id"),
        )
        for response, collection, key in operations:
            assert response.status_code == 200, response.text
            assert (source_id in {row[key] for row in response.json()[collection]}) == eligible, collection
        assert client.get(url).status_code == (200 if eligible else 404)

    verify(True)
    removed = client.put(url + "/link-status", headers=admin, json={
        "link_status": "invalid", "reason": "合成链接失效验收",
    })
    assert removed.status_code == 200
    verify(False)
    invalid = removed.json()["source"]
    restored = client.put(url + "/link-status", headers=admin, json={
        "link_status": "verified", "reason": "核对并恢复合成链接",
        "restoration": {"expected_updated_at": invalid["updated_at"], "course_name": invalid["course_name"],
                        "confirm_reviewed": True, "basis_action": "reuse"},
    })
    assert restored.status_code == 200, restored.text
    verify(True)
