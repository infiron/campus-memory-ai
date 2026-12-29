# 本地验证记录

## Phase 6A.5 maintenance focus and answer presentation

Fresh isolated selection passed 24 tests with the existing warning. Chrome verified maintenance dialog focus before and after, D6A-03 and D6A-04 regressions, local Q&A presentation and revoked historical citation handling. FR-09-09 also passed with distinct current and fixed demo scoring descriptions.

## Phase 6A.5 permission focus and maintenance

Fresh focused selection passed 22 tests with the existing warning. Chrome verified permission dialog exit and fallback, prior source-detail behavior, and maintenance cap, thresholds, role, error handling and audit checks. FR-06-09 also passed the separate Chrome Q&A loading, double-click, offline and timeout recovery checks.

## Phase 6A.5 final write recovery groups

Fresh isolated selection passed 77 tests with the existing warning. Chrome and read-only SQLite verified source permission, withdrawal/reopen and catalog recovery. Permission editor Escape and Cancel reproduced loss of keyboard focus at desktop and 390 CSS px. FR-19-02 also passed the Chrome course application field checks.

## Phase 6A.5 reviewer and administrative recovery

The isolated focused group passed 44 tests with the existing warning. Chrome and read-only SQLite verified four reviewer outcomes and one transition per response-loss case, plus source invalidation and catalog deactivation. Chrome checked review keyboard navigation, validation and cancellation.

## Phase 6A.5 focus and appeal acceptance

Chrome verified D6A-03 focus restoration at desktop and 390 CSS px, appeal creation and resolution response loss, and AT-33 boundaries. The final focused backend group passed 15 tests with the existing warning. One earlier combined run failed in the citation concurrency fixture and was corrected by using an isolated synthetic decision without competing source data.

## Phase 6A.5 citation feedback acceptance

Fresh 18-test selection passed with the existing warning. Separate Chrome evidence verified citation retry and guest login flows. Read-only SQLite verification found exactly one citation context for each intended report and none for the ordinary report.

## Phase 6A.5 course workflow recovery

Fresh isolated selections passed 61 mixed-claim and Q&A tests and five scope tests with the existing warning. Chrome verified lost-response course edit and submission recovery and account isolation.

## Phase 6A.5 feedback and protected-write acceptance

Fresh selections passed 19 protected-write and feedback tests and 40 catalog, source and admin tests. Chrome confirmed ordinary feedback lost-response recovery, separate reports, account isolation and reviewer ordering. Source-detail Escape returned focus to BODY at desktop and 390 CSS px.

## Phase 6A.5 protected writes and source boundaries

Fresh isolated selections passed 54 protected-write and related tests, 3 source-validation tests, and 7 eligibility and ranking tests, each with the existing warning. Chrome verified experience edit and submission response loss and same-name/disabled course filtering.

## Phase 6A.5 continuation evidence

The accepted checkpoint rerun passed five tests. The next focused group passed 54 tests. The updated acceptance module passed five tests including mocked extraction. Fresh Chrome covered overview navigation, search and audit recovery, desktop and 390 CSS px admin checklist checks, and experience-draft retry and account isolation.

## Phase 6A.5 targeted acceptance

Restored search passed five focused tests, including exact parity and connected FI-3. Tests for authorization, bilingual search, maintenance and applicability passed 26 cases. Five additional focused tests passed for invalid Q&A input, ambiguity and clarification. Each run had one existing warning. The prior unified result and offline checkpoints remain historical evidence.

## Phase 6A exit review

Fresh isolated focused evidence passed 39 tests with the existing warning. Two new paired runs measured 4.904 s to 4.556 s and 4.004 s to 4.370 s at five clients, with zero HTTP errors. Fresh compatibility checks preserved schema, sampled records and foreign keys. The prior unified run, accepted Chrome checks and both offline FI-3 demo stages are carried forward.

## Phase 6A.3.4 targeted evidence

- Focused backend run on an isolated copy passed 24 tests in 20.40 s with the existing Starlette/AnyIO deprecation warning.
- The focused exact HTTP comparison against `f6c09c3` passed all 18 requests across anonymous and administrator access, ranking, pagination, empty results, and invalid parameters.
- Headless Chrome at 1280 and 390 CSS px displayed all eight checklist rows without horizontal overflow or external success badges. Guest access was denied, the unauthenticated admin metrics API returned 401, Escape restored dialog trigger focus, and a simulated 503 recovered through page retry. The focused backend run also checked reader denial.
- Both disposable FI-3 demo stages passed. The complete stage also produced feedback and a decision-linked appeal.

- The unified suite completed with 419 passed, three opt-in Ollama skips, and the existing Starlette/AnyIO warning in 611.21 seconds. The connected FI-3 test was included.
- Two startups of the isolated Phase 5D SQLite fixture preserved schema, sampled records and foreign-key integrity. Course draft replay retained one identity across lifespans.
- Three additional disposable retry probes passed for course edit and submit conflicts, general feedback replay and intentional repeats, and concurrent account creation.
- Two paired 638-source runs used the original workload and matched all 144 expanded baseline HTTP responses per optimized repetition. At five clients, P95 search latency was 3.894 s → 4.741 s and 4.284 s → 3.740 s. The advisory 3 s target remains open. The full run results and browser evidence are in the Phase 6A continuation bundle. Edge did not yield usable application evidence.

## Phase 6A.3 course draft and local acceptance

| Check | Observed |
|---|---|
| Focused backend | 64 passed, 1 existing Starlette/AnyIO deprecation warning. |
| Unified backend | 419 passed, 3 opt-in Ollama tests skipped, 1 existing Starlette/AnyIO deprecation warning (510.80 s) |
| Existing Phase 5D SQLite | Two starts preserved schema and sampled user/course/evidence/history/audit rows. Foreign-key checks passed. Two different Uvicorn processes independently returned HTTP 201 with draft ID 2 for one owner/key. |
| FI-3 | Connected pytest case and both disposable demo checkpoints passed. |
| Chrome desktop | Before: two 201 responses with draft IDs 2 and 3 after losing a committed response. After: two 201 responses with draft ID 2, one visible draft, one HTTP request for the double-dispatch and changed payload blocked without another create. Also verified source registration failure/retry, display of saved ID/state/permission, QA error input retention, and overview lifecycle/principles. |
| Chrome 390 CSS px | Two deliberate drafts used distinct keys and returned distinct IDs without horizontal overflow. Enter opened the login dialog, Tab returned to its first control after the edge hop, Escape restored focus, and a background focus attempt was blocked. |
| Expanded search | 638 sources, 5 clients, 100 mixed requests. P95 3.229 s mixed, 3.324 s search, 0 HTTP errors. The V1.2 non-AI 3-second P95 is suggested. Instrumentation showed pre-pagination scoring/assembly and ORM candidate load dominating. No performance behavior changed. |

All checks used disposable data and offline or mocked providers. Phase 5D unified 416/3 is carried-forward baseline evidence, distinct from the new unified run. Additional-browser and physical mobile coverage remain open. FR-18-07 is a newly verified local defect awaiting approval. The checklist currently groups cloud, license and evidence under one status without marking them passed.

## Phase 5D dashboard and owner experience

Phase 5C baseline `b1ae4ea`. Tests ran against disposable data with no external model quota and isolated Windows pytest directories.

