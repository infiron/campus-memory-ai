# 需求追踪与实现状态（基线：项目需求规格说明书 V1.2，2026-12-07）

## Phase 6A.5 maintenance focus and answer presentation

FR-06-10 and FR-06-12 are verified. The 248-row matrix has 175 verified, 62 partial and 11 external gates, with 53 mandatory local rows outstanding. FR-09-09 also passed with distinct current and fixed demo scoring descriptions.

## Phase 6A.5 permission focus and maintenance

The 248-row matrix has 172 verified, 64 partial, one confirmed defect and 11 external gates. NFR-07 remains open for D6A-05, remaining keyboard journeys and actual mobile evidence.

## Phase 6A.5 final write recovery groups

The 248-row matrix contains 168 verified, 68 partial, one confirmed defect and 11 external-gate rows. D6A-04 is tracked under NFR-07. D6A-03 remains accepted. FR-19-02 also passed the Chrome course application field checks.

## Phase 6A.5 reviewer and administrative recovery

AT-03 is verified. The matrix has 164 verified, 73 partial and 11 external-gate rows. FR-18-05 is partial for remaining action-specific browser recovery.

## Phase 6A.5 focus and appeal acceptance

AT-33 is verified. NFR-07 is partially verified after removing the D6A-03 defect status. The 248-row matrix has 163 verified, 74 partial and 11 external-gate entries.

## Phase 6A.5 citation feedback acceptance

FR-11-14 and FR-11-16 are verified through guest login, context cancellation, replay, and account isolation. Overall 162/248, or 162/237 outside external gates. Mandatory local 170/236. NFR-07 remains open for D6A-03 and device evidence.

## Phase 6A.5 course workflow recovery

FR-19-04 and FR-06-02 are verified. The matrix records 160 verified, 76 partial, one confirmed defect and 11 external-gate rows.

## Phase 6A.5 feedback and protected-write acceptance

AT-09, FR-10-03, FR-11-02 and FR-11-05 are verified. The matrix records 158 verified, 78 partial, one confirmed defect and 11 external-gate rows. NFR-07 tracks D6A-03 and the distinct actual-mobile limitation.

## Phase 6A.5 protected writes and source boundaries

FR-01-01, FR-07-01, FR-12-03 and AT-29 are verified. The matrix records 154 verified, 83 partially verified, and 11 external-gate rows. Mandatory local acceptance is 162/236, with 74 rows outstanding.

## Phase 6A.5 continuation evidence

Fresh evidence closes FR-01-10, FR-03-03, FR-13-03, FR-16-01, FR-16-02, FR-16-03 and FR-19-09. The matrix records 150 verified, 87 partial and 11 external-gate rows. Mandatory local acceptance is 158/236, with 78 outstanding.

## Phase 6A.5 targeted acceptance

Fresh evidence closes AT-34, FR-01-03, FR-15-03 and AT-22. Overall verification is 143/248, or 143/237 outside the 11 external-gate rows. Mandatory local acceptance is 151/236. The batch matrix retains all 248 rows and AT-01–AT-52.

## Phase 6A exit review

Direct regression evidence closes FR-01-07 and FR-15-02. The updated 248-entry matrix retains all AT-01–52 IDs. Overall verification is 139/248. Verification outside the 11 external-gate rows is 139/237. Mandatory local acceptance is 147/236, counting each row once and excluding NFR-05 as advisory. The 89 remaining mandatory local rows block the Phase 6A exit.

## Phase 6A.3.4 reconciliation

FR-18-07 is locally verified through separately rendered checklist states, admin access checks, and desktop and 390 CSS px Chrome evidence. CR-01–CR-08 remain external gates. FR-18-05 remains partial pending verification beyond the covered retry cases. The 248-row matrix now records 137 verified, 100 partially verified, zero confirmed defects, and 11 external gates. This is a requirements evidence rollup. Local acceptance completion requires verifying the local components of partial and external rows.

## Phase 6A.3 reconciliation

All 248 detailed requirement rows and AT-01–52 were reconciled against the original V1.2 analysis and new evidence. The review bundle retains the original Chinese wording, prior evidence, local gaps and later gates.

| Category | Verified | Partial | Evidence missing | Confirmed defect | External gate | Total |
|---|---:|---:|---:|---:|---:|---:|
| FR | 95 | 71 | 0 | 1 | 1 | 168 |
| BR | 5 | 4 | 0 | 0 | 0 | 9 |
| AT | 33 | 18 | 0 | 0 | 1 | 52 |
| NFR | 3 | 7 | 0 | 0 | 1 | 11 |
| CR | 0 | 0 | 0 | 0 | 8 | 8 |
| Total | 136 | 100 | 0 | 1 | 11 | 248 |

FR-06-01, FR-07-03 and FR-16-08 now have direct acceptance evidence. FR-18-07 moved from missing evidence to a confirmed defect because the admin checklist combines cloud, license and evidence into one status. D6A-01 is resolved. AT-41 and NFR-04 now have positive replay, retry, concurrency, rollback and process restart evidence. FR-18-05 remains partially verified pending broader operation-by-operation retry evidence. See TEST_REPORT.md for the measured search gap under NFR-05 and device limits under NFR-07.

## Phase 5D and remaining V1.2 evidence

| Requirements | Current implementation and remaining acceptance |
|---|---|
| FR-16 and AT-19 | Approved count definitions and role scopes implemented on the existing dashboard. Live public predicates exclude withdrawn, suspended, revoked and independently ineligible material. Confirmed pending experience matches queue filters. Staff queue total uses the full permitted queue. Owner pending submissions include confirmed experience in enabled courses and course applications awaiting review or admin confirmation. See the test report for zero, failure, retry and session evidence. |
| FR-17 and AT-25–28 | My Records links signed-in owners to protected Q&A history, feedback and eligible appeals. Contributor editing, course status, actual recorded reasons, history, correction and supplementary actions remain on existing endpoints. Accessible expansion state and safe unknown status rendering are available. The remaining broad browser and abnormal-state matrix belongs to local acceptance. |
| FR-18 and AT-39–40 | Existing session boundaries, unsaved drafts and workflow actions are reused. Dashboard loading, failed request and retry are distinct from valid zero. Repository-wide duplicate-submit, error, keyboard and device coverage still needs evidence. Any truly unprotected write discovered there is a potential implementation gap. |
| Other FR / BR | Reuse AI-1–8, FI-1–3 and Phase 5A–5C evidence for role restrictions, permission/reinstatement, history, replay, retrieval, scoring and appeals. Verify remaining mixed factual applicability, cross-school supplementary labeling, optional maintenance and end-to-end negative cases before changing implementations. |
| Remaining AT | Map each case in the handover ledger to an actual automated or browser result. Prioritize core owner workflows, multi-role authorization, failed/cancelled writes and an additional browser. Mark cases requiring external evidence separately. |
| NFR | Local privacy, transactional integrity and replay have prior regression evidence. Latency, broader browser support, reproducible operations and dependency/security evidence remain local work. Authorized corpus, independent live quality review and real deployment remain separate gates. |
| CR | Actual CodeArts artifacts, deployed infrastructure, approved live provider evaluation, TLS, backups and licensed delivery artifacts require separate execution and evidence. Redis remains conditional on the formal requirement. |

## Phase 5C restoration and historical protection matrix

The table describes current behavior. Public access is evaluated against current authorization, catalog and publication state. A permitted source is still evaluated for scoring, scope, originality, applicability and citation eligibility. Owner history masks answer text and citations when a saved citation is no longer eligible. Saved scores, ranks, quotations and decisions are retained for authorized replay, subject to owner deletion. A source revision change can keep an old answer masked after an otherwise valid restoration.

