# 跨学期课程经验可信评估与 AI 溯源问答平台

## Competition requirements addendum v0.3

V1.2 (2026-12-07) is the functional baseline. This addendum records the competition requirements and the approvals that affect the current implementation. The project remains focused on university course experience, term applicability, credibility and evidence-based Q&A.

## Approved decisions — 2026-12-16

| Decision | Approval |
|---|---|
| D-AI-07 | Use a persistent database worker for AI-1. Keep leases, bounded retries and audit records in the existing database. |
| AI-1 pilot data and provider | Use only labeled synthetic fixtures and an in-process mock provider. Run in shadow mode. Retain the existing human publication workflow and permissions. |
| AI-2 factual term matching | Option A. Match canonical terms after unambiguous normalization. Keep unmapped labels and conflicting original-text terms unresolved. |
| AI-2 evidence with an unknown term | Option A. Show a separately labeled, bounded reviewer group for relevant authorized passages with an unverified term. Keep it out of same-term factual comparison. |
| AI-2 local provider rollout | Option A for both decisions. Enable Ollama only in the synthetic shadow worker and keep passage vectors in bounded worker memory. GLM-4.7-Flash remains the intended cloud LLM. |

## AI-1 acceptance

| ID | Requirement | Local evidence |
|---|---|---|
| AI-1-01 | Contributor confirmation and a valid evidence reply create at most one job for a submission revision and policy. Job creation, submission state and audit are atomic. | API tests cover confirmation races, replay of a supplemental reply, enqueue rollback and restricted enrollment. |
| AI-1-02 | A separate worker can resume expired jobs, prevent duplicate report writes and stop after bounded provider failure. | Mocked tests cover timeouts, malformed output, concurrent claims, expired leases and result rollback. A separate process ran the worker in the Chrome scenario. |
| AI-1-03 | Use only synthetic submissions and eligible synthetic evidence. Scope to the same school and stable course ID. Validate literal spans and candidate identifiers. | Tests cover private input, distinct term buckets, cross-school and cross-course exclusion, unauthorized and unverified external evidence, unsupported spans and IDs, and instructions embedded in submitted text. |
| AI-1-04 | Recheck the revision, course and evidence before dispatch, on persistence and when displaying a saved report. Suppress stale evidence-derived content. | Tests cover stale revisions, revocation before dispatch, revocation during a provider call and masking after persistence. |
| AI-1-05 | The owner can see progress. Authorized review staff can read validated private reports for submissions they do not own. Review results leave publication, credibility and the knowledge base under existing workflow rules. | API and desktop/mobile-width Chrome checks covered owner and staff views, refresh and recovery, evidence invalidation and manual publication. |

AI-1 worker reports record a text-overlap observation, a suspected privacy risk, or insufficient evidence. They store validated source IDs, offsets, version fingerprints, policy and mock model identifiers, and a rule-derived recommendation. Public evidence, scores and historical-answer views continue to use V1.2 rules. See [test evidence](TEST_REPORT.md) and [requirement traceability](REQUIREMENTS_TRACEABILITY.md).

## AI-2 acceptance

| ID | Requirement | Local evidence |
|---|---|---|
| AI-2-01 | The shadow worker extracts typed, atomic original-text spans and preserves material qualifiers and scope context. | Synthetic cases cover format, weighting, assignments, labs, teaching, difficulty, advice, uncertainty, term conflicts, and invalid provider spans. |
| AI-2-02 | Select authorized, relevant passages separately for each claim. Keep exact-term, earlier-term, term-unverified, and reviewed general-advice candidates distinct. | Tested bounded retrieval groups, canonical terms, later-term exclusion, equal-label legacy ambiguity, synthetic and school/course isolation, and proof checks for external evidence. |
| AI-2-03 | Persist a versioned claim payload with source references and offsets. Preserve AI-1 jobs and mask results when a source or permission proof changes. | Tested additive migration, AI-1 queue compatibility, isolated mock reranking and lexical fallback, dispatch checks, and revoked-source masking. |

AI-2 returns candidate passages with scope labels. Independent evidence assessment, semantic conflict, same-origin judgments and verification of factual claims remain AI-3 work. See [local verification](TEST_REPORT.md).

## Local embedding integration

Ollama sends batches to `/api/embed` with UTF-8 Chinese text. The adapter validates the response count, 1,024 dimensions for BGE-M3, and finite nonzero vectors. Reranking stays inside each authorized lexical evidence group. The worker reuses vectors while the source version and Ollama model digest are current and falls back to lexical ordering on provider failure.

## AI-3 verification plan

- Build labeled Chinese claim and evidence pairs for support, contradiction, insufficient evidence, historical changes, and offering differences. Include negation and numeric differences among top-ranked near neighbors.
- Use AI-2's current authorized passages, scope labels, and versioned references as input. Define a structured GLM result that cites exact evidence and supports an explicit insufficient-evidence outcome.
- Assess the semantic verdict against human labels. Review per-class results, citation support, and scope errors before approving a live GLM evaluation. Include revoked and changed-source cases in the verification suite.

## Proposed changes for later phases

| Phase | Proposal and affected V1.2 requirements |
|---|---|
| AI-3 | Evaluate AI-2 candidates for factual contradiction, term or offering changes, evidence sufficiency, duplication and possible shared origin (FR-05/07/08/15). |
| AI-4 | Amend FR-04/05/16/17 for deterministic publication and supplementation. Resolve cold-start handling, automatic publication thresholds, same-term conflicts and exception authority before enabling state changes. |
| AI-5 | Introduce evidence-backed candidate inputs for FR-09 while preserving the approved formula, rule versions, verified-origin requirements and historical replay. |
| AI-6 | Amend routine course approval under FR-19/20 after trusted course verification and insufficient-evidence paths are validated. |
| AI-7 | Complete structured citation feedback first. Add feedback revalidation, governed correction and maintenance under FR-11–15. Preserve existing authorization and historical-answer masking. |
| AI-8 | Amend role dependencies in FR-05/10/16/17/19 after the automated workflows pass acceptance. Preserve restricted administration and appeals. |

The competition evaluation remains planned. Use at least 60 submissions with independent double annotation, comparing rules, direct model review and evidence-driven review. Measure precision, recall, F1, erroneous approvals, supplementation and failure handling. Keep the 30-question Q&A comparison and human citation-support measurement separate. AI-1 and AI-2 evidence covers synthetic local tests and Chrome. The Ollama integration is verified locally. Live GLM review quality, device acceptance, production database behavior and Huawei Cloud acceptance remain pending.