| Check | Observed |
|---|---|
| Focused backend | 30 passed. Included dashboard scopes, confirmation and current permissions, direct ownership/session revocation, course management, Phase 5B correction proof, history and FI-3. An initial test assertion used the dashboard payload to check an admin-only analytics key. The corrected assertion and the final focused suite passed. |
| Full backend | 416 passed, 3 opt-in Ollama tests skipped, and one existing Starlette/AnyIO deprecation warning (481.63 s). |
| Existing-data SQLite | Two startups on a disposable existing Phase 5C FI-3 SQLite copy preserved schema and sampled rows. Foreign-key checks passed before and after both startups. |
| Desktop and 390 px Chrome | Desktop and 390 px passed. Checked guest/owner/staff metric scopes, 503 and retry, valid zeros and production display with mocked responses, keyboard history and question reuse, revoked sessions and delayed dashboard responses after cross-tab logout, owner appeal outcome, long/empty/unknown experience lists, and cancellation retaining an unsaved mobile edit. |
| FI-3 | Both disposable stages passed on mocked providers. Connected acceptance is included in backend regression. |

## Phase 5C restoration and historical protection acceptance

Verified baseline `f6fc7cc` on `rey`. Used isolated synthetic SQLite data and mocked providers. See the restoration matrix in REQUIREMENTS_TRACEABILITY.md.

| Check | Observed result |
|---|---|
| Focused backend | 200 passed, 3 opt-in Ollama tests skipped, and 216 deselected in the restoration selection. Final targeted rerun of the strengthened FI-2 dependency and course-history cases: 3 passed. |
| Full unified backend | 416 passed, 3 opt-in Ollama tests skipped, and one existing Starlette/AnyIO deprecation warning (478.53 s). The Phase 5B baseline reproduced at 415 passed and 3 skipped. |
| Existing-data SQLite | Two startups against a disposable Phase 5B database copy preserved the existing schema and sampled users, catalog, evidence, answer, and audit rows. Foreign-key checks were clean before and after both startups. |
| Chrome desktop and 390 px | At desktop width (1052 CSS px), the rename dialog warned about revalidation, and the same course ID showed the new name while the old automatic publication stayed excluded. At 390 CSS px, disabling and re-enabling the course left that publication excluded, with no horizontal overflow. |
| FI-3 connected and disposable checkpoints | Both disposable scripts passed. The answer stage reached a replay-verified saved citation. The complete stage also reached feedback governance and a decision-linked appeal. The connected pytest case is included in the backend runs. |

New regression coverage distinguishes revoking a quoted source from invalidating a claim association while the source remains public. It checks storage preservation and prevents stale associations from reaching Q&A assembly. Course suspension now invalidates structured feedback citation status, and dependent experiences still require their own review. No schema changes or external quota use.

## Phase 5B feedback closure acceptance

Baseline `ac28c99` on the original `rey` checkout. All testing used synthetic data, mocked external providers and isolated Windows pytest directories.

| Check | Observed result |
|---|---|
| Focused backend | 100 passed in the closure, governance and replay selection. After the compatibility corrections, all 55 tests in the targeted follow-up selection passed. Each run emitted the existing Starlette/AnyIO deprecation warning. |
| Full unified backend | 415 passed, 3 opt-in Ollama tests skipped, and one existing Starlette/AnyIO warning in one unified run. |
| SQLite compatibility | Two startups on a Phase 5A SQLite copy preserved schema, sampled records and foreign-key integrity. No schema changes are needed. |
| Desktop Chrome, 1050 px | Reviewer selected the dispute category and current authorized linked source, entered a reason and recorded a disputed decision. |
| Chrome, 390 px | After a linked appeal received a revalidation outcome, a reviewer reopened the same case from the feedback card. History retained the dispute and reopening, with no horizontal overflow. |
| FI-3 | The connected backend case and both disposable checkpoints passed. |

Focused cases include owner-only answer replacement, scope and citation proof, unauthorized corrections, unchanged saved answer and replay, deletion masking, unapproved reopening, identical concurrent retry, injected rollback, evidence permission checks and an appeal that preserves the automatic supplementation receipt. The first unified run exposed four failures from changing the experience audit detail format and one failure from removing the unavailable-source metadata response. Both contracts were restored while retaining revision checks and current-content masking. An earlier focused check also preserved the legacy human history shape.

No external model quota was used. Evaluation datasets and the demo harness remain unchanged. Phase 5C reinstatement, formal comparative evaluation, human citation assessment and deployment remain open.

## Phase 5A session, role and identity acceptance

Baseline `a9b148d` on `rey`. Tests used disposable databases and unique writable Windows pytest `--basetemp` paths.

| Check | Observed result |
|---|---|
| Focused regression | 56 passed, one existing Starlette/AnyIO warning. |
| Full unified regression | 412 passed and 3 opt-in Ollama checks skipped in one run, with one existing Starlette/AnyIO warning. Two existing frontend checks also passed after the final demo-prompt cleanup. |
| Existing-data SQLite | Two startups added only `auth_sessions`. Sampled accounts, sources, answers, citations, workflow and audit rows stayed identical. Foreign-key checks passed. The pre-upgrade signed test bearer was rejected. |
| Chrome desktop, two tabs | Login and reload restored the same valid session. Logout removed it in both tabs and the old server bearer returned 401. A response deliberately delayed until after logout was discarded. |
| Chrome at 390 px | Switched accounts, discarded a delayed response from the previous account, and cleared the view after the active bearer returned 401. No page overflow. |
| Production-mode Chrome on imported fixtures | The chooser stayed hidden, the account endpoint returned no hints and an imported reserved account could not sign in. Follow-up tested that the guest feedback sign-in prompt left both fields blank in production. |
| Guest citation handoff | Same public source stayed prefilled through login. Anonymous citations gained no private answer association. |
| FI-3 | Connected backend test passed. Both the answer and complete disposable checkpoints ran. |

The original legacy-token assertion expected a valid old token and was updated to follow approved migration semantics. An intermediate cache-header compatibility failure was corrected by preserving explicit existing no-store headers. The checked-in evaluation datasets and demo harness are unchanged. No external model quota was used.

## FI-3 connected synthetic acceptance

Authoritative baseline `5c48558` on `rey`, with 406 prior passes and three opt-in skips. The annotated AI-8 fallback tag remains at `31d08d4`.

| Check | Observed result |
|---|---|
| Connected journey | The same admitted course, published experience, source and saved grading citation continued through activated credibility, answer replay, citation feedback, requeue, source revocation and masked history. A course appeal preserved the original suspension. Restoration required fresh verified evidence and left the ineligible experience hidden. |
| Recovery | One mocked overload triggered provider cooldown without spending a supplement request. After the simulated cooldown, the expired lease was recovered and processing resumed. The harness initially attempted the retry before cooldown expiry and was corrected to advance the provider clock. No production safeguards were relaxed. |
| Focused regression | 85 passed, one existing Starlette/AnyIO warning. The expanded connected journey was rerun separately and passed with and without local Ollama. |
| Unified backend | 407 passed and 3 opt-in Ollama checks skipped in one pytest run, with one existing Starlette/AnyIO warning. The final added assertions on report fingerprints, post-revocation Q&A, and ranking were verified in the separate journey rerun. |
| Existing-data startup | Two starts preserved the schema and sampled rows, including a saved answer with three citations, an activation, four workflow tasks, a feedback case and an appeal. Foreign-key checks passed. |
| Desktop Chrome, 1048 px | On the answer checkpoint, submitted the grading question, saw the exact quotation and opened citation-prefilled feedback. Browser submit-to-citation observation was 692 ms on the lexical setup. |
| Chrome, 390 px | On the governance checkpoint, saved history was visibly masked with zero citation controls. The contributor could view the written course-appeal outcome. Neither screen overflowed horizontally. |
| Controlled local timings | First observed and repeat embeddings returned 1024 dimensions in 526 ms and 51 ms. No model unload was forced, so FI-3 did not establish a cold start. FI-2 recorded cold deadline fallback. Scoped lexical retrieval and retrieval plus local rerank took 314 ms and 608 ms. The separately instrumented semantic step scored three passages in 705 ms, then 319 ms on repeat. Complete HTTP Q&A took 352 ms lexical and 556 ms with warm Ollama. These are single observations on the synthetic demo, not load results. |