| Transition | Authorized actor and required basis | State and version gates | Public visibility and search/Q&A | Credibility and owner history | Audit |
|---|---|---|---|---|---|
| Permission revocation | Administrator with explicit reason | Permission change under catalog lock; supplied source revision checked | Pending or prohibited source excluded; no content dispatch | No live score or badge; affected history masked | `source.permission.update`, prior/new permission, status, proof and source version |
| Permission restoration | Independent administrator for a linked contribution; external full-text/abstract use requires fresh verified permission and authorized excerpt | Current source revision required; active matching course and published matching experience; privacy and locator checks | Source may return if otherwise eligible; an invalid or unchecked link still blocks Q&A | Recomputed under current rules; new revision can keep old citations masked; dependency holds remain | `source.permission.update` with proof references and resulting source version |
| External-link invalidation | Administrator with reason | External link and current revision if supplied | Excluded from public detail/search and Q&A | No live score or badge; previous citation masked | `source.link_status.update` with before/after and version |
| External-link revalidation | Independent administrator for a linked contribution; verified locator, scope and permission; existing current external proof reusable or replaced | Exact source revision, existing visible permission, eligible linked course/experience and privacy | Public visibility follows current permission; link-only remains excluded from Q&A | Recompute live eligibility; link verification does not restore an expired or revised snapshot | `source.link_status.update` and reviewed basis/record references |
| Source withdrawal | Administrator using prohibited permission and documented reason | Independent from experience/course state; current revision if supplied | Withdrawn text excluded from public detail, search, embedding and Q&A | No active score, badge or authorized old quote | `source.permission.update`; safe metadata only in restricted context |
| Experience withdrawal and return | Independent reviewer or admin withdraws with reason; reopening and owner confirmation precede approval; additional admin authority and conflict basis where required | Published → withdrawn → draft → pending review → eligible publication; current revision if supplied, course and privacy checks | Absent while withdrawn or pending; live reads resume after approval if eligible | Recompute score; stale assessments require revalidation; old citations subject to current checks | Experience review/revision logs preserve withdrawal and later decisions |
| Course suspension | Administrator with reason, or existing synthetic admission dependency invalidation | Current course version; automatic path tied to approved admission/evidence | Course and linked public sources excluded; scoped Q&A unavailable | Excluded from ranking; owner citations masked while course inactive | `course.visibility` or `course_verification.auto_suspend` |
| Course restoration | Independent administrator with reason; suspended synthetic admission requires newly verified authorized official identity evidence | Current catalog version, unique identity, current supporting course evidence when required | Opens the course; independently withdrawn, pending or dependency-blocked content stays excluded | Reassesses only eligible sources; history still requires valid citations and bindings | `course.visibility` with admission report/evidence references where applicable |
| Automatic publication dependency failure and recovery | Backend applies recorded per-claim dependency checks; manual reviewer/admin approval through existing rules; governance suspension requires independent admin and written basis | Current course/source versions, live permissions and eligible support; two distinct origins per material claim for automatic eligibility | Blocking is live even before reconciliation; source restoration does not reopen the suspended publication | No live badge for blocked source; manual recovery is a separate approval, with stale/conflict rules preserved | Suspension audit and subsequent review retain prior publication evidence |
| Shared-origin evidence changes | Authorized review of source/claim origin; backend recomputes | Compare current duplicate/origin grouping and recorded inputs | Eligible source may still be searchable; shared origin does not become independent factual corroboration | Independence thresholds and badge checked again; claim-bound history is masked when association is no longer current | Existing claim/review, automatic suspension or activation records |
| Evidence-version changes | Authorized source/experience editor or reviewer, depending on action | Current version/required proof matched; no restoring via cached vectors | Superseded evidence withheld from in-flight assembly and persistence; eligible current revision can be selected anew | Historic snapshot retained; old quote or binding masked if stale | Existing version-bearing source actions and decision logs |
| Material contradictions | Independent reviewer confirms findings; required admin resolution for synthetic conflict publication | Same course/term for material findings, current evidence and explicit resolution where required | Conflict is shown on eligible evidence; cannot treat it as settled solely by republishing | Confirmed unresolved conflict uses A=20; warning persists across invalidation, badge withheld | Claim confirmation and activation, or documented admin conflict-resolution action |
| Stale credibility assessments | Independent reviewer revalidates and activates eligible current inputs | Current source, report, submission, supporting versions, rule and prior activation | Eligible source may remain searchable; stale claim association withheld | Live pending/evidence-unavailable state and persistent distinct conflict warning; original replay retained | Historical activation, confirmation and new activation records |
| Decision-linked appeal | Owner files; independent authorized admin resolves with reason | Current eligible decision/receipt; any actual restoration is a separate checked action | Appeal alone leaves publication/permission/visibility as determined by current state | No score, badge, claim applicability or deletion override | Original decision, appeal and restoration recorded separately |
| Deleted answer / detached feedback | Answer owner deletes their own answer | Ownership and live-answer status checked under catalog lock | Deleted answer inaccessible; feedback keeps minimal detached context; no reconstruction | Answer text, citation rows and replay erased for deletion; restricted audit contains no recovered text | Retained answer ID tombstone; linked context detached transactionally |
| Cosmetic course rename | Authorized administrator with reason | Current course version and identity restrictions; stable ID; source label sync | Public labels follow the current catalog; affected automatic publications remain subject to version revalidation | Current score/claim gates remain in force; historical score inputs and quotes are never rewritten | `course.edit` previous/new metadata and reason |

## Phase 5B feedback closure

| Scope | Phase 5B evidence |
|---|---|
| FR-11-06–09, D-07, AT-14/33–35 | Existing feedback screen and transitions now require linked correction/withdrawal proof, allow written structured disputes, and reopen the same case under a matching decision and current evidence. The original disposition is retained. |
| FR-06, FR-09, FR-11-13–17, FR-12, NFR-02/03/09/11 | Owner-only replacement association reuses saved ordinary Q&A. Original answers, citations and replay remain unchanged. Revoked or deleted records remain masked and cannot grant replacement proof. Staff do not receive the private question or replacement answer identifier from feedback proof listings. |
| FR-10, FR-13, AI-7/8 | Existing self-review and eligibility gates remain. New audits identify actors, reasons, source/version or decision references without copying private questions. Reopening does not increment the automatic supplement cycle or reset receipts. Concurrent retries and rollback use the existing transaction. |

## Phase 5A identity assurance

| Scope | Phase 5A coverage |
|---|---|
| FR-10-01–03, D-01, NFR-01/02 | Opaque bearer sessions, expiry, per-session logout, no-store responses, legacy-token rejection, cross-tab state clearing and stale-response suppression. Direct tests exercise guest, reader, contributor, reviewer, administrator and super-administrator reads plus role and ownership cases from FI-3. |
| FR-10-04–07, AT-09/10/39 | Existing effective-role inheritance and concurrent account-mutation serialization remain. Non-demo administration checks whether an active, initialized real account could still authenticate and exercise admin authority. Reserved, inactive and pending-setup accounts are excluded. |
| FR-10-08, BR-08, NFR-02 | Reserved identities share the same gate for login, sessions and setup/reset. Seeded dev/test retains its chooser; production omits the shortcuts and blocks imported demo users. Historical account rows are preserved. |

Production deployment, formal security and full AT-01–52 acceptance remain separate.

## FI-3 integrated acceptance ledger

