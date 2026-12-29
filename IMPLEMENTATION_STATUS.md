# 实现状态与交付边界

基线：`校园集体记忆 AI 传承助手——项目需求规格说明书 V1.2`（2026-12-07）
更新时间：2026-12-11

## V1.2 progress

Phase 1A implements reviewed exact occurrence dates, a T=30 unknown-date policy for internal experiences, and an explanation shared by live scoring, search detail and answer citations. Revisions follow the existing re-review flow. Live scores for older published experiences without a reviewed occurrence date can decrease, while saved answer scores retain their recorded values. Migration runs at startup without filling unknown dates from submission timestamps. The other credibility scoring inputs and rule replay remain open.

The first Phase 1B group adds reviewer-confirmed claim scope and independent-source review. Matching locators, repeated contributors and exact excerpt copies collapse to a single origin. Clearly scoped legacy records remain eligible for a single-source score until reviewed. The next Phase 1B group added private item-level S/D review, verified-link locator points and public-safe breakdowns for new answer snapshots. The credibility ranking group adds scoped comparisons, calendar-day ties and a verified evidence gate for the top badge. Local backend and Chrome verification passed.

The final Phase 1B group adds exact version lookup, confirmed and atomic rule activation, and reproducible historical score/rank for new owner answers. D-05 option A keeps unavailable answers and score details hidden. Legacy saved values remain available where sources qualify. Tests passed locally on SQLite and in targeted Chrome flows. The full P0/P1/P2 acceptance ledger and external verification remain open.

Phase 2 implements D-02 options 1A and 2A. Model extraction is validated against complete original sentences. Q&A asks for clarification when scope affects evidence use. Only authorized relevant excerpts can become primary answers, and supplemental evidence stays explicitly labeled even in saved history. The 30-case offline run recorded 24 automatic matches, no differences, and six pending human judgments. Live-provider and human quality acceptance remain open.

The first Phase 3 slice enforces contributor-only course application writes and explicit boolean confirmation before experience review. Legacy owner history and fields omitted from a review submission remain available. Backend regression and targeted Chrome checks passed. D-03 options 1A and 2A are implemented. Read-only duplicate guidance, same-school identity checks and logged direct confirmation are verified locally. Broader catalog and experience lifecycle acceptance remains open.

Phase 3 local lifecycle acceptance covers owner application and experience histories, catalog changes, private review evidence, provider exclusions and concurrent withdrawal. Broader device and production acceptance and the unresolved retention and identity migration rules are tracked separately. Phase 4.1 source disclosure and invalidation passed local acceptance. Competition AI-1 and AI-2 provide private synthetic shadow reports with structured original-text claims and authorized, scope-labeled evidence candidates. Optional Ollama BGE-M3 reranking passed live local tests with synthetic Chinese data. The regular V1.2 publication workflow remains active. AI-3 adds citation-checked GLM judgments for eligible synthetic reports. AI-4 adds deterministic recommendations and opt-in synthetic publication, supplementation and suspension. See the [competition addendum](COMPETITION_AI_REQUIREMENTS.md) for the policy and real-data rollout gate.

The checkout also contains course application and catalog management, persistent maintenance reviews, private answer history, and answer voting and knowledge-gap counts. Their remaining gaps are recorded in [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md).

Current verification is in [TEST_REPORT.md](TEST_REPORT.md). The original prototype results below are historical evidence.

## 当前交付

- FastAPI + SQLAlchemy + SQLite 本地 Web 原型。
- 课程检索、经验原文保存与结构化字段、贡献者确认、人工审核与发布/退回/拒绝/下架。
- 跨校资料隔离（需求 V1.0 第6.2节）：选定课程时搜索、AI问答、可信度三入口核对 SourceRecord.school 与 Course.school，不匹配或来源 school 为空者排除；课程 school 为空时保守放行；评分分组键已含 school，外校来源不增加本校独立佐证数。
- 后端角色鉴权；不允许审核自己的提交；基础审核与操作留痕。
- 已有回答/来源登记、用途权限标注、转载归并、人工外链状态记录；仅可展示链接不进入 RAG 和评分。
- 基于获准的已发布证据进行问答，答案绑定可定位来源；无证据时提示不足。
- A/S/T/D 评分、版本记录、M1–M4 V1.0 样例与最可信参考限制。
- 隐私初筛、匿名署名默认、原始提交快照保留；检测到邮箱/常见手机号时阻止发布。
- P1 反馈记录、完整操作日志基础路径、近似重复/过期候选提示；P2 匿名聚合指标基础接口。
- 30题AI评估集模板；合成演示数据库覆盖至少3门课程、多个学期和30余条获准演示记录，另有未发布负例。
- 本地启动脚本、Dockerfile/Compose、管理员创建脚本、README和需求追踪表。

## 历史原型验证结果

- `pytest -q backend/tests`：**25 passed in 6.35s**（本机 Windows PowerShell，2026-10-28；原 22 + 跨校隔离 2 + 空学校边界 1）。注：CodeArts 沙箱因网络限制（127.0.0.1 被拦截，TestClient socketpair 失败）输出 25 errors，属环境限制非代码缺陷；该结果为当时的本机测试证据。
- `python -m compileall -q backend/app scripts`：通过。
- `node --check backend/app/static/app.js`：通过。
- API smoke check：主页、JS、CSS、health、演示账号、课程列表和可信度API均返回 HTTP 200；确认M1=87.5、M2=81.0、M4=57.0，M3不计分。
- 生产模式 smoke check：在强密钥和 `SEED_DEMO_DATA=false` 下启动；无演示账号、无预置演示数据。
- 新增 P1/P2 回归：反馈有 ID、处理记录不直接改写知识库；近似重复/过期仅提示不自动修改；操作日志仅管理员可读；P2统计仅返回聚合字段。

## 尚未完成/不能声称已通过

1. 华为云 CodeArts 的真实开发记录、RDS/模型服务配额、在线部署与在线 Demo。当前容器没有 Docker 可执行程序，未验证 Docker 镜像构建。
2. 全量 Chrome/Edge 与实际移动浏览器人工兼容性验收仍待完成。桌面及移动模拟的本轮验证范围见测试报告。
3. 30题 AI 评估集尚未与最终选定的真实模型运行并双人复核。未配置模型时系统会使用规则抽取、关键词检索与证据模板回退。
4. 真实外部来源需团队逐条核验作者、权限、出处和链接；目前所有种子内容是合成演示数据，`example.org` 是占位链接。
5. 性能目标（非AI查询95%在3秒内）尚未压测。
6. 团队尚未决定最终项目代码许可证；发布前需补齐许可证选择与第三方依赖声明。
7. 本轮已验证同组排序、并列及来源失效后的刷新；仅 M1 时为 75.5 分且不标注“最可信参考”。历史评分及排序复算和未知规则版本校验已完成本地验证。旧问答可能缺少复算输入。
8. 方案PPT建议的前端技术栈是 Vue 3 + Vite；当前首个可运行原型用静态 HTML/CSS/JavaScript 降低启动门槛，后端为 FastAPI。需求文档未强制前端框架，但若团队决定严格遵循 PPT 的技术栈，需要将前端迁移 Vue 并再次验收。

## 安全提醒

演示密码仅供本地开发。不要将 `.env`、数据库、真实学生个人信息、模型密钥或未授权来源上传到公共仓库。部署前须配置强随机密钥、关闭种子数据、设置 HTTPS、建立独立管理员并完成部署审查。