The 12 verification pairs and six Q&A fixtures retain their original expected outcomes. No external model calls or comparative evaluations ran. Complete V1.2, live models and real failover, independently double-annotated experiments, human citation support, performance/security and cloud acceptance remain open.

## FI-2 controlled synthetic Q&A acceptance

Baseline `rey` at `92437ff` with the annotated `demo-ai8-accepted` tag still targeting `31d08d4`.

| Check | Observed result |
|---|---|
| Focused regression | 58 passed, 3 opt-in Ollama tests skipped, one existing Starlette/AnyIO deprecation warning. |
| Unified regression | 406 passed and 3 opt-in Ollama tests skipped in one pytest run, with one existing Starlette/AnyIO deprecation warning. |
| Repeated SQLite startup | Two startups preserved the schema and sampled accounts, sources, answers and five existing citation links. Foreign-key checks were clean. FI-2 extends citation snapshot JSON in place and needs no schema migration. |
| Desktop Chrome, 1048 px | Submitted a scoped grading question, saw the original grading quotation, three saved citations and structured citation-report controls. |
| Mobile-width Chrome, 390 px | Opened the saved answer after source permission was revoked. The UI masked the answer and showed no citation controls, with no horizontal overflow. |
| Controlled local reranking | BGE-M3 returned 1024 dimensions. First cold attempts hit the three-second deadline and returned lexical results. A separate warm-up took 4,323 ms. The three-passage lexical ordering step was below 1 ms. Warm Ollama rerank took 453 ms and a repeated run took 323 ms. These are point observations on synthetic text, excluding retrieval and answer generation. |

The initial focused ordering exposed an existing dependency on prior database setup for the credibility-ranking cleanup fixture. That fixture now explicitly depends on the test client. No cloud calls were made. The six Q&A inputs have predefined expectations and are separate from the 12 verification pairs and the future comparative and human citation-support evaluations.

## FI-1 public credibility acceptance

Baseline `rey` at `31d08d4`. The annotated local fallback tag is `demo-ai8-accepted`. Verification used synthetic fixtures, mocked providers, isolated SQLite databases, and unique writable Windows pytest `--basetemp` directories.

| Check | Observed result |
|---|---|
| Focused regression | 52 passed, including all 10 provider-routing tests, with one existing Starlette/AnyIO deprecation warning. |
| Full backend regression | 401 distinct cases passed and 3 opt-in Ollama cases skipped. The first unified run passed 401. The exact final unified run passed 400 and failed the admin bootstrap case because the test copy lacked the baseline scripts directory. After restoring that directory, the full super-admin module passed all 5 cases, including the bootstrap case. Each run emitted the existing Starlette/AnyIO deprecation warning. |
| Additive SQLite migration | Two startups upgraded an AI-8 SQLite database with a saved answer and five citation links. Startup added only `ai_credibility_activations`. Sampled accounts, source and experience records, answers, citations, jobs and audit rows were unchanged. Foreign-key checks passed. |
| Desktop Chrome, 1046 px | Reviewer opened the published source, viewed the saved confirmations, activated the assessment and observed A = 20 plus the confirmed material conflict in source detail. |
| Chrome at 390 px | After authorized revocation in the disposable database, a reader observed ordinary fallback A = 50, revalidation status and the retained conflict, without a most-credible badge, staff controls or horizontal overflow. |

Regression coverage combines AI-5 claim and authorization cases with FI-1 activation, rollback, concurrent writes, scoring consistency across detail, search and citation snapshots, replay v1/v2, and conflict hold and release. The activation flag remains default-off, and turning it off in the synthetic environment retains existing unresolved conflict safeguards. Historical quotations remain subject to current eligibility masking.

The 12 paired cases in [evidence/fi1_preliminary_pairs.json](evidence/fi1_preliminary_pairs.json) define synthetic inputs and expected outcomes. No comparison results were generated and no cloud quota was used. FI-2 and FI-3, live GLM acceptance and real failover, pinned-model quality, automatic publication approval, real-user rollout, complete V1.2 acceptance, formal experiments, human citation support, performance and security acceptance, and Huawei Cloud delivery remain open.

## AI-8.2 and AI-8.3 controlled synthetic acceptance

Baseline `rey` at `dc2c152`. Windows SQLite with writable pytest `--basetemp` directories, synthetic fixtures and mocked providers. No cloud API quota used.

| Check | Observed result |
|---|---|
| Focused regression | 63 passed with one existing Starlette/AnyIO deprecation warning. All 10 provider-routing tests passed with their existing assertions. |
| Full backend regression | 399 passed, 3 opt-in Ollama checks skipped across three isolated SQLite partitions. One existing Starlette/AnyIO deprecation warning per partition. The final focused run also exercised the maintenance fixture isolation added after the unpartitioned run exposed cross-test interference. |
| Additive SQLite migration | Started the completed app twice against a database created at `dc2c152`. Only `ai_workflow_tasks` and `workflow_appeals` were added. Roles, existing feedback, evidence links, source and experience rows, and operation log samples were unchanged. Foreign-key checks passed. |
| Desktop Chrome, 1044 px | Reporter saw the requested-evidence status, submitted a reply and opened an appeal against the original decision. |
| Mobile-width Chrome, 390 px | Administrator saw the unchanged-gap exception with authorized evidence and history, then recorded a written appeal outcome. The reporter saw it and retained the original decision. Staff controls were absent in the reporter view and the page had no horizontal overflow. |

The API and worker regression covers concurrent intake and reply deduplication, held course intake until authorized evidence exists, course approval, timeout and revocation, stale tasks, lease recovery, rollback, unchanged-gap escalation, the two-request cap and appeal ownership and attribution. Existing suites cover experience initiation and checkpoints, model overload and invalid responses, course restoration, role restrictions and manual workflow compatibility. Chrome checks cover the focused end-to-end feedback and appeal path.

GLM-4.7-Flash remains primary. Qwen's initial capped live integration previously passed. Full GLM live acceptance, real cross-provider failover, pinned-model evaluation, automatic publication model approval, real-user rollout and the Final Integration gates remain open.

## AI-7.3 controlled synthetic governance

Verified locally from `rey` commit `e8ebb71` using synthetic SQLite fixtures and mocked providers. The checkout owner recorded the prior AI-7.2 baseline of 377 passed, three skipped, and one warning.