| Requirement or case | Integrated evidence and remaining scope |
|---|---|
| FR-01–05, AT-01–03, AT-16, AT-20, AT-25–28 | Connected synthetic experience submission, mixed review, automatic publication, search and dependent exclusion verified. Full UI and provider-quality matrices remain partial. |
| FR-06–09, AT-04–08, AT-11, AT-13, AT-21–24, AT-29–32, AT-36–37 | Exact grade quotation, authorized supports, shared public score, persisted claim reference and replay v2 carried through the same saved answer and later masking. Existing local regression covers historical terms, conflict bands, ties and replay v1. Human citation support, external license proof, and broader term and scoring matrices stay open. |
| FR-10–13, AT-09–10, AT-12, AT-14, AT-17, AT-30, AT-33–35, AT-39, AT-52 | Cross-account citation attempt refused, overloaded task spent no supplement allowance, lease recovered, reply generated a new report, and permission and appeal controls held. Existing assisted regression covers targeted rollback and multi-role denial. Remaining role/session, failure UI and feedback target-type matrix remains partial. |
| FR-14–18, AT-18–19, AT-25–27, AT-38–39 | Existing dashboard, maintenance and experience progress retain their recorded local status. FI-3 verifies the linked administrator exception and owner outcome. Broad dashboard and maintenance UI acceptance remains open. |
| FR-19–20, AT-41–52 | Synthetic admission waits for verified official input, approval is recorded once, evidence revocation suspends eligibility, and only fresh authorized input restores the same course. Existing local catalog, edit, audit, return/reject and concurrency results remain separately recorded. |
| NFR-01–04, NFR-07–09, NFR-11 | Scoped integration evidence for authorization, privacy, logs, restart/recovery, browser widths, evidence lifecycle and replay. Broader security, compatibility and reliability acceptance remains partial. |
| NFR-05–06 and NFR-10, AT-15, AT-40, CR-01–08 | Local timing and startup checks are recorded. Formal performance and model quality are unverified. Online deployment, authenticated CodeArts and Huawei Cloud acceptance remain externally blocked or subject to separate approval, with Redis applicability and licensing still open. |

This ledger supplements the detailed FR and AT rows in [DEVELOPMENT_HANDOVER.md](DEVELOPMENT_HANDOVER.md). The approved competition amendments are covered only for the named synthetic paths.

## FI-2 ordinary retrieval and citation integration

| Scope | FI-2 synthetic coverage |
|---|---|
| FR-01, FR-06–09 and NFR-09 | Existing disabled-path keyword and lexical behavior, bounded authorized passage reranking, exact claim spans, FI-1 score and ranking inputs, and conflict or insufficient-evidence presentation. |
| FR-10–13 and NFR-02/03/04/11 | Save-time source/claim revalidation, exact versioned citation snapshots, replay v1/v2, current historical masking, feedback compatibility, and fail-closed source changes. |
| NFR-05/06 and CR-03 | Controlled loopback latency and mocked embeddings are scoped checks. Formal throughput, model quality, human citation support, and cloud acceptance remain open. |

## FI-1 cross-workflow acceptance

| Scope | Implementation |
|---|---|
| FR-01, FR-07–09 and NFR-11 | Source and experience detail, search, rankings and ordinary citation score snapshots use the shared scorer. Replay v2 captures resolved agreement and conflict inputs for every comparison row and uses the existing ranking function. V1 history stays readable. |
| FR-05, FR-10, FR-12–13 and NFR-09 | Role-gated synthetic activation under the catalog lock binds exact confirmations, report, target revision, evidence versions, scoring rule and audit actor. Source eligibility and current evidence checks remain authoritative. |
| FR-06 and FR-11 | Existing answers retain current access masking. The FI-1 transaction rechecks pilot comparison inputs before saving. Claim-level Q&A retrieval and governed end-to-end acceptance are separate FI-2 and FI-3 gates. |

See [TEST_REPORT.md](TEST_REPORT.md) for observed FI-1 checks.

## AI-8 synthetic orchestration and exceptions

| Requirement | Implementation and acceptance |
|---|---|
| FR-05, FR-19/20 | Shared worker retains existing experience jobs. Committed course intake, resubmission and official-evidence events create version-bound course tasks. Catalog execution still goes through the established evidence policy and eligibility checks. |
| FR-10, FR-11, FR-15 | Backend checks reject reporter and author self-handling, conflicted appeals, self-restoration of approved courses and governance of a user's own linked student source, including duplicate maintenance comparisons. Structured feedback and its accepted replies create revision-bound work. |
| FR-11, FR-13 | Existing reports, receipts and logs support the shared exception list, cap and deduplication. Appeals reference an original logged decision. Written administrator outcomes preserve the decision and existing restoration checks. |
| FR-16/17 | Current course and feedback screens display safe progress. Administrators see authorized exception references and history. Chrome covered desktop reply and appeal creation plus mobile-width exception resolution and owner outcome. |

AI-8 coverage is limited to the opted-in synthetic pilot. See [TEST_REPORT.md](TEST_REPORT.md).

状态说明：**代码路径已实现** 不等于 **AT已通过**。实际验收需运行、留存结果并记录缺陷；凡涉及真实授权、模型质量、浏览器、性能或云端部署的要求，不能只凭源码判定通过。

The V1.2 baseline includes P0, P1, P2 and the proposed FR-16–FR-20 scope. Historical tests and the V1.0 sample weights remain useful evidence for their stated scope.

## Phase 1A Experienced date and timeliness

**Confirmed decisions D-03.1 and D-03.2 / D-04.1.** A contributor may supply an exact calendar day or leave it unknown. The app rejects future occurrence dates against its UTC scoring day. An undated internal experience gets T=30. A draft creation time or even a documented publication time does not fill that gap. For external sources only, the existing publication-date fallback applies. Reviewers inspect the date when approving the experience. Published date revisions follow the established private draft and re-review flow.

| V1.2 requirement | Implementation | Evidence and remaining scope |
|---|---|---|
| FR-02-02/03/06, FR-04-03, AT-01/27 | An optional date is saved before extraction and participates in same-request recovery. An owner can change or clear it on an editable draft and must save it before confirming. | Covered date validation, exact-day entry, cleared date, role denial, stale confirmation and original snapshots. Phase 3 verifies the explicit confirmation API requirement. |
| FR-05-02/06/08/12, AT-03/28 | Review shows current date and changed metadata. Approval copies the reviewed date (or unknown) to the source in the same transaction and audits known dates and explicit clearance. | Desktop review and API evidence, including rollback and concurrent approval. This covers the date slice of these multi-part cases. |
| FR-09-04/05/06, §5 T, AT-08/32 | T uses completed calendar months and shows the date basis, scoring day, elapsed months and course-change limit. Legacy draft-derived dates are excluded from date-based scoring and maintenance. Seeded sample dates remain available. | Date tests cover month boundaries, leap day, known/unknown and major changes. M1–M4 reference regression passed. The remaining A/S/D and ranking gaps are open. |
| FR-09-08/12, NFR-11, AT-37 | New Q&A snapshots use the same T basis and points as the answer shown. Startup upgrades add nullable fields and an explicit review marker. Existing answer snapshots retain their values. | API and migration tests cover consistency, re-review, legacy scores and repeated startup. Replay of all ranking inputs and unknown-version handling remain open. |

See [TEST_REPORT.md](TEST_REPORT.md) for current isolated regression and browser evidence.

## Phase 1B claim scope and independent support

**Confirmed decisions (D-03 and D-04, 9 December 2026).** The interface suggests possible related sources from existing metadata. The reviewer confirms scope and independence. Otherwise eligible sources awaiting review get the single-source A=50 baseline, cannot contribute corroboration to peers, and cannot earn the top label. Reviewers may explicitly approve general advice as applicable across terms of the same course. Semester-specific facts require the corresponding term. Cross-school records remain separate.

