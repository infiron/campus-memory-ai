from dataclasses import replace
import json

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Course, CourseApplication, LLMAttempt
from app.services import course_verification as verification, llm
from test_course_management import application, course_fields, register, submit, decide


@pytest.fixture
def pilot(client, tokens, monkeypatch):
    monkeypatch.setattr(verification, "settings", replace(verification.settings, ai_course_review=True))
    return client, {role: tokens(role + "_demo") for role in ("contributor", "reviewer", "admin", "reader")}


def fields(suffix, **changes):
    return course_fields("合成核查课程" + suffix, "AI6测试院校" + suffix, "AI6-" + suffix) | {
        "evidence_note": "private-marker 不参加模型核查", "evidence_url": "https://example.test/private-applicant"
    } | changes


def enrolled(pilot, raw):
    client, roles = pilot
    item = application(client, roles["contributor"], raw)
    with SessionLocal.begin() as db:
        db.get(CourseApplication, item["id"]).demo_data = True
    result = submit(client, roles["contributor"], item)
    assert result.status_code == 200, result.text
    return result.json()


def root(item):
    return f"/api/course-applications/{item['id']}"


def official(pilot, item, raw, **overrides):
    client, roles = pilot
    body = {key: raw[key] for key in ("school", "name", "code")}
    body |= {"url": "https://example.test/official", "excerpt": "官方记录 " + " ".join(body.values()),
             "verification_basis": "独立核对已核实的合成校方记录", "authorization_reference": "合成授权记录",
             "authorized_for_ai": True}
    result = client.post(root(item) + "/official-evidence", headers=roles["admin"], json=body | overrides)
    assert result.status_code == 201, result.text
    return result.json()["id"]


def run(pilot, item, role="reviewer"):
    client, roles = pilot
    return client.post(root(item) + "/course-verification", headers=roles[role], json={"version": item["version"]})


def fake_result(messages, assessment="consistent", **changes):
    data = json.loads(messages[-1]["content"])
    assert "private-marker" not in str(data)
    assert "private-applicant" not in str(data)
    result = {"assessment": assessment, "possible_duplicates": [],
              "evidence": [{"evidence_id": entry["id"], "quote": entry["excerpt"]} for entry in data["evidence"]]}
    return result | changes