| Check | Result |
| --- | --- |
| Routing isolation | 10 passed with a disposable conflicting `.env`. The overrides pin provider routing, budgets, and embedding settings before application imports. |
| Focused backend | 81 passed across feedback governance, AI revalidation, supplements, provider routing, publication rules, credibility and historical replay. |
| Full backend | 389 passed, three opt-in Ollama checks skipped. The existing Starlette/AnyIO deprecation warning remains. The final revision ran all 35 test modules across three disposable SQLite databases with explicit pytest base temporary directories. |
| SQLite upgrade | Passed two startups from AI-7.2. Preserved one feedback case, one review report and five citation links. The existing report retained its current fingerprint. The receipt table remained empty with execution disabled. |
| Desktop and mobile Chrome | Passed at 1042×702 and 390×844. Verified automatic request, deduplication, reporter-only reply, requeue, stale report masking and a second receipt after fresh staff verification. |

Acceptance covers concurrent request retries, permission changes, deletion, invalid output, provider failure, rollback, deterministic publication dependency failure, search/Q&A exclusion, historical masking and administrator restoration. Existing credibility and manual feedback regression paths remain covered. No cloud quota was used.

## AI-7.2 advisory feedback revalidation

Verified locally with synthetic SQLite data, mocked LLM responses, and mocked optional BGE-M3. The pilot is disabled by default.

| Check | Result |
| --- | --- |
| Focused backend | 49 passed across feedback verification, structured citation feedback, supplements, and provider routing. |
| Full backend | 377 passed and three opt-in Ollama checks skipped. The existing Starlette/AnyIO deprecation warning remains. |
| SQLite upgrade | Passed two startups from the AI-7.1 schema. The existing structured feedback case and five evidence links were retained, and the new review fields defaulted off. |
| Chrome desktop and mobile | Passed at 1040×700 and 390×844. Verified the contradiction report, copying a recommendation, staff submission of the evidence request, reporter privacy, reply and requeue, stale report masking, and advisory rerun. |

The acceptance scope covers term changes, subjective differences, advice premises, incorrect quotes, irrelevance, shared origins, unsupported evidence, invalid output, provider failures, concurrent retries, rollback, deletion and authorization changes. No live provider quota was used. AI-7.3 synthetic governance is covered above. See the AI-8 synthetic acceptance results above. Public AI credibility, ordinary Q&A integration, complete GLM live acceptance, real provider failover, pinned-model quality evaluation, real-user automation, formal comparative evaluation, and Huawei Cloud deployment remain open.

## AI-7.1 structured citation feedback

Verified locally on 2026-12-20 from `rey` commit `5236b37` using synthetic SQLite data and offline Q&A. Feedback performs no model dispatch.

| Check | Result |
| --- | --- |
| Focused backend | 54 passed across citation feedback, supplements, saved answers, acceptance, source governance, maintenance and the V1.1 legacy feedback migration. |
| Full backend | 351 passed and three opt-in Ollama checks skipped. The existing Starlette/AnyIO deprecation warning remains. |
| SQLite upgrade | Passed. Migrated a database created by AI-6.2 and booted it twice. Preserved one legacy feedback record, one saved answer, five evidence links, four courses and 32 sources. Existing scoring snapshots, permission records and publication dependencies were checked for unchanged values. Verified that a legacy citation can receive structured feedback with an unknown original source version. |
| Chrome desktop and mobile | Passed at 1280×900 and 390×844. Verified distinct citation prefill, cancellation and reset, live and saved citation submission, guest login hand-off, reviewer privacy and deletion detachment. |

Original citation versions remain unknown for pre-migration links. An exact source span is recorded only for a unique verbatim excerpt. AI-7.2 advisory revalidation is covered above. AI-7.3 synthetic governance is covered separately. Complete GLM live acceptance, real provider failover, pinned-model evaluation, automatic publication model approval, real-user automation, public AI credibility, ordinary Q&A integration and Huawei Cloud deployment remain open.

## AI-6.2 controlled synthetic course approval

Verified locally on 2026-12-20 with synthetic fixtures and mocked providers. The default configuration leaves automatic course execution off.

| Check | Result |
| --- | --- |
| Focused backend | 42 passed across course execution, verification and management. Cases include concurrent approval, exact and semantic duplicates, pending applications, private evidence, targeted returns, provider failures, malformed output, manual confirmation, revocation, restoration and transactional rollback. |
| Full backend | 341 passed, 3 opt-in Ollama checks skipped. The existing Starlette/AnyIO deprecation warning remains. |
| SQLite upgrade | Passed. Booted an existing AI-6.1 seeded database twice with the new code. The additive admission table has three unique references. All four original courses and all 29 published experience links were preserved. |
| Chrome desktop and mobile | Passed at 1280×900 and 390×844. Verified the targeted return, automatic admission receipt, contributor privacy, semantic duplicate hold, evidence revocation, denied restoration without fresh evidence and successful manual restoration of the same course ID. |

Qwen's initial three-call live integration remains passed. Complete GLM-4.7-Flash live acceptance, real cross-provider failover, pinned-model quality evaluation, automatic publication model approval, real-user automation and production database acceptance remain open. See the AI-7.1 section for the later feedback milestone.

## AI-6.1 course verification recommendations

Verified on 2026-12-20 using disposable SQLite and mocked providers.

| Check | Result |
|---|---|
| Focused backend | 27 passed for course verification and existing course management. Cases cover independent evidence, missing codes, cross-school isolation, duplicate identity, invalid citations, provider failure, revocation, stale and superseded reports, administrator exception handling and existing concurrency and rollback guards. |
| Full backend | 326 passed, including 12 AI-6.1 cases. Three opt-in Ollama checks skipped. The existing Starlette/AnyIO deprecation warning remains. |
| Additional boundary probes | Both passed. Repeated runs on one application revision shared a request budget, and revocation during a mocked response discarded the result. |
| Additive migration | The previous SQLite schema upgraded twice with four existing course IDs and 29 published experience links preserved. The two private tables, synthetic marker and course-specific LLM attempt reference were added. |
| Desktop and mobile Chrome | Passed at 1280×900 and 390×844. Verified suggested supplementation, official evidence registration, recommendation, existing manual confirmation, potential duplicate, contributor privacy and stale-report masking after revocation. |
| Provider scope | LLM and embeddings were mocked. No external requests or paid usage. GLM remains primary and Qwen remains secondary. |

The pilot accepts one independently verified authorized official record for a complete new identity. It distinguishes incomplete and conflicting information, exact and potential duplicates, stale evidence and unavailable providers. Linked recommendations are rechecked inside the existing manual confirmation transaction. AI-6.2 synthetic execution and AI-7.1 are covered above. Production database acceptance, pinned-model quality, real-provider failover and the remaining AI-7 milestones are open.

## AI-5 reviewer credibility pilot

Verified on 2026-12-19 with disposable synthetic SQLite databases and mocked providers.

| Check | Result |
|---|---|
| Focused backend | 12 passed. Coverage includes scoped support, lowest material band, conflict override, embedded advice premise, non-factual submissions, insufficient evidence, historical and offering context, possible shared origins, access boundaries, automatic-publication exclusion and stale evidence. |
| Full regression | 314 passed, including 12 AI-5 cases. Three opt-in Ollama checks were skipped. The existing Starlette/AnyIO deprecation warning remains. |
| Additive SQLite setup | Created only the new assessment table on an existing schema and preserved a pre-existing catalog revision. |
| Chrome | Passed in Chrome at 1280×900 and 390×844. Confirmed two claims, observed the conflict band A = 20, inspected S/T/D hints, verified contributor restrictions and reloaded a stale candidate after permission revocation. No mobile overflow was observed. |
| Provider and automation scope | The only provider inputs were mocks. Qwen's initial AI-4.2 live integration passed separately. GLM live acceptance, real failover, pinned-model quality, automatic publication approval and real-user automation remain open. |