| V1.2 requirement | Implementation | Verification and remaining scope |
|---|---|---|
| FR-05-05/06/12, FR-07-01/04, BR-03–06 | Experience approval and authorized source management record a concrete claim, scope, origin decision and review basis. Suggested metadata matches are protected and require a human decision. The source review and its audit record commit together. | Tests cover scope, author/contributor duplication, privacy, role restrictions, stale and concurrent writes, and rollback. Desktop Chrome verified both review surfaces. Full multi-claim answer evidence semantics remain open. |
| FR-09-02/03/05/06/07, FR-12-01/03/05, AT-08/13/29–32 | Agreement uses distinct reviewed origins. Explicit copies, the same internal contributor, matching external locators and exact normalized excerpts do not add origins. Use of unverified or shared records is limited to their own score. Missing locator/scope yields no score. A scoped conflict still gives A=20. Live revocation/invalidation recalculates peers. | Reference M1–M4 numbers and the M1-only case reproduced. Tests cover one/two/three origins, copy exclusion, school and semester isolation, official fact eligibility, conflicts, and retained answer scores. Final ranking rules, detailed S/D assessments and the full AT set remain open. |
| FR-09-08/12 and NFR-11 | New and existing answers keep their saved numeric scores while live A may change. Current search detail, scoring and citation metadata share the A explanation. | Verified that an existing answer retained A=50 after the live source moved to A=80. Replay inputs and rejection of an unknown historical weight version remain open. |

Existing non-demo records require a reviewer decision to corroborate another record. The compatible schema adds an optional review record and carries forward the explicitly reviewed synthetic M1/M2 example. Some legacy live scores can decrease under the stricter policy. See [TEST_REPORT.md](TEST_REPORT.md) for the recorded verification.

## Phase 1B traceability and content completeness

**Confirmed decisions on 10 December 2026.** Each external attribution, concrete scenario or actionable detail awarded points requires its own short private basis. Existing unsupported flags remain pending in live scoring. An external locator earns 40 S points once the link is verified. The M1–M4 reference data use explicit synthetic assessments.

| V1.2 requirement | Implementation and evidence |
|---|---|
| FR-05-02/03/08/12 and FR-07-01/05/06 | Experience approval and authorized source registration or reassessment accept item-level bases. The app validates eligibility and role and records assessments with their audit entries. Replacing authorized text invalidates the D assessment. Relevant changes to the reviewed claim or scope require reassessment. API and Chrome checks covered the normal workflow and publication rollback. |
| FR-09-04/05/06/12 and §5 | The live score and explanations use reviewed attribution, verified external locators, stable internal account records, known course/time, separately reviewed scenario/detail, source type and current permission. Verified by synthetic S/D arithmetic and locator tests and the M1–M4 reference probes. |
| FR-09-08 and NFR-11 | New Q&A citations retain the public-safe S/D point breakdown. Existing records retain their stored numeric scores, and older records can lack the new breakdown. Regression coverage includes earlier values after reassessment. Full historical replay and complete rank/tie acceptance remain open. |

## Phase 1B credibility ranking and ties

**Confirmed decisions on 11 December 2026 (1A and 2A).** An external top reference needs a verified original link, a known effective date, a recognized source type, current content permission and approved claim scope and origin. Attribution review affects S. If all sources at the highest position fail the badge check, the group withholds the badge and explains the missing evidence. Exact top ties can earn one badge per qualifying independent origin.

| V1.2 requirement | Implementation | Evidence and remaining scope |
|---|---|---|
| FR-09-02/04/05/06 and §5, AT-08/13/31/32 | Sources compare within the same school, course, claim and applicable time scope. Ranking compares displayed total, independently reviewed origin count, effective calendar date and S in descending order. Identical keys share a position. The score table displays groups and their ranks. | Backend and Chrome verified same-day ties, term isolation, ordered tie-breaks and source invalidation. The synthetic M1–M4 reference scores and single-source result were reproduced. |
| FR-09-07/12, FR-08 and §5, AT-13/31/32 | The shared scorer restricts badges to qualifying sources at the highest position. A group needs at least two verified independent origins and a qualifying score of at least 60. Unresolved conflicts suppress the badge. Groups with all scores below 60 show an insufficient-evidence message. Live scoring, search, detail and Q&A expose the rank and badge reason. Q&A also retains its answer-level conflict safeguard. | Backend tests cover the 60-point boundary, incomplete leaders, independent ties and conflicts. Desktop Chrome verified tied badges in scoring, detail and Q&A, and refreshed the score table after marking a synthetic source invalid. Full acceptance for the broader Q&A and conflict scenarios remains open. |
| FR-09-08/12, NFR-11, AT-37 | Live rank derives from current source data. Existing history continues to use saved score snapshots. | Full historical score and ranking replay and rejection of unrecognized rule versions remain open. |

See [TEST_REPORT.md](TEST_REPORT.md) for the regression, Chrome and offline evaluation results.

## Phase 1B historical score and ranking replay

**Confirmed D-05 option A (11 December 2026).** If an original citation is unavailable or has changed, owner history displays the evidence-unavailable notice and withholds the answer, references and scores. The existing confirmed deletion action removes the saved evidence and replay data. General retention durations remain open.

| V1.2 requirement | Implementation | Verification and remaining scope |
|---|---|---|
| FR-09-10/11, FR-13-01, §7 SystemSetting, AT-36 | Admin and super admin confirm a valid expected version. Activation, immutable archive and audit write commit together. Exact known versions are available and unknown versions return 404. | Numeric endpoints and tolerance, validation, denial, unknown/corrupt versions, concurrent and stale saves, and rollback passed on SQLite. Chrome verified confirmation, cancellation, archive selection and reloading. |
| FR-09-01/07/08/12, FR-06-08/12, §7 AnswerRecord/EvidenceLink, NFR-11, AT-08/32/37 | One rule and reference day per operation, subject to fixed synthetic reference dates. New owner answers store versioned score and rank inputs, including anonymous comparison rows. Live and eligible history views expose the applicable rule. Legacy inputs stay nullable and saved values retain their dates and totals. | Reference scores and tie replay passed locally after a rule change and after an uncited peer lost eligibility. The answer-level conflict restriction and transactional citation-write failure passed. Chrome verified the current formula and original history. |
| FR-12-06, FR-20-09, D-05 | Owner-only history gates replay behind current citation eligibility. Citation invalidation masks the whole answer and all scores. Deletion clears the replay snapshot and citations. | API and Chrome verified masking and deletion. Full source lifecycle, production database migration and broader retention policy remain open. |

See [TEST_REPORT.md](TEST_REPORT.md) for the full local run and offline evaluation.

## Phase 2 extraction and evidence-based Q&A

**Confirmed D-02 options 1A and 2A (11 December 2026).** Ask for scope when it affects the answer. Allow verified general advice within its declared scope. Show relevant permitted supplementary excerpts separately, with evidence insufficiency if no primary support remains.

| Requirement | Implementation and local verification | Remaining acceptance |
|---|---|---|
| FR-03-01–04, AT-02/12 | Require four valid fields grounded in complete original sentences. Invalid, invented and timed-out outputs fall back to editable rules. Draft-first persistence, original/current text separation and processing mode continue. Covered by mocked model tests, draft regression and Chrome. | Actual provider extraction quality and independent human judgment. |
| FR-06-01–04, AT-22/24 | Validate course and term, resolve clarification in the form, and check publication, source use, privacy and link permissions before provider steps. An eligible excerpt needs lexical support; embeddings only rerank. Checked forbidden and revoked inputs, malformed embeddings and false relevance. | Provider-specific relevance and timeout calibration on an approved corpus. |
| FR-06-05–12 and FR-08, AT-04/06/07/12/23 | Scoped primary and supplemental evidence, reviewed conflicts, fallback, applicable date and link detail, stable citation marker, and system guidance for app/rule queries. Citation excerpts, roles and scope notes are persisted with score replay. D-05 preserves current-eligibility masking. | Formal claim-by-claim human support rate and full browser and permission coverage. |

