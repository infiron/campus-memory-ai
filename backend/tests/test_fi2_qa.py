import asyncio
from dataclasses import replace
import json

import httpx
import pytest

from sqlalchemy import select

from app import main
from app.models import AnswerRecord, EvidenceLink, Experience, SourceRecord
from app.services import ai_credibility, qa_claim_evidence as qa
from test_ai42_mixed import ADVICE, EXAM, EXAM_SOURCES, GRADE, GRADE_SOURCES, PERSONAL, mixed, run
from test_ai4_decisions import actions, verified_submission
from test_ai3_verification import verifying
from test_ai2_claims import structured
from test_ai_review import pilot
from test_ai_credibility import credibility, request, route, state


@pytest.mark.parametrize("behavior", ["ok", "dimensions", "timeout"])
def test_local_rerank_batches_only_selected_passages(monkeypatch, behavior):
    monkeypatch.setattr(qa, "settings", replace(qa.settings, embedding_provider="ollama", embedding_dimensions=2))
    monkeypatch.setattr(qa, "_cache", qa.OrderedDict())
    batches = []
    client_type = httpx.AsyncClient

    def transport(req):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": qa.settings.embedding_model, "digest": "test"}]})
        inputs = json.loads(req.content)["input"]
        batches.append(inputs)
        if behavior == "timeout":
            raise httpx.ReadTimeout("fixture")
        vectors = [[1, 0] if "成绩" in text else [0, 1] for text in inputs]
        return httpx.Response(200, json={"embeddings": vectors if behavior == "ok" else [[1]] * len(inputs)})

    monkeypatch.setattr(qa.httpx, "AsyncClient",
                        lambda **kw: client_type(transport=httpx.MockTransport(transport), **kw))
    items = [{"id": index, "_qa_version": "v1", "_qa_span": [0, len(text)], "term": "2026春",
              "_qa_lexical": 0.7, "relevance": .7, "score": 60, "citation_use": "primary",
              "answer_excerpt": text}
             for index, text in enumerate(["期末闭卷考试", "期末成绩占六成", "撤销许可私密文字"], 1)]
    visits = []
    def eligible(ids):
        visits.append(ids)
        return set(ids) - {3}

    rows = asyncio.run(qa.order("期末成绩", items, eligible, 6))
    assert all("撤销许可私密文字" not in batch and len(batch) <= 8 for batch in batches)
    assert visits and [row["id"] for row in rows] == ([2, 1] if behavior == "ok" else [1, 2])
    if behavior == "ok":
        asyncio.run(qa.order("期末成绩", items, eligible, 6))
        assert batches[-1] == ["期末成绩"]
        items[1]["_qa_version"] = "v2"
        asyncio.run(qa.order("期末成绩", items, eligible, 6))
        assert batches[-1] == ["期末成绩", "期末成绩占六成"]


@pytest.mark.parametrize("revoked_dependency", [False, True])
def test_validated_claim_snapshot_and_revocation_during_rerank(credibility, monkeypatch, revoked_dependency):
    client, sessions, roles = credibility
    monkeypatch.setattr(qa, "settings", replace(qa.settings, ai_qa_claim_evidence=True))
    monkeypatch.setattr(ai_credibility, "settings", replace(ai_credibility.settings, ai_public_credibility=True))
    exp_id, ids = verified_submission(credibility, f"{EXAM}。{GRADE}。{PERSONAL}。{ADVICE}。",
                                      passages=EXAM_SOURCES + GRADE_SOURCES)
    run()
    first = request(credibility, exp_id, state(credibility, exp_id), 1, ids[:2])
    request(credibility, exp_id, first, 2, ids[2:])
    assert client.post(f"/api/experiences/{exp_id}/review", headers=roles["reviewer"],
                       json={"action": "approve", "claim_group": "合成 FI-2 评分证据"}).status_code == 200
    view = state(credibility, exp_id)
    activation = client.post(route(exp_id) + "/activation", headers=roles["reviewer"],
                             json={"report_id": view["report_id"], **view["activation"]})
    assert activation.status_code == 200, activation.text
    with sessions() as db:
        exp = db.get(Experience, exp_id)
        source_id = exp.source.id
        body = {"course_id": exp.course_id, "term": exp.term, "question": GRADE}
    original = main.answer_from_evidence

    async def cite_target(question, evidence):
        return await original(question, [item for item in evidence if item["id"] == source_id])

    with monkeypatch.context() as patch:
        patch.setattr(main, "answer_from_evidence", cite_target)
        answer = client.post("/api/qa", headers=roles["reader"], json=body)
    assert answer.status_code == 200, answer.text
    result = answer.json()
    assert [item["id"] for item in result["citations"]] == [source_id]
    with sessions() as db:
        link = db.scalar(select(EvidenceLink).where(EvidenceLink.answer_id == result["answer_id"],
                                                   EvidenceLink.source_id == source_id))
        assert link is not None, result
        meta = link.citation_snapshot
        assert meta["validated_claim"]["claim_id"] == 2
        assert link.claim == GRADE
        span = meta["source_excerpt_span"]
        assert link.source.content_excerpt[span["start"]:span["end"]] == GRADE

    path = f"/api/answers/{result['answer_id']}"
    current = client.get(path, headers=roles["reader"]).json()
    assert not current["evidence_unavailable"]
    feedback = client.post("/api/feedback", headers=roles["reader"], json={
        "target_type": "source", "target_id": source_id, "category": "irrelevant_citation",
        "description": "请复核合成案例的主张关联。", "citation": {
            "answer_id": result["answer_id"], "evidence_link_id": link.id},
    })
    assert feedback.status_code == 200, feedback.text
    feedback_source = f"/api/feedback/{feedback.json()['feedback_id']}/source"
    assert client.get(feedback_source, headers=roles["reviewer"]).status_code == 200
    with sessions() as db:
        replay = db.get(AnswerRecord, result["answer_id"]).score_replay

    sent = []

    async def capture(question, evidence):
        sent.extend(evidence)
        return await original(question, evidence)

    monkeypatch.setattr(main, "answer_from_evidence", capture)

    async def revoke(_question, _items, _current):
        with sessions.begin() as db:
            db.get(SourceRecord, ids[2] if revoked_dependency else source_id).permission = "prohibited"
        return {}

    monkeypatch.setattr(qa, "_semantic", revoke)
    fresh = client.post("/api/qa", headers=roles["reader"], json=body).json()
    assert source_id not in [item["id"] for item in fresh["citations"]]
    if revoked_dependency:
        assert client.get(f"/api/sources/{source_id}").status_code == 200
        assert not sent
    history = client.get(path, headers=roles["reader"]).json()
    assert history["evidence_unavailable"] and history["citations"] == []
    assert client.get(feedback_source, headers=roles["reviewer"]).status_code == 404
    with sessions() as db:
        assert db.get(AnswerRecord, result["answer_id"]).score_replay == replay
        assert db.get(EvidenceLink, link.id).citation_snapshot == meta


def test_validated_opposition_survives_rank_cutoff(monkeypatch):
    monkeypatch.setattr(qa, "settings", replace(qa.settings, embedding_provider="none"))
    rows = [dict(id=i, relevance=1 - i / 10, score=70, citation_use="primary") for i in range(1, 9)]
    for i, stance in ((6, "claim"), (7, "contradicts")):
        rows[i]["_qa_claim"] = dict(report_id=12, claim_id=1, stance=stance)
    rows[7]["citation_use"] = "supplement"
    result = asyncio.run(qa.order("期末开卷还是闭卷", rows, set, 6))
    assert len(result) == 6
    assert result[0]["id"] == 7 and result[-1]["id"] == 8