The reviewer candidate uses the existing formula and leaves public scores, rankings, ties and historical replay on the existing path. AI-6 awaits review of this acceptance.

## AI-4.2 mixed-claim synthetic pilot

Verified with disposable SQLite databases and synthetic course content on 2026-12-16.

| Check | Result |
|---|---|
| Backend regression | 288 passed, including 21 AI-4.2 cases. Three opt-in Ollama tests skipped. Existing Starlette/AnyIO deprecation warning. |
| API and database | The suite covers independent support per claim, advice and personal experience, embedded premises, targeted supplementation, conflicts and historical context, shared origins, incomplete coverage, bounded batches, timeouts, reviewer races, evidence revocation and atomic rollback. Existing AI-4 publication tests still run. |
| Chrome | Headless Google Chrome at 1280×900 and 390×844 passed mixed publication, the contributor's own claim labels and public links, selective revocation and reviewer handoff, and a targeted evidence request with contributor reply. |
| Live GLM-4.7-Flash | Incomplete. The first provider run stopped after one extraction request because the exact-span coverage guard held the submission. A later attempt failed during provider invocation. The final run returned HTTP 429 on call one and queued a bounded retry. No factual or quality calls completed and no publication was attempted. |

### Acceptance follow-up

The first live response was discarded with its disposable database. The original output could not be recovered for diagnosis. Replaying the exact smoke submission locally with four exact claim spans passed coverage. Three controlled variants reproduced the hold by omitting `建议`, omitting the embedded exam claim, or folding that claim into the advice. These results establish the behavior of the coverage guard. The precise defect in the first model response remains unconfirmed.