Local results are in [TEST_REPORT.md](TEST_REPORT.md). NFR-06 and CR-03 remain open pending an approved live provider and independent review.

## Phase 3 application and confirmation permissions

| Requirement | Implementation and local evidence | Remaining scope |
|---|---|---|
| FR-04-03, AT-02/03/27 | Only an explicit JSON boolean `true` confirms the fields. Publication authorization stays separate. Invalid confirmation retains a draft or returned record and its saved fields. API regression and the `我已核对，提交审核` browser flow passed. | Remaining end-to-end experience lifecycle acceptance. |
| FR-19-01/05/06, applicable AT-41/43/45 steps | Course application create, edit and submit require contributor. A reviewer or administrator needs that role to apply. Existing owner-only history remains readable under its prior permissions. The reviewer queue retains its own role check. API and Chrome verified contributor entry, reviewer restriction and review queue. | Broader course application and catalog acceptance. |

## Phase 3 course matching and direct confirmation

**Confirmed D-03 options 1A and 2A (12 December 2026).** Same-school and same-name candidates overlap if either course code is missing. Distinct verified codes distinguish same-name courses. Administrator direct confirmation of another applicant's pending request requires a reason and written verification.

| Requirement | Implementation and local evidence | Remaining scope |
|---|---|---|
| FR-19-03/04, FR-20-03 and AT-41/42/48 | Contributor preflight finds normalized matches and offers an existing enabled course. Other applicants' references and inactive catalog details are withheld. Transactional validation still runs at submission and catalog changes. API and Chrome checks passed. | Verify broader catalog form and workflow acceptance. |
| FR-19-08/10–12 and AT-44–46 | Reviewer and admin queues list all course candidates. Admin explicitly selects a matching active course when linking. Direct confirmation records verification and an exception reason atomically, with self-review and stale-write guards. | Verify broader browser review states and production database behavior. |

## Phase 3 lifecycle acceptance

| Requirements | Local evidence | Remaining scope |
|---|---|---|
| FR-17-01–09, AT-25–28 | Chrome verified owner progress states, details, unknown, empty and error handling, and returned experience resubmission preserving the original snapshot. API coverage includes ownership and concurrent withdrawal with one audit event and synchronized public filtering and answer history. | Formal deployment and broad device acceptance. |
| FR-19-04–15, AT-41/43–47/52 | Return and reject at both stages, resubmission, private application materials, reviewer basis minimization, timestamps, linked-course status and restricted audit. Covered with API and Chrome plus the prior D-03 checks. | Proof retention and production database verification. |
| FR-20-01–11, AT-48–52 | Catalog rename, filters, failure and empty results, stable course ID, visibility, public selectors and provider inputs. Re-enabling only restores still-eligible sources. Audit reason and before/after values checked locally. | Formal identity migration and deployment acceptance. |

## Phase 4.1 Source disclosure and invalidation

Verified on 2026-12-13 with synthetic SQLite data and targeted headless Chrome checks. Legacy permissions missing structured evidence are flagged for administrators. The flag does not change their existing eligibility. Restricting historical grants requires a separately approved transition policy.

| V1.2 requirement | Implementation | Local evidence and remaining scope |
|---|---|---|
| FR-07-01–03, FR-12-01/02, AT-29 | Source registration validates bounded identifiers, scope, dates, locators and authorization. Reposts normalize to an existing original. Each browser registration attempt has an admin-scoped idempotency key. | API tested invalid fields, missing and cyclic reposts, concurrent retries, changed payload conflicts and rollback. Chrome recovered the same source after a committed request lost its response. |
| FR-07-04/05, FR-12-03, AT-21/30 | Registry, case-scoped feedback detail and maintenance reads check current authorization before returning source text. Reviewers can view permitted material through shared review workflows. Permission evidence and the legacy review queue are admin-only. | API verified unavailable bodies, role restrictions and review access. Chrome verified reviewer source detail after invalidation and the administrator legacy filter. Structured citation-report storage belongs to Phase 4.2. |
| FR-07-06–09, FR-12-04, AT-10/11/30 | External grants save structured authorization and audit references. Link restoration and permission reactivation recheck applicable scope, publication and current revision. Replaced authorization evidence remains available through an admin-only history lookup. | API tested archived proof, invalid and disabled scopes, stale edits, concurrent restoration and audit rollback. Chrome verified link invalidation and reviewed restoration. Permission for real materials requires human verification. |
| FR-12-05/06, AT-13/37 | Current eligibility feeds live scoring and D-05 history. Q&A checks sources before provider calls and coordinates the final citation write with source and catalog changes. | API regression covers recalculation, historical scores and masking, and revocation before embedding, during generation and at the final write boundary. Live-provider and production-database acceptance remain open. |

## Competition AI-1 shadow review

| V1.2 linkage | AI-1 increment | Acceptance |
|---|---|---|
| FR-02–05, FR-17 | Confirmed synthetic submissions and valid supplemental replies enqueue a revision-bound review. Owner progress is private. Manual review continues to control publication. | Atomic enrollment and rollback, concurrent confirmation, stale revision, supplemental reply replay, private owner progress and manual approval verified locally. |
| FR-07, FR-12, FR-20-08/09 | Review uses current AI source filters, same school and stable course ID, synthetic provenance and versioned evidence references. Reports reconstruct permitted excerpts only after a fresh eligibility check. | Provider-boundary tests cover unauthorized, cross-scope and revoked evidence. Chrome verified a previously displayed report becomes unavailable after evidence revocation and refresh. |
| FR-10, FR-13 | Private staff report, owner progress, versioned job and audit trail. A bounded persistent worker recovers leases after interruption. | Reviewer and owner access, denied access for other readers, worker restart simulation, malformed and unsupported provider responses, retry exhaustion, and result rollback verified locally. |
| FR-09, FR-11, FR-15, FR-19/20 | Scoring, feedback governance and course approval continue under V1.2. | AI-1 has no write path into these decisions. Proposed amendments are tracked in [the competition addendum](COMPETITION_AI_REQUIREMENTS.md). |

## Competition AI-2 structured claims and authorized evidence

| V1.2 linkage | AI-2 increment | Acceptance |
|---|---|---|
| FR-02–05, FR-17 | Add original-text claim spans and trusted school/course scope to the private report. Preserve quoted qualifications, separate factual and subjective language, and surface ambiguous terms. | Verified against synthetic mixed submissions, invalid spans, canonical aliases, legacy labels and mismatched explicit terms. The four-field submission and manual review workflows continue. |
| FR-07, FR-08, FR-12, FR-20-08/09 | Retrieve bounded groups per claim after authorization and scope checks. Keep historical passages and evidence with unknown terms separate. Store only source references and versioned offsets. | Tests cover earlier/current/unverified/later distinctions, approved advice, cross-school/course isolation, unauthorized and unverified external sources, mocked optional reranking and evidence revocation. |
| FR-10, FR-13 | Reuse the owner progress and reviewer report boundaries, audit records and policy-versioned worker. | Tested AI-1 compatibility and migration; see the [test report](TEST_REPORT.md) for the Chrome checks. |

## Local Ollama embeddings for AI-2

| V1.2 linkage | Increment | Acceptance |
|---|---|---|
| FR-05, FR-07, FR-08, FR-12 | BGE-M3 reranks eligible synthetic passages within each lexical scope group. Source checks guard both cached and fresh vectors. | Live localhost and mocked tests cover Chinese batch embeddings, same-source reuse across claims, source revocation and the lexical fallback. |
| NFR-10 | Worker embeddings and cloud LLM configuration are independent. | Native Windows pilot uses Ollama with no chat credentials. Deployment can configure a private embedding endpoint. |

