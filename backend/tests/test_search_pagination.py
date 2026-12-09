from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete

from app.database import SessionLocal
from app.models import Course, OperationLog, SourceRecord


SEARCH = "/api/search"
TERM = "2026秋"


@pytest.fixture
def catalog():
    with SessionLocal() as db:
        course = Course(name="Pagination course", school="Pagination school", code="PAGING-ON")
        other = Course(name=course.name, school="Different school", code="PAGING-OTHER")
        disabled = Course(name=course.name, school=course.school, code="PAGING-OFF", active=False)
        db.add_all([course, other, disabled])
        db.flush()

        def source(suffix, **overrides):
            defaults = {
                "source_code": f"PAGING-{suffix}", "course_id": course.id, "school": course.school,
                "course_name": course.name, "term": TERM, "title": f"pageproof source {suffix}",
                "url": "https://example.org/search-pagination", "status": "active", "permission": "link_only",
                "claim_group": "Synthetic pagination comparison claim",
            }
            item = SourceRecord(**(defaults | overrides))
            db.add(item)
            return item

        public = [source(str(index), published_at=datetime(2026, 1, 1) - timedelta(days=index)) for index in range(65)]
        db.flush()
        source("cross-school", course_id=other.id, school=other.school)
        source("wrong-school", school=other.school)
        source("disabled", course_id=disabled.id)
        source("removed", status="withdrawn")
        source("unpermitted", permission="pending")
        source("invalid-link", link_status="invalid")
        source("duplicate", duplicate_of_id=public[0].id)
        source("unknown-term", term="")
        source("other-term", term="2025秋")
        source("literal-link", title="rankalpha rankbeta", term="2027春")
        source("literal-scored", title="rankalpha rankbeta", term="2027春",
               content_excerpt="Approved sample explanation.", permission="abstract_allowed")
        source("weighted-scope", title="rankbeta rankalpha", term="2027春",
               content_excerpt="Approved sample notes.", permission="abstract_allowed")
        course_id = course.id
        course_ids = [course.id, other.id, disabled.id]
        ids = [item.id for item in public]
        db.commit()
    yield course_id, ids
    with SessionLocal() as db:
        db.execute(delete(OperationLog).where(OperationLog.target_type == "source",
                                              OperationLog.target_id.in_([str(source_id) for source_id in ids])))
        db.execute(delete(SourceRecord).where(SourceRecord.course_id.in_(course_ids)))
        db.execute(delete(Course).where(Course.id.in_(course_ids)))
        db.commit()


def test_search_pages_have_a_filtered_total_and_stable_nonoverlapping_ids(client, catalog):
    course, ids = catalog
    params = {"course_id": course, "term": TERM, "q": "  PAGEPROOF  "}
    received = []
    for page, count in [(1, 30), (2, 30), (3, 5)]:
        response = client.get(SEARCH, params=params | {"page": page})
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["page"], body["count"], body["page_size"], body["total"], body["total_pages"]) == (
            page, count, 30, 65, 3
        )
        assert all(item["navigation_only"] and "content_excerpt" not in item for item in body["results"])
        received.extend(result["id"] for result in body["results"])
    assert received == ids
    assert client.get(SEARCH, params=params | {"page": 2}).json()["results"][0]["id"] == ids[30]


def test_search_clamps_a_disappearing_page_and_handles_empty_filters(client, tokens, catalog):
    course, ids = catalog
    params = {"course_id": course, "term": TERM, "q": "pageproof", "page": 3, "limit": 32}
    last = client.get(SEARCH, params=params).json()
    assert [row["id"] for row in last["results"]] == [ids[-1]]
    removed = client.put(f"/api/sources/{ids[-1]}/permission", headers=tokens("admin_demo"),
                         json={"permission": "prohibited", "reason": "撤回分页验收来源的许可"})
    assert removed.status_code == 200, removed.text
    result = client.get(SEARCH, params=params).json()
    assert (result["page"], result["total_pages"], result["total"], result["count"]) == (2, 2, 64, 32)
    assert [row["id"] for row in result["results"]] == ids[32:-1]
    assert client.get(f"/api/sources/{ids[-1]}").status_code == 404

    empty = client.get(SEARCH, params=params | {"term": "2099冬"}).json()
    assert (empty["page"], empty["total_pages"], empty["total"], empty["count"], empty["results"]) == (1, 0, 0, 0, [])
    assert client.get(SEARCH, params={"page": 0}).status_code == 422
    assert client.get(SEARCH, params={"limit": 101}).status_code == 422


def test_search_orders_by_relevance_then_credibility_and_handles_short_queries(client, catalog):
    course, _ = catalog
    params = {"course_id": course, "term": "2027春"}
    result = client.get(SEARCH, params=params | {"q": "rankalpha rankbeta"}).json()["results"]
    assert [row["source_code"] for row in result] == [
        "PAGING-literal-scored", "PAGING-literal-link", "PAGING-weighted-scope"
    ]
    assert result[0]["relevance"] == result[1]["relevance"] > result[2]["relevance"]
    assert result[0]["score"] > 0 and result[1]["score"] is None
    assert client.get(SEARCH, params=params | {"q": "   "}).json()["total"] == 3
    assert client.get(SEARCH, params=params | {"q": "z"}).json()["total"] == 0
