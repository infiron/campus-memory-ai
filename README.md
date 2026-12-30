# 校园集体记忆 AI 传承助手

**文件导入、OCR 与私有附件 AI 分析**：贡献者可从 TXT、MD、CSV、DOCX、PPTX、XLSX、PDF 或图片提取文字（无固定页数或字符限制），保存原文件后自动生成私有内容整理与经验比对，经明确授权可调用本项目配置模型。审核员可查看线索和下载原文件；核对后的文字可追加到经验原文；也可单独授权附件文字，经审核员明确选中并发布后，文件名与该文字可进入经验检索和 AI 问答；原文件默认私有，另行获得贡献者授权和审核员批准后可在检索中预览图片、下载原件。安装及限制见 [文件导入与 OCR 指南](docs/file-import-ocr.md)。

**完整课件智能分析**：逐页/逐幻灯片/逐工作表解析长文件，生成全文学习摘要、分段知识点和完整提取覆盖信息；已配置文本模型可对各分段生成语义摘要，配置视觉模型并获贡献者单独授权后，可逐页理解 PDF 的图表、公式和版面内容。原文件默认 100 MiB/个，支持管理员配置容量和处理时间；完整附件无需重复复制到经验原文。详见 [长课件与视觉分析](docs/file-import-ocr.md#长课件完整解析与视觉分析lim-更新)。

**AI 问答灵活检索**：直接输入课程名称、常用简称、课程代码、英文名称或简短关键词，即可检索已审核且许可有效的资料；课程名称查询展示课程资料概览，具体问题搜索完整的可公开文本与附件提取文字，并保留准确引用。找不到直接证据时，可单独浏览该课程的相关资料，不将其当作答案证据。无需另装模型或配置新的 API。详见 [问答检索说明](docs/file-import-ocr.md#ai-问答灵活检索lim-更新)。

## Phase 6A.5 maintenance focus and answer presentation

D6A-05 is fixed locally. FR-06-10 and FR-06-12 are verified. Phase 6A remains open with 183/236 mandatory local rows evidenced. FR-09-09 also passed with distinct current and fixed demo scoring descriptions.

## Phase 6A.5 permission focus and maintenance

D6A-04 is fixed locally. AT-38, FR-15-01 and FR-15-05 are verified. Phase 6A remains open with 180/236 local rows accepted and 56 outstanding.

## Phase 6A.5 final write recovery groups

Phase 6A remains open. FR-18-05, FR-05-10 and FR-20-02 are verified. Mandatory local acceptance is 176/236. FR-19-02 also passed the Chrome course application field checks.

## Phase 6A.5 reviewer and administrative recovery

Phase 6A remains open. AT-03 is verified and mandatory local acceptance is 172/236, with 64 rows outstanding.

## Phase 6A.5 focus and appeal acceptance

Phase 6A remains open. D6A-03 is fixed, AT-33 is newly verified, and mandatory local acceptance is 171/236.

## Phase 6A.5 citation feedback acceptance

Phase 6A remains open. Citation feedback browser acceptance raises mandatory local coverage to 170/236, with 66 rows outstanding.

## Phase 6A.5 course workflow recovery

Phase 6A remains open with 168/236 mandatory local rows verified and 68 outstanding.

## Phase 6A.5 feedback and protected-write acceptance

Phase 6A remains open with 166/236 mandatory local rows accepted. The remaining 70 conditions include one confirmed keyboard focus defect.

## Phase 6A.5 protected writes and source boundaries

Phase 6A remains open. The latest targeted checks close four more requirement rows and bring mandatory local acceptance to 162/236.

## Phase 6A.5 continuation evidence

Phase 6A remains open. Targeted testing verified seven more requirement rows and brought mandatory local acceptance to 158/236.

## Phase 6A.5 targeted acceptance

The retained search implementation is the pre-experiment baseline. Phase 6A remains open with 151 of 236 mandatory local rows evidenced and 85 outstanding.

## Phase 6A exit review

The Phase 6A exit assessment remains open. The latest matrix records 139 verified, 98 partial and 11 external-gate rows. The accompanying gap register lists the 89 rows with outstanding mandatory local evidence.

## Phase 6A local acceptance in progress

The administrator delivery checklist shows individual CR-01–CR-08 statuses. Search assembles response fields for the selected page after scoring and sorting all matches. See [TEST_REPORT.md](TEST_REPORT.md) for verified coverage and remaining acceptance work.

## Phase 6A.3 course draft retries

If saving a new course application returns a connection error, retry from the same form with its original inputs. The browser reuses the same operation key and the server returns the existing application if the earlier save committed. If edits were made after an ambiguous error, restore the previous inputs or check My Records before starting another operation. Distinct drafts remain allowed. Duplicate formal applications are still rejected under the approved course rules.

The existing create endpoint accepts an optional UUID Idempotency-Key header. An identical replay returns HTTP 201 and the original application's current owner-readable state. Reusing a key for a different validated payload returns HTTP 409. Existing callers may keep sending an unkeyed create. The receipt stores the key, a digest and target identity in the existing audit ledger, with no extra copy of application materials.

## Phase 5D dashboard and My Records

The public dashboard counts currently eligible published experience, public knowledge sources with usable text, and enabled courses. External evidence must also satisfy link verification and applicability checks before Q&A can cite it. Signed-in users see their own confirmed pending experience and open course applications. Reviewers and administrators also see the confirmed experience review queue total.

A successful zero is displayed as zero. Unavailable statistics show a retry action. Dataset disclosure uses current public synthetic markers, and the demo environment banner also checks runtime configuration. **我的记录** links signed-in users to their saved Q&A, feedback, and eligible appeal controls. Contributors retain their experience and course application workflows. History, publication and restoration eligibility remain controlled by the existing APIs.

## Phase 5C source reinstatement and historical protection

Reinstatement follows the relevant permission, course or publication workflow. A successful appeal can request revalidation. Each restoration still requires its own authorization and evidence. A saved answer preserves its historical score and decision under current access controls. If a claim association or citation becomes invalid, the answer view masks the affected saved answer and its citations. A catalog rename keeps the course ID and can require revalidation of version-bound automation. See [restoration matrix](REQUIREMENTS_TRACEABILITY.md#phase-5c-restoration-and-historical-protection-matrix) and [test report](TEST_REPORT.md).

## Phase 5B feedback corrections and disputes

The feedback screen offers a verified closure workflow. To associate an answer correction, the owner reasks the same question in its original scope through ordinary Q&A, saves the updated answer, then enters that saved answer’s ID in the feedback card. Reviewers select the verified correction proof without opening the private answer. While the new answer remains eligible, the owner can open it from the original answer’s history.

Reviewers can record a structured dispute, choose a verified source update, withdrawal or invalidation, and reopen a closed case with an eligible new source, newer corrective proof or linked revalidation decision. Reopening retains the decision history and supplement allowance. Source and course eligibility remain controlled by the existing authorization and restoration workflows.

## Phase 5A session and guest access

Existing users sign in once after upgrading. A bearer expires after the configured lifetime. Logout revokes the current server session and clears the browser view and same-session tabs. Password reset and deactivation invalidate all of that account’s sessions. No bearer token is stored in plaintext on the server. An authenticated API call returning an invalid session clears private UI state.

The public browsing allowlist is the overview and static assets, `GET /api/health`, `GET /api/dashboard`, `GET /api/courses`, `GET /api/search`, `GET /api/search/terms`, `GET /api/sources/{id}`, `GET /api/credibility`, and the existing `POST /api/qa`. Login and possession-based password setup/reset are authentication entry points. The demo-account hint endpoint only returns eligible users in explicitly seeded development/test. Guest citation reports retain the existing handoff to login. Private histories, voting, submissions, feedback and staff actions require their existing authorization.

Demo choices are populated only when the server enables them. In the disposable FI-3 demo, choose the role and enter the seeded password described below. Production login and outstanding setup/reset links reject reserved demo identities from imported databases.

## FI-3 disposable synthetic presentation demo

Run these commands from the repository root with the backend virtual environment active and its dependencies, including pytest, installed.

```powershell
python scripts/run_fi3_demo.py --stage answer --serve --port 18793
python scripts/run_fi3_demo.py --stage complete --serve --port 18794
```

Run the two checkpoints in separate terminals. The harness prints the course, source, saved answer and, at the complete checkpoint, feedback and appeal IDs. Open the displayed loopback app and sign in with the built-in demo account chooser. The answer checkpoint demonstrates scoped search, grading Q&A and citation feedback. The complete checkpoint demonstrates masked history, the administrator exception flow and the contributor's written appeal outcome. Seeded inputs and live workflow decisions are detailed in the [handover](DEVELOPMENT_HANDOVER.md).

The harness sets `APP_ENV=test` and `SEED_DEMO_DATA=true` and enables the synthetic workflow, course, feedback, mixed-review, credibility and claim-Q&A flags for that process. It steps the existing worker with mocked transports. To reset, stop the server and rerun the command. It prints a new disposable database path each time. Old run directories can be removed after their corresponding server stops. The normal database is outside this procedure.

For optional local reranking, start your installed Ollama service and verify `bge-m3:latest` is present. Preload using only synthetic text:

```powershell
$demoBody = @{model='bge-m3:latest'; input='合成演示：期末成绩占六成。'} | ConvertTo-Json
$result = Invoke-RestMethod -Uri 'http://localhost:11434/api/embed' -Method Post -ContentType 'application/json' -Body $demoBody
$result.embeddings[0].Count
ollama ps
python scripts/run_fi3_demo.py --stage answer --serve --ollama
```

The probe should report 1024 dimensions and `ollama ps` should show the loaded model. The app keeps the three-second reranking deadline and lexical fallback.

## FI-2 synthetic ordinary Q&A pilot

Enable `AI_QA_CLAIM_EVIDENCE=true` on a seeded development/test database. Configure `EMBEDDING_PROVIDER=ollama` with the existing loopback BGE-M3 endpoint to opt into reranking. The pilot uses eligible lexical passages and falls back to lexical ordering after an embedding failure or timeout. It uses the existing FI-1 score resolver, source permissions, citation limits and offline templates. The legacy ordinary Q&A path remains the default. See [TEST_REPORT.md](TEST_REPORT.md).

## FI-1 synthetic public credibility pilot

Set `AI_PUBLIC_CREDIBILITY=true` in seeded development/test alongside `AI_REVIEW_SHADOW` and `AI_REVIEW_CREDIBILITY`, with the applicable mixed-review settings. The switch defaults to false. Start the app to create the additive activation table. An authorized reviewer opens the published synthetic source detail, reviews its saved claim confirmations, and selects 启用公开可信度评估. If evidence becomes unavailable, the live number uses the ordinary scorer and the page marks the assessment for revalidation. Previously confirmed unresolved conflicts continue to block the badge.

New Q&A saves replay v2 when a saved comparison group includes an activated assessment. Existing history retains its recorded score and current source masking. The local annotated tag `demo-ai8-accepted` preserves the previous demo baseline. See [TEST_REPORT.md](TEST_REPORT.md).

**项目形态：** 可在本地运行的 Web 原型（FastAPI + SQLAlchemy + SQLite），前端为独立 HTML/CSS/JavaScript 静态资源。核心 API 已按模块拆分，并预留 OpenAI-compatible 模型与向量嵌入服务接口。项目以 V1.2 规格为需求基线，适用范围及验收进度见 [需求追踪](REQUIREMENTS_TRACEABILITY.md)。

> **请先阅读：** 数据库预置的课程、学生经验、M1–M4 评分样例和外部链接均为合成演示数据。`example.org` URL 是占位地址。不能把这些记录称作真实校内调查、真实学生经验或已经获得授权的真实外部资料。正式演示前请替换为获准资料，或持续显示“演示数据”标记。

> V1.1 本地演示版的启动、演示顺序与本轮验证结果见 [LOCAL_DEMO_V11.md](LOCAL_DEMO_V11.md)。

## 1. 运行环境

- Python 3.11 或更新版本
- 浏览器：Chrome / Edge；移动浏览器可用于基本页面检查
- 默认 SQLite，无需先安装数据库服务器
- 可选：OpenAI-compatible 对话模型和 Embedding 服务；未配置时系统将采用规则抽取、关键词检索与基于证据片段的模板回答

## 2. 本地启动

**快捷启动：** Windows 双击项目根目录的 `run_local.bat`；macOS/Linux/Ubuntu 在项目根目录运行 `./run_local.sh`。脚本会建立虚拟环境、安装依赖并在缺少时复制 `.env.example`。第一次启动需要网络下载 Python 依赖。

### Windows PowerShell

```powershell
cd campus_memory_ai\backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### macOS / Linux / Ubuntu

```bash
cd campus_memory_ai/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

浏览器打开：<http://127.0.0.1:8000>  
API 文档：<http://127.0.0.1:8000/docs>  
健康检查：<http://127.0.0.1:8000/api/health>

首次启动时会建立 `backend/campus_memory.db` 并加载合成演示数据。默认包含至少 3 门课程、多个学期、30 条以上标明“演示/合成数据”的已发布可用示例，以及待审核负向样例。它们只用于演示检索、状态过滤和评分流程，不代表真实校园调查。不要把本地数据库文件、`.env`、密钥或真实个人信息提交到公开仓库。

## 3. 本地演示账号

仅本地演示使用，演示账号的初始密码都是 `demo123!`。前端右上角可切换角色。

| 用户名 | 角色 | 典型验证操作 |
|---|---|---|
| `reader_demo` | 查询者 | 搜索公开经验、问答、查看引用 |
| `contributor_demo` | 查询者 + 贡献者 | 提交原文、确认 AI 字段、查看个人记录 |
| `reviewer_demo` | 查询者 + 审核员 | 审核队列、通过/退回/拒绝、反馈处理 |
| `admin_demo` | 查询者 + 审核员 + 管理员 | 来源许可、角色和规则配置、日志与维护建议 |
| `super_admin_demo` | 查询者 + 超级管理员 | 继承管理员权限，可授予或移除其他账号的管理员角色 |

所有 API 都在后端校验角色。仅隐藏前端按钮并不构成权限控制。生产部署须禁用演示数据、创建安全管理员账号、设置强 `SECRET_KEY`、使用 HTTPS，并完成部署环境的安全审查。匿名署名是默认值；选择公开昵称会记录在经验中。若文本检测到邮箱或常见手机号，审核发布会被阻止；贡献者可修订当前文本，首次提交快照仍保留为私有记录。此规则检测只是初步防护，不替代人工隐私审核。

## 4. 配置 AI 服务（可选）

对话模型和 AI-2 向量模型分别配置。GLM-4.7-Flash 是计划采用的云端对话模型。已获准使用 BigModel 服务时，可在后端环境中配置以下参数。

```env
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
LLM_API_KEY=
LLM_MODEL=glm-4.7-flash
LLM_TIMEOUT_SECONDS=20
```

无可用对话模型时，现有体验整理使用规则抽取，问答使用证据模板。旧版 `AI_BASE_URL`、`AI_API_KEY`、`AI_MODEL` 和 `AI_TIMEOUT_SECONDS` 仍可作为对话配置。普通问答的可选 OpenAI-compatible 向量服务使用 `QA_EMBEDDING_BASE_URL`、`QA_EMBEDDING_API_KEY`、`QA_EMBEDDING_MODEL` 和 `QA_EMBEDDING_TIMEOUT_SECONDS`，继续兼容旧版显式启用的 `AI_EMBEDDING_MODEL`。Ollama 设置用于 AI-2 合成数据试点。

把密钥填入本机的 `backend/.env`。保存后重启后端，可用合成体验检查“已配置模型”标签，并在问答页查看“模型筛选 · 原文摘录”模式。体验整理仍要求完整原句并保留提交原文。可选的问答向量服务仅调整已经通过文本相关性检查的资料排序，故障时使用关键词排序。

## Synthetic AI review pilot

The AI review worker runs on an explicitly enabled development or test database containing synthetic fixtures. Set `AI_REVIEW_SHADOW=true` and `SEED_DEMO_DATA=true` for both the web app and the worker. Point both processes at the same disposable `DATABASE_URL`. Start the web app first so startup creates or upgrades the review schema. Then run the worker from `backend` using the same Python environment.

```powershell
python -m app.ai_review_worker
```

The worker uses an in-process mock for claim extraction. Enable Ollama explicitly to rerank AI-2 evidence with local embeddings. The default is lexical retrieval. Only fixtures with a trusted database `demo_data` marker enter the pilot. The normal submission API cannot set that marker. The local integration tests provision labeled drafts and exercise confirmation through the public application entry point. Use `python -m app.ai_review_worker --enroll EXPERIENCE_ID` to enroll an existing synthetic fixture that is pending review, confirmed and has publication authorization. Use `--once` to process at most one due job, or run continuously to reclaim expired leases and retry transient failures.

The owner can check progress under 我的记录. Review staff can open the report in 审核工作台. New jobs use AI-2 and show original-text claims, applicable scope and separate evidence groups. The worker can also finish queued jobs under their original policy. Enabling GLM sends newly enrolled synthetic jobs through AI-3. Publishing still uses the existing reviewer workflow. The pilot is disabled by default. See [competition requirements](COMPETITION_AI_REQUIREMENTS.md) and [local verification](TEST_REPORT.md).

### Enable local Ollama reranking

Use the installed `bge-m3:latest` model. For a native Windows worker, set the following in `backend/.env` or in its environment.

```env
EMBEDDING_PROVIDER=ollama
EMBEDDING_ENDPOINT=http://localhost:11434/api/embed
EMBEDDING_MODEL=bge-m3:latest
EMBEDDING_DIMENSIONS=1024
EMBEDDING_TIMEOUT_SECONDS=15
```

The worker embeds only authorized synthetic passages that pass lexical retrieval. It batches UTF-8 text, checks the returned dimensions, and uses lexical ordering if Ollama is unavailable or its output fails validation. Passage vectors stay in a bounded process-memory cache for up to ten minutes. Source eligibility is checked when using cached vectors, and the model digest and source version identify cache entries.

From the repository root, a Windows developer can opt in to the live checks with a running Ollama instance on the documented localhost endpoint.

```powershell
$env:RUN_OLLAMA_LIVE_TESTS = "1"
.\backend\.venv\Scripts\python.exe -B -m pytest -q -s backend/tests/test_ollama_embeddings.py
```

For a future container or Huawei Cloud deployment, configure the endpoint from the worker's network. Use a privately reachable embedding service and configure the cloud chat endpoint separately.

### Enable GLM evidence verification for synthetic review

Set `AI_REVIEW_VERIFY_LLM=true` for the app and worker along with the synthetic pilot settings above. Configure the worker with your local BigModel API credentials and `LLM_MODEL=glm-4.7-flash`. New synthetic submissions are evaluated against authorized passages. Reviewers see the citations and verdict, including conflicting evidence, unresolved offering scope, insufficient evidence, or verification unavailable. Human reviewers continue to make publication decisions.

With the BigModel credentials in your local environment or ignored `backend/.env`, this opt-in command exercises one synthetic job with at most one request to GLM. It uses a disposable SQLite database.

```powershell
.\backend\.venv\Scripts\python.exe -B scripts/run_ai3_glm_smoke.py
```

### AI-4 decision policy

The default `AI_REVIEW_ACTION_MODE=recommend` records a recommendation in the reviewer report. Existing publication and evidence-request actions remain available. Run the synthetic pilot against a disposable seeded database with the app and worker set to `AI_REVIEW_ACTION_MODE=synthetic`, `AI_REVIEW_SHADOW=true`, and `AI_REVIEW_VERIFY_LLM=true` to exercise automatic decisions with an approved primary model profile. The pilot requires a trusted synthetic marker and current publication authorization.

Automatic publication requires one in-scope factual claim covering the full submission and current support from two reviewed independent origins. Previously published or withdrawn material, cold starts, advice-only records, conflicting accounts, and incomplete reports go to staff. The worker may ask for evidence once per review cycle. A reply requeues the experience, and an unresolved gap goes to staff. A same-scope conflict requires an administrator to record its resolution before publication.

The publication records its supporting source versions and permission proofs. If fewer than two qualifying origins remain, the experience leaves public search, scoring and AI evidence immediately and returns to the review queue. Staff reopen public use through manual review.

### AI-4.2 multi-claim synthetic pilot

Set `AI_REVIEW_MIXED=true` on the seeded development or test app and worker alongside `AI_REVIEW_SHADOW=true` and `AI_REVIEW_VERIFY_LLM=true`. With the mixed flag off, new jobs use the existing single-claim policy. The default action mode records recommendations. Explicit `AI_REVIEW_ACTION_MODE=synthetic` also requires an approved primary model profile before executing publications or evidence requests for trusted synthetic fixtures with current publication authorization. GLM-4.7-Flash and optional Ollama BGE-M3 retain separate configuration and lexical fallback.

The mixed worker preserves the full original. Each factual claim needs two verified independent origins for its scope. Explicit personal experiences and actionable advice can qualify after content checks. A contradiction, credible duplicate, material shared-origin concern or incomplete check holds the whole submission for reviewers. The contributor sees original excerpts, specific evidence requests and links to currently public sources. Reviewers can inspect authorized passages.

Seeded database startup adds four tables for checkpoints and claim-level publication dependencies. Existing job policies and publication records remain readable. The worker limits each submission to 24 claims and four factual batches of up to 18 passages each, with a final content and similarity check. Job progress resumes after a failed batch. Source permission or version changes trigger claim-level revalidation and can suspend the whole publication.

The opt-in GLM check uses one disposable synthetic case and permits up to three cloud calls. It uses the existing local GLM configuration. See [TEST_REPORT.md](TEST_REPORT.md) for the latest outcome.

```powershell
.\backend\.venv\Scripts\python.exe -B scripts/run_ai42_glm_smoke.py
```

### LLM routing for the synthetic pilot

BigModel GLM-4.7-Flash is the default primary model when BigModel chat is configured. The previous `LLM_*` and `AI_*` endpoint, key, model and timeout variables remain usable. Set `LLM_PRIMARY_*` overrides and independent `LLM_SECONDARY_*` values to configure two profiles. The secondary is unset by default. `AI_REVIEW_VERIFY_GLM` remains an alias for `AI_REVIEW_VERIFY_LLM`. Start the app before the worker to initialize the two shared admission tables.

| Settings | Behavior |
|---|---|
| `LLM_PRIMARY_{ID,ADAPTER,BASE_URL,API_KEY,MODEL,REVISION,TIMEOUT_SECONDS,QUOTA_GROUP,PRICES}` and the matching `LLM_SECONDARY_*` values | Configure independent provider details. Use `bigmodel`, `openai`, `dashscope` or `ollama`. The `dashscope` adapter disables thinking for supported Qwen4 models during structured review. Local Ollama chat uses a loopback OpenAI-compatible endpoint. BGE-M3 keeps its own `EMBEDDING_*` settings. |
| `LLM_MAX_CONCURRENCY`, `LLM_REQUESTS_PER_MINUTE`, `LLM_BREAKER_SECONDS` | Default to 2 in-flight requests, 30 requests per minute per quota group, and 90 seconds model cooldown. Use the same quota group for profiles sharing an account quota. App and worker share the database counters. |
| `LLM_STAGE_SECONDS`, `LLM_REVIEW_MAX_REQUESTS`, `LLM_REVIEW_FALLBACK` | Default to 20 seconds, 12 reserved attempts per review across restarts, and fallback enabled for eligible synthetic review stages when a secondary is configured. Draft extraction and Q&A retain primary-only routing and their existing local fallbacks. |
| `LLM_DAILY_COST_MICRO_CNY`, `LLM_REVIEW_COST_MICRO_CNY`, `LLM_*_PRICES` | Zero disables a ceiling. The daily ceiling uses UTC. Prices are a comma-separated pair of input and output micro-CNY per million tokens. A paid secondary requires explicit prices and both ceilings. When using ceilings, configure prices for each profile you want eligible, with `0,0` for a confirmed zero-cost endpoint. Usage is reserved using a conservative estimate and reconciled against provider-reported tokens. Missing usage retains the reservation. |
| `LLM_REVIEW_APPROVED_PRIMARY` | Leave blank until the exact primary version passes evaluation and receives approval. The value is the primary identity shown in the reviewer stage provenance for that configuration. An explicitly configured revision and matching reported model are required. A secondary result, a mixed run or a legacy checkpoint without provenance stays advisory in this rollout. |

An overload or transient failure can move an eligible stage to the secondary within the original stage deadline. Database queue retries back off and respect provider retry guidance. A secondary cannot bypass an invalid schema, incomplete coverage, contradiction, or risk hold. The worker rechecks authorization before each attempt and on checkpoint and report writes. If required verification remains unavailable, the submission stays pending for staff.

The same capped smoke fixture can evaluate each configured profile independently using `--profile primary` or `--profile secondary`. Each run allows at most three requests and uses a disposable synthetic database in recommendation mode. A successful smoke checks integration. Publication approval also requires a separate pinned-model review of exact spans, citations, semantic verdicts, risk cases and unsafe approval rate.

#### Prepare a free-quota Qwen secondary

Edit the ignored `backend/.env` locally. Update existing settings in place and keep the primary GLM settings. Use the OpenAI-compatible base URL from the Model Studio workspace and region that granted the quota. Enter the matching key in the local file.

```dotenv
LLM_SECONDARY_ID=qwen
LLM_SECONDARY_ADAPTER=dashscope
LLM_SECONDARY_BASE_URL=<quota workspace OpenAI-compatible base URL>
LLM_SECONDARY_API_KEY=<enter locally>
LLM_SECONDARY_MODEL=qwen4-35b-a3b
LLM_SECONDARY_PRICES=0,0
LLM_REVIEW_FALLBACK=false
AI_REVIEW_ACTION_MODE=recommend
```

Keep **免费额度用完即停** active for this model and check the remaining quota before running the smoke. The `0,0` estimate does not change Alibaba Cloud billing. [Alibaba Cloud free-quota controls](https://help.aliyun.com/zh/model-studio/new-free-quota)

```powershell
.\backend\.venv\Scripts\python.exe -B scripts/run_ai42_glm_smoke.py --profile secondary
```

This command isolates the secondary in a disposable synthetic database, uses recommendation mode, and caps the run at three requests. Setting `LLM_REVIEW_FALLBACK=false` keeps the ordinary worker from using the secondary during setup.

### AI-5 reviewer credibility pilot

Set `AI_REVIEW_CREDIBILITY=true` on a seeded development or test app with a synthetic shadow review. In the reviewer queue, open **查看 AI 核查进度** and **查看可信度候选**. The panel shows the original factual spans, applicable support and opposition, and hints for S/T/D. Confirm each fact with a private written basis. Possible shared origins require manual review. If the report's submission, course or evidence versions change, the panel withholds its stale candidate.

The lowest material factual A band drives the candidate. A confirmed material conflict uses A = 20. Personal experience and non-factual advice need no factual witnesses. An eligible existing source supplies S/T/D for the optional candidate total using `C = 0.40A + 0.25S + 0.20T + 0.15D`. The panel shows the existing live score separately. The pilot stores confirmations in one additive table. Staff read and confirm existing synthetic evidence without making new provider calls. No approval, ranking or historical replay is produced by this workflow.

### AI-6.1 course verification pilot

Set `AI_COURSE_REVIEW=true` in a seeded development or test environment and use a server-marked synthetic course application. Open the existing staff course queue. An administrator can record an official excerpt, verification basis and authorization reference. Staff can run verification, inspect the report, and copy a targeted return reason into the existing decision form. Reviewer access follows the existing pending-review and pending-administrator queues. Contributors continue to see their existing status and decision notes.

A valid report can be linked to the existing manual confirmation. Conflicting or stale reports require an explicit acknowledgment and reason if an administrator chooses a separate manual exception. Evidence revocation makes the report stale. The recommendation-only configuration keeps catalog writes manual. The pilot makes no web fetches and excludes private application notes and URLs from provider input. The local acceptance used mocked LLM and embedding responses. See [TEST_REPORT.md](TEST_REPORT.md).

### AI-6.2 controlled synthetic course approval

For a disposable seeded development or test database with mocked providers, set `AI_COURSE_REVIEW=true` and `AI_COURSE_AUTO_EXECUTION=true`. Execution defaults to false and requires a server-marked synthetic application. In the initial review queue, run verification after an administrator registers independently verified official evidence. A current report that establishes the institution, name and code and clears the duplicate checks adds the course and displays an execution receipt. A deterministic missing item can return the application with a specific note. Staff handle repeated gaps, conflicts, possible duplicates and unavailable verification.

Open **课程管理** in the administrator view to inspect official evidence for a synthetic admission. Revoking its last supporting record suspends that course. Register fresh, independently verified and authorized evidence there, then explicitly enable the existing course to restore the same ID. Startup adds the admission table. Keep both pilot flags disabled for ordinary use. See [TEST_REPORT.md](TEST_REPORT.md).

### AI-7.1 structured citation feedback

On a citation card, choose **报告引用问题**. When the answer is yours, the report is linked to that exact citation in either the live result or **历史问答**. From a guest answer, sign in to submit a source-level report. The feedback form preserves the reason and description separately from verified context. Reviewers keep using the existing feedback queue, supplements and resolution history.

If a cited source changes or loses authorization, an existing citation reference can still be submitted as metadata-only feedback. The case shows that the citation is unavailable. Masked saved answers keep their citation cards hidden. Deleting the answer detaches its citations while keeping the feedback case. Older saved citations may have an unknown source version. AI-7.1 makes no AI-provider calls for feedback. AI-7.2 is described below. AI-7.3 synthetic governance is described below. See [TEST_REPORT.md](TEST_REPORT.md).

### AI-7.2 synthetic feedback revalidation

For a disposable seeded development or test installation, set `AI_FEEDBACK_REVIEW=true` and use a trusted fixture with `Feedback.demo_review` set by the server. An administrator or reviewer opens **反馈与纠错** and chooses **运行复核**. The report shows applicable evidence and can fill a suggested supplement reason. The reviewer must submit that request through the existing form. A reply lets staff review the new context.

The pilot works with eligible synthetic course evidence and loopback providers. Use the mocked tests to exercise routing and BGE-M3 without cloud quota. Cloud profiles for existing features stay configured separately from this pilot. Legacy or unavailable citations produce a hold. See [TEST_REPORT.md](TEST_REPORT.md).

### AI-8 synthetic AI-first workflow

On a seeded development/test database, set `AI_WORKFLOW_ORCHESTRATION=true` alongside the existing review and execution flags for the domains you want to exercise. Start the app first so startup creates the additive task and appeal tables, then run the existing `python -m app.ai_review_worker` command from `backend`. The same worker processes existing experience reviews and eligible course and structured feedback tasks. The master flag defaults to false. Use synthetic fixtures and loopback mocks for the demo.

Eligible course submissions wait for authorized official evidence. Structured citation reports and accepted replies enter the worker automatically. The Feedback screen includes the owner's decision-linked appeals. Administrators handle exceptions and record written appeal outcomes in the existing administration screen. Verify the separate publication or activation status on the underlying record. See [TEST_REPORT.md](TEST_REPORT.md).

### AI-7.3 controlled synthetic feedback governance

For seeded development or test fixtures, set `AI_FEEDBACK_REVIEW=true` and `AI_FEEDBACK_AUTO_GOVERNANCE=true`. The case needs the server-only synthetic marker. Run the existing staff review. An eligible report issues one request during the current feedback cycle. The reporter replies in **反馈与纠错**, then staff can verify the requeued case. The review panel shows the execution receipt and masks stale findings.

Suspension is limited to linked synthetic publications whose existing backend dependency check fails. Experience text and history are preserved. An administrator must record a basis when approving restoration. Both flags default to false. See [TEST_REPORT.md](TEST_REPORT.md).

## AI 问答的适用范围

课程事实的适用范围不明确时，在当前表单选择学校、课程或学期后继续。已核查的一般建议可以作为范围明确的复习参考，不能证明特定学期的安排。低于 60 分、无法核实适用范围或用于考察旧资料是否仍有效的内容出现在「补充参考」。仅有补充资料时，页面显示「证据不足」并说明限制。已审核的冲突来源按适用范围并列查看。

可在本地演示中输入「2024秋的线性代数经验现在还适用吗？」并查看 M4 的适用性提示。登录后从「历史问答」可核对原答引用类型及评分。若原引用失效，原答和评分详情按既有规则隐藏。

## 5. 首期功能路线

### 已进入当前原型（P0 代码路径）

- 按课程、学期、关键词检索，过滤未发布、下架和许可失效内容。
- 提交并先保存原文，再尝试 AI 结构化抽取；缺失字段使用“未提及”。
- 贡献者编辑抽取字段并确认后送审。
- 审核员通过、退回、拒绝和下架；禁止审核本人提交的经验。
- 外部来源登记、许可状态与转载归并；仅链接内容不进入 RAG、不计分；管理员可登记外链待核验/有效/失效状态，标记失效后不再进入公开搜索、评分与 RAG。外链有效性是人工核验，不是自动网络探测。
- RAG 问答保存回答与 `EvidenceLink` 关联；无证据时明确提示不足。
- A/S/T/D 可复算评分、M1–M4 参考样例与“最可信参考”门槛。
- 基础审核日志、角色 API 校验、下架后查询过滤、管理与交付检查界面。

### P1 / P2 分阶段模块

- P1 反馈与纠错：审核员先在审核工作台或来源管理中完成对应变更，再为课程经验或来源反馈选择该条操作记录，以“已更新”或“下架”结案。提交者可查看处理结果和时间。
- P1 完整操作日志：角色/评分配置变更日志已有基础实现；还需按正式部署要求强化日志访问审计与保留策略。
- P1 近似重复与过期复核：仅生成候选并提醒人工复核；不会自动合并、删除或覆盖内容。
- P2 反馈统计：仅输出聚合数量，不包含个人排名或个人敏感信息；复杂分析与可视化仍需后续扩展。

## 6. 评分规则

默认权重来自需求文档 V1.0：

`C = 0.40 × A + 0.25 × S + 0.20 × T + 0.15 × D`

站内投稿可以填实际经历日期（精确到日），也可以留空。日期校验及评分日采用 UTC。审核通过后才发布该日期。站内经历日期未知时 T=30，旧稿创建时间不会被用于时效评分。外部来源缺少经历日期时仍可采用发布日期。评分表、详情和引用显示 T 的日期依据。

S 的外部链接定位分在人工核验链接后计入。作者或机构、具体情境及可操作细节须分别核查并填写依据。旧版缺少依据的勾选项待复核。评分表、来源详情及问答仅展示分项得分及状态，审核依据仅供授权人员查看。

已有本地数据库在后端启动时会增加可空的复算字段。登录用户的新问答保存当时规则、评分日、分项与同组排序所需的计算数据。**历史问答**在引用仍可用时显示原分、规则、日期及可复算的排名和标签。无法复算的旧记录保留已保存的分数，并显示「历史复算资料不足」。任一引用资格变更或资料失效后，原回答、引用及评分详情统一隐藏，仅提示重新提问。永久删除会清除该回答的引用和复算数据。

管理员在 **管理与交付 → 可信度评分权重** 查看当前或历史规则。四项权重须为 0 至 1 的有限数值，合计为 1.0，容差为 0.0001。确认保存后启用新版本，旧版本可查。若保存期间其他管理员已启用新版本，请重新加载规则后核对并确认。

默认样例（评分日固定为 2026-10-14）：

| 样例 | A | S | T | D | C | 处理 |
|---|---:|---:|---:|---:|---:|---|
| M1 | 80 | 100 | 100 | 70 | 87.5 | 较高；满足条件时为最可信参考 |
| M2 | 80 | 100 | 60 | 80 | 81.0 | 较高；时间较早，未注明经历学期 |
| M3 | — | — | — | — | 不计分 | 转载归并至 M2，不重复计分 |
| M4 | 50 | 100 | 30 | 40 | 57.0 | 较低，仅作补充 |

评分表示证据质量。通过审核的同一学校、课程、具体主张及适用范围内，每个独立出处只计一次。具体课程事实按学期核查。一般建议经人工确认后，可在同一课程内跨学期作为佐证。出处、许可和范围符合要求但独立性未核实时，单条来源按 A=50 计分，不增加其他来源的佐证数。同范围已标记的实质性冲突按 A=20 处理。

同组按总分、已核实的独立来源数、有效日期（精确到日）及 S 分依次降序排列。四项均相同则并列。标注“最可信参考”需至少两个核实的独立来源，且同组最高位的候选需达到 60 分并符合日期、出处、来源类型及许可要求。并列时每个符合条件的独立出处至多标注一次。最高位没有符合条件的来源时，评分表显示原因。有未解决的实质性冲突时不标注；同组分数均低于 60 时提示证据不足。

在 **审核工作台** 可核查投稿主张及出处，并查找候选来源。管理员也可以在 **来源管理** 为外部来源登记或补核主张和独立性。候选来自已有元数据，需要人工确认。后端首次启动会添加核查记录字段，原知识库和历史问答 ID 保留。

## 7. 测试

在 `backend` 目录执行：

```bash
pip install -r requirements.txt
pytest -q
```

测试使用独立测试数据库，不会用演示记录以外的资料冒充真实数据。测试覆盖健康检查、M1–M4 评分复算、权限过滤、仅链接来源隔离、证据不足、提交—确认—审核—发布闭环、角色权限和许可撤销后同步过滤。它们是自动化回归测试，不替代完整的 AT-01 至 AT-18、浏览器兼容性、30 题人工评估集或云端验收。

可使用 `data/ai_evaluation_set.json` 的 30 题在独立合成数据库中运行问答评估。从项目根目录执行以下 PowerShell 命令。

```powershell
.\backend\.venv\Scripts\python.exe scripts/run_ai_evaluation.py --output "$env:TEMP\campus-ai-offline.md"
.\backend\.venv\Scripts\python.exe scripts/run_ai_evaluation.py --live --output "$env:TEMP\campus-ai-bigmodel.md"
```

默认运行离线证据模板。实时运行使用本机 `backend/.env` 的 BigModel 标准 API 配置，模型请求之间默认间隔 5 秒。报告记录 HTTP 失败、模型筛选模式、回退和每题引用。两名组员需分别核对每条引用是否支持问题的回答，再汇总引用支持率。

## 8. Docker 本地运行

在项目根目录：

```bash
cp .env.example .env
docker compose up --build
```

打开 <http://localhost:8000>。正式上线前把 `APP_ENV` 设置为 `production`、`SEED_DEMO_DATA=false`、设置强密钥并执行部署与安全核查。首次生产环境通过 `scripts/create_admin.py --super-admin` 创建超级管理员。已有的普通管理员账号保留其角色，部署人员可用同一命令创建一个新的超级管理员。使用 Docker Compose 时，先确认 `APP_ENV=production`、`SEED_DEMO_DATA=false`、强随机 `SECRET_KEY` 与数据库卷配置，再执行 `docker compose exec campus-memory python /app/scripts/create_admin.py --super-admin`。该脚本会交互式读取强密码。省略 `--super-admin` 可建立普通管理员，网页中的角色编辑只能授予普通管理员权限。

在「管理与交付 → 用户角色」选择「新建账号」，然后将一次性设置链接交给对应用户。已启用且待设置密码的账号可重新生成链接，旧链接随即失效。链接有效期为 24 小时，用户自行设置密码后即可登录。已启用且已设置密码的账号可以通过同一列表的「重置密码」生成一次性链接。用户保存新密码后，原会话失效。

## 9. 许可与第三方依赖说明

项目自己的代码目前尚未指定对外开源许可证，因此不要把该仓库视为已授权公开再分发的成品。`backend/requirements.txt` 固定本次测试使用的直接 Python 依赖版本；`THIRD_PARTY_NOTICES.md` 记录直接依赖的上游许可证。正式分发前仍需核查完整传递依赖并生成最终 SBOM/声明，同时由团队确定项目代码许可证。当前仓库不包含获准的真实外部回答正文；示例链接使用 `example.org` 占位符。

## 10. 华为云 / CodeArts 交付注意

本地原型并不代表已经完成华为云部署。正式交付仍需根据赛事账号和配额确认 CodeArts 开发流程、云端数据库（如 RDS）、可选缓存（Redis）、模型服务、在线 Demo、依赖/部署/使用说明、许可证及无密钥源码。请保存实际构建与部署记录，不在报告中声称未发生的部署或测试已经完成。

**实现与方案说明：** 当前原型使用独立静态 HTML/CSS/JavaScript 前端，而非方案 PPT 中建议的 Vue 3 + Vite；后端仍是 FastAPI。这样先免去 Node 构建步骤，便于快速运行与验收核心流程，但这是一个有意的原型简化，不应在汇报中说已经完成 Vue 版。如果教师要求严格按 Vue 技术栈交付，下一阶段需迁移前端并重新运行兼容性与端到端测试。

## 11. 目录

```text
campus_memory_ai/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI routes / auth / lifecycle
│   │   ├── models.py               # SQLAlchemy data model
│   │   ├── security.py             # PBKDF2 password hashes + signed token
│   │   ├── seed.py                 # clearly marked demo records
│   │   ├── services/
│   │   │   ├── ai.py               # extraction / grounded answer fallback
│   │   │   ├── embeddings.py        # optional semantic retrieval adapter
│   │   │   ├── retrieval.py         # public filtering / retrieval
│   │   │   └── scoring.py           # A/S/T/D + rules version
│   │   └── static/                 # responsive browser interface
│   ├── tests/                      # acceptance-oriented regression tests
│   ├── requirements.txt
│   └── .env.example
├── data/ai_evaluation_set.json
├── scripts/create_admin.py
├── run_local.bat                 # Windows 快捷启动
├── run_local.sh                  # macOS/Linux 快捷启动
├── Dockerfile
├── docker-compose.yml
├── REQUIREMENTS_TRACEABILITY.md
├── IMPLEMENTATION_STATUS.md
├── TEST_REPORT.md
├── THIRD_PARTY_NOTICES.md
├── CODEARTS_HANDOFF.md
└── README.md
```


## 课程申请与管理

- 「我的课程申请」显示送审、审核和确认处理时间，以及关联课程的当前启停状态。本人可展开已提交的验证材料并查看处理意见。内部核实依据由审核人员或管理员查看。
- 停用课程时保留已批准的申请和对应课程编号。恢复启用后，只有仍符合发布和许可条件的资料恢复公开。

- 送审前可用「查找匹配课程」核对相同学校及课程编号，或缺少编号的同校同名课程。查找不保存申请。可在结果中选择已启用的课程；如确为不同的同名课程，请核实课程编号。已有在途申请时会提示等待处理。
- 管理员可在例外情况下直接核实并确认他人的待审核申请，须填写核实依据及原因。关联现有目录时从匹配项中明确选择课程。结果和依据会写入审计记录。

- 新建、修改和提交课程申请需要贡献者角色。兼任审核员或管理员时仍可申请，本人申请须由他人处理。已有申请历史按原权限和归属读取。
- 「我已核对，提交审核」发送 `confirm: true`，发布授权仍需单独确认。直接调用送审接口时也须明确提供这两项。送审请求省略某个已保存字段时，该字段保留原值。

- 贡献者在**提交经验**点击“找不到课程？申请新增课程”，可保存草稿或提交。进入**我的记录 → 我的课程申请**查看进度，收到退回意见后可修改并重新送审。
- 审核员在**审核工作台 → 课程申请审核**查看验证材料和申请信息。核实通过后，管理员在**管理与交付 → 课程管理 → 待确认课程申请**确认启用。管理人员不能处理自己的申请。
- 管理员在**课程管理 → 正式课程目录**查询、直接登记、修改及启停课程。停用课程退出公开入口，保留课程编号及历史关联。恢复时按资料当前发布状态和许可决定是否重新公开。
- 课程依据支持文字说明和可选 HTTP(S) 链接。暂停期间仍可查看授权的私人历史。课程和申请的操作可在管理员审计页面按对象类型和 ID 查询。