## Competition AI-3 evidence verification

| V1.2 linkage | AI-3 increment | Acceptance |
|---|---|---|
| FR-05, FR-08 | Evidence judgments with exact excerpts; backend derives comparable contradiction, conflict, uncertain offering, support and insufficient evidence. | Mocked scope, citation and failure cases. One live synthetic GLM job produced a direct contradiction and single-source support. |
| FR-07, FR-10, FR-12, FR-13 | Review remains private and version checks protect dispatch, persistence and display. Source permission proof and revision checks apply to AI-3. | Reviewer-only findings, masked revoked evidence, retries that preserve valid AI-2 passages, and compatibility with older jobs. |

## Competition AI-4.2 multi-claim review

| V1.2 linkage | AI-4.2 increment | Acceptance |
|---|---|---|
| FR-04/05 | Cover the complete original with exact spans, classify facts, personal experience and advice, and split embedded premises. | Regression exercises mixed and non-factual submissions, missing spans, embedded facts and preservation of original text. |
| FR-05/06 | Apply two reviewed independent origins per fact, publish the whole original, target one supplement request per cycle and hold unresolved conflicts or content risks. | Regression exercises case-specific evidence, offering and historical differences, shared-origin and duplicate risks, unavailable verification, batch retries and human review races. Chrome verifies contributor and reviewer handoff. |
| FR-06/08/11 | Persist per-claim versions and authorization proof, and suspend the complete publication when one fact loses support. | The API and Chrome exercise selective revocation and public masking. Regression covers stale evidence, rollback and legacy publication records. |
| FR-10/16/18 | Show contributor spans and public evidence links with private reviewer detail behind existing roles. | Contributor API and desktop/mobile-width Chrome verify own quotes and absence of evidence excerpts. |
| NFR-05/07 | Keep external extraction and verification opt-in and bounded, with checkpoints, retry fencing and an authorized synthetic corpus. | Mocked acceptance passes. Live GLM acceptance remains open after incomplete output and rate limiting. |

## Configurable LLM routing

| Scope | Implementation and acceptance |
|---|---|
| FR-04/05/11 | Draft extraction and Q&A use the primary with their existing local fallbacks. Synthetic verification can route to a configured secondary after transient failures. Existing schema, coverage, citation and risk checks govern both providers. |
| FR-05/06/09 | Checkpoints retain stage provenance, and the lease-fenced decision transaction remains the execution entry point. Mixed or unapproved profiles stay advisory. Review retries create no scoring actions. |
| NFR-05/07 | Shared rate and concurrency admission, model breaker, persistent request and estimated cost budgets, and bounded review retries. Capped live smoke runs evaluate one configured model at a time. See [TEST_REPORT.md](TEST_REPORT.md) for the results. |

## Competition AI-5 reviewer credibility pilot

| Linkage | Implementation and acceptance |
|---|---|
| FR-05/09 | Staff confirm each material factual claim from a current synthetic mixed review. Conflicts take priority and the lowest confirmed factual band controls the candidate. Mock-backed API tests cover mixed and non-factual content, insufficient support, historical comparisons and offering uncertainty. |
| FR-07/09/12 | Current permission and proof, source identity and reviewed independent origins gate evidence. Tests cover suspected shared origins, automatic-publication witnesses, revocation, and optimistic write conflicts. |
| FR-09 and D-05 | The reviewer panel displays candidate A, S/T/D suggestions and a separate total where existing eligibility supplies authoritative S/T/D. Existing scoring and historical replay regression cases still apply. |
| FR-10/16/18 | Reviewer or administrator access, self-review exclusion, opt-in synthetic gate and contributor privacy. See [TEST_REPORT.md](TEST_REPORT.md) for the API and browser results. |

## AI-6 course verification and synthetic acceptance

| Scope | Current status and next acceptance gate |
|---|---|
| FR-01–10 and applicable AT-01–40 | Core submissions, search, scoped Q&A, source eligibility and historical replay are implemented with local scenario evidence. Integrated public AI credibility and ordinary Q&A use of the worker's findings and local reranking remain partial. |
| FR-11–15 and AT-14/33–35/38 | Feedback reporting, supplemental workflow and source-lifecycle checks have local coverage. Structured citation storage and AI feedback revalidation remain to be implemented. |
| FR-16–18 and AT-39 | Existing account roles and privacy gates remain. AI-8 would require an approved role amendment and replacement-workflow acceptance. |
| FR-19/20 and AT-41–52 | AI-6.1 adds scoped official evidence, conflict and duplicate recommendations, invalidation and linked manual confirmation. AI-6.2 implements the approved synthetic exception to FR-19-08/10. Focused tests check real-user exclusion, approval, targeted returns, stale/duplicate and failure holds, audit, rollback and evidence suspension. SQLite migration and desktop/mobile Chrome checks passed locally with synthetic data. Existing staff paths and FR-19-14 remain covered. |
| NFR-01–11 and CR-01–08 | Preserve the granular baseline acceptance below and in the handover. Provider-quality evaluation, broader browser and performance evidence, real failover, deployment and formal delivery remain open. |
| P0/P1/P2 and competition amendments | Prioritize core workflow and end-to-end presentation acceptance. Keep deferred feedback governance, role transformation and public score/Q&A integration visible in their original requirement rows. |

## AI-7.1 structured citation feedback acceptance

| V1.2 scope | Verification and remaining work |
|---|---|
| FR-11-01–09 and AT-14/34–35 | Existing feedback ownership, reviewer history, supplements, requeue and resolution guards remain. Exact retries reuse the same case. New structured feedback and context commit together. AI-driven review and new dispute rules are deferred. |
| FR-11-11–17 and AT-33 | Live and saved citation cards report a server-verified answer and evidence link for the owner. Guest login keeps a generic source prefill. Legacy context remains in storage and separate from validated fields. Current or unavailable scope is rendered without private question text. |
| FR-12/13 and AT-17 | Existing authorization and history visibility are reapplied. Revocation or source revision masks old evidence and answer deletion detaches the case context. Original feedback, case history and operation records survive. |
| FR-14/15 and AT-18/38 | Voting, aggregate metrics and manual maintenance are preserved. AI-7.2 advisory revalidation is tracked below. AI-7.3 synthetic governance is tracked below. |

## AI-7.2 advisory verification

| V1.2 scope | Local implementation and remaining work |
|---|---|
| FR-11 and AT-33–35 | Staff can run one versioned synthetic advisory review per context. A reviewer copies a targeted recommendation into the established evidence request. The reporter reply requeues the same case. Closure and authorization stay in existing routes. |
| FR-12/13 and AT-17 | Recheck source versions, course applicability, evidence authorization and reply revisions. Stale report views hide evidence. Persist provider provenance and private action records. |
| FR-14/15 and AT-18/38 | Existing analytics and maintenance remain in use. AI-7.3 synthetic governance is tracked below. AI-8 role changes await approval. |

## AI-7.3 controlled synthetic governance

| Scope | Local implementation and acceptance |
|---|---|
| FR-11/13 and AT-33–35 | A current synthetic review can issue one evidence request per accepted reply cycle. The request, execution receipt and system audit are atomic. The existing reply and manual resolution flows remain available. |
| FR-12 and FR-05/06/09 | Linked synthetic publication suspension uses the existing deterministic dependency check. Search, Q&A, history, and credibility retain their eligibility filters. Restoration requires administrator approval. |
| FR-10/14/15 and FR-16–19 | Production reviewer role transformation, ordinary Q&A integration and public AI credibility remain open. Synthetic execution does not confer real-user authority. |

