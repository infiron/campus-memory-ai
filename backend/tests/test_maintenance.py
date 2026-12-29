from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete

from app import maintenance
from app.database import SessionLocal
from app.models import OperationLog, SourceRecord


CANDIDATES = "/api/admin/maintenance/candidates"
NOW = datetime(2026, 12, 8)


@pytest.fixture
def sources(monkeypatch):
    monkeypatch.setattr(maintenance, "utcnow", lambda: NOW)
    inserted_ids = []

    def add(*kwargs_list):
        with SessionLocal() as db:
            records = []
            for kwargs in kwargs_list:
                defaults = {
                    "source_code": f"MAINT-{len(inserted_ids) + len(records)}",
                    "school": "Maintenance Test School",
                    "course_name": "Maintenance Test Course",
                    "title": "marker",
                    "content_excerpt": "token set",
                    "permission": "full_text_allowed",
                    "status": "active",
                }
                records.append(SourceRecord(**(defaults | kwargs)))
            db.add_all(records)
            db.flush()
            ids = [row.id for row in records]
            db.commit()
        inserted_ids.extend(ids)
        return ids

    yield add

    with SessionLocal() as db:
        keys = [f"{kind}:{source_id}" for source_id in inserted_ids for kind in ("unknown_date", "expiry_review")]
        db.execute(delete(OperationLog).where(OperationLog.target_type == "maintenance_candidate",
                                              OperationLog.target_id.in_(keys)))
        db.execute(delete(SourceRecord).where(SourceRecord.id.in_(inserted_ids)))
        db.commit()


def test_candidate_scope_date_precedence_and_similarity_boundary(client, tokens, sources, monkeypatch):
    old = NOW - timedelta(days=730)
    recent = NOW - timedelta(days=729)
    common = ["marker", *(f"tok{i:02}" for i in range(10))]
    left, exact, below, other_school, link_only, unknown = sources(
        {"experience_date": old, "published_at": recent, "content_excerpt": " ".join(common)},
        {"experience_date": recent, "published_at": old, "content_excerpt": " ".join(common + [f"extra{i:02}" for i in range(9)])},
        {"published_at": recent, "content_excerpt": " ".join(common + [f"other{i:02}" for i in range(10)])},
        {"school": "Other School", "published_at": recent, "content_excerpt": " ".join(common)},
        {"permission": "link_only", "published_at": recent, "content_excerpt": " ".join(common)},
        {"course_name": "Other Course"},
    )
    # Keep earlier fixtures from filling the bounded candidate list.
    active_sources = maintenance.active_sources
    fixture_ids = (left, exact, below, other_school, link_only, unknown)
    monkeypatch.setattr(maintenance, "active_sources",
                        lambda: active_sources().where(SourceRecord.id.in_(fixture_ids)))
    response = client.get(CANDIDATES, headers=tokens("reviewer_demo"))
    assert response.status_code == 200, response.text
    results = {item["candidate_id"]: item for item in response.json()["results"]}
    assert "经历日期" in results[f"expiry_review:{left}"]["reason"]
    assert f"expiry_review:{exact}" not in results
    match = results[f"possible_duplicate:{left}:{exact}"]
    assert match["similarity"] == 0.55
    assert match["other_title"] == "marker"
    for other in (below, other_school, link_only, unknown):
        assert f"possible_duplicate:{left}:{other}" not in results
    assert results[f"unknown_date:{unknown}"]["source_id"] == unknown


def test_candidate_review_audit_history_and_stale_candidates(client, tokens, sources):
    source_id, = sources({"title": "未标日期的课程经验"})
    key = f"unknown_date:{source_id}"
    reader, reviewer, admin = (tokens(name) for name in ("reader_demo", "reviewer_demo", "admin_demo"))
    path = f"{CANDIDATES}/{key}"
    review = {"decision": "needs_more_evidence", "reason": " 需核查经历日期 "}
    assert client.get(CANDIDATES).status_code == 401
    assert client.get(CANDIDATES, headers=reader).status_code == 403
    assert client.get(path, headers=reader).status_code == 403
    assert client.post(f"{path}/reviews", headers=reader, json=review).status_code == 403
    assert client.post(f"{path}/reviews", headers=reviewer, json=review | {"reason": "  "}).status_code == 422
    assert client.get(path, headers=reviewer).json()["reviews"] == []

    reviewed = client.post(f"{path}/reviews", headers=reviewer, json=review)
    assert reviewed.status_code == 201, reviewed.text
    assert reviewed.json()["reason"] == "需核查经历日期"
    later = client.post(f"{path}/reviews", headers=admin,
                        json={"decision": "follow_up", "reason": "依据课表核实"})
    assert later.status_code == 201, later.text
    detail = client.get(path, headers=reviewer).json()
    assert detail["reviews"] == [later.json(), reviewed.json()]
    assert detail["sources"][0]["id"] == source_id

    logs = client.get("/api/admin/logs", headers=admin,
                      params={"target_type": "maintenance_candidate", "target_id": key}).json()
    assert [log["id"] for log in logs["operation_logs"]] == [later.json()["id"], reviewed.json()["id"]]
    assert logs["operation_logs"][0]["details"]["candidate"]["source_id"] == source_id
    assert client.get("/api/admin/logs", headers=reviewer).status_code == 403

    with SessionLocal() as db:
        source = db.get(SourceRecord, source_id)
        assert (source.status, source.permission, source.duplicate_of_id, source.experience_date) == (
            "active", "full_text_allowed", None, None
        )
        source.experience_date = NOW
        db.commit()

    stale = client.post(f"{path}/reviews", headers=reviewer, json=review)
    assert stale.status_code == 409
    assert client.get("/api/admin/logs", headers=admin,
                      params={"target_type": "maintenance_candidate", "target_id": key}).json() == logs


def test_candidate_list_reports_truncation_in_stable_order(client, tokens, sources):
    sources(*({"course_name": "", "title": f"Unknown date {index}"} for index in range(201)))
    headers = tokens("admin_demo")
    first = client.get(CANDIDATES, headers=headers).json()
    second = client.get(CANDIDATES, headers=headers).json()
    assert first["has_more"] is True
    assert first["sources_checked"] >= 201
    assert len(first["results"]) == first["limit"] == 200
    assert first == second
    assert [item["source_id"] for item in first["results"]] == sorted(
        item["source_id"] for item in first["results"]
    )