The focused AI-4.2 suite passed all 25 cases, including the four coverage replays. Three live attempts during this follow-up stopped on the initial extraction call with HTTP 429. The diagnostic run and the cooldown retry both returned code `1305`, which [BigModel documents as model overload](https://docs.bigmodel.cn/cn/faq/api-code). Neither diagnostic response provided a numeric retry delay. The worker queued its bounded retry and the smoke command exited. Live acceptance remains open because the provider returned no extraction to verify.

The smoke command below makes at most three requests for one disposable synthetic job and exits without draining queued retries. It prints the provider's numeric error code and any numeric retry delay when available. Mock-backed regression covers the multi-stage workflow. Similarity and privacy checks remain bounded heuristics.

```powershell
.\backend\.venv\Scripts\python.exe -B scripts/run_ai42_glm_smoke.py
```

## AI-4.2 provider routing follow-up

Verified in a disposable SQLite database on 2026-12-18.

| Check | Result |
|---|---|
| Backend regression | 300 passed, including eight provider-routing cases. Three opt-in Ollama checks skipped. The existing Starlette/AnyIO deprecation warning remains. |
| Offline Q&A | 30 synthetic cases. 24 automatic matches, zero differences, and six reserved for human judgment. |
| Shared routing and publication | Mocked BigModel overload and Qwen failover, checkpoint resume, reviewer-only provenance, malformed output, shared concurrency and rate limits, half-open probes, retry guidance, request and cost limits, revocation before failover, and approved single-profile execution. |
| Live extraction diagnosis | A synthetic GLM response contained overlapping advice and premise spans and labeled the exam fact as `other`. The extractor now sends clear causal premises as separate original-text segments, provides a category hint for recognized facts, and retains the sentence context for the validation and scope checks. Regression rejects the observed overlapping response. |
| Capped primary live smoke | Incomplete. After the extraction correction, the cooldown run validated exact extraction coverage and saved the factual citation batch. The third and final permitted request, the risk and quality stage, returned HTTP 429 with BigModel code `1305`. The recommendation-mode run performed no publication. On 2026-12-18, all three follow-up attempts in recommendation mode, including two retries after separate 90-second cooldowns, returned HTTP 429 / BigModel code `1305` at extraction. Each stopped after one call. AI-4.2 live acceptance remains open. |
| Capped secondary live smoke | Passed on 2026-12-18. Alibaba Cloud `qwen4-35b-a3b` completed extraction, factual verification and risk and quality assessment in three calls in recommendation mode. |

Each CLI smoke run selects one profile independently and allows at most three attempts for one synthetic case in recommendation mode. A single passing fixture establishes integration. A separate pinned-model quality evaluation and explicit approval are required for publication.

```powershell
.\backend\.venv\Scripts\python.exe -B scripts/run_ai42_glm_smoke.py --profile primary
.\backend\.venv\Scripts\python.exe -B scripts/run_ai42_glm_smoke.py --profile secondary
```

### Qwen4 secondary preparation

The focused provider-routing and AI-4.2 suite passed all 36 cases. An offline run of the secondary smoke command completed the exact three-call synthetic fixture in recommendation mode. The mocked DashScope endpoint received `enable_thinking=false` for each stage. The separate live run used the configured Alibaba Cloud `qwen4-35b-a3b` secondary with fallback disabled. It covered all four original claim spans, validated exact citations, identified the exam contradiction and recorded single-source support for the grade weight. Advice and personal experience passed their quality checks, and the conflict held publication. The run performed no automatic action. GLM-4.7-Flash remains the default primary, and its complete live verification is still pending. This result does not confer publication approval.

## AI-4 synthetic decision policy

Verified on 2026-12-16 with isolated, seeded SQLite databases and mocked claim judgments.

| Check | Result |
|---|---|
| Backend regression | 267 passed, including 11 AI-4 cases. Three opt-in live Ollama cases skipped. The existing Starlette/AnyIO deprecation warning remains. |
| Offline Q&A | 24 automatic matches, zero differences and six cases for human judgment across 30 synthetic cases. |
| API and database | Recommendation-only behavior, verified independent witnesses, duplicate and incomplete claims, single request per cycle, reply replay, administrator resolution, and publication revocation. The permission API preserved publication with two remaining origins and suspended it below the threshold. |
| Chrome | Desktop and 390×844 verified synthetic publication, permission revocation and reviewer handoff, one system request with contributor reply, and staff handoff after unresolved supplementation. |

The pilot uses labeled synthetic fixtures. Broader efficacy with independently annotated data and production rollout remain pending.

## AI-3 shadow evidence verification

Verified on 2026-12-16 with synthetic SQLite fixtures.

| Check | Result |
|---|---|
| Backend regression | 256 passed, including 16 AI-3 cases. Three opt-in live Ollama cases skipped. The existing Starlette/AnyIO deprecation warning remains. |
| Offline Q&A regression | 30 synthetic cases reproduced 24 automatic matches, zero differences, and six cases for human judgment. |
| Evidence and safeguards | Mocked cases cover direct contradiction, competing evidence, unresolved offering scope, historical difference, insufficient evidence, provenance grouping, malformed citations, bounded retries and revocation. |
| Live GLM-4.7-Flash | The explicitly authorized external run completed one synthetic job in one provider request. Exact citations passed validation. The closed-book claim was contradicted by the open-book passage, and the 60% grade weighting had single-source support. |
| Chrome | Desktop and 390×844 checks covered owner progress, reviewer-only verdicts and citations, conflict, single-source support, insufficient evidence, historical differences, unresolved offering scope, unavailable verification with retained candidates, and report masking after revocation. |

The synthetic smoke test establishes connectivity and the two cited outcomes. The independently annotated evaluation remains planned.

## AI-2 live Ollama embedding integration

Verified on Windows using synthetic Chinese text, `bge-m3:latest` and the local `/api/embed` endpoint. The full suite ran with `RUN_OLLAMA_LIVE_TESTS=1`.

| Check | Result |
|---|---|
| Backend regression | **243 passed**, with the existing Starlette/AnyIO deprecation warning. |
| Offline Q&A regression | 30 synthetic cases reproduced 24 automatic matches, zero differences, and six cases for human judgment. |
| Live adapter and worker | The adapter returned 1,024 dimensions for each item. The worker produced a hybrid report through Ollama and completed a lexical-only report with an unreachable endpoint. |
| Cache and authorization | Mocked transport checks covered UTF-8 batch bytes, deduplication, LRU and expiry, model and source version changes, invalid vectors, and access after source revocation. |
| Hardware observation | Immediately after the live run, `ollama ps` reported 689 MB loaded, 100% GPU and a 4,096-token context. |
| Observed batch latency | A first six-text call took 9,595 ms after the model was unloaded. The six-text call in the warm regression took 412 ms. These are individual observations. |

| Synthetic pair | Cosine similarity |
|---|---:|
| Assessment paraphrase / unrelated comparison | 0.6835 / 0.3536 |
| Grade-weight paraphrase / unrelated comparison | 0.8279 / 0.3054 |
| Closed-book versus open-book | 0.9161 |
| 60% versus 40% | 0.9297 |

The high scores for conflicting statements are fixtures for AI-3 verification. The live run exercised Ollama and synthetic evidence retrieval. GLM verification and Huawei Cloud runtime validation remain planned.

## Competition AI-2 structured claims and authorized evidence

Verified on 2026-12-16 with isolated synthetic SQLite databases and in-process mocks.

| Check | Result |
|---|---|
| Backend regression | **231 passed**, including 12 new AI-2 cases. One existing Starlette/AnyIO deprecation warning. |
| Claims and scope | Verified exact spans, mixed claim types, conjunctions, preserved negation and qualifiers, canonical and unresolved terms, and invalid extractor output. |
| Evidence | Verified lexical ranking caps by claim and scope, authorized excerpts, school and course isolation, earlier versus later term, separate unknown-term context, permission proof checks, mock reranking, lexical fallback, and revocation during retrieval and on report read. |
| Backward compatibility | Verified AI-1 jobs complete under their original policy and old reports stay readable after repeated additive migration. |
| Chrome desktop and 390×844 emulation | Verified contributor confirmation and status, staff-only claim reports, distinct same-term, historical and term-unverified groups, later-term exclusion, retry after a failed status request, report masking after revocation, and the unresolved-scope display. A separate worker process produced the reports. |
| Frontend syntax | The updated JavaScript passed node --check. |

AI-2 tests cover candidate retrieval and report boundaries. Semantic support and contradiction assessment, live-model quality, production database behavior, physical device testing and Huawei Cloud acceptance remain pending.

## Competition AI-1 shadow review

Verified on 2026-12-16 with isolated synthetic SQLite databases and an in-process mock provider.

| Check | Result |
|---|---|
| Backend regression | **219 passed**, including 16 AI-1 cases. One existing Starlette/AnyIO deprecation warning. |
| Worker and persistence | Verified atomic enrollment and rollback, duplicate confirmation and claims, expired-lease recovery, stale submission revisions, supplemental reply replay, and bounded failures. |
| Provider and evidence boundaries | Verified malformed output, invented evidence IDs, unsupported text spans, timeout, privacy blocks, cross-school/course and permission exclusions, and revocation before dispatch, during processing and after saving. |
| Chrome desktop and 390×844 emulation | Contributor confirmation and queued/completed/failed progress, reviewer-only report, recovery from a failed status request, evidence revocation and report masking, and the ordinary manual publication action. The completed report was produced by a separate worker process. |
| Frontend syntax | Ran `node --check` on the three modified JavaScript modules. |

The pilot made no live provider calls. The prior 30-question offline baseline was reproduced at 24 automatic matches, zero differences, and six cases for human judgment. Formal review precision, live-model quality, real-device behavior, MySQL and Huawei Cloud acceptance remain pending.

## V1.2 Phase 4.1 source disclosure and invalidation

Verified on 2026-12-13 in an isolated export of the Phase 4.1 changes using synthetic SQLite data and mocked provider-boundary tests.

| Check | Result |
|---|---|
| Full backend regression | **203 passed** with one existing Starlette/AnyIO deprecation warning. |
| Registration and migrations | Tested bounded and cyclic repost references, concurrent registration retries, mismatched retry data, audit rollback, repeated schema upgrades and preservation of legacy authorization records. |
| Source reactivation and visibility | Tested permissions and scoped detail, historical proof access, stale revisions, disabled courses, scope mismatch, restore concurrency and rollback. Exercised revocation before embedding, during generation and at final citation persistence. |
| Chrome desktop and 390×844 emulation | Tested the legacy review queue, invalid registration and preserved form, lost-response replay, reviewer registry and feedback visibility, and manual link restoration. Registry had no page overflow at the tested width. |

Production database behavior, real external permissions, live providers and real-device browser acceptance remain open.

## V1.2 Phase 3 lifecycle acceptance

Verified on 2026-12-13 using a disposable export with synthetic SQLite data. Provider-boundary cases used mocks.

| Check | Result |
|---|---|
| Full backend regression | **196 passed in 53.32 seconds**, including six added lifecycle cases. One existing Starlette/AnyIO deprecation warning. |
| Course application states and privacy | Return and reject at both review stages, resubmission reset, rejected-state guards, timestamps, and private reviewer notes verified. Verified application materials stay outside embedding and model inputs. |
| Catalog and audit | Verified stable course ID, edit/visibility audit fields, linked application status while disabled, exclusion from model inputs, private answer masking, and restoration of eligible sources. An expired link stayed out after reactivation. |
| Experience withdrawal | Concurrent withdrawals produced one successful change, one conflict, and single review and operation records. Search, scoring, Q&A, source detail and saved-answer masking matched the new state. |
| Chrome desktop | Verified all six application and experience lifecycle states plus the experience supplement state, simulated unknown/empty/error states, catalog filters and failed reads, rename/default term, selector refresh, applicant history, draft resubmission and original snapshot preservation. |
| Thirty offline cases | **24 automatic matches, no differences, six cases awaiting human judgment** on the same synthetic evaluation set. |

Local checks cover AT-25–28 and applicable AT-41–52 paths. Production database behavior, policy decisions on proof retention, and broad device/production acceptance remain open.

## V1.2 Phase 3 course matching and direct confirmation

Verified on 2026-12-12 with synthetic SQLite data and offline AI configuration.

| Check | Result |
|---|---|
| Full backend regression | **190 passed in 50.32 seconds**, including three additional course tests. One existing Starlette/AnyIO deprecation warning. |
| D-03 1A | Normalized school, code and name checks. Distinct codes and different schools remain separate. Missing-code matches block creation and submission, with read-only preview for contributors. Preview redacts other applicants' reference numbers and inactive catalog details. Verified explicit selection when more than one known course matches. |
| D-03 2A | Direct confirmation continues to require an admin, another owner's pending application, written verification and a separate reason. Checked role denial, missing fields, required selection, stale repeat, stable existing course ID and a single audit record. Existing concurrency and rollback tests passed. |
| Chrome desktop | Exercised match preview, choosing a course from the submission and personal-record entry points, duplicate prevention before draft creation, distinct-code submission, and direct confirmation of a selected matching course. The earlier contributor and experience-confirmation browser flow also passed. |
| Offline AI regression | **24 automatic matches, 0 differences, 6 pending human judgments** across the same 30 synthetic cases. |

The applicable local FR-19-03/08/10–12 and FR-20-03 checks passed. Full catalog, lifecycle and deployment acceptance remains open.

## V1.2 Phase 3 application and confirmation permissions

Verified on 2026-12-12 using a disposable export with synthetic SQLite data and offline AI configuration.

| Check | Result |
|---|---|
| Full backend regression | **187 passed in 54.97 seconds**. Two focused regressions added. One existing Starlette/AnyIO deprecation warning. |
| API permissions | Course application create, edit and submit require the contributor role. Reviewer-only, administrator-only, super-admin-only and reader accounts were denied. Dual-role users can apply, and the applicant cannot review or approve their own application. Legacy owner history remains readable where the existing history permission allowed it. |
| Experience review entry | Missing, false, string, numeric and null confirmation values were rejected. Draft and returned states were preserved on failure. `confirm: true` with publication authorization submitted the draft, preserving saved fields omitted by the caller. |
| Chrome desktop | Verified reviewer entry controls, contributor course application, separate publication authorization, submission request with `confirm: true`, and reviewer course queue. |
| Offline AI regression | **24 automatic matches, 0 differences, 6 cases awaiting human judgment**, across the same 30 synthetic cases. |

This verifies the local FR-04-03 and FR-19-01 changes and relevant AT-02/03/27/41/43/45 scenarios. The remaining Phase 3 scope and D-03 decisions are tracked in the handover.

## V1.2 Phase 2 extraction and evidence-based Q&A

Verified on 2026-12-11 on an isolated export of the working tree with synthetic Windows SQLite data and the external providers disabled.

| Check | Result |
|---|---|
| Full backend regression | **185 passed in 49.89 seconds**, including 17 new Phase 2 cases. One existing Starlette/AnyIO deprecation warning. |
| Extraction and model boundaries | Tested four-field validation, complete original sentences, invented/malformed values, timeout, simulated high embedding similarity for an irrelevant source, revoked sources before embedding, revocation between embedding and generation, malformed embedding replies, and authorized citation excerpt persistence. Existing draft recovery, answer-write rollback and permission tests passed. |
| Scope, sufficiency and history | Tested course and semester mismatches, asking for a missing term without saving an answer, private questions, public rule guidance, supplemental M4 at 57.0, citation role/excerpt persistence, and continued score replay. |
| Chrome desktop and 390 px emulation | Verified clarification focus and retained input, separate supplemental evidence, recovered historical citation role and replay, score-rule guidance and navigation, editable extraction fallback and preserved original. Mobile supplemental result had no page overflow. Also reran the prior replay and D-05 browser flows after Phase 2 backend integration. |
| Thirty offline cases | **24 automatic matches, 0 differences, 6 designated for human judgment.** ANS-02 verifies synthetic M2 only in its isolated fixture, with M1/M2 as the only citations. EDGE-02 shows M4 as supplemental and current applicability as unconfirmed. EDGE-05 checks the rule explanation and independently verifies M1 at 75.5 without the top badge. |
| Static checks | `git diff --check` and both changed JavaScript files passed `node --check`. |

The offline checks cover cited IDs, known boundaries and expected behavior in the synthetic cases. An approved live provider, independent human citation-support judgments, provider-specific relevance calibration and complete device acceptance remain open.

## V1.2 Phase 1B historical score and ranking replay

Verified on 2026-12-11 against an isolated export of `rey` at `00f645a` with the replay changes applied, synthetic SQLite data, and AI provider configuration disabled.

| Check | Result |
|---|---|
| Full backend regression | **168 passed in 49.46 seconds**. One existing Starlette/AnyIO deprecation warning. Seven new replay cases cover AT-36/37, D-05, schema compatibility, and transaction failures. |
| Rules and rollout | Validated finite numeric inputs, exact tolerance bounds, explicit admin confirmation, unknown and corrupt versions, role denial, immutable archives, and successful concurrent-save arbitration and audit rollback on SQLite. |
| Replay and data lifecycle | Replayed a historical top tie after changing the weights and invalidating an uncited peer. Verified one rule during an in-flight weight change, answer-level conflict suppression, legacy and corrupt snapshots, current eligibility masking, confirmed deletion, repeatable startup migration, and rollback when a citation write fails. |
| Reference examples | M1 87.5, M2 81.0, M3 unscored, M4 57.0. M1 alone 75.5 without the top badge. |
| Chrome desktop | Verified canceling and confirming activation, archive lookup, stale edit and reload, synchronized live rule display, replayed tie and badge, D-05 masking and permanent deletion. |
| Chrome at 390 px | Owner history showed the original replayed scores without page-level horizontal overflow. |
| Offline 30-case evaluation | 21 automatic matches, 3 existing differences (ANS-02, EDGE-02, EDGE-05), and 6 designated for human judgment. Live-model acceptance remains open. |
| Static checks | `git diff --check` and `node --check` for `app.js` and `answer_history.js` passed. |

Older answers retain stored values and can lack sufficient data to replay. Full AT-01–AT-52, physical mobile and cloud database acceptance remain open.

## V1.2 Phase 1B credibility ranking and ties

Verified on 2026-12-11 on an isolated Windows checkout snapshot with synthetic SQLite data and model configuration disabled.

| Check | Result |
|---|---|
| Complete backend regression | **161 passed in 47.17 s**, including four new ranking tests in `backend/tests/test_credibility_ranking.py`. One existing Starlette/AnyIO deprecation warning. |
| Ranking coverage | Verified independent count, calendar date and S tie-breaks, complete same-day ties, separate term groups, checked and unchecked locators, unknown effective dates, a blocked leader, the 60-point boundary, insufficient groups, unresolved conflict and changes in source eligibility. Existing tie tests now verify their synthetic links before checking the same tie assertions. |
| Desktop Chrome | Verified scope group headers, same-day tie badges in the score table, source detail and Q&A, and refreshed rankings after marking one source link invalid. |
| Chrome at 390 px | The scoring view rendered without page-level horizontal overflow in mobile emulation. |
| Reference scores | M1 87.5, M2 81.0, M3 unscored and M4 57.0. M1 alone scored 75.5 without a top badge. |
| Offline 30-case AI evaluation | 21 automatic matches, 3 existing differences (ANS-02, EDGE-02, EDGE-05) and 6 designated human checks. Modes, outcomes and recorded differences matched the previous group across all 30 cases. |

Historical replay, unknown rule version validation and live-model acceptance remain open.

## V1.2 Phase 1B traceability and content completeness

Verified on 2026-12-10 on an isolated Windows checkout snapshot with synthetic SQLite data and the model configuration disabled.

| Check | Result |
|---|---|
| Complete backend regression | **157 passed in 60.93 s**, including six new tests in `backend/tests/test_quality_review.py`. One existing Starlette/AnyIO deprecation warning. |
| S/D and data coverage | Verified locator status, attribution basis, eligibility and roles, known time, legacy flags, generic advice, source changes, atomic approval, repeatable migration and preserved answer snapshots. |
| Desktop Chrome | Verified external registration with a private basis, link verification, experience approval with scenario/detail evidence, and public scoring and source detail breakdowns. |
| Chrome at 390 px | The scoring table showed no page-level horizontal overflow. |
| Reference scores | M1 87.5, M2 81.0, M3 unscored and M4 57.0. M1 alone scored 75.5 without a top label. |
| Offline 30-case AI evaluation | 21 automatic matches, 3 differences and 6 cases designated for manual checks. The case modes and automatic outcomes match the previous group. |

## V1.2 Phase 1B claim scope and independent support

Verified on 2026-12-09 in a disposable Windows snapshot with seeded synthetic SQLite data and the model configuration disabled.

| Check | Result |
|---|---|
| Complete backend regression | **151 passed in 46.04 s**, including seven new cases in `backend/tests/test_claim_review.py`. One existing Starlette/AnyIO deprecation warning. |
| Claim and origin cases | Same-origin and transitive exact-copy collapse, single-source fallback, independent support and scope exclusion, unresolved conflict, official fact gate, missing scope/locator, suggestions and review permissions, stale and concurrent decisions, rollback, repeatable migration, and saved answer scoring. The existing semester/tie and relevance/tiebreak tests retain their assertions and use fixtures that satisfy the new scoring prerequisites. |
| Desktop Chrome | Registered a reviewed independent external source, found it through reviewer suggestions, independently approved an experience, and saw two origins and A=80 in scoring and detail. Reclassified the external source as sharing the original and saw A=50. |
| Chrome at 390×844 mobile emulation | Scoring table rendered with horizontal scrolling constrained to the table, with no page-level overflow. |
| Reference probes | M1 87.5, M2 81.0, M3 unscored, M4 57.0. M1 alone 75.5 without a top label. Same author and origin with two eligible rows scored A=50, and a fixture lacking scope and locator was unscored. |
| Offline 30-case AI runner | 21 automatic matches, 3 differences (ANS-02, EDGE-02, EDGE-05), and 6 designated human checks. Modes and outcomes matched Phase 1A. |

Complete ranking and historical replay, live-model acceptance, and physical mobile acceptance are outside these results.

## V1.2 Phase 1A reviewed dates and timeliness

Verified on 2026-12-09 using a disposable Windows checkout copy, Python 3.14.7, seeded synthetic SQLite data, and offline model configuration.

| Check | Result |
|---|---|
| Complete `python -m pytest -q backend/tests` | 144 passed in 45.78 s, including 12 new cases in `backend/tests/test_experience_timeliness.py`. One existing Starlette/AnyIO deprecation warning. |
| Date-specific coverage | Invalid/future inputs, exact-day entry and date clearance, draft retry and ownership, stale approval, publication rollback and concurrent approval, leap day/month-end and score bands, legacy schema applied twice, historical answer snapshot and no date disclosure on a link-only internal source. |
| Desktop Chrome | The browser prevented a future date, saved a dated synthetic draft, displayed the date in review, and displayed T=60 for the 500-day-old date in the score table, detail, live citations, and answer history. Feedback and withdrawal still worked. |
| Chrome at 390×844 mobile emulation | Search and saving an undated synthetic draft passed with no page-level horizontal overflow. |
| Offline 30-case AI runner | 21 automatic matches, 3 differences (ANS-02, EDGE-02, EDGE-05), and 6 designated human checks. Modes, outcomes and differences matched the initial baseline. This is offline behavior. |
| Scoring references | The regression case covers M1 87.5, M2 81.0, M3 unscored, and M4 57.0 with the same default weights. A separate isolated probe produced M1 75.5 with no top label after M2 left the evidence set. |

`node --check` passed for all four changed JavaScript files. The existing Python browser runner was not executable in this environment because its Playwright module was unavailable. Browser verification used the installed Chrome and bundled Node Playwright against disposable databases. Actual mobile devices, live model support, full P0/P1/P2 acceptance, performance and cloud delivery remain pending.

## Historical V1.0 prototype verification

> 本页保留历史测试记录。V1.1 本地演示版的当轮结果见 [LOCAL_DEMO_V11.md](LOCAL_DEMO_V11.md)。

日期：2026-10-28  
测试基线：项目需求文档 V1.0（2026-10-17）

## 自动测试

执行命令：

```bash
cd backend
pytest -q
```

结果：`25 passed in 6.35s`（本机 Windows PowerShell，2026-10-28）。

覆盖范围包括：

- Health / 初始课程与演示数据；
- M1–M4评分值复算和转载不重复计分；
- 课程、学期、关键词组合检索及未发布负例过滤；
- 仅链接来源不泄露正文、不参与 RAG；
- 无证据时不编造答案或引用；
- 经验提交、贡献者确认、审核发布、权限和自审限制；
- 来源许可撤销/链接失效后从公开检索与问答中排除；
- 规则权重校验、规则版本快照；
- P1反馈 ID/处理状态、处理前后内容不被直接覆盖；
- P1维护建议不会自动合并或删除；P2聚合指标不返回个人身份字段；
- 管理配置变更日志和日志访问权限；
- 演示数据覆盖与隐私初筛/修订流程；
- 跨校资料隔离（V1.0 §6.2）：跨校来源不进入本校课程搜索/问答/可信度候选；
- 同课程同适用学校获准来源仍可正常使用；
- 来源 school 为空时选定课程的三入口排除。

其他检查：

- `python -m compileall -q backend/app scripts`：通过。
- `node --check backend/app/static/app.js`：通过。
- HTTP smoke check：`/`、`/static/app.js`、`/static/styles.css`、`/api/health`、`/api/auth/demo-accounts`、`/api/courses`、`/api/credibility` 均返回 200。
- 生产模式 smoke check：强密钥且 `SEED_DEMO_DATA=false` 可启动；不会预置或公开演示账号与演示课程。

## 未测试或待实测

- 仅 M1 时 75.5 且不标注"最可信参考"尚无直接自动化断言（现有测试针对 M1+M2+M4 共存场景）；
- 正式 Chrome / Edge / 移动浏览器操作流程；
- 30题 AI 评估集的真实模型运行与人工复核；
- NFR-05 性能压测；
- Docker build / compose；当前执行环境无 Docker CLI；
- Huawei Cloud CodeArts / RDS / MaaS 以及在线演示地址；
- 真实外部来源许可与失效链接逐条人工核验。

这些项目不得在最终汇报中填为"已通过"，直到真实执行并保存日志/截图/结果。


## Local Windows Test Verification

Date: 2026-10-28
Environment: Windows PowerShell
Working directory: campus_memory_ai/backend
Command: `python -m pytest -q`
Result: 25 passed in 6.35s

This is the real local execution result. The test suite includes
the original 22 acceptance tests plus 3 cross-school isolation
regression tests (cross-school exclusion, same-school usability,
empty-school exclusion).

Note on sandbox limitation: In the CodeArts agent sandbox, the
same test suite reports 25 errors because the sandbox network
policy blocks loopback 127.0.0.1, which Starlette's TestClient
requires for `socket.socketpair()`. This is an environment
restriction, not a code or assertion failure. The local Windows
result above is the current test evidence.

Status: Local automated test suite passed (25/25).
Scope: This result does not establish that all P0
acceptance tests, Huawei Cloud integrations, or deployment
requirements have passed.