## Competition AI-4 decision policy

| V1.2 linkage | AI-4 increment | Acceptance |
|---|---|---|
| FR-04/05 | A versioned worker decision recommends or executes the two-origin synthetic publication rule. Human reviewers own cold starts and an administrator records the resolution of a same-scope conflict. | Tested recommendation isolation, authorized publication, single-source and duplicate-origin holds, full-text coverage and exception permissions. |
| FR-05, FR-12/13 | Persist supporting source versions and proof IDs. A loss of support immediately excludes the publication from public eligibility and opens a manual recheck. | Revocation preserves publication with two current origins and suspends it below threshold. System audit and atomic action paths are verified. |
| FR-16/17 | A capped system request uses existing contributor reply and review queues. | Tested one request per cycle, replay-safe reply, and handoff after unresolved supplementation. |

## P0 功能需求

| 需求 | 当前实现 | 验收/限制 |
|---|---|---|
| FR-01 浏览与检索 | `/api/search` 支持课程、学期和关键词筛选；只展示已发布且许可有效的来源 | AT-16、AT-20：公开检索按相关性、可信度及来源 ID 稳定排序。默认每页 30 条，显示实际匹配总数；翻页与重试保留组合条件。 |
| FR-02 提交与原文保存 | 先提交原文落库，再尝试抽取；响应记录 ID；首次提交快照与可修订当前文本分开保存 | AT-01、AT-12：首次保存按账号和请求编号去重。断网后重试可找回原草稿；未保存编辑仅保留在当前页面会话，离开或退出时提示。 |
| FR-03 AI 结构化抽取 | 难点、作业、考核、建议四字段；模型失败时规则回退；缺失为“未提及” | 完整原句校验及规则回退有本地测试；获准真实模型的质量评估待完成 |
| FR-04 贡献者确认 | 抽取字段可修改；确认后送审；原文独立保存 | 核查未确认草稿不可公开 |
| FR-05 审核与发布 | 通过、退回、拒绝、下架；主张、范围和独立性由授权人员确认并留痕；不能审核本人提交 | FR-05-01/02、AT-03/28：按课程、学期及经验编号筛选；待审核按最近送审时间升序，缺时间的历史记录使用最近更新时间；操作后刷新当前分页。 |
| FR-06 引用式 AI 问答 | 只检索有效权限来源；答案与 EvidenceLink 绑定；空证据返回不足提示 | 已按出处、范围和相关摘录校验，并区分补充资料；实际模型和人工引用支持率待核查 |
| FR-07 来源管理 | 来源登记、当前资格检查、许可和外链核验、历史授权待复核 | 管理员管理结构化许可凭证。审核员按工作流读取当前获准内容。旧授权先标记待复核。见 Phase 4.1 与 AT-21、29、30。 |
| FR-08 不足与冲突提示 | 无证据提示、单样本限制、人工冲突标记、过期/范围提示；跨校资料不作为本校课程事实证据（§6.2 已实现代码级强制隔离） | 冲突识别依赖来源登记/审核员标记，自动语义冲突识别不是当前保证 |
| FR-09 评分表与排序 | A/S/T/D公式、分项依据、规则版本与 M1–M4样例；已核查独立出处按学校、课程、主张和适用范围计数 | AT-08 样例已复算，AT-13/31/32 的独立来源和适用范围切片已验证；已验证 S/D 核查、同组排序与并列、历史复算、规则版本校验和管理端权重变更 |
| FR-10 身份与角色权限 | 后端校验 reader/contributor/reviewer/admin；可管理角色；签名令牌 | FR-10-05～07、AT-39：超级管理员继承管理员权限，并管理其他账号的管理员角色；网页保留超级管理员角色，角色变更记录前后值。两类管理员均可启停非管理员账号，普通管理员的账号状态仅由超级管理员管理。停用会使旧会话失效，重新启用后需登录。FR-10-08 / D-01：管理员按权限开通账号，用户通过 24 小时内一次性链接设置密码；重发使旧链接失效。已开通账号可按权限生成一次性密码重置链接，用户保存新密码后旧会话失效。生产需强密钥与 HTTPS。 |
| FR-12 来源归并与失效同步 | 转载归并至原始来源。公开查询、评分、问答和历史详情核查当前资格。 | 当前原型无独立向量缓存。对后续缓存和索引部署需单独验证失效。 |
| 跨校资料隔离（V1.0 §6.2） | 选定课程时 `search_sources`/`retrieve_evidence`/`/api/credibility` 三入口按 `source.school == course.school` 过滤；来源 school 为空排除；课程 school 为空保守放行；scoring 分组键已含 school，外校不增加本校独立佐证数；M2（外部作者、school=本校）保持 81.0 | 3 个回归测试（跨校排除、同校可用、空学校排除）在本机 Windows PowerShell `pytest -q` 中通过（25 passed in 6.35s）；CodeArts 沙箱因 loopback 网络限制无法运行 TestClient，属环境限制非代码缺陷 |
| AT-11 失效外链处理 | 管理员可记录链接“待核验/已核验/失效”；标记失效后从公开检索、评分、来源详情和问答候选中排除 | 已有回归测试；系统不声称自动验证任意 URL，管理员必须实际打开链接并记录核验依据 |

## P0 非功能需求

| 需求 | 当前实现 | 尚需验证 |
|---|---|---|
| NFR-01 安全权限 | 后端角色依赖、发布状态和权限过滤 | 越权、数据泄漏与部署安全测试 |
| NFR-02 隐私 | 最小字段设计；匿名署名默认；初步扫描邮箱/常见手机号，含疑似个人信息的经验或获准摘要不能直接发布；首次文本快照不进入公开来源 | 已增加邮箱阻断/修订/匿名署名回归测试；扫描规则并非完整PII检测，人工审核和真实手机号样例仍需补充 |
| NFR-03 可追溯 | AnswerRecord 与 EvidenceLink，来源 ID、评分和规则版本；外部失效链接可标记并排除 | 用人工标注集验证引用是否真正支持主张；外链有效性由管理员人工核验 |
| NFR-04 可靠性 | 原文先提交；模型调用失败回退；异常时不覆盖原文 | 还需模拟数据库写入失败与进程中断 |
| NFR-05 性能 | SQLite/关键词基线；有检索接口 | 95%请求≤3秒为待测目标，尚未形成压测结论 |
| NFR-06 AI质量 | 30题评估集模板；来源限制和不足提示 | 30题运行、双人复核及失败案例修复尚待完成 |
| NFR-07 兼容性 | 响应式 Web 界面 | 桌面 Chrome/Edge 与一种移动浏览器实测待完成 |
| NFR-08 可维护性 | UI、API、模型、AI、检索、评分模块分离；配置走环境变量 | 代码审查、依赖扫描与错误监控部署待完成 |
| NFR-09 来源用途 | permission状态过滤；仅链接不入RAG | 逐条来源权利确认要由实际数据维护者完成 |
| NFR-10 部署交付 | Dockerfile、Compose、README、管理员创建脚本 | 华为云、CodeArts流程、在线Demo、许可证及部署记录尚未完成 |
| NFR-11 评分复现 | 新历史问答用原规则版本、评分日和固定输入复算，规则归档可查 | 已本地验证权重变化、失效的同组资料和边界样例；旧记录缺少必要输入时标明不可复算 |

## P1 / P2