@pytest.fixture
def mock_provider(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "settings", replace(llm.settings, ai_base_url="https://open.bigmodel.cn/api/paas/v4",
                        ai_api_key="synthetic", ai_model=llm.GLM_MODEL))

    async def transport(profile, payload, timeout):
        calls.append(payload)
        output = fake_result(payload["messages"])
        return {"model": profile.model, "choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr(llm, "_request", transport)
    return calls


def test_one_official_record_leads_to_advisory_and_manual_confirmation(pilot, mock_provider):
    client, roles = pilot
    raw = fields("ONE")
    item = enrolled(pilot, raw)
    first = run(pilot, item).json()
    assert first["state"] == "supplement" and not mock_provider
    official(pilot, item, raw, authorized_for_ai=False)
    assert run(pilot, item).json()["state"] == "supplement" and not mock_provider
    official(pilot, item, raw)
    result = run(pilot, item)
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["state"] == "recommend" and len(mock_provider) == 1
    assert report["provider"]["model"] == llm.GLM_MODEL and len(report["citations"]) == 1
    with SessionLocal() as db:
        assert db.get(CourseApplication, item["id"]).status == "pending_review"
        assert db.scalar(select(Course.id).where(Course.code == raw["code"])) is None
        attempt = db.scalar(select(LLMAttempt).where(LLMAttempt.course_report_id == report["id"]))
        assert attempt.job_id is None and attempt.stage == "course_verification"
    final = decide(client, roles["admin"], item, "direct_approve", reason="合成管理员确认", verification="人工校核依据",
                   verification_report_id=report["id"])
    assert final.status_code == 200 and final.json()["course_id"]
    assert decide(client, roles["admin"], item, "direct_approve", reason="重复", verification="依据",
                  verification_report_id=report["id"]).status_code == 409


@pytest.mark.parametrize("case", ["missing", "wrong_school", "wrong_code"])
def test_missing_or_conflicting_identity_is_deterministic(pilot, mock_provider, case):
    raw = fields(case, **({"code": ""} if case == "missing" else {}))
    item = enrolled(pilot, raw)
    record = raw | ({"school": "其他合成院校"} if case == "wrong_school" else
                    {"code": "AI6-other"} if case == "wrong_code" else {})
    official(pilot, item, record)
    reply = run(pilot, item).json()
    assert reply["state"] == ("supplement" if case == "missing" else "conflict")
    assert not mock_provider


def test_exact_duplicate_and_distinct_same_name_code(pilot, mock_provider):
    client, roles = pilot
    raw = fields("DUPS")
    item = enrolled(pilot, raw)
    other = register(client, roles["admin"], raw | {"code": "DISTINCT-CODE"})
    assert other["code"] == "DISTINCT-CODE"
    official(pilot, item, raw)
    assert run(pilot, item).json()["state"] == "recommend"
    assert json.loads(mock_provider[0]["messages"][-1]["content"])["candidates"] == []
    exact = register(client, roles["admin"], raw)
    assert exact["code"] == raw["code"]
    assert run(pilot, item).json()["state"] == "duplicate"
    assert len(mock_provider) == 1


def test_semantic_candidates_are_scoped_authorized_catalog_labels(pilot, monkeypatch, mock_provider):
    client, roles = pilot
    raw = fields("SEM")
    item = enrolled(pilot, raw)
    official(pilot, item, raw)
    similar = register(client, roles["admin"], raw | {"name": "相似课程名称", "code": "SIM"})
    foreign = register(client, roles["admin"], raw | {"school": "外校范围", "code": "FOREIGN"})
    disabled = register(client, roles["admin"], raw | {"name": "停用的课程", "code": "INACTIVE"})
    assert foreign["id"] != similar["id"]
    with SessionLocal.begin() as db:
        db.get(Course, disabled["id"]).active = False

    class Embeddings:
        def __init__(self, *args):
            pass

        async def model_digest(self):
            return "mock-digest"

        async def embed(self, inputs):
            assert set(inputs) <= {raw["name"], "相似课程名称"}
            return [[1.0, 0.0] for _ in inputs]

        model = "bge-m3"

    monkeypatch.setattr(verification, "OllamaEmbeddings", Embeddings)
    monkeypatch.setattr(verification, "settings", replace(verification.settings, embedding_provider="ollama"))
    report = run(pilot, item).json()
    assert report["state"] == "possible_duplicate"
    assert [row["id"] for row in report["candidates"]] == [similar["id"]]
    assert report["embedding"]["digest"] == "mock-digest"


@pytest.mark.parametrize("failure", ["fabricated", "timeout", "overload"])
def test_failure_cannot_recommend(pilot, monkeypatch, failure):
    raw = fields(failure)
    item = enrolled(pilot, raw)
    official(pilot, item, raw)

    async def provider(messages, **kwargs):
        if failure == "overload":
            raise llm.Unavailable("verification_rate_limited", code="1305")
        if failure == "timeout":
            raise TimeoutError
        return llm.Reply(json.dumps(fake_result(messages, evidence=[{"evidence_id": 99999, "quote": "假造证据"}])),
                         {"model": "synthetic"})

    monkeypatch.setattr(llm, "chat", provider)
    report = run(pilot, item).json()
    assert report["state"] == "unavailable"
    client, roles = pilot
    assert decide(client, roles["admin"], item, "direct_approve", reason="合成确认", verification="模拟依据",
                  verification_report_id=report["id"]).status_code == 409


def test_revocation_invalidates_recommendation_and_admin_binding(pilot, mock_provider):
    client, roles = pilot
    raw = fields("REVOKED")
    item = enrolled(pilot, raw)
    evidence = official(pilot, item, raw)
    result = run(pilot, item).json()
    assert result["state"] == "recommend"
    response = client.post(root(item) + f"/official-evidence/{evidence}/revoke",
                           headers=roles["admin"], json={"reason": "合成授权撤回"})
    assert response.status_code == 200
    view = client.get(root(item) + "/course-verification", headers=roles["reviewer"]).json()
    assert view["report"]["state"] == "stale" and not view["evidence"]
    assert "citations" not in view["report"]
    assert decide(client, roles["admin"], item, "direct_approve", reason="应拒绝", verification="已撤销",
                  verification_report_id=result["id"]).status_code == 409
    assert decide(client, roles["reviewer"], item, "direct_approve", reason="应拒绝", verification="越权",
                  verification_report_id=result["id"]).status_code == 403
    assert decide(client, roles["admin"], item, "direct_approve", reason="未确认例外",
                  verification="另行处理").status_code == 409
    override = decide(client, roles["admin"], item, "direct_approve", reason="已核对失效建议，另行独立核实",
                      verification="独立人工核对合成记录", acknowledge_course_verification_exception=True)
    assert override.status_code == 200, override.text


def test_private_authority_and_literal_official_excerpt(pilot):
    client, roles = pilot
    raw = fields("PRIV")
    item = enrolled(pilot, raw)
    for role in ("reader", "contributor"):
        assert client.get(root(item) + "/course-verification", headers=roles[role]).status_code == 403
    assert client.post(root(item) + "/official-evidence", headers=roles["reviewer"], json={}).status_code == 403
    response = client.post(root(item) + "/official-evidence", headers=roles["admin"], json={
        "school": raw["school"], "name": raw["name"], "code": raw["code"], "url": "https://example.test/official",
        "excerpt": "网页无课程编号", "authorization_reference": "人工授权", "verification_basis": "手工核实",
        "authorized_for_ai": True,
    })
    assert response.status_code == 422
    with SessionLocal.begin() as db:
        db.get(CourseApplication, item["id"]).demo_data = False
    assert run(pilot, item, "admin").status_code == 404



def test_newer_verification_supersedes_same_version_recommendation(pilot, mock_provider, monkeypatch):
    client, roles = pilot
    raw = fields("SUPERSEDED")
    item = enrolled(pilot, raw)
    official(pilot, item, raw)
    old = run(pilot, item).json()
    assert old["state"] == "recommend"

    async def conflict(messages, **kwargs):
        return llm.Reply(json.dumps(fake_result(messages, "conflicting")), {"model": "synthetic"})

    monkeypatch.setattr(llm, "chat", conflict)
    latest = run(pilot, item).json()
    assert latest["state"] == "conflict" and latest["application_version"] == old["application_version"]
    blocked = decide(client, roles["admin"], item, "direct_approve", reason="合成确认",
                     verification="请检查报告", verification_report_id=old["id"])
    assert blocked.status_code == 409
