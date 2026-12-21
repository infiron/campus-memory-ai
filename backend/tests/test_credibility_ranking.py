from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.database import SessionLocal
from app.models import AnswerRecord, EvidenceLink, OperationLog, SourceRecord
from app.services.scoring import score_sources

from test_claim_review import assessment, catalog_course, change_link, create_source, detail


QUALITY = {
    "attribution_basis": "已对照合成原文的署名。",
    "scenario_basis": "已检查合成材料中的复习情境。",
    "actionable_basis": "已复核合成材料给出的可操作步骤。",
}


@pytest.fixture(autouse=True)
def clear_ranking_records(client):
    yield
    with SessionLocal() as db:
        sources = db.scalars(select(SourceRecord.id).where(
            SourceRecord.url.like("https://example.org/claim-review/rank-%")
        )).all()
        answers = select(EvidenceLink.answer_id).where(EvidenceLink.source_id.in_(sources))
        answer_ids = db.scalars(answers).all()
        db.execute(delete(EvidenceLink).where(EvidenceLink.answer_id.in_(answer_ids)))
        db.execute(delete(AnswerRecord).where(AnswerRecord.id.in_(answer_ids)))
        db.execute(delete(OperationLog).where(
            OperationLog.target_type == "source", OperationLog.target_id.in_([str(item) for item in sources])
        ))
        db.execute(delete(SourceRecord).where(SourceRecord.id.in_(sources)))
        db.commit()


def test_same_day_ties_propagate_to_search_detail_and_qa(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    day = datetime.now(timezone.utc).date().isoformat()
    claim = "合成排名：用蓝绿圆点定位遗漏的推导"
    items = []
    for tag, hour in (("早", "08"), ("晚", "18")):
        source = create_source(client, admin, course, f"rank-{hour}", assessment(), claim_group=claim,
                               published_at=f"{day}T{hour}:00:00",
                               content_excerpt=f"合成{tag}版：用蓝绿圆点定位遗漏的推导，按步骤逐一复查。")
        change_link(client, admin, source, "verified")
        items.append(source["id"])

    scope = {"course_id": course["id"], "term": "2026春"}
    ranking = client.get("/api/credibility", params={"course_id": course["id"]}).json()["results"]
    rows = [row for row in ranking if row["source_id"] in items]
    assert [row["source_id"] for row in rows] == items
    for row in rows:
        assert row["ranking"]["position"] == 1
        assert row["ranking"]["tied"] and row["tied_for_first"] and row["most_credible"]
        # Verified original links suffice for a top badge when author attribution is pending.
        assert row["quality_breakdown"]["traceability"]["attribution"]["points"] == 0
        assert detail(client, {"id": row["source_id"]})["ranking"] == row["ranking"]

    search = client.get("/api/search", params={**scope, "q": "蓝绿圆点"}).json()["results"]
    assert all(item["tied_for_first"] for item in search if item["id"] in items)
    assert set(items) <= {item["id"] for item in search}
    response = client.post("/api/qa", json={**scope, "question": "如何用蓝绿圆点定位遗漏的推导？"})
    assert response.status_code == 200, response.text
    cited = {item["id"]: item for item in response.json()["citations"]}
    assert set(items) <= cited.keys()
    assert all(cited[source_id]["tied_for_first"] for source_id in items)


def test_missing_leader_evidence_withholds_badge_without_promoting_peer(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    today = datetime.now(timezone.utc).date().isoformat()
    for block in ("locator_unverified", "date_missing"):
        claim = f"合成排名：榜首关键依据 {block}"
        lead = create_source(client, admin, course, f"rank-lead-{block}", assessment(), claim_group=claim,
                             author="合成署名", quality_review=QUALITY,
                             published_at=today if block == "locator_unverified" else None)
        if block == "date_missing":
            change_link(client, admin, lead, "verified")
        older = create_source(client, admin, course, f"rank-peer-{block}", assessment(),
                              claim_group=claim, published_at="2020-01-10")
        change_link(client, admin, older, "verified")
        lead_row, peer_row = detail(client, lead), detail(client, older)
        assert lead_row["score"] > peer_row["score"] >= 60
        assert lead_row["ranking"]["badge_reason"] == block
        assert peer_row["ranking"]["badge_reason"] == "leader_missing_evidence"
        assert not lead_row["most_credible"] and not peer_row["most_credible"]
        if block == "locator_unverified":
            change_link(client, admin, lead, "verified")
            assert detail(client, lead)["most_credible"]
            change_link(client, admin, lead, "invalid")
            updated = detail(client, older)
            assert updated["ranking"]["position"] == 1
            assert updated["independent_candidates"] == 1
            assert updated["ranking"]["badge_reason"] == "insufficient_score"
            assert not updated["most_credible"]


def test_tie_break_precedence_and_group_boundaries(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    claim = "合成排名：同分比较顺序"
    setups = [
        ("rank-date-first", assessment(), "2023-05-02", None, "2026春"),
        ("rank-s-first", assessment(), "2023-05-01", {"attribution_basis": QUALITY["attribution_basis"]}, "2026春"),
        ("rank-s-second", assessment(), "2023-05-01", None, "2026春"),
        ("rank-unreviewed", None, "2024-05-01", None, "2026春"),
        ("rank-other-term", assessment(), "2024-05-01", None, "2025秋"),
    ]
    ids = []
    for tag, review, published, quality, term in setups:
        source = create_source(client, admin, course, tag, review, claim_group=claim,
                               term=term, author="合成作者", published_at=published, quality_review=quality)
        change_link(client, admin, source, "verified")
        ids.append(source["id"])

    with SessionLocal() as db:
        sources = [db.get(SourceRecord, source_id) for source_id in ids]
        rows = score_sources(sources, {"A": 0, "S": 0, "T": 0, "D": 1}, "synthetic-test")
    by_id = {row["source_id"]: row for row in rows}
    assert [by_id[source_id]["ranking"]["position"] for source_id in ids] == [1, 2, 3, 4, 1]
    assert by_id[ids[-1]]["ranking"]["group"] != by_id[ids[0]]["ranking"]["group"]
    assert by_id[ids[0]]["score"] == by_id[ids[2]]["score"] == 40
    assert by_id[ids[-1]]["ranking"]["insufficient"]


def test_badge_threshold_and_unresolved_conflict(client, tokens):
    admin = tokens("admin_demo")
    course = catalog_course(client)
    sources = []
    for tag in ("rank-threshold-first", "rank-threshold-second"):
        source = create_source(client, admin, course, tag, assessment(), claim_group="合成排名：六十分门槛",
                               published_at=date(2020, 1, 1).isoformat())
        change_link(client, admin, source, "verified")
        sources.append(source["id"])
    with SessionLocal() as db:
        rows = [db.get(SourceRecord, source_id) for source_id in sources]
        exactly_sixty = score_sources(rows, {"A": .4, "S": .15, "T": .2, "D": .25}, "synthetic-test")
        below_sixty = score_sources(rows, {"A": .35, "S": .15, "T": .25, "D": .25}, "synthetic-test")
        rows[0].unresolved_conflict = True
        conflict = score_sources(rows, {"A": .4, "S": .25, "T": .2, "D": .15}, "synthetic-test")
    assert all(row["score"] == 60 and row["tied_for_first"] for row in exactly_sixty)
    assert all(row["ranking"]["insufficient"] and not row["most_credible"] for row in below_sixty)
    assert all(row["score_a"] == 20 and row["ranking"]["badge_reason"] == "conflict"
               and not row["most_credible"] for row in conflict)