- **FR-11 / AT-14、AT-34、AT-35（P1）**：反馈有 ID、状态和处理记录。课程经验或来源反馈标记为“已更新”或“下架”前，审核员须选择该反馈提交后实际发生的对应操作。校验目标、状态及审核权限。原提交者可回应待补证请求，补证后返回待处理并保留同一反馈编号。提交者、审核员和管理员可查看处理与补证记录。
- **FR-13 / AT-17（P1）**：管理员可按对象类型、对象 ID 或操作记录 ID 查询操作与审核记录，查看操作者、时间、结果及细节。接口默认每类 100 条，上限 500 条，超限时建议缩小范围。生产日志留存、读取审计及导出规则待确认。
- **FR-15 / AT-18、AT-38（P1）**：审核员和管理员可生成疑似重复、过期及日期未知候选，查看来源并保存复核结论和依据。结果按来源 ID 稳定排序，超出 200 条时明确提示。复核保留历史并写入管理员审计日志；不会自动改动来源。
- **FR-14 / AT-19（P2）**：管理员可查看当前聚合总数，以及近 30 天的反馈分类、AI 回答评价和按课程、学期统计的证据不足次数。登录后可对本人生成的回答提交并修改一次评价。统计仅返回计数和课程范围。

## 核心验收脚本位置

`backend/tests/test_acceptance.py` 覆盖健康、课程种子、M1–M4复算、未发布负例、仅链接隔离、无证据回答、提交—确认—审核—发布、未授权操作和许可撤销过滤，以及跨校资料隔离（跨校排除、同校可用、空学校排除）。本机 Windows PowerShell 运行 `python -m pytest -q` 结果：25 passed in 6.35s（2026-10-28）。CodeArts 沙箱因 loopback 网络限制无法运行 TestClient，属环境限制非代码缺陷。


## 实现说明与技术栈偏差

- 当前交付为 FastAPI + SQLAlchemy + SQLite 的本地可运行原型；前端目前是静态 HTML/CSS/JavaScript，不是设计 PPT 建议的 Vue 3 + Vite。需求文档 V1.0 并未强制指定 Vue，但这是设计材料与代码实现的差异，应在后续方案或开发中明确处理。
- 本环境已运行自动化测试与 API/静态资源 smoke check；没有完成真实 Chrome/Edge/移动浏览器人工测试，也没有可用的华为云/CodeArts 账号配额证明。
- 项目尚未选择最终开源许可证；发布前需由团队确定许可证并核查第三方依赖声明。


## Additional V1.2 functional requirements

| Requirement | Current implementation and acceptance scope |
|---|---|
| FR-16 / AT-19 | Overview and eligibility counts exist. Confirm pending-count visibility and verify failure and zero-result states. |
| FR-17 / AT-25–27 | Owner history and status-based progress exist. Complete the abnormal-state and browser matrix. |
| FR-18 / AT-39–40 | Navigation, feedback and draft protection exist. Complete cross-page duplicate-submit, error, and mobile coverage and check delivery evidence. |

## V1.2 课程功能

| 需求 | 实现与本地核查 |
|---|---|
| FR-19 / AT-41～47 | 课程申请支持草稿、送审、退回重提、审核员核实、管理员确认及记录理由的直接确认。API 验证本人、角色、状态、重复、历史可见性和批准事务。 |
| FR-20 / AT-48～51 | 管理员可筛选、登记、编辑和启停课程。停用会影响公开目录、经验发布、搜索、来源、评分和问答资格。已有课程主键及历史关系保留。 |
| FR-19-15、FR-20-11 / AT-52 | 申请及课程变更记录审核或管理动作，可按课程或申请 ID 查询。 |

V1.2 本地采用文字验证及可选 HTTP(S) 链接。同校同代码判为重复；缺代码时同校同名称提示现有课程，由管理员核对。附件留存与学校正式验收待确认。

## Proposed V1.3 Phase 6B

V1.2 evidence and all 13 open formal gaps remain frozen. V1.3 baseline source is the hash-verified archive of 2f30418, with checkpoint fe13de4 cited in the handoff.

| Batch | Requirements and scope | Evidence |
| --- | --- | --- |
| 1 | FR-10-01–08, FR-13-01, FR-18-01, AT-39, NFR-01. Ordinary User is the canonical account role. Admin provisioning defaults to it. Legacy arrays remain readable and writable through the compatibility encoder. Staff contribution still requires a separate grant. Active sessions resolve current roles, and legacy or stale role edits require refresh. Historical role projections retain legacy values. | Offline account setup/status/reset, super-administrator, session and audit privacy tests. 27 passed, exit 0. |
| 2 | FR-02-01, FR-04–05, FR-16-02, FR-18-01/02/03/06, FR-19-01/05/06, BR-01/02/06–09, AT-01/03/09/10/21/25–28/39/41–45, NFR-01/02/07. Former Viewers and newly activated Ordinary Users can use both contribution entry points. Reviewer and administrator controls, owner checks and public eligibility apply through the existing workflows. | Offline targeted contribution, authorization, account and audit regression. 95 passed, exit 0. Desktop Chrome 159 on Windows at 1052×712 verified guest and ungranted reviewer navigation, new-account contribution entry, former Viewer identity refresh, and D-09 modal focus, Tab/Shift+Tab/Escape, retained input, offline and lost-response retry with one durable draft, and explicit discard before saving an experience over a dirty course editor. This is desktop evidence only. |
| 3 | FR-10-01–08, FR-13-01, FR-19-05/06, AT-09/27/39/43/45, NFR-01/02/08. Explicit SQLite normalization validates all stored roles before updating. Migration events commit with the role writes. Per-user reversal records stay out of API audit projections. Reversal preserves current staff assignments and restores new ordinary accounts to legacy reader. | 73 focused tests passed, exit 0. Disposable copies covered exceptional arrays, simultaneous normalization, injected failures before audit persistence in each direction, setup and session continuity, staff edits, audit history, owner recovery of experience and course records, and SQLite integrity and foreign keys. CLI rehearsal changed 5 role arrays in each direction and 0 on each repeated command. |
| 4 | FR-10-01–08, FR-13-01, FR-18-01, FR-19-01/05/06, AT-09/39/41–45, NFR-01/02/08/10. Account provisioning, role edits, new demo rows, and admin bootstrap write canonical roles. Legacy rows remain inspectable and usable, and stale legacy role edits require refresh. Existing privilege levels and historical audit roles remain interpretable. | 65 focused tests passed, exit 0, including normalization and reversal after canonical account and staff writes. Chrome 159 passed the stopped-writer session and contribution rehearsal and D-09 retry. The cached-dependency Docker image passed two network-disabled starts. Compatibility commit 4d22f34 recovered both post-cutover drafts after reversal. The unified run on 8e922b1 finished with 473 passed, 3 skipped and 5 failed. The former Viewer non-owner assertion and migration fixture isolation were corrected without changing application code. The 82-test focused follow-up passed, including all five cases and the foreign-key rejection check. Unified regression on the corrected candidate 2da89bd passed, exit 0 (479 passed, 3 skipped, 1 warning in 639.62s (0:10:39)). See the [V1.3 stabilization checkpoint](docs/phase-6b-v13-checkpoint.md). |

Batch 3 rehearsal uses an existing disposable SQLite copy. From `backend`, run `python -m app.role_migration normalize --sqlite-copy <copy-path>` and `python -m app.role_migration reverse --sqlite-copy <copy-path>`. Each completed operation is idempotent for its phase. The compatibility application still writes legacy role arrays, so a repeated normalize command during the same rehearsal is a no-op even if that application has written new rows. Reversal re-reads current assignments under the SQLite writer lock. Use the Phase 6B compatibility build for contribution recovery after reversal. A stock V1.2 reader has query access only.

The [V1.3 local SQLite role cutover](docs/v13-local-role-cutover.md) records backup, stopped-writer migration, restart, smoke checks, and reversal. Actual use requires separate authorization and a verified target backup. No V1.2 acceptance status was changed.
