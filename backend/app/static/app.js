const API = "/api";
const $ = (id) => document.getElementById(id);
const state = { token: localStorage.getItem("campus_token") || "", user: null, page: "overview", courses: [], demoMode: false, draft: null, editing: false, dismissDemo: false, feedbackDraft: null, reviewQueue: "pending_review", qaSearchScope: null };
const titles = {
  overview: ["项目概览", "从课程经验入库到引用式问答，先跑通可验证的知识闭环。"],
  search: ["经验检索", "按课程、学期和关键词查找已发布且允许公开的经验与资料。"],
  qa: ["AI 问答", "仅检索已审核、许可有效的证据；每个来源都可以打开或追溯。"],
  submit: ["提交课程经验", "保存原始表达，再由 AI 整理成草稿；只有你确认后才会进入审核。"],
  mine: ["我的记录", "查看自己的提交、历史问答、反馈和申诉。"],
  review: ["审核工作台", "审核员核查内容、隐私、来源和具体主张，再决定是否公开。"],
  sources: ["来源管理", "登记公开回答和资料的出处、适用范围、使用许可与转载关系。"],
  scoring: ["可信度评分", "解释 A/S/T/D 分项与排序；参考分表示证据质量，不是事实为真的概率。"],
  feedback: ["反馈与纠错", "反馈待审核，不会直接改写知识库。反馈处理属于 P1。"],
  admin: ["管理与交付", "维护账号角色、规则版本、日志和交付前核查项。"]
};
const roleLabels = { reader: "查询者", contributor: "贡献者", reviewer: "审核员", admin: "管理员", super_admin: "超级管理员" };
const statusLabels = { draft: "草稿", pending_review: "待审核", returned: "退回修改", rejected: "已拒绝", published: "已发布", withdrawn: "已下架", pending: "待确认", active: "有效", maintained: "维持原样", updated: "已更正", disputed: "存在争议", needs_more_evidence: "需要补证" };
const permissionLabels = { link_only: "仅可展示链接", abstract_allowed: "允许摘要用于生成", full_text_allowed: "允许全文用于生成", pending: "待确认", prohibited: "禁止使用" };
const feedbackCategoryLabels = { outdated: "资料过时", incorrect: "内容错误", irrelevant_citation: "引用不相关", privacy: "隐私问题", other: "其他" };
const feedbackTargetLabels = { experience: "课程经验", answer: "AI回答", source: "来源" };
const linkStatusLabels = { unchecked: "链接待核验", verified: "链接已核验", invalid: "链接失效", demo_placeholder: "演示占位链接", not_applicable: "内部记录" };

function esc(v) { return String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c])); }
function prettyDate(s) { if (!s) return "日期未注明"; const d = new Date(s); return Number.isNaN(d.getTime()) ? esc(s) : d.toLocaleDateString("zh-CN", {year:"numeric",month:"2-digit",day:"2-digit"}); }
function roleHas(...roles) {
  const assigned = state.user?.roles || [];
  return roles.some(role => assigned.includes(role) || (role === "admin" && assigned.includes("super_admin")));
}
function roleText() { return state.user ? (state.user.roles || []).map(r => roleLabels[r] || r).join(" / ") : "访客"; }
function tag(text, cls="gray") { return `<span class="tag ${cls}">${esc(text)}</span>`; }
function scoreClass(grade) { return grade === "较高" ? "" : grade === "中等" ? "medium" : grade === "较低" ? "low" : "none"; }
function scorePill(score, grade) { return score == null ? `<span class="score-pill none">${esc(grade || "不计分")}</span>` : `<span class="score-pill ${scoreClass(grade)}">${Number(score).toFixed(1)} · ${esc(grade)}</span>`; }
function toast(message, error=false) { const t = $("toast"); t.textContent = message; t.style.background = error ? "#962f24" : "#111214"; t.classList.add("show"); window.clearTimeout(toast.timer); toast.timer = window.setTimeout(() => t.classList.remove("show"), 3400); }
let authGeneration = 0;
async function api(path, options={}) {
  const generation = authGeneration;
  const requestingToken = state.token;
  const publicAuthAction = ["/auth/login", "/auth/setup-password", "/auth/reset-password"].includes(path);
  const headers = { ...(options.headers || {}) };
  if (requestingToken && !publicAuthAction) headers.Authorization = `Bearer ${requestingToken}`;
  const rawBody = options.body instanceof FormData || options.body instanceof Blob;
  if (options.body && !rawBody) headers["Content-Type"] = "application/json";
  const method = String(options.method || "GET").toUpperCase();
  const url = API + path;
  window.dispatchEvent(new CustomEvent("campus:api-request", { detail: { phase: "start", path, method } }));
  let response;
  try {
    response = await window.fetch(url, {
      ...options,
      headers,
      cache: options.cache || "no-store",
      body: options.body && typeof options.body !== "string" && !rawBody ? JSON.stringify(options.body) : options.body
    });
  } catch (networkError) {
    if (generation !== authGeneration) throw new Error("会话已变更。");
    let healthOk = false;
    try {
      const healthResponse = await window.fetch(`${API}/health`, { cache: "no-store" });
      healthOk = healthResponse.ok;
    } catch (_) { /* Health probe intentionally has no UI side effects. */ }
    const message = healthOk
      ? `接口 ${url} 连接失败，但 /api/health 可以访问。请查看运行 Uvicorn 的终端，检查该接口的异常。`
      : `无法连接本地后端接口 ${url}。请确认 Uvicorn 仍在运行，然后在新标签打开 ${window.location.origin}/api/health 检查服务。`;
    throw new Error(message);
  } finally {
    window.dispatchEvent(new CustomEvent("campus:api-request", { detail: { phase: "end", path, method } }));
  }
  let data = {};
  try { data = await response.json(); } catch (_) { data = {}; }
  if (generation !== authGeneration) throw new Error("会话已变更。");
  if (!response.ok) {
    if (response.status === 401 && requestingToken && !publicAuthAction && path !== "/auth/logout") {
      signOut();
    }
    const error = new Error(typeof data.detail === "string" ? data.detail :
      data.message || `接口 ${url} 返回 HTTP ${response.status}`);
    error.status = response.status;
    error.field = response.headers.get("X-Validation-Field");
    throw error;
  }
  return data;
}
function setUser(user, token, persist = true) {
  const previousRoles = state.user?.roles?.join(",");
  if (state.user?.id !== user?.id || previousRoles !== user?.roles?.join(",") ||
      (token !== undefined && state.token !== token)) {
    ++authGeneration;
    ++renderSequence;
    clearExperienceDraftSession();
    state.feedbackDraft = null;
    state.reviewQueue = "pending_review";
    state.page = "overview";
    $("review-count").textContent = "—";
    const host = $("page-content");
    host.replaceWith(host.cloneNode(false));
    for (const dialog of document.querySelectorAll("dialog[open]:not(#login-dialog)")) dialog.close();
    if ($("detail-dialog").open) $("detail-dialog").close();
    $("detail-content").replaceChildren();
    if (state.feedbackDraft?.citation) state.feedbackDraft = null;
    state.qaSearchScope = null;
    $("qa-history-delete-dialog")?.remove();
    $("qa-history-dialog")?.remove();
    $("qa-result")?.replaceChildren();
    if ($("qa-question")) $("qa-question").value = "";
  }
  state.user = user || null;
  if (token !== undefined) {
    state.token = token || "";
    if (persist) {
      if (token) localStorage.setItem("campus_token", token); else localStorage.removeItem("campus_token");
    }
  }
  renderHeader();
}
function renderHeader() {
  const indicator = $("user-indicator");
  if (state.user) {
    const first = (state.user.display_name || state.user.username || "用").slice(0,1);
    indicator.innerHTML = `<div class="avatar">${esc(first)}</div><div><strong>${esc(state.user.display_name || state.user.username)}</strong><small>${esc(roleText())}</small></div>`;
    $("login-open").classList.add("hidden"); $("logout-button").classList.remove("hidden");
  } else {
    indicator.innerHTML = `<div class="avatar">访</div><div><strong>访客</strong><small>可浏览公开内容</small></div>`;
    $("login-open").classList.remove("hidden"); $("logout-button").classList.add("hidden");
  }
  document.querySelectorAll(".nav-item").forEach(btn => {
    const p = btn.dataset.view;
    const gated = (p === "submit" && !roleHas("contributor")) || (p === "mine" && !state.user);
    const reviewer = p === "review" && !roleHas("reviewer", "admin");
    const admin = p === "admin" && !roleHas("admin");
    btn.classList.toggle("nav-restricted", gated || reviewer || admin);
  });
}
function setPageTitle() {
  const [title] = titles[state.page] || titles.overview;
  $("page-crumb").textContent = title;
  document.querySelectorAll(".nav-item").forEach(btn => btn.classList.toggle("active", btn.dataset.view === state.page));
}
function pageHeading(eyebrow, title, description, action="") {
  return `<div class="page-heading"><div><div class="eyebrow">${esc(eyebrow)}</div><h1>${esc(title)}</h1><p>${esc(description)}</p></div>${action ? `<div class="heading-actions">${action}</div>` : ""}</div>`;
}
function cardHead(title, subtitle="", right="") { return `<div class="card-header"><div><h2 class="card-title">${esc(title)}</h2>${subtitle ? `<div class="card-subtitle">${esc(subtitle)}</div>` : ""}</div>${right}</div>`; }
function emptyState(title, detail, icon="⌕") { return `<div class="empty-state"><div class="empty-icon">${icon}</div><strong>${esc(title)}</strong><p>${esc(detail)}</p></div>`; }
function courseOptions(selected="") { return `<option value="">全部课程</option>` + state.courses.map(c => `<option value="${c.id}" ${String(selected)===String(c.id)?"selected":""}>${esc(c.name)} · ${esc(c.school)}</option>`).join(""); }
function statusTag(status) { const cls = status === "published" || status === "active" ? "green" : ["pending_review","pending","needs_more_evidence"].includes(status) ? "amber" : ["rejected","withdrawn","prohibited"].includes(status) ? "red" : status === "returned" ? "purple" : "gray"; return tag(statusLabels[status] || "状态未知", cls); }
function sourceTypeLabel(t) { return ({student_experience:"学生经验",external_answer:"外部公开回答",official_document:"官方资料",other:"其他来源"})[t] || t; }

let renderSequence = 0;
async function renderPage() {
  experienceComposeEvents.abort();
  const sequence = ++renderSequence;
  const page = state.page;
  setPageTitle();
  const host = $("page-content");
  host.innerHTML = '<div class="card card-pad" role="status">正在加载页面…</div>';
  syncExperienceUnloadWarning();
  const showDashboard = page === "overview" || roleHas("reviewer", "admin");
  const [courses, dashboard] = await Promise.allSettled([
    api("/courses"), showDashboard ? api("/dashboard") : Promise.resolve(null)
  ]);
  if (sequence !== renderSequence) return;
  state.courses = courses.status === "fulfilled" ? courses.value : [];
  const counts = dashboard.status === "fulfilled" ? dashboard.value : null;
  const catalogUnavailable = page === "submit" && roleHas("contributor") && courses.status === "rejected";
  $("review-count").textContent = roleHas("reviewer", "admin") ? counts?.pending_review ?? "—" : "—";
  try {
    if (catalogUnavailable) throw new Error(`课程目录读取失败。${courses.reason.message}`);
    const filters = ["search", "qa"].includes(state.page) ? await api("/search/terms") : null;
    if (sequence !== renderSequence) return;
    switch (state.page) {
      case "overview": renderOverview(host, counts, dashboard.reason?.status); break;
      case "search": await renderSearch(host, filters); break;
      case "qa": await renderQA(host, filters); break;
      case "submit":
        await renderSubmit(host);
        if (sequence === renderSequence) mountCourseApplicationEntry(host);
        break;
      case "mine":
        await renderMine(host);
        if (sequence === renderSequence && state.user) {
          mountAnswerHistory(host);
          mountMyCourseApplications(host);
          mountWorkflowAppeals(host);
        }
        break;
      case "review": await renderReview(host); break;
      case "sources": await renderSources(host); break;
      case "scoring": await renderScoring(host); break;
      case "feedback": await renderFeedback(host); break;
      case "admin": await renderAdmin(host); break;
      default: state.page = "overview"; renderOverview(host, counts);
    }
    if (sequence === renderSequence) applyPageSectionSurfaces(host);
  } catch (e) {
    if (sequence !== renderSequence) return;
    host.innerHTML = pageHeading("请求出错", titles[state.page][0], "当前页面没有正常加载。请先检查后端连接，再重试。") +
      `<section class="request-error-band"><div class="notice danger"><span class="notice-icon">!</span><div>${esc(e.message)}</div></div><div class="request-error-actions"><button class="btn btn-primary" id="retry-page-load" type="button">重试此页面</button><a class="btn btn-quiet" href="/api/health" target="_blank" rel="noopener noreferrer">检查后端健康状态 ↗</a></div></section>`;
    const retry = $("retry-page-load");
    if (catalogUnavailable) {
      retry.addEventListener("click", renderPage);
      retry.focus();
    } else {
      retry.addEventListener("click", () => navigate(state.page));
    }
  }
}
function applyPageSectionSurfaces(host) {
  host.dataset.page = state.page;
  const add = (selector, ...classes) => host.querySelectorAll(selector).forEach(el => el.classList.add(...classes));
  const addOne = (selector, ...classes) => { const el = host.querySelector(selector); if (el) el.classList.add(...classes); };
  switch (state.page) {
    case "search":
      addOne("#search-form", "surface-band", "surface-sand");
      addOne("#search-results", "surface-results");
      break;
    case "qa":
      addOne(".qa-input-card", "surface-band", "surface-sand");
      addOne(".qa-layout > .card:last-child", "surface-band", "surface-peach");
      break;
    case "submit":
      break;
    case "mine":
      addOne(":scope > .card", "surface-results");
      break;
    case "review":
      add(".review-card:nth-child(even)", "surface-row-sand");
      add(".review-card:nth-child(odd)", "surface-row-white");
      break;
    case "sources":
      const sourceForm = host.querySelector("#source-create-form");
      if (sourceForm && sourceForm.closest(".card")) sourceForm.closest(".card").classList.add("surface-band", "surface-sand");
      addOne(":scope > .card:last-child", "surface-results");
      break;
    case "scoring":
      addOne(":scope > .notice", "surface-band", "surface-peach");
      addOne(":scope > .card", "surface-results");
      add(".grid.grid-2 > .card:first-child", "surface-band", "surface-sage");
      add(".grid.grid-2 > .card:last-child", "surface-band", "surface-sand");
      break;
    case "feedback":
      add(".grid.grid-2 > .card:first-child", "surface-band", "surface-sand");
      add(".grid.grid-2 > .card:last-child", "surface-band", "surface-peach");
      break;
    case "admin":
      add(".grid.grid-2 > .card:first-child", "surface-band", "surface-sand");
      add(".grid.grid-2 > .card:last-child", "surface-band", "surface-sage");
      addOne(":scope > .card:last-child", "surface-band", "surface-peach");
      break;
    default:
      break;
  }
}

function navigate(page) {
  if (state.page === "submit") {
    leaveExperienceEditor(() => goToPage(page));
    return;
  }
  goToPage(page);
}

function goToPage(page) {
  // A citation report is a one-time hand-off. Keep it while opening Feedback,
  // but discard it if the user leaves Feedback without submitting or clearing it.
  if (state.page === "feedback" && page !== "feedback") state.feedbackDraft = null;
  state.page = page;
  return renderPage();
}

function renderOverview(host, counts, failureStatus) {
  const metrics = [
    ["已发布课程经验", "published_experiences", "当前可公开查阅的经验"],
    ["有效知识来源", "active_sources", "允许公开使用正文或摘要。AI 引用还需满足链接和适用范围要求。"],
    ["已收录课程", "courses", "当前已启用的课程"]
  ];
  if (state.user) metrics.push(["我的待处理提交", "my_pending_submissions", "已确认且待审核的经验及正在审核的课程申请"]);
  if (roleHas("reviewer", "admin")) metrics.push(["待处理审核", "pending_review", "审核工作台当前可见的待审核经验"]);
  const available = counts && metrics.every(([, key]) => Number.isInteger(counts[key]));
  const failed = !failureStatus || failureStatus >= 500 ? "统计暂不可用" : "统计请求失败";
  const statistics = available ? `<section class="metric-strip" aria-label="知识库概况" style="--metric-columns:${metrics.length}">
    ${metrics.map(([label, key, description]) => `<article class="metric-item"><div class="metric-top">${esc(label)}</div>
      <div class="metric-value">${counts[key]}</div><div class="metric-foot">${esc(description)}</div></article>`).join("")}
  </section>` : `<section class="card card-pad" aria-label="知识库概况">
    <p role="status">${failed}，请重试以获取当前数量。</p><button type="button" class="btn btn-ghost" data-dashboard-retry>重试统计</button></section>`;
  $("demo-banner").classList.toggle("hidden", !state.demoMode || !counts?.demo_data || state.dismissDemo);
  host.innerHTML = pageHeading(
    "CAMPUS MEMORY ARCHIVE",
    "经验，让下一届少走弯路。",
    "把分散的课程体验整理为可检索、可追溯、可持续更新的校园知识。",
    `<button class="btn btn-primary" data-go="submit">＋ 提交一条经验</button><button class="btn btn-quiet" data-go="qa">试用 AI 问答 ↗</button>`
  ) + `
  ${statistics}

  <section class="overview-workflow editorial-section" aria-labelledby="workflow-heading">
    <div class="editorial-heading">
      <div><div class="eyebrow">01 / THE KNOWLEDGE LIFECYCLE</div><h2 id="workflow-heading">从一段经验，到一个有依据的答案。</h2><p>首期围绕课程经验建立闭环。每一步保留状态、原文与来源关联。</p></div>
      ${tag("P0 · 首期核心", "gray")}
    </div>
    <div class="step-flow" role="list">
      <article class="step-item" role="listitem"><span class="step-number">01 <i>COLLECT</i></span><strong>提交原文</strong><p>保留原始表达，创建稳定记录 ID。</p></article>
      <article class="step-item" role="listitem"><span class="step-number">02 <i>ORGANIZE</i></span><strong>AI 整理草稿</strong><p>抽取难点、作业、考核与建议；缺失不猜。</p></article>
      <article class="step-item" role="listitem"><span class="step-number">03 <i>CONFIRM</i></span><strong>本人确认</strong><p>贡献者可修改字段，原文独立保存。</p></article>
      <article class="step-item" role="listitem"><span class="step-number">04 <i>REVIEW</i></span><strong>人工审核</strong><p>核查权限、隐私、重复与适用范围。</p></article>
      <article class="step-item" role="listitem"><span class="step-number">05 <i>PASS ON</i></span><strong>检索与问答</strong><p>回答绑定可追溯证据，并说明限制。</p></article>
    </div>
  </section>

  <section class="overview-lower editorial-section" aria-label="设计原则与演示数据说明">
    <div class="principles-panel">
      <div class="editorial-heading compact"><div><div class="eyebrow">02 / PRODUCT PRINCIPLES</div><h2>可信知识，从出处开始。</h2></div>${tag("需求 V1.0", "gray")}</div>
      <div class="principle-list">
        <div class="principle-row"><span class="principle-index">01</span><div><strong>原文与 AI 整理结果分开保存</strong><p>模型失败时仍保留提交内容；AI 输出需要贡献者确认。</p></div><span class="principle-mark" aria-hidden="true">↗</span></div>
        <div class="principle-row"><span class="principle-index">02</span><div><strong>权限过滤先于检索</strong><p>未审核、已下架或许可失效的内容不进入公开检索。</p></div><span class="principle-mark" aria-hidden="true">↗</span></div>
        <div class="principle-row"><span class="principle-index">03</span><div><strong>相关性与可信度分开计算</strong><p>查到相似材料，不等于材料足够可靠。</p></div><span class="principle-mark" aria-hidden="true">↗</span></div>
      </div>
    </div>
    <aside class="demo-disclosure">
      ${counts?.demo_data ? `
      <div class="eyebrow">DATA DISCLOSURE</div>
      <div class="disclosure-marker"><span></span> 合成演示数据</div>
      <h2>先验证规则，再替换为获准资料。</h2>
      <p>内置课程、经验及 M1–M4 资料用于验证交互、过滤、评分和验收路径。example.org 演示链接为占位地址。</p>` : ""}
      <div class="disclosure-actions"><button class="btn btn-quiet" data-go="scoring">查看可信度规则 ↗</button><button class="btn btn-quiet" data-go="search">浏览已发布经验 ↗</button></div>
    </aside>
  </section>`;
  host.querySelectorAll("[data-go]").forEach(b => b.addEventListener("click", () => navigate(b.dataset.go)));
  host.querySelector("[data-dashboard-retry]")?.addEventListener("click", renderPage);
}

const rankReasons = {
  conflict: "同组存在未解决的实质冲突",
  supplement_only: "作为补充参考，暂不展示最可信标签",
  answer_conflict: "当前回答涉及冲突证据，暂不授予推荐标签",
  insufficient_score: "同组证据不足，所有来源都低于 60 分",
  too_few_origins: "同组不足两个已核实的独立来源",
  origin_unverified: "该来源未获独立出处确认",
  locator_unverified: "该来源缺少已核验的原始链接或站内记录",
  date_missing: "该来源缺少可用于评分的日期",
  source_type_unknown: "该来源的类型未确认",
  origin_already_represented: "同源记录已有一项获得标签",
  leader_missing_evidence: "同组榜首资料缺少关键依据，暂不授予标签"
};

function credibilityBadge(item) {
  return item.most_credible ? tag(item.tied_for_first ? "并列最可信参考" : "最可信参考", "green") : "";
}

function credibilityRank(item) {
  if (!item.ranking) return "";
  const { position, tied, badge_reason, insufficient } = item.ranking;
  const place = `同组${tied ? "并列" : ""}第 ${position} 位`;
  const scoreReason = insufficient && badge_reason !== "insufficient_score" ? rankReasons.insufficient_score : "";
  const summary = [place, rankReasons[badge_reason], scoreReason].filter(Boolean).join(" · ");
  return `<div class="small muted">${esc(summary)}</div>`;
}

function renderPublicOriginal(sourceId, doc, detail = false) {
  if (!doc.original || !Number.isSafeInteger(Number(sourceId)) || !Number.isSafeInteger(Number(doc.attachment_id))) return "";
  const url = `/api/sources/${Number(sourceId)}/attachments/${Number(doc.attachment_id)}/original`;
  const isImage = doc.original.previewable === true;
  const name = esc(doc.filename);
  return `<article class="public-original-card ${detail ? "is-detail" : ""}">
    ${isImage ? `<a class="public-original-preview" href="${url}?preview=true" target="_blank" rel="noopener noreferrer" aria-label="查看原图：${name}"><img src="${url}?preview=true" loading="lazy" alt="${name}"></a>`
      : '<div class="public-original-document"><span>FILE</span></div>'}
    <div class="public-original-info"><strong>${name}</strong><p>${esc(attachmentSize(doc.original.byte_size))} · 已授权原文件</p>
      <div class="public-original-actions">${isImage ? `<a class="btn btn-ghost btn-inline" href="${url}?preview=true" target="_blank" rel="noopener noreferrer">查看原图 ↗</a>` : ""}
        <a class="btn btn-primary btn-inline" href="${url}" download>下载原文件</a></div></div></article>`;
}

function resultCard(item, index) {
  const sourceInfo = [sourceTypeLabel(item.source_type), item.school || "学校未注明", item.course_name || "课程未指定", item.term || "学期未注明"].join(" · ");
  const linkStatus = item.url ? tag(linkStatusLabels[item.link_status] || "链接状态未知",
    item.link_status === "verified" ? "green" : "amber") : "";
  const tags = [
    item.demo_data ? tag("演示数据", "amber") : "",
    item.navigation_only ? tag("仅链接导航", "gray") : "",
    tag(permissionLabels[item.permission] || "许可未注明", "blue"),
    linkStatus,
    credibilityBadge(item)
  ].join("");
  const limitations = [...new Set([...(item.limitations || []), item.permission_note].filter(Boolean))];
  return `<article class="result-item"><div class="result-top"><div><h3 class="result-title">${esc(item.title)}</h3><div class="result-meta"><span>${esc(sourceInfo)}</span><span>编号 ${esc(item.source_code || item.id)}</span>${item.timeliness?.date
    ? `<span>${item.timeliness.basis === "experience_date" ? "经历日期" : "发布日期"} ${esc(item.timeliness.date)}</span>` : "<span>日期未注明</span>"}</div></div><div class="tag-line">${tags}${item.score != null ? scorePill(item.score,item.grade) : tag("未评分", "gray")}</div></div>${credibilityRank(item)}<p class="result-excerpt">${esc((item.content_excerpt || "该来源未登记可显示的正文。").slice(0,500))}</p> ${item.public_attachment_count ? `<section class="search-attachment-matches"><h4>已审核附件 · ${item.public_attachment_count} 份</h4>${(item.matched_attachments || []).map(doc => `<div class="search-attachment-match"><strong>${esc(doc.filename)}</strong><p>${esc(doc.excerpt)}</p></div>`).join("")}<p class="small muted">点击查看详情阅读获准公开的附件文字。</p></section>` : ""}
 ${item.public_originals?.length ? `<section class="public-original-list"><h4>原始附件 · ${item.public_originals.length} 份</h4>${item.public_originals.map(doc => renderPublicOriginal(item.id, doc)).join("")}</section>` : ""}
${limitations.length ? `<p class="small muted">限制：${esc(limitations.join("；"))}</p>` : ""}<div class="result-actions"><button class="btn btn-ghost btn-inline" data-source-details="${item.id}">查看详情</button>${item.url ? `<a class="btn btn-ghost btn-inline" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">打开原始链接 ↗</a>` : ""}${item.scope_note ? `<span class="small muted">${esc(item.scope_note)}</span>` : ""}</div></article>`;
}
async function readSourceForAction(button, path, show) {
  const token = state.token, sequence = renderSequence;
  const isCurrent = () => state.token === token && renderSequence === sequence;
  button.disabled = true;
  try {
    const data = await api(path);
    if (button.isConnected && isCurrent()) show(data, button);
  } catch (error) {
    if (button.isConnected && isCurrent()) toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function bindSourceDetails(host, registry = false) {
  host.querySelectorAll("[data-source-details]").forEach(button => button.addEventListener("click", () => {
    const path = `/sources/${button.dataset.sourceDetails}${registry ? "/registry" : ""}`;
    readSourceForAction(button, path, showSourceDetail);
  }));
}
function timelinessText(details) {
  const basis = details.basis === "experience_date" ? "经历日期"
    : details.basis === "published_at" ? "发布日期" : "日期未知";
  const parts = [details.date ? `${basis} ${details.date}` : basis, `评分日 ${details.reference_date}（UTC）`];
  if (details.elapsed_months != null) parts.push(`已满 ${details.elapsed_months} 个月`);
  if (details.major_course_change) parts.push("课程有重大变化");
  return parts.join(" · ");
}

let sourceDetailOrigin;
$("detail-dialog").addEventListener("close", () => {
  if ($("detail-dialog").open) return;
  const origin = sourceDetailOrigin;
  sourceDetailOrigin = undefined;
  restoreSourceDialogFocus(origin);
});

function restoreSourceDialogFocus(origin) {
  if (!origin || origin.token !== state.token || origin.sequence !== renderSequence
      || document.querySelector("dialog[open]")) return;
  const button = origin.button;
  if (button?.isConnected && !button.disabled && button.checkVisibility({visibilityProperty: true})) {
    button.focus();
    return;
  }
  const heading = $("page-content").querySelector("h1");
  if (heading?.checkVisibility({visibilityProperty: true})) {
    heading.tabIndex = -1;
    heading.focus();
  }
}

function showSourceDetail(item, button) {
  sourceDetailOrigin = {button, token: state.token, sequence: renderSequence};
  $("detail-content").innerHTML = `<div class="dialog-head"><div><div class="eyebrow">SOURCE TRACEABILITY</div><h2 style="margin:7px 0">${esc(item.title)}</h2><p>${esc(item.source_code)} · ${esc(sourceTypeLabel(item.source_type))}</p></div><button class="icon-close" data-close-detail>×</button></div>
  <div class="tag-line">${statusTag(item.status)}${tag(permissionLabels[item.permission] || item.permission, item.permission === "prohibited" ? "red" : item.permission === "pending" ? "amber" : "blue")}${item.demo_data ? tag("合成演示数据", "amber") : ""}${item.duplicate_of_code ? tag("转载归并至 " + item.duplicate_of_code, "purple") : ""}</div>
  <div class="detail-grid"><div class="detail-score"><span>A · 一致性</span><strong>${item.score_a == null ? "—" : item.score_a}</strong></div><div class="detail-score"><span>S · 可追溯</span><strong>${item.score_s == null ? "—" : item.score_s}</strong></div><div class="detail-score"><span>T · 时效性</span><strong>${item.score_t == null ? "—" : item.score_t}</strong></div><div class="detail-score"><span>D · 完整性</span><strong>${item.score_d == null ? "—" : item.score_d}</strong></div></div>
  ${item.score_formula ? `<p class="small muted">评分规则 ${esc(item.rule_version)} · ${esc(item.score_formula)}${item.score_reference_date ? ` · 评分日 ${esc(item.score_reference_date)}` : ""}</p>` : ""}
  ${item.agreement ? `<p class="small muted">一致性依据：${esc(agreementText(item.agreement))}</p>` : ""}
  ${item.timeliness ? `<p class="small muted">时效依据：${esc(timelinessText(item.timeliness))}</p>` : ""}
  ${qualityScoreDetails(item.quality_breakdown)}
  ${credibilityBadge(item)}${credibilityRank(item)}
  <div class="subsection-title">内容 / 摘要</div><div class="policy-callout" style="white-space:pre-wrap">${esc(item.content_excerpt || item.content_unavailable_reason || "未登记正文")}</div>
  ${item.published_attachments?.length ? `<section class="source-attachment-section"><div class="subsection-title">已审核附件文字 · ${item.published_attachments.length} 份</div>
    <p class="small muted">以下文字获准供 AI 引用。已单独授权并审核通过的原文件可预览及下载。</p>
     ${item.published_attachments.map(doc => `<div class="source-attachment-entry">${renderPublicOriginal(item.id, doc, true)}<details class="source-attachment-detail"><summary>${esc(doc.filename)} · 提取文字</summary><div class="source-attachment-text">${esc(doc.text)}</div></details></div>`).join("")}</section>` : ""}
  <div class="subsection-title">来源与范围</div><div class="policy-callout">作者：${esc(item.author || "未注明")}<br>学校 / 课程：${esc(item.school || "未注明")} / ${esc(item.course_name || "未指定")}<br>适用学期：${esc(item.term || "未注明")}<br>可信度：${item.score == null ? "不计分" : Number(item.score).toFixed(1) + "（" + esc(item.grade) + "）"}<br>链接状态：${esc(item.link_status_note || linkStatusLabels[item.link_status] || "未记录")}<br>限制：${esc((item.limitations || []).join("；") || "未记录")}<br>${item.url ? `原始链接：<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.url)}</a>` : "内部记录以稳定记录 ID 定位。"}</div>
  ${item.credibility_activation_available ? `<section data-public-credibility>
    <button class="btn btn-ghost btn-inline" type="button" data-open-credibility>查看可信度评估</button>
    <div data-credibility-content></div></section>` : ""}
  <div class="form-footer"><button class="btn btn-primary" data-close-detail>关闭</button></div>`;
  if (!$("detail-dialog").open) $("detail-dialog").showModal();
  $("detail-content").querySelectorAll("[data-close-detail]").forEach(b => b.addEventListener("click", () => $("detail-dialog").close()));
  const assessment = $("detail-content").querySelector("[data-public-credibility]");
  if (assessment) bindCredibilityCandidate(assessment, item.experience_id, state.token);
}

function bindTermOptions(courseSelect, termSelect, filters) {
  function update() {
    const selected = termSelect.value;
    const terms = courseSelect.value ? filters.by_course[courseSelect.value] || [] : filters.terms;
    termSelect.replaceChildren(termSelect.options[0], ...terms.map(term => new Option(term, term)));
    termSelect.value = terms.includes(selected) ? selected : "";
  }
  courseSelect.addEventListener("change", update);
  update();
}

function paginatedResultSummary(data, emptySummary) {
  if (!data.total) return emptySummary;
  const last = (data.page - 1) * data.page_size + data.count;
  const first = last - data.count + 1;
  const range = first === last ? String(first) : `${first}–${last}`;
  return `第 ${range} 条，共 ${data.total} 条`;
}

function pageControls(current, totalPages, label) {
  if (totalPages < 2) return "";
  const pages = [...new Set([1, current - 1, current, current + 1, totalPages])]
    .filter(page => page >= 1 && page <= totalPages).sort((left, right) => left - right);
  const numbers = pages.map((page, index) => {
    const separator = index > 0 && page - pages[index - 1] > 1 ? '<span aria-hidden="true">…</span>' : "";
    const active = page === current;
    return `${separator}<button class="btn ${active ? "btn-primary" : "btn-ghost"}" type="button"
      data-page-number="${page}" aria-label="第 ${page} 页" ${active ? 'aria-current="page"' : ""}>${page}</button>`;
  }).join("");
  return `<nav class="page-controls" aria-label="${label}">
    <button class="btn btn-ghost" type="button" data-page-number="${current - 1}" ${current === 1 ? "disabled" : ""}>上一页</button>
    ${numbers}
    <button class="btn btn-ghost" type="button" data-page-number="${current + 1}" ${current === totalPages ? "disabled" : ""}>下一页</button>
  </nav>`;
}

async function renderSearch(host, filters) {
  host.innerHTML = pageHeading("KNOWLEDGE SEARCH", "经验检索", titles.search[1]) + `<div class="card"><form id="search-form" class="filters"><div class="field"><label class="field-label" for="search-course">课程</label><select class="select" id="search-course">${courseOptions()}</select></div><div class="field"><label class="field-label" for="search-term">学期</label><select class="select" id="search-term"><option value="">全部学期</option></select></div><div class="field"><label class="field-label" for="search-query">关键词</label><input class="input" id="search-query" placeholder="例如：期末复习、矩阵、树与图"></div><button class="btn btn-primary" type="submit">检索资料</button></form><div id="search-results"><div class="empty-state">正在读取已发布资料…</div></div></div><div class="spacer-20"></div><div class="notice"><span class="notice-icon">i</span><div>搜索结果只包含当前已发布且许可有效的记录。仅可展示链接的来源可作导航，但不作为 AI 问答证据，也不参与可信度评分。</div></div>`;
  const form = $("search-form"), resultsHost = $("search-results");
  const courseSelect = $("search-course"), termSelect = $("search-term"), keyword = $("search-query");
  const requestedScope = state.qaSearchScope;
  if (requestedScope) courseSelect.value = requestedScope.course_id ? String(requestedScope.course_id) : "";
  bindTermOptions(courseSelect, termSelect, filters);
  // Only use a one-time, valid scope from the previous Q&A result.
  if (requestedScope) {
    if ([...termSelect.options].some(option => option.value === requestedScope.term)) termSelect.value = requestedScope.term;
    state.qaSearchScope = null;
  }
  let latestSearch = 0;

  function selectedFilters() {
    const params = new URLSearchParams();
    if (courseSelect.value) params.set("course_id", courseSelect.value);
    if (termSelect.value) params.set("term", termSelect.value);
    if (keyword.value.trim()) params.set("q", keyword.value.trim());
    return params;
  }

  async function doSearch(appliedFilters, page = 1, focusResults = false) {
    const search = ++latestSearch;
    resultsHost.innerHTML = '<div class="empty-state" role="status">正在检索…</div>';
    const params = new URLSearchParams(appliedFilters);
    params.set("page", String(page));
    try {
      const data = await api(`/search?${params}`);
      if (search !== latestSearch || !resultsHost.isConnected) return;
      const summary = paginatedResultSummary(data, "共 0 条匹配资料");
      resultsHost.innerHTML = `<div class="result-bar" id="search-summary" tabindex="-1" role="status"><strong>${summary}</strong></div>`
        + (data.count ? `<div class="result-list">${data.results.map(resultCard).join("")}</div>`
          : emptyState("没有找到匹配资料", "可尝试移除学期限制或使用更短关键词。未发布与已下架记录不会出现在这里。"))
        + pageControls(data.page, data.total_pages, "检索结果分页");
      bindSourceDetails(resultsHost);
      if (focusResults) resultsHost.querySelector("#search-summary").focus();
      resultsHost.querySelectorAll("[data-page-number]").forEach(button => {
        button.addEventListener("click", () => {
          const selected = selectedFilters();
          if (selected.toString() !== appliedFilters.toString()) doSearch(selected, 1, true);
          else doSearch(appliedFilters, Number(button.dataset.pageNumber), true);
        });
      });
    } catch (error) {
      if (search !== latestSearch || !resultsHost.isConnected) return;
      resultsHost.innerHTML = `<div class="card-pad"><div class="notice danger" role="alert">
        检索失败。${esc(error.message)}</div><button class="btn btn-ghost" type="button" data-search-retry>重试检索</button></div>`;
      const retry = resultsHost.querySelector("[data-search-retry]");
      retry.addEventListener("click", () => doSearch(appliedFilters, page, true));
      if (focusResults) retry.focus();
    }
  }
  form.addEventListener("submit", event => {
    event.preventDefault();
    doSearch(selectedFilters());
  });
  await doSearch(selectedFilters());
}

function renderQaCitation(citation, index) {
  const scope = [sourceTypeLabel(citation.source_type), citation.school || "学校未注明",
    citation.course_name || "课程未注明", citation.term || "学期未注明",
    citation.author || "作者未注明", citation.timeliness?.date || "日期未注明"];
  return `<div class="citation-item">
    <div class="citation-title">[${index + 1}] ${esc(citation.title)} <span class="mono muted">[${esc(citation.source_code)}]</span></div>
    <div class="citation-meta">${scope.map(text => `<span>${esc(text)}</span>`).join("")}
      ${citation.demo_data ? tag("演示数据", "amber") : ""}
      ${citation.stance === "conflicts" ? tag("存在分歧", "amber") : ""}</div>
    <div class="tag-line">${scorePill(citation.score, citation.grade)} ${credibilityBadge(citation)}</div>
    ${credibilityRank(citation)}
    ${citation.score_reference_date ? `<p class="small muted">${esc(citation.rule_version)} · 评分日 ${esc(citation.score_reference_date)}</p>` : ""}
    ${citation.attachment_filename ? `<p class="citation-attachment-name">引用附件：${esc(citation.attachment_filename)}</p>` : ""}
    ${citation.quote ? `<blockquote class="qa-citation-quote">${esc(citation.quote)}</blockquote>` : ""}
    ${citation.scope_note ? `<p class="small muted">${esc(citation.scope_note)}</p>` : ""}
    ${citation.agreement ? `<p class="small muted">A ${citation.score_a} · ${esc(agreementText(citation.agreement))}</p>` : ""}
    ${citation.timeliness ? `<p class="small muted">T ${citation.score_t} · ${esc(timelinessText(citation.timeliness))}</p>` : ""}
    ${qualityScoreDetails(citation.quality_breakdown)}
    <div class="citation-actions" style="margin-top:8px;display:flex;flex-wrap:wrap;gap:8px">
      <button class="btn btn-ghost btn-inline" type="button" data-cite-detail="${citation.id}">查看当前来源详情</button>
      ${citation.url ? `<a class="btn btn-ghost btn-inline" href="${esc(citation.url)}" target="_blank" rel="noopener noreferrer">打开原始链接</a>` : ""}
      <button class="btn btn-ghost btn-inline" type="button" data-report-citation="${index}">⚑ 报告引用问题</button>
    </div>
  </div>`;
}

function renderQaResult(output, result) {
  const primary = [], supplements = [];
  result.citations.forEach((citation, index) => {
    const section = citation.citation_use === "supplement" ? supplements : primary;
    section.push(renderQaCitation(citation, index));
  });
  const statuses = {
    supported: ["存在多条可用证据", "green"], limited: ["样本有限", "amber"],
    conflict: ["存在冲突", "red"], informational: [result.model_mode === "course-overview" ? "课程资料概览" : result.next_view === "search" ? "查阅说明" : "评分规则说明", "blue"],
    insufficient: ["证据不足", "gray"],
  };
  const modes = { "configured-model": "模型筛选 · 原文摘录", "evidence-template": "已审核资料摘录", "course-overview": "课程名检索" };
  const rule = result.scoring_rule;
  output.innerHTML = `<div class="tag-line">${tag(...(statuses[result.sufficiency] || statuses.insufficient))}
    ${modes[result.model_mode] ? tag(modes[result.model_mode], "blue") : ""}
    ${result.evidence_has_conflict && result.sufficiency !== "conflict" ? tag("资料存在分歧", "amber") : ""}</div>
    <p class="small muted">${esc(result.question)}</p>
    <div class="qa-answer">${esc(result.answer)}</div>
    ${result.notice || result.demo_warning ? `<div class="notice" style="margin-top:12px"><div>${esc(result.notice)} ${esc(result.demo_warning || "")}</div></div>` : ""}
    ${result.citations.length && rule ? `<p class="small muted">评分规则 ${esc(rule.version)} · ${esc(rule.formula)}</p>` : ""}
    ${primary.length ? `<div class="subsection-title">主要引用（${primary.length}）</div>${primary.join("")}` : ""}
    ${supplements.length ? `<div class="subsection-title">${result.model_mode === "course-overview" ? "课程资料" : "补充参考"}（${supplements.length}）</div>${supplements.join("")}` : ""}
    ${result.related_materials?.length ? `<section class="qa-related-materials"><h3>该课程的其他已发布资料</h3>
      <p class="small muted">没有找到直接回答的摘录。以下是浏览入口，不作为本题引用证据。</p>
      ${result.related_materials.map(item => `<div class="qa-related-item"><div><strong>${esc(item.title)}</strong><small>${esc(item.term || "学期未注明")} · ${esc(item.source_code)}${item.navigation_only ? " · 仅链接" : ""}${item.public_attachment_count ? " · " + item.public_attachment_count + " 份附件" : ""}</small></div><button class="btn btn-ghost btn-inline" data-cite-detail="${item.id}" type="button">查看详情</button></div>`).join("")}</section>` : ""}
    ${result.course_id && (result.citations.length || result.related_materials?.length) && !result.next_view
      ? '<button class="btn btn-ghost btn-inline qa-browse-course" type="button" data-qa-browse-course>查看该课程全部资料 →</button>' : ""}
    ${result.next_view ? `<button class="btn btn-ghost btn-inline" type="button" data-qa-guide>${result.next_view === "search" ? "浏览与检索" : "查看可信度评分表"}</button>` : ""}`;
  output.querySelector("[data-qa-guide]")?.addEventListener("click", () => navigate(result.next_view === "search" ? "search" : "scoring"));
  output.querySelector("[data-qa-browse-course]")?.addEventListener("click", () => {
    state.qaSearchScope = {course_id: result.course_id, term: result.term || ""};
    navigate("search");
  });
}

async function renderQA(host, filters) {
  host.innerHTML = pageHeading("RETRIEVAL AUGMENTED ANSWERS", "AI 问答", titles.qa[1], state.user
    ? '<button class="btn btn-ghost" id="qa-history-open" type="button">历史问答</button>' : "") + `<div class="qa-layout"><div class="card qa-input-card"><div class="eyebrow">ASK CAMPUS MEMORY</div><h2 style="margin:7px 0 8px;font-size:18px">你想了解哪门课程？</h2><p class="card-subtitle" style="margin:0 0 18px">直接输入课程名、简短关键词或完整问题即可。系统会匹配课程、同义关键词及已审核附件；未配置模型时使用真实资料摘录。</p><form id="qa-form"><div class="field"><label class="field-label" for="qa-question">问题</label><textarea class="textarea qa-question" id="qa-question" required minlength="2" placeholder="例如：计算机网络、TCP/IP、网络层实验，或如何复习线性代数？"></textarea></div><div class="form-grid" style="margin-top:13px"><div class="field"><label class="field-label" for="qa-course">课程（可选）</label><select class="select" id="qa-course">${courseOptions()}</select></div><div class="field"><label class="field-label" for="qa-term">学期（可选）</label><select class="select" id="qa-term"><option value="">不指定</option></select></div></div><div id="qa-history-scope" class="field-hint" role="status"></div><div class="form-footer"><button class="btn btn-primary" type="submit">检索证据并回答　→</button></div></form><div class="policy-callout" style="margin-top:14px">只引用已审核且许可有效的资料。没有直接答案时会提供可浏览的课程资料（如有），不会编造事实。</div></div><div class="card"><div class="card-header"><div><h2 class="card-title">回答与引用</h2><div class="card-subtitle">引用源可定位；参考分附带分项依据。</div></div>${tag("RAG", "blue")}</div><div id="qa-result" class="card-body">${emptyState("等待提问", "提交问题后，这里会显示回答、证据来源与适用限制。", "✳")}</div></div></div>`;
  bindTermOptions($("qa-course"), $("qa-term"), filters);
  $("qa-course").addEventListener("change", () => { $("qa-history-scope").textContent = ""; });
  mountAnswerHistory(host);
  $("qa-form").addEventListener("submit", async e => {
    e.preventDefault(); const btn = e.currentTarget.querySelector("button[type=submit]"); btn.disabled = true; btn.textContent = "正在检索证据…";
    const q = $("qa-question").value.trim(), course = $("qa-course").value, term = $("qa-term").value;
    const output = $("qa-result");
    const questionToken = state.token;
    try {
      const result = await api("/qa", {method:"POST", body:{question:q,course_id:course?Number(course):null,term:term||null}});
      if (!output.isConnected || state.token !== questionToken) return;
      if (result.answer_id == null) delete output.dataset.answerId;
      else output.dataset.answerId = String(result.answer_id);
      if (result.clarification) {
        output.innerHTML = `<p class="notice warning" role="status">${esc(result.answer)}</p>`;
        const courseSelect = $("qa-course");
        if (!courseSelect.value && [...courseSelect.options].some(option => option.value === String(result.course_id))) {
          courseSelect.value = String(result.course_id);
          courseSelect.dispatchEvent(new Event("change"));
        }
        (result.clarification === "term" ? $("qa-term") : courseSelect).focus();
        return;
      }
      renderQaResult(output, result);
      $("qa-result").querySelectorAll("[data-cite-detail]").forEach(button => button.addEventListener("click", () =>
        readSourceForAction(button, `/sources/${button.dataset.citeDetail}`, showSourceDetail)
      ));
      $("qa-result").querySelectorAll("[data-report-citation]").forEach(b=>b.addEventListener("click",()=>reportCitationIssue(result,Number(b.dataset.reportCitation))));
      mountAnswerVoting(output, result);
    } catch(err) {
      if (output.isConnected && state.token === questionToken) {
        delete output.dataset.answerId;
        output.innerHTML = `<div class="notice danger" role="alert">${esc(err.message)}</div>`;
        if (err.status === 422 && err.message.includes("学期")) $("qa-term").focus();
        else if (err.status === 422 && err.message.includes("课程及学校")) $("qa-course").focus();
      }
    }
    finally { btn.disabled = false; btn.textContent = "检索证据并回答　→"; }
  });
}

// Reuse the existing source feedback flow for both live and saved citations.
function reportCitationIssue(result, index) {
  const citation = result && Array.isArray(result.citations) ? result.citations[index] : null;
  const sourceId = Number(citation?.source_id ?? citation?.id);
  if (!Number.isSafeInteger(sourceId) || sourceId <= 0) {
    toast("无法读取该引用的有效来源编号，请重新提问后再试。", true);
    return;
  }
  const answerId = Number(result.answer_id ?? result.id);
  const linkId = Number(citation.evidence_link_id);
  const exact = state.user && Number.isSafeInteger(answerId) && answerId > 0
    && Number.isSafeInteger(linkId) && linkId > 0;
  state.feedbackDraft = {
    target_type: "source",
    target_id: sourceId,
    category: "irrelevant_citation",
    source_code: citation.source_code || "",
    source_title: citation.title || "",
    citation_no: index + 1,
    citation: exact ? {answer_id: answerId, evidence_link_id: linkId} : null
  };
  navigate("feedback");
}

function feedbackPrefillNotice(draft) {
  const scope = draft.citation ? "系统会核对该引用与本人保存回答的关联。"
    : "此反馈将关联来源。";
  return `<div class="notice" id="feedback-prefill-notice" style="margin-bottom:14px"><span class="notice-icon">⚑</span><div><strong>已从 AI 问答带入引用 [${esc(draft.citation_no)}]</strong><br>来源：${esc(draft.source_code || "—")} · ${esc(draft.source_title || "未命名来源")}（来源 ID ${esc(draft.target_id)}）<br>${scope}<div style="margin-top:8px"><button type="button" class="btn btn-ghost btn-inline" id="feedback-prefill-clear">清除预填，改为普通反馈</button></div></div></div>`;
}

function feedbackCitationSummary(feedback) {
  const context = feedback.citation_context;
  if (!context) return feedback.legacy_citation_context
    ? "旧版引用关联未经核验。"
    : "";
  if (context.state === "detached") return "原回答已删除，保留反馈与处理记录。";
  return [
    `已核对引用 [${context.citation_no}]`,
    context.requested_term && `提问学期 ${context.requested_term}`,
    context.source_term && `来源适用学期 ${context.source_term}`,
    !context.source_version && "原引用来源版本未记录",
    context.state === "unavailable" && "原引用依据已变更或不可用"
  ].filter(Boolean).join(" · ");
}

function experienceEditor(exp) {
  const fields = [["difficulty","学习难点"], ["assignments","作业情况"], ["assessment","考核信息"], ["advice","备考建议"]];
  return `<section id="draft-editor" class="experience-draft experience-panel" aria-labelledby="draft-editor-title" tabindex="-1">
    <header class="experience-panel-header">
      <div><span class="experience-step-label">第二步 · 核对与送审</span>
        <h2 id="draft-editor-title" tabindex="-1">AI 整理草稿 <span class="experience-id">#EXP-${exp.id}</span></h2>
        <p>核对整理内容及附件，修改后再提交审核。</p></div>
      <div class="experience-header-actions">${statusTag(exp.status)}
        <button class="btn btn-ghost experience-compact-btn" type="button" data-edit-original>编辑原文与附件 ↑</button></div>
    </header>
    <div class="notice success experience-draft-notice"><span class="notice-icon">✓</span>
      <div><strong>原文已保存。</strong> ${exp.ai_processed_at || exp.demo_data ? `抽取模式：${esc(exp.ai_mode === "configured-model" ? "已配置模型" : exp.demo_data ? "演示数据" : "规则回退")}。` : "整理结果尚未保存，请核对原文并填写字段。"}确认前不会公开。</div></div>
    ${exp.privacy_warnings?.length ? `<div class="notice warning experience-draft-notice"><span class="notice-icon">!</span><div>隐私检查提示：${esc(exp.privacy_warnings.join("、"))}。请先编辑原文；首次提交快照保留，检测到风险的内容无法发布。</div></div>` : ""}
    <div class="experience-original-preview">
      <div class="experience-original-heading"><h3>当前原文</h3><span>只读</span></div>
      <div class="experience-original-text">${esc(exp.raw_text)}</div>
    </div>
    ${renderExperienceAttachments(exp, true)}
    <form id="draft-edit-form" class="experience-structured-form">
      <div class="experience-structured-heading"><h3>核对整理结果</h3><p>没有在原文中提到的信息不要补猜。</p></div>
      <div class="form-grid experience-field-grid">
        ${fields.map(([name,label]) => `<div class="field"><label class="field-label" for="draft-field-${name}">${label}</label><textarea class="textarea small" id="draft-field-${name}" name="${name}">${esc(exp[name])}</textarea></div>`).join("")}
      </div>
      <label class="checkline publication-authorization experience-authorization">
        <input type="checkbox" name="publication_authorized" required>
        <span><strong>发布授权声明</strong><br>我确认以上经验真实，不含私人联系方式或未经授权的材料，并同意审核通过后按所选署名方式公开展示经验及所填经历日期，并用于站内检索和引用式 AI 问答。</span>
      </label>
      <div class="experience-submit-footer"><p class="experience-feedback" data-draft-status role="status"></p>
        <div class="experience-form-actions"><button class="btn btn-ghost" type="button" id="save-draft">保存字段</button>
          <button class="btn btn-primary" type="submit">我已核对，提交审核 <span aria-hidden="true">→</span></button></div></div>
    </form>
  </section>`;
}
function experienceCourseOptions(exp) {
  const courses = state.courses.filter(course => course.name);
  const matched = state.courseFromApplication;
  state.courseFromApplication = null;
  if (matched && !courses.some(course => course.id === matched.id)) courses.unshift(matched);
  const selectedId = exp?.course_id ?? matched?.id;
  if (exp && !courses.some(course => course.id === exp.course_id)) {
    courses.unshift({ id: exp.course_id, name: exp.course_name, school: exp.school, inactive: true });
  }
  return courses.map(course => `<option value="${course.id}" ${course.id === selectedId ? "selected" : ""}>
    ${esc(course.name)} · ${esc(course.school)}${course.inactive ? "（已停用）" : ""}
  </option>`).join("");
}

let experienceComposeEvents = new AbortController();

async function renderSubmit(host) {
  experienceComposeEvents.abort();
  experienceComposeEvents = new AbortController();
  if (!roleHas("contributor")) {
    host.innerHTML = pageHeading("CONTRIBUTE", "提交课程经验", titles.submit[1]) + `<div class="card card-pad">${emptyState("请先使用贡献者账号登录", "提交和修改记录需要贡献者权限。点击右上角登录，并选择贡献者演示账号。", "＋")}<div class="form-footer"><button class="btn btn-primary" id="submit-login">登录为贡献者</button></div></div>`;
    $("submit-login").addEventListener("click",()=>openLogin()); return;
  }
  const edit = state.draft;
  host.innerHTML = pageHeading("CONTRIBUTE EXPERIENCE", edit ? "继续编辑经验" : "提交课程经验", titles.submit[1]) + `
    <div class="experience-compose">
      <div class="experience-stepper" aria-label="经验提交步骤">
        <div class="experience-step ${edit ? "is-complete" : "is-current"}"><span>${edit ? "✓" : "1"}</span><div><strong>填写经验与附件</strong><small>${edit ? "原文已保存，可继续修改" : "选择课程、填写原文"}</small></div></div>
        <div class="experience-step-divider"></div>
        <div class="experience-step ${edit ? "is-current" : ""}"><span>2</span><div><strong>核对整理结果</strong><small>确认后提交审核</small></div></div>
      </div>
      <div class="experience-compose-layout">
        <section id="experience-original" class="experience-panel experience-original" tabindex="-1" aria-labelledby="experience-original-title">
          <header class="experience-panel-header"><div><span class="experience-step-label">第一步 · 原文与文件</span><h2 id="experience-original-title">经验原文</h2><p>填写课程经历，或从文件提取文字。</p></div>
            ${edit ? '<button class="btn btn-ghost experience-compact-btn" type="button" data-jump-draft>前往草稿 ↓</button>' : ""}
          </header>
          <form id="submit-form" class="experience-original-form">
            <div class="field"><label class="field-label" for="experience-course">课程</label><select class="select" id="experience-course" name="course_id" required ${edit?.course_locked ? "disabled" : ""}>${experienceCourseOptions(edit)}</select>${edit?.course_locked ? '<div class="field-hint">首次发布后，关联课程固定。</div>' : ""}</div>
            <div class="form-grid experience-field-grid">
              <div class="field"><label class="field-label" for="experience-term">经历学期</label><input class="input" id="experience-term" name="term" required maxlength="80" placeholder="例如：2026春" value="${esc(edit?.term || "")}"></div>
              <div class="field"><label class="field-label" for="experience-occurrence">经历日期（选填）</label><input class="input" id="experience-occurrence" name="experience_date" type="date" max="${new Date().toISOString().slice(0, 10)}" value="${esc(edit?.experience_date || "")}" aria-describedby="experience-occurrence-hint"><div class="field-hint" id="experience-occurrence-hint">只记得学期时可留空；不得晚于今天（UTC）。</div></div>
            </div>
            <div class="field"><label class="field-label" for="experience-raw-text">${edit ? "当前文本修订" : "经验原文"}（至少 8 字）</label>
              <textarea class="textarea" id="experience-raw-text" name="raw_text" required minlength="8" placeholder="写下课程难点、作业、考核或实际复习建议。不要填写未经确认的具体考试安排。">${esc(edit?.raw_text || "")}</textarea>
              <div class="field-hint">${edit ? "修改原文、课程或学期后会重新整理，首次提交原文仍保留。" : "原文先保存，再尝试 AI 整理。请勿填写私人联系方式。"}</div></div>
            ${renderExperienceFileImport()}
            <div class="field"><label class="field-label" for="experience-attribution">公开署名方式</label><select class="select" id="experience-attribution" name="author_visibility"><option value="anonymous">匿名展示（默认）</option><option value="display_name" ${edit?.author_visibility === "display_name" ? "selected" : ""}>显示账户昵称</option></select></div>
            <div class="experience-submit-footer"><p class="experience-feedback" data-draft-status role="status"></p><button class="btn btn-primary" type="submit">${edit ? "保存修订" : "保存原文并整理"} <span aria-hidden="true">→</span></button></div>
          </form>
        </section>
        <aside class="experience-guidance">
          <h2>提交前须知</h2>
          <div class="experience-guide-item"><span aria-hidden="true">✓</span><div><strong>原文独立保存</strong><p>AI 整理不覆盖真实表达。可以在草稿中核对修改。</p></div></div>
          <div class="experience-guide-item"><span aria-hidden="true">↗</span><div><strong>附件仅供审核</strong><p>原文件只向本人及有审核权限的人员开放，不会公开或进入 AI 问答。</p></div></div>
          <div class="experience-guide-item"><span aria-hidden="true">✓</span><div><strong>本人确认后送审</strong><p>审核通过的经验才进入公开检索和问答。</p></div></div>
          <div class="experience-guide-warning"><strong>保护个人隐私</strong><p>请勿上传私人群聊、未授权笔记、敏感个人信息或未经证实的指控。演示内容需明确标注。</p></div>
        </aside>
      </div>
      ${edit ? experienceEditor(edit) : '<div id="editor-mount"></div>'}
    </div>`;
  bindExperienceDraftWorkflow(host, edit);
  const importReady = bindExperienceFileImport(host, edit);
  const attachmentsReady = bindExperienceAttachments(host);
  host.querySelector("[data-jump-draft]")?.addEventListener("click", () => focusExperienceSection(host.querySelector("#draft-editor")));
  host.querySelector("[data-edit-original]")?.addEventListener("click", () => focusExperienceSection(host.querySelector("#experience-original")));
  await Promise.allSettled([importReady, attachmentsReady]);
}


function experienceProgress(exp) {
  // The three main stages of a course experience.
  const steps = ["保存草稿", "提交审核", "审核发布"];

  // Map backend statuses to the correct progress stage.
  const statusConfig = {
    draft: {
      index: 0,
      type: "normal",
      message: "草稿已保存，请核对整理结果并提交审核。"
    },
    pending_review: {
      index: 1,
      type: "normal",
      message: "经验已提交，正在等待审核员处理。"
    },
    needs_more_evidence: {
      index: 1,
      type: "normal",
      stageLabel: "待补充证据",
      message: "请按审核员的要求补充证据。提交后会自动返回待审核。"
    },
    published: {
      index: 2,
      type: "normal",
      message: "审核通过，经验已发布，可进入公开检索。"
    },
    returned: {
      index: 1,
      type: "stopped",
      message: "审核员已退回，请查看原因并修改后重新提交。"
    },
    rejected: {
      index: 1,
      type: "stopped",
      message: "审核未通过，请查看拒绝原因。"
    },
    withdrawn: {
      index: 2,
      type: "stopped",
      message: "此经验已下架，不再参与公开检索和问答。"
    }
  };

  const current = Object.hasOwn(statusConfig, exp.status) ? statusConfig[exp.status] : {
    index: 0,
    type: "stopped",
    message: "当前状态尚未识别，请联系管理员。"
  };

  const stages = steps.map((label, index) => {
    let stageState = "upcoming";

    if (exp.status === "published") {
      // Once published, all three stages are completed.
      stageState = "complete";
    } else if (index < current.index) {
      // Earlier stages have already been completed.
      stageState = "complete";
    } else if (index === current.index) {
      // The active stage or an exceptional status.
      stageState = current.type === "stopped"
        ? "alert"
        : "current";
    }

    const symbol = stageState === "complete"
      ? "✓"
      : String(index + 1);
    const stageLabel = {complete:"已完成", current:current.stageLabel || "进行中", upcoming:"未开始", alert:"异常"};

    return `
      <div class="experience-progress-stage is-${stageState}">
        <span class="experience-progress-dot"
              aria-hidden="true">${symbol}</span>
        <span>${label} · ${stageLabel[stageState]}</span>
      </div>
    `;
  }).join("");

  return `
    <section class="experience-progress"
             aria-label="经验审核进度">
      <div class="experience-progress-steps">
        ${stages}
      </div>
      <p class="experience-progress-note">
        ${esc(current.message)}
      </p>
    </section>
  `;
}


function mineExperienceCard(exp) {
  const revisionEntries = [...(exp.withdrawal_history || []), ...(exp.rejection_history || [])];
  const alreadyShown = ["draft", "withdrawn", "rejected"].includes(exp.status) && revisionEntries.some(
    entry => ["unpublish", "reject"].includes(entry.action) && entry.reason === exp.review_reason
  );
  const showReviewReason = exp.review_reason && exp.status !== "needs_more_evidence" && !alreadyShown;
  return `<article class="result-item" data-mine-experience="${exp.id}"><div class="result-top"><div><h3 class="result-title">${esc(exp.course_name)} · ${esc(exp.term)}</h3><div class="result-meta"><span>#EXP-${exp.id}</span><span>更新于 ${prettyDate(exp.updated_at)}</span></div></div><div class="tag-line">${statusTag(exp.status)}${exp.demo_data?tag("演示记录","amber"):""}</div></div>${experienceProgress(exp)}<p class="result-excerpt">${esc(exp.raw_text)}</p>${showReviewReason ?`<div class="notice warning" style="margin-top:10px">处理意见：${esc(exp.review_reason)}</div>`:""}${renderExperienceRevisionHistory(exp, ["draft","withdrawn","rejected"].includes(exp.status))}${renderExperienceEvidence(exp, true)}${renderExperienceAttachments(exp)}${renderAIReviewControl(exp)}<div class="result-actions">${["draft","returned"].includes(exp.status)?`<button class="btn btn-primary btn-inline" data-edit-exp="${exp.id}">继续编辑 / 重新送审</button>`:""}${exp.status==="published"?`<button class="btn btn-ghost btn-inline" data-revise-exp="${exp.id}">修订已发布经验</button>`:""}<button class="btn btn-ghost btn-inline" data-view-exp="${exp.id}" aria-controls="exp-details-${exp.id}" aria-expanded="false">查看结构化字段</button></div><div id="exp-details-${exp.id}" class="hidden policy-callout" style="margin-top:12px">难点：${esc(exp.difficulty)}<br>作业：${esc(exp.assignments)}<br>考核：${esc(exp.assessment)}<br>建议：${esc(exp.advice)}</div></article>`;
}

async function renderMine(host) {
  if (!state.user) {
    host.innerHTML = pageHeading("MY RECORDS", "我的记录", titles.mine[1]) +
      `<div class="card card-pad">${emptyState("请先登录", "登录后查看自己的记录。", "▤")}<button type="button" class="btn btn-primary" id="mine-login">登录</button></div>`;
    $("mine-login").onclick = () => openLogin();
    return;
  }
  const maySubmit = roleHas("contributor");
  const sequence = renderSequence;
  const data = maySubmit ? await api("/experiences/mine") : null;
  if (sequence !== renderSequence) return;
  host.innerHTML = pageHeading("MY RECORDS", "我的记录", titles.mine[1],
    `<button type="button" class="btn btn-ghost" id="qa-history-open">历史问答</button>
    <button type="button" class="btn btn-ghost" data-owner-feedback>${roleHas("reviewer", "admin") ? "反馈与纠错" : "我的反馈"}</button>
    ${maySubmit ? '<button type="button" class="btn btn-primary" id="new-experience">＋ 新建经验</button>' : ""}`) +
    (data ? `<section class="card" aria-label="我的经验"><div class="result-bar"><span>共 ${data.results.length} 条个人经验</span></div>
      ${data.results.length ? `<div class="result-list">${data.results.map(mineExperienceCard).join("")}</div>`
        : emptyState("你还没有提交经验","从“提交经验”开始，先保存原文，再确认 AI 整理结果。","＋")}</section>` : "");
  host.querySelector("[data-owner-feedback]").onclick = () => navigate("feedback");
  if (maySubmit) host.querySelector("#new-experience").onclick = () => { state.draft = null; navigate("submit"); };
  bindMineExperienceActions(host);
  bindExperienceAttachments(host);
}

function bindMineExperienceActions(root) {
  bindExperienceEvidenceReplies(root);
  bindAIReviewControls(root);
  root.querySelectorAll("[data-view-exp]").forEach(b=>b.addEventListener("click",() => {
    const collapsed = root.querySelector(`#exp-details-${b.dataset.viewExp}`).classList.toggle("hidden");
    b.setAttribute("aria-expanded", String(!collapsed));
  }));
  root.querySelectorAll("[data-revise-exp]").forEach(button => button.addEventListener("click", async () => {
    if (!confirm("开始修订后，此经验会暂时退出公开检索。重新审核通过后恢复公开。")) return;
    button.disabled = true;
    try {
      state.draft = await api(`/experiences/${button.dataset.reviseExp}/revise`, {method: "POST"});
      navigate("submit");
    } catch (error) {
      toast(error.message, true);
      button.disabled = false;
    }
  }));
  root.querySelectorAll("[data-edit-exp]").forEach(b=>b.addEventListener("click",async()=>{try{state.draft=await api(`/experiences/${b.dataset.editExp}`);navigate("submit");}catch(e){toast(e.message,true);}}));
}

async function renderReview(host) {
  if (!roleHas("reviewer","admin")) {host.innerHTML=pageHeading("REVIEW WORKBENCH","审核工作台",titles.review[1])+`<div class="card card-pad">${emptyState("审核权限受限","请登录审核员或管理员账号。后端会再次检查权限，前端隐藏按钮不作为安全控制。","✓")}<div class="form-footer"><button class="btn btn-primary" id="review-login">登录审核员</button></div></div>`;$("review-login").addEventListener("click",()=>openLogin());return;}
  const canManageRejected = roleHas("admin");
  if (state.reviewQueue === "rejected" && !canManageRejected) state.reviewQueue = "pending_review";
  const queues = Object.entries(reviewQueueLabels).filter(([status]) => status !== "rejected" || canManageRejected);
  const tabs = `<div class="heading-actions" role="group" aria-label="审核队列">
    ${queues.map(([status, label]) => `<button class="btn btn-ghost" type="button"
      aria-pressed="${state.reviewQueue === status}" data-review-queue="${status}">${label}</button>`).join("")}
  </div>`;
  host.innerHTML = pageHeading("REVIEW WORKBENCH", "审核工作台", titles.review[1], tabs) + `
    <div class="notice" style="margin-bottom:16px"><span class="notice-icon">i</span>
      <div>审核通过须填写具体主张或主题组。审核员不能审核本人提交的内容。</div>
    </div>
    <section class="card" aria-label="经验审核筛选">
      <form id="review-filters" class="filters">
        <div class="field"><label class="field-label" for="review-course">课程</label>
          <select class="select" id="review-course" name="course_id">${courseOptions()}</select>
        </div>
        <label class="field"><span class="field-label">学期</span>
          <input class="input" name="term" maxlength="80" placeholder="例如：2026秋">
        </label>
        <label class="field"><span class="field-label">经验编号</span>
          <input class="input" name="experience_id" maxlength="24" placeholder="例如：#EXP-12">
        </label>
        <button class="btn btn-primary" type="submit">筛选经验</button>
      </form>
    </section>
    <div id="experience-review-results"></div>`;
  mountCourseReview(host);
  mountMaintenance(host);
  await mountReviewQueue(host);
}

async function renderSources(host) {
  if (!roleHas("admin","reviewer")) {host.innerHTML=pageHeading("SOURCE REGISTRY","来源管理",titles.sources[1])+`<div class="card card-pad">${emptyState("来源管理需要授权角色","查询者不能登记或修改来源许可。","↗")}<div class="form-footer"><button class="btn btn-primary" id="source-login">登录管理员</button></div></div>`;$("source-login").addEventListener("click",()=>openLogin());return;}
  const requestToken = state.token;
  const data=await api("/sources");
  if (state.page !== "sources" || requestToken !== state.token) return;
  const pendingGrants = data.results.filter(source => source.permission_review_required).length;
  const reviewQueue = roleHas("admin") ? `<label class="checkline">
    <input type="checkbox" id="source-legacy-queue">仅显示待复核的历史许可（${pendingGrants}）
  </label><p id="source-legacy-empty" class="small muted hidden">没有待复核的历史许可。</p>` : "";
  const formHTML=roleHas("admin")?`<div class="card card-pad" style="margin-bottom:16px"><div class="section-title-row"><div><h2>登记已有回答 / 公开资料</h2><p>先登记真实出处与适用范围，再核查内容许可；不得把“可访问链接”当作“获准处理正文”。</p></div>${tag("FR-07 · P0","blue")}</div><form id="source-create-form"><div class="form-grid"><div class="field span-2"><label class="field-label">标题</label><input class="input" name="title" required minlength="2"></div><div class="field"><label class="field-label">来源类型</label><select class="select" name="source_type"><option value="external_answer">外部公开回答</option><option value="official_document">官方资料</option><option value="student_experience">学生经验</option><option value="other">其他</option></select></div><div class="field"><label class="field-label">课程（可选）</label><select class="select" name="course_id">${courseOptions()}</select></div><div class="field"><label class="field-label">作者 / 发布机构</label><input class="input" name="author" placeholder="若未知请如实留空"></div><div class="field"><label class="field-label">机构（补充）</label><input class="input" name="organization"></div><div class="field span-2"><label class="field-label">原始链接</label><input class="input" name="url" type="url" required placeholder="https://…"></div><div class="field"><label class="field-label">适用学期</label><input class="input" name="term" placeholder="未知就留空"></div><div class="field"><label class="field-label">主张 / 主题组</label><input class="input" name="claim_group" required placeholder="例如：线性代数-期末复习方法"></div><div class="field"><label class="field-label">发布时间（可选）</label><input class="input" name="published_at" type="date"></div><div class="field"><label class="field-label">经历时间（优先用于时效评分）</label><input class="input" name="experience_date" type="date" max="${new Date().toISOString().slice(0, 10)}"></div><div class="field span-2"><label class="field-label">允许使用的正文 / 摘要</label><textarea class="textarea" name="content_excerpt" placeholder="只有获准使用的内容才能填写进可检索正文；仅可展示链接的资料不要复制其正文。"></textarea></div><div class="field"><label class="field-label">内容使用权限</label><select class="select" name="permission"><option value="pending">待确认（默认安全）</option><option value="link_only">仅可展示链接</option><option value="abstract_allowed">允许摘要用于检索生成</option><option value="full_text_allowed">允许全文用于检索生成</option><option value="prohibited">禁止使用</option></select></div><div class="field"><label class="field-label" for="source-duplicate-id">转载归并到来源 ID（可选）</label><input class="input" id="source-duplicate-id" name="duplicate_of_id" type="number" min="1" aria-describedby="source-duplicate-error" placeholder="例如：对应原始来源ID"><p class="field-hint" id="source-duplicate-error" role="status"></p></div></div><div class="grid grid-2" style="margin-top:12px"><label class="checkline"><input type="checkbox" name="official">来源为官方资料</label><label class="checkline"><input type="checkbox" name="current_official_fact">当前有效官方资料直接支持正式事实</label><label class="checkline"><input type="checkbox" name="major_course_change">已知重大课程变化（T=30并限制适用范围）</label><label class="checkline"><input type="checkbox" name="unresolved_conflict">存在未解决的实质性冲突</label><label class="checkline span-2"><input type="checkbox" name="confirm_reviewed">我已核查作者、出处、适用范围和内容使用许可（摘要/全文权限必选）</label></div>${permissionBasisFields({ id: "create", text: "选择摘要或全文许可时必填。写明授权方、许可条款或可追溯说明，避免填写私人联系方式。" })}${claimReviewFields(null, true)}${qualityReviewFields(null, true)}<div class="form-footer"><button class="btn btn-primary" type="submit">登记来源</button></div></form></div>`:"";
host.innerHTML=pageHeading("SOURCE REGISTRY","来源管理",titles.sources[1])+formHTML+`<div class="card"><div class="card-header"><div><h2 class="card-title">来源目录</h2><div class="card-subtitle">包括已获准来源、仅链接、转载归并及管理员待处理项。</div></div>${tag(`${data.results.length} 条`,"gray")}</div>${reviewQueue}<div class="result-list">${data.results.length?data.results.map(s=>`<article class="result-item" data-source-registry-row data-source-legacy="${Boolean(s.permission_review_required)}"><div class="result-top"><div><h3 class="result-title">${esc(s.title)}</h3><div class="result-meta"><span class="mono">${esc(s.source_code)}</span><span>${esc(sourceTypeLabel(s.source_type))}</span><span>${esc(s.course_name||"未指定课程")}</span></div></div><div class="tag-line">${statusTag(s.status)}${tag(permissionLabels[s.permission]||s.permission,s.permission==="prohibited"?"red":s.permission==="pending"?"amber":"blue")}${s.url?tag(linkStatusLabels[s.link_status]||"链接状态未知",s.link_status==="invalid"?"red":s.link_status==="verified"?"green":"amber"):""}${s.demo_data?tag("演示", "amber"):""}</div></div><p class="result-excerpt">${esc(s.content_excerpt || s.content_unavailable_reason || "未登记正文")}</p>${renderPermissionRecord(s)}<div class="result-actions"><button class="btn btn-ghost btn-inline" data-source-details="${s.id}">详情 / 评分</button>${s.can_review_claim && s.status === "active" && s.course_id && !s.duplicate_of_id
      && !s.content_unavailable_reason
      ? `<button class="btn btn-ghost btn-inline" data-edit-claim-review="${s.id}">核查主张与来源</button>` : ""}${s.duplicate_of_code?tag("转载 → "+s.duplicate_of_code,"purple"):""}${roleHas("admin")?`<button class="btn btn-ghost btn-inline" data-save-permission="${s.id}">更新许可</button>${s.url?`<select class="select link-status-select" data-link-status-id="${s.id}" style="max-width:170px;padding:6px;font-size:10px"><option value="unchecked" ${s.link_status==="invalid"?"disabled":""} ${s.link_status==="unchecked"?"selected":""}>待核验</option><option value="verified" ${s.link_status==="verified"?"selected":""}>已核验</option><option value="invalid" ${s.link_status==="invalid"?"selected":""}>链接失效</option></select><button class="btn btn-ghost btn-inline" data-save-link-status="${s.id}">更新链接状态</button>`:""}`:""}</div></article>`).join(""):emptyState("还没有来源","管理员可以登记已获准的外部回答、官方资料或来源链接。","↗")}</div><div class="table-foot">来源用途规则：待确认或禁止来源不会进入问答；仅链接资料只用于导航，不参与内容评分；转载应指向原始来源，不重复计分。</div></div>`;
  if (roleHas("admin")) {
    const form = $("source-create-form");
    bindSourceCreationBasis(form);
    const queue = $("source-legacy-queue");
    queue.addEventListener("change", () => {
      host.querySelectorAll("[data-source-registry-row]").forEach(row => {
        row.classList.toggle("hidden", queue.checked && row.dataset.sourceLegacy !== "true");
      });
      $("source-legacy-empty").classList.toggle("hidden", !queue.checked || pendingGrants > 0);
    });
    bindClaimReviewFields(form.querySelector("[data-claim-review]"), () => ({
      claim_group: form.elements.claim_group.value.trim(), term: form.elements.term.value.trim(),
      course_id: Number(form.elements.course_id.value) || null, url: form.elements.url.value.trim()
    }));
  }
  host.querySelectorAll("[data-edit-claim-review]").forEach(button => {
    button.addEventListener("click", () => readSourceForAction(
      button, `/sources/${button.dataset.editClaimReview}/registry`, source => openSourceClaimReview(host, source)
    ));
  });
  if (roleHas("admin")) {
    const form = $("source-create-form");
    const submit = form.querySelector('[type="submit"]');
    const duplicate = form.elements.duplicate_of_id;
    const duplicateError = form.querySelector("#source-duplicate-error");
    function clearDuplicateError() {
      duplicate.removeAttribute("aria-invalid");
      duplicateError.textContent = "";
    }
    duplicate.addEventListener("input", clearDuplicateError);
    let attempt;
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const body = Object.fromEntries(new FormData(form));
      for (const name of ["course_id", "duplicate_of_id"]) body[name] = body[name] ? Number(body[name]) : null;
      for (const name of ["official", "current_official_fact", "major_course_change", "unresolved_conflict", "confirm_reviewed"]) {
        body[name] = form.elements[name].checked;
      }
      for (const name of ["experience_date", "published_at", "obtained_at"]) body[name] = body[name] || null;
      body.claim_review = readClaimReview(form.querySelector("[data-claim-review]"));
      body.quality_review = readQualityReview(form);
      const payload = JSON.stringify(body);
      if (attempt?.payload !== payload) attempt = {payload, key: createRequestId()};
      submit.disabled = true;
      let result;
      try {
        result = await api("/sources", {method: "POST", headers: {"Idempotency-Key": attempt.key}, body});
      } catch (error) {
        if (form.isConnected && state.token === requestToken) {
          if (error.field === "duplicate_of_id" && Number(duplicate.value) === body.duplicate_of_id) {
            duplicate.setAttribute("aria-invalid", "true");
            duplicateError.textContent = error.message;
            duplicate.focus();
          } else {
            toast(error.message, true);
          }
        }
      } finally {
        submit.disabled = false;
      }
      if (!result || !form.isConnected || state.token !== requestToken) return;
      attempt = undefined;
      form.reset();
      clearDuplicateError();
      form.elements.permission.dispatchEvent(new Event("change"));
      const {source} = result;
      const saved = `来源已登记 · ${source.source_code}（ID ${source.id}） · ${statusLabels[source.status]} · ${permissionLabels[source.permission]}`;
      toast(saved);
      try {
        await renderSources(host);
      } catch (error) {
        if (form.isConnected && state.token === requestToken) toast(`${saved}。目录刷新失败，请重新加载。`, true);
      }
    });
  }
  bindSourceDetails(host, true);
  host.querySelectorAll("[data-save-permission]").forEach(button => {
    button.addEventListener("click", () => readSourceForAction(
      button, `/sources/${button.dataset.savePermission}/registry`,
      (source, opener) => openSourcePermissionDialog(host, source, opener)
    ));
  });
  host.querySelectorAll("[data-save-link-status]").forEach(button => {
    const id = button.dataset.saveLinkStatus;
    const source = data.results.find(item => String(item.id) === id);
    const select = host.querySelector(`[data-link-status-id="${id}"]`);
    select.addEventListener("change", () => {
      button.textContent = source.link_status === "invalid" && select.value === "verified" ? "核查并恢复链接" : "更新链接状态";
    });
    button.addEventListener("click", async () => {
      const value = select.value;
      if (source.link_status === "invalid" && value === "verified") {
        await readSourceForAction(button, `/sources/${id}/registry`, current => openSourceRestorationDialog(host, current));
        return;
      }
      const notes = { verified: "管理员已打开并核验原始链接", invalid: "管理员核查发现链接失效", unchecked: "重新核验链接状态" };
      const reason = prompt("请记录人工核验依据（必填；标记失效后将退出公开搜索与 AI 问答）", notes[value]);
      if (!reason) return;
      button.disabled = true;
      try {
        const result = await api(`/sources/${id}/link-status`, { method: "PUT", body: { link_status: value, reason, expected_updated_at: source.updated_at } });
        toast(result.message);
        if (button.isConnected) await renderSources(host);
      } catch (error) {
        toast(error.message, true);
      } finally {
        button.disabled = false;
      }
    });
  });
}

function credibilityTableBodies(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = JSON.stringify(row.ranking?.group || ["unscored"]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return [...groups.values()].map(group => {
    const first = group[0];
    const applicableTerm = first.agreement?.scope === "general_advice" ? "本课程一般建议" : first.term;
    const title = first.ranking
      ? [first.school, first.course_name, first.claim_group, applicableTerm].filter(Boolean).join(" · ")
      : "不计分的来源";
    return `<tbody><tr><th scope="rowgroup" colspan="7">${esc(title)}</th></tr>
      ${group.map(credibilityTableRow).join("")}</tbody>`;
  }).join("");
}

function credibilityTableRow(r) {
  return `<tr><td><strong>${esc(r.source_code||r.id)} · ${esc(r.title)}</strong><div class="small muted" style="margin-top:5px;overflow-wrap:anywhere">${[r.school || "未指定学校", r.course_name || "未指定课程", r.term || "未指定学期"].map(esc).join(" · ")}</div>${r.duplicate_of_id?`<div style="margin-top:5px">${tag("转载已归并","purple")}</div>`:""}</td><td>${r.score_a == null ? "—" : `<strong>${r.score_a}</strong>
      <div class="small muted">${esc(agreementText(r.agreement))}</div>`}</td><td>${r.score_s == null ? "—" : `<strong>${r.score_s}</strong>${qualityScoreDetail(r.quality_breakdown?.traceability, "评分依据")}`}</td><td>${r.score_t == null ? "—" : `<strong>${r.score_t}</strong>${r.timeliness
      ? `<div class="small muted">${esc(timelinessText(r.timeliness))}</div>` : ""}`}</td><td>${r.score_d == null ? "—" : `<strong>${r.score_d}</strong>${qualityScoreDetail(r.quality_breakdown?.completeness, "评分依据")}`}</td><td>${r.score==null?"—":`<strong>${Number(r.score).toFixed(1)}</strong><div class="score-bar"><span style="width:${Math.max(0,Math.min(100,r.score))}%"></span></div>`}</td><td>${scorePill(r.score,r.grade)}${credibilityBadge(r)}${credibilityRank(r)}<div class="small muted" style="margin-top:5px;max-width:230px">${esc((r.limitations||[]).join("；"))}</div></td></tr>`;
}

async function renderScoring(host) {
  const data = await api("/credibility");
  if (state.page !== "scoring") return;
  host.innerHTML=pageHeading("EVIDENCE QUALITY", "可信度评分表", titles.scoring[1], `<button class="btn btn-ghost" id="score-refresh">重新计算</button>`)+`<div class="notice" style="margin-bottom:16px"><span class="notice-icon">◎</span><div><strong>${esc(data.formula)}</strong><br>${esc(data.note)} 当前规则版本：${esc(data.rule_version)}。</div></div><div class="card"><div class="card-header"><div><h2 class="card-title">同类资料排序</h2><div class="card-subtitle">组内依次比较总分、独立来源数、日期及 S 分。各组按主张与适用范围区分。</div></div>${tag("A/S/T/D", "blue")}</div><div class="table-wrap"><table class="data-table"><thead><tr><th>来源</th><th>A 一致性</th><th>S 可追溯</th><th>T 时效</th><th>D 完整</th><th>总分 C</th><th>结论</th></tr></thead>${credibilityTableBodies(data.results)}</table></div><div class="table-foot">M1–M4 是需求文档中的合成演示例子。M1=87.5、M2=81.0、M4=57.0；M3 是 M2 的转载，不额外计分。示例采用 V1.0 默认权重和固定评分日 2026-10-14；新来源采用实际评分日。</div></div><div class="spacer-20"></div><div class="grid grid-2"><div class="card card-pad"><h2 class="card-title">四个评分维度</h2><div class="status-list" style="margin-top:13px"><div class="status-row"><span class="status-dot"></span><div><strong>A · 多来源一致性（${(data.weights.A * 100).toFixed(1)}%）</strong><p>独立来源数量与冲突状态；复制转载不增加佐证数量。</p></div></div><div class="status-row"><span class="status-dot"></span><div><strong>S · 来源可追溯性（${(data.weights.S * 100).toFixed(1)}%）</strong><p>可定位出处、作者/机构标识、来源类型与许可状态。</p></div></div><div class="status-row"><span class="status-dot"></span><div><strong>T · 时效性（${(data.weights.T * 100).toFixed(1)}%）</strong><p>平台内经验使用审核通过的实际经历日期。外部来源缺少经历日期时可使用发布日期。日期未知或课程有重大变化时计 30 分。</p></div></div><div class="status-row"><span class="status-dot"></span><div><strong>D · 内容完整性（${(data.weights.D * 100).toFixed(1)}%）</strong><p>课程、经历学期、具体场景和可执行细节。</p></div></div></div></div><div class="card card-pad"><h2 class="card-title">标签限制</h2><div class="status-list" style="margin-top:13px"><div class="status-row"><span class="status-dot"></span><div><strong>较高：80–100</strong><p>至少两份独立来源相互支持，或当前有效官方资料直接支持正式事实，且无重大冲突。单条主观经验最多为中等。</p></div></div><div class="status-row"><span class="status-dot"></span><div><strong>最可信参考</strong><p>同组至少有两个独立来源。达到 60 分的榜首资料须具备可评分日期、明确的来源类型和核验出处。同组有实质冲突时暂不授予。</p></div></div><div class="status-row"><span class="status-dot"></span><div><strong>暂不评分</strong><p>来源缺失、权限不足或适用范围不清时，不强行生成数字评分。</p></div></div></div></div></div>`;
  const refresh = $("score-refresh");
  refresh.addEventListener("click", async () => {
    refresh.disabled = true;
    refresh.textContent = "正在计算…";
    try {
      await renderScoring(host);
    } catch (error) {
      if (state.page === "scoring") toast(error.message, true);
    } finally {
      refresh.disabled = false;
      refresh.textContent = "重新计算";
    }
  });
}

async function renderFeedback(host) {
  if (!state.user) {
    const pendingReport = state.feedbackDraft;
    host.innerHTML = pageHeading("FEEDBACK LOOP", "反馈与纠错", titles.feedback[1]) +
      `<div class="card card-pad">${pendingReport ? `<div class="notice" style="margin-bottom:14px"><span class="notice-icon">⚑</span><div>你正在报告引用 [${esc(pendingReport.citation_no)}]（${esc(pendingReport.source_code || `来源 #${pendingReport.target_id}`)}）的问题。登录后会自动带入来源信息和问题类型。</div></div>` : ""}` +
      `${emptyState("请登录后提交反馈", "反馈提交需要可识别账号；反馈经审核后才可处理知识库。", "◇")}<div class="form-footer"><button class="btn btn-primary" id="feedback-login">登录</button></div></div>`;
    $("feedback-login").addEventListener("click", () => openLogin());
    return;
  }

  const requestToken = state.token;
  const data = await api("/feedback");
  const draft = state.feedbackDraft;
  let activeDraft = draft;
  const isReviewer = roleHas("reviewer", "admin");
  if (state.page !== "feedback" || state.token !== requestToken) return;

  const prefillTarget = draft ? draft.target_type : "";
  const prefillCategory = draft ? draft.category : "";
  const feedbackRows = data.results.length ? data.results.map(feedback => {
    const citationSummary = feedbackCitationSummary(feedback);
    const showSource = !feedback.citation_context || feedback.citation_context.state === "current";
    const sourceSummary = isReviewer && feedback.target_type === "source" && showSource
      ? `<div class="policy-callout" style="margin-top:9px">关联来源 #${esc(feedback.target_id)}
          <button class="btn btn-ghost btn-inline" type="button" data-feedback-source="${feedback.target_id}"
            data-source-feedback-id="${feedback.id}">查看关联来源详情</button></div>`
      : "";

    const contextBlock = citationSummary
      ? `<p class="policy-callout" data-citation-context>${esc(citationSummary)}</p>`
      : "";

    return `<article class="result-item" data-feedback-id="${feedback.id}"><div class="result-top"><div><h3 class="result-title">${esc(feedback.feedback_code)} · ${esc(feedbackCategoryLabels[feedback.category] || feedback.category)}</h3><div class="result-meta">${esc(feedbackTargetLabels[feedback.target_type] || feedback.target_type)} #${esc(feedback.target_id)} · ${prettyDate(feedback.created_at)}</div></div><div data-feedback-current-state>${feedback.reopened ? tag("已重新开启", "amber") : feedbackStatusTag(feedback.status)}</div></div><p class="result-excerpt">${esc(feedback.description)}</p>${contextBlock}${sourceSummary}${workflowProgress(feedback.workflow_progress, feedback.workflow_progress && feedback.status === "needs_more_evidence" ? "需要补证" : "")}${feedback.handling_note ? `<div class="policy-callout" style="margin-top:8px">最近处理意见：${esc(feedback.handling_note)}${feedback.handled_at ? `<div class="small muted">处理时间 ${esc(feedback.handled_at.replace("T", " ").slice(0, 16))}（UTC）</div>` : ""}${feedback.resolution_log_id ? `<div class="small muted">关联操作记录 #${esc(feedback.resolution_log_id)}</div>` : ""}</div>` : ""}${feedback.correction_recorded ? '<p class="small muted">已关联核验处理记录，原决定保留。</p>' : ""}${renderFeedbackClosure(feedback)}${renderFeedbackFollowup(feedback)}${feedback.verification_pilot ? feedbackVerificationPanel(feedback) : ""}${feedback.can_handle && ["pending","needs_more_evidence"].includes(feedback.status) ? `<div class="result-actions" data-feedback-review-actions><select class="select" data-feedback-state="${feedback.id}" style="max-width:180px"><option value="maintained">维持原样</option><option value="updated">已更正</option><option value="disputed">存在争议</option><option value="withdrawn">下架</option><option value="needs_more_evidence">需要补证</option></select><select class="select hidden" data-feedback-resolution="${feedback.id}" aria-label="关联处理记录" style="max-width:250px"></select><fieldset data-feedback-dispute="${feedback.id}" hidden><legend>争议依据</legend>
      <label>类别<select name="category" class="select"><option value="factual_conflict">事实冲突</option><option value="applicability">适用范围</option><option value="provenance">出处与许可</option></select></label>
      <label>下一步<select name="next_action" class="select"><option value="request_review">转复核</option><option value="retain_warning">保留争议提示</option></select></label>
      <label>关联的有效来源编号<input name="source_id" type="number" min="1" class="input"></label>
      <label>或已核验的失效操作编号<input name="proof_id" type="number" min="1" class="input"></label></fieldset>
      <input class="input" data-feedback-note="${feedback.id}" aria-label="处理理由" placeholder="处理理由（必填）" style="max-width:240px"><button class="btn btn-primary btn-inline" data-handle-feedback="${feedback.id}">处理</button></div><p class="small muted hidden" role="status" data-feedback-resolution-hint="${feedback.id}"></p>` : ""}</article>`;
  }).join("") : emptyState("暂无反馈记录", "有过时或引用不匹配的资料时，可在此提交给审核人员。", "◇");

  host.innerHTML = pageHeading("FEEDBACK LOOP", "反馈与纠错", titles.feedback[1]) +
    `<div class="grid grid-2"><div class="card card-pad"><div class="section-title-row"><h2>${draft ? "报告 AI 引用问题" : "提交纠错反馈"}</h2>${tag("P1", "amber")}</div>${draft ? feedbackPrefillNotice(draft) : ""}<form id="feedback-form"><div class="form-grid"><div class="field"><label class="field-label">目标类型</label><select class="select" name="target_type" ${draft ? "disabled" : ""}><option value="experience" ${(!draft || prefillTarget === "experience") ? "selected" : ""}>课程经验</option><option value="answer" ${prefillTarget === "answer" ? "selected" : ""}>AI回答</option><option value="source" ${prefillTarget === "source" ? "selected" : ""}>外部来源</option></select>${draft ? `<input type="hidden" name="target_type" value="${esc(draft.target_type)}" data-prefill-hidden>` : ""}</div><div class="field"><label class="field-label">目标 ID</label><input class="input" name="target_id" type="number" min="1" required value="${draft ? esc(draft.target_id) : ""}" ${draft ? "readonly" : ""}></div><div class="field span-2"><label class="field-label">问题类型</label><select class="select" name="category" ${draft ? "disabled" : ""}><option value="outdated" ${(!draft || prefillCategory === "outdated") ? "selected" : ""}>资料过时</option><option value="incorrect" ${prefillCategory === "incorrect" ? "selected" : ""}>内容错误</option><option value="irrelevant_citation" ${prefillCategory === "irrelevant_citation" ? "selected" : ""}>引用不相关</option><option value="privacy" ${prefillCategory === "privacy" ? "selected" : ""}>隐私问题</option><option value="other" ${prefillCategory === "other" ? "selected" : ""}>其他</option></select>${draft ? `<input type="hidden" name="category" value="${esc(draft.category)}" data-prefill-hidden>` : ""}</div><div class="field span-2"><label class="field-label">描述</label><textarea class="textarea" name="description" required minlength="5" maxlength="3000" placeholder="${draft ? "请说明该引用为何与问题不相关（至少5个字），审核员会据此核查。" : "说明哪里过时/错误、适用范围，以及可供审核的理由或出处。"}"></textarea></div></div><div class="form-footer"><button class="btn btn-primary" type="submit">提交反馈</button></div></form><div class="policy-callout" style="margin-top:13px">反馈会生成 ID 与状态。未经审核的反馈不会直接修改内容；处理结果将留痕。</div></div><div class="card"><div class="card-header"><div><h2 class="card-title">${isReviewer ? "待处理反馈" : "我的反馈"}</h2><div class="card-subtitle">${data.results.length} 条记录</div></div></div><div class="result-list">${feedbackRows}</div></div></div>`;

  bindFeedbackFollowups(host);
  bindFeedbackVerification(host);
  mountWorkflowAppeals(host);

  let lastRequest;
  const clearPrefill = $("feedback-prefill-clear");
  if (clearPrefill) {
    clearPrefill.addEventListener("click", () => {
      state.feedbackDraft = null;
      activeDraft = null;
      lastRequest = null;
      const form = $("feedback-form");
      form.querySelectorAll("[data-prefill-hidden]").forEach(input => input.remove());
      form.elements.target_type.disabled = false;
      form.elements.target_type.value = "experience";
      form.elements.target_id.readOnly = false;
      form.elements.target_id.value = "";
      form.elements.category.disabled = false;
      form.elements.category.value = "outdated";
      form.elements.description.maxLength = 3000;
      form.elements.description.placeholder = "说明哪里过时/错误、适用范围，以及可供审核的理由或出处。";
      $("feedback-prefill-notice")?.remove();
      const heading = form.closest(".card")?.querySelector("h2");
      if (heading) heading.textContent = "提交纠错反馈";
    });
  }

  if (draft) {
    const description = $("feedback-form").elements.description;
    if (description) description.focus();
  }

  $("feedback-form").addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const body = Object.fromEntries(formData.entries());
    const userDescription = String(body.description || "").trim();
    if (userDescription.length < 5) {
      toast("请至少填写5个字的反馈说明。", true);
      return;
    }
    body.target_id = Number(body.target_id);
    body.description = userDescription;
    if (activeDraft?.citation) body.citation = activeDraft.citation;
    if (!Number.isSafeInteger(body.target_id) || body.target_id <= 0) {
      toast("目标 ID 必须是有效的正整数。", true);
      return;
    }
    const payload = JSON.stringify(body);
    if (lastRequest?.payload !== payload) lastRequest = {payload, id: createRequestId()};
    body.request_id = lastRequest.id;
    const submitButton = form.querySelector('button[type="submit"]');
    submitButton.disabled = true;
    try {
      const result = await api("/feedback", { method: "POST", body });
      state.feedbackDraft = null;
      toast(`反馈已记录：${result.feedback_code}`);
      await renderFeedback(host);
    } catch (error) {
      toast(error.message, true);
    } finally {
      submitButton.disabled = false;
    }
  });

  host.querySelectorAll("[data-feedback-source]").forEach(button => {
    button.addEventListener("click", () => readSourceForAction(
      button, `/feedback/${button.dataset.sourceFeedbackId}/source`, showSourceDetail
    ));
  });

  bindFeedbackClosure(host);
  const resolutionActions = {
    "feedback.answer_correction": "提交者关联重新生成的回答",
    "experience.approve": "审核发布",
    "experience.unpublish": "经验下架",
    "source.permission.update": "来源许可或正文变更",
    "source.link_status.update": "来源链接状态变更",
  };
  host.querySelectorAll("[data-handle-feedback]").forEach(button => {
    const id = button.dataset.handleFeedback;
    const feedback = data.results.find(item => String(item.id) === id);
    const statusSelect = host.querySelector(`[data-feedback-state="${id}"]`);
    const resolutionSelect = host.querySelector(`[data-feedback-resolution="${id}"]`);
    const hint = host.querySelector(`[data-feedback-resolution-hint="${id}"]`);
    const disputeFields = host.querySelector(`[data-feedback-dispute="${id}"]`);
    const needsResolution = () => ["updated", "withdrawn"].includes(statusSelect.value);
    let request = 0;
    statusSelect.addEventListener("change", async () => {
      const sequence = ++request;
      const required = needsResolution();
      disputeFields.hidden = statusSelect.value !== "disputed";
      resolutionSelect.classList.toggle("hidden", !required);
      hint.classList.toggle("hidden", !required);
      resolutionSelect.replaceChildren();
      if (!required) return;
      hint.textContent = "正在读取处理记录…";
      try {
        const records = await api(`/feedback/${id}/resolutions?status=${statusSelect.value}`);
        if (sequence !== request || !resolutionSelect.isConnected) return;
        resolutionSelect.append(new Option("选择本次处理记录", ""));
        for (const entry of records.results) {
          const label = resolutionActions[entry.action] || entry.action;
          const time = entry.created_at.replace("T", " ").slice(0, 16);
          resolutionSelect.append(new Option(`#${entry.id} · ${label} · ${time} UTC`, entry.id));
        }
        hint.textContent = records.results.length ? "选择该反馈提交后产生的对应操作。"
          : "请先在审核工作台或来源管理中完成更正或下架。";
      } catch (error) {
        if (sequence === request) hint.textContent = error.message;
      }
    });
    button.addEventListener("click", async () => {
      const status = statusSelect.value;
      const note = host.querySelector(`[data-feedback-note="${id}"]`).value.trim();
      if (note.length < 2) { toast("请记录实际处理结果或维持原样的理由。", true); return; }
      const resolutionId = needsResolution() ? Number(resolutionSelect.value) : null;
      if (needsResolution() && !resolutionId) { toast("请选择已完成的对应处理记录。", true); return; }
      button.disabled = true;
      statusSelect.disabled = true;
      try {
        const dispute = status === "disputed" ? {
          category: disputeFields.querySelector('[name="category"]').value,
          next_action: disputeFields.querySelector('[name="next_action"]').value,
          source_id: Number(disputeFields.querySelector('[name="source_id"]').value) || null,
          proof_id: Number(disputeFields.querySelector('[name="proof_id"]').value) || null
        } : null;
        await api(`/feedback/${id}`, { method: "PATCH", body: {
          status, handling_note: note, resolution_log_id: resolutionId,
          expected_event_id: feedback.event_id, dispute
        } });
        toast("反馈处理已记录。");
        if (state.page === "feedback" && button.isConnected) await renderFeedback(host);
      } catch (error) {
        toast(error.message, true);
      } finally {
        button.disabled = false;
        statusSelect.disabled = false;
      }
    });
  });
}
function renderAuditOperationDetails(row) {
  if (row.action !== "experience.approve") {
    return `<pre style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(JSON.stringify(row.details, null, 2))}</pre>`;
  }
  const details = row.details || {};
  const flagLabel = value => typeof value === "boolean" ? (value ? "已标记" : "未标记") : "未记录";
  return `<dl class="audit-approval-details">
    <dt>主张 / 主题组</dt><dd>${esc(details.claim_group || "未记录")}</dd>
    <dt>通过理由</dt><dd>${esc(details.reason || "未填写")}</dd>
    <dt>未解决的实质性冲突</dt><dd>${flagLabel(details.unresolved_conflict)}</dd>
    <dt>重大课程变化</dt><dd>${flagLabel(details.major_course_change)}</dd>
  </dl>`;
}

const scoreDimensions = ["A", "S", "T", "D"];

function renderScoreConfig(config, error) {
  if (!config) {
    return `<div class="card card-pad"><h2 class="card-title">可信度评分权重</h2>
      <p class="notice warning" role="status">${esc(error)}</p>
      <button class="btn btn-ghost" type="button" id="score-config-reload">重新加载规则</button></div>`;
  }
  return `<div class="card card-pad">
    <div class="section-title-row"><h2>可信度评分权重</h2>${tag(config.version, "blue")}</div>
    <p class="small muted">当前公式：${esc(config.formula)}</p>
    <form id="score-config-form">
      <div class="form-grid">${scoreDimensions.map(key => `<div class="field">
        <label class="field-label" for="score-weight-${key}">${key} 权重</label>
        <input class="input" id="score-weight-${key}" type="number" min="0" max="1" step="any"
          name="${key}" value="${esc(config.weights[key])}" required></div>`).join("")}</div>
      <p class="field-hint">四项合计需为 1.0，容差 0.0001。启用新规则会保留旧版本。</p>
      <div class="form-footer"><button class="btn btn-ghost hidden" type="button" id="score-config-reload">重新加载规则</button>
        <button class="btn btn-primary" type="submit">保存新规则版本</button></div>
      <p class="small" id="score-config-status" role="status"></p>
    </form>
    <form id="score-archive-form">
      <div class="field"><label class="field-label" for="score-archive-version">历史规则版本</label>
        <select class="select" id="score-archive-version" required>
          <option value="">${config.archived_versions.length ? "请选择版本" : "暂无历史版本"}</option>
          ${config.archived_versions.map(version => `<option value="${esc(version)}">${esc(version)}</option>`).join("")}
        </select></div>
      <div class="form-footer"><button class="btn btn-ghost" type="submit" ${config.archived_versions.length ? "" : "disabled"}>查看规则</button></div>
      <p class="small" id="score-archive-status" role="status"></p>
    </form>
  </div>`;
}

function bindScoreConfig(host, config, token) {
  const active = () => state.page === "admin" && state.token === token;
  $("score-config-reload").addEventListener("click", () => {
    if (active()) renderAdmin(host).catch(error => toast(error.message, true));
  });
  if (!config) return;
  const form = $("score-config-form");
  const save = form.querySelector('button[type="submit"]');
  const status = $("score-config-status");
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (save.disabled) return;
    const weights = Object.fromEntries(scoreDimensions.map(key => [key, form.elements[key].valueAsNumber]));
    const proposed = scoreDimensions.map(key => `${key} ${weights[key]}`).join(" · ");
    if (!window.confirm(`确认从 ${config.version} 启用新权重？\n${proposed}`)) return;
    save.disabled = true;
    status.textContent = "正在保存评分规则…";
    try {
      const body = { ...weights, confirmed: true, expected_version: config.version };
      const result = await api("/admin/scoring-config", { method: "PUT", body });
      if (!active() || !form.isConnected) return;
      toast(`评分规则已更新：${result.version}`);
      $("score-config-reload").classList.remove("hidden");
      status.textContent = `已启用 ${result.version}。`;
      await renderAdmin(host);
    } catch (error) {
      if (!active() || !form.isConnected) return;
      status.textContent = error.message;
      if (error.status === 409) $("score-config-reload").classList.remove("hidden");
      else save.disabled = false;
    }
  });

  const archiveForm = $("score-archive-form");
  const archiveStatus = $("score-archive-status");
  let request = 0;
  archiveForm.addEventListener("submit", async event => {
    event.preventDefault();
    const version = $("score-archive-version").value;
    if (!version) return;
    const id = ++request;
    archiveStatus.textContent = "正在加载历史规则…";
    try {
      const rule = await api(`/admin/scoring-config?version=${encodeURIComponent(version)}`);
      if (active() && archiveForm.isConnected && id === request) archiveStatus.textContent = `${rule.version} · ${rule.formula}`;
    } catch (error) {
      if (active() && archiveForm.isConnected && id === request) archiveStatus.textContent = error.message;
    }
  });
}

function renderDeliveryChecklist() {
  const requirements = [
    ["CR-01 · CodeArts", "证据不足", "待提供真实工作日志、变更记录和人工复核结果。"],
    ["CR-02 · 云数据库 RDS", "待验收", "已有本地 SQLite 证据，待验证云数据库迁移、权限及备份恢复。"],
    ["CR-03 · 模型服务", "待验收", "已有离线和模拟测试，待使用获准模型完成真实评估。"],
    ["CR-04 · 智能体与 Skills", "证据不足", "已有交接指南，待提供资源创建和部署日志。"],
    ["CR-05 · Redis", "适用性未知", "待确认赛事或部署是否要求 Redis；如适用，须验证缓存失效和权限隔离。"],
    ["CR-06 · 部署与安全", "待验收", "待验证在线 Demo、HTTPS、健康检查和演示数据隔离。"],
    ["CR-07 · 交付与许可", "待补齐", "已有直接依赖许可说明；原创代码尚未选定公开许可证，待复核正式交付包。"],
    ["CR-08 · 云端验收", "待验收", "已有本地回归记录，待保存云端功能、模型及安全测试结果。"],
  ];
  return requirements.map(([title, status, detail]) =>
    `<div class="status-row"><span class="status-dot" aria-hidden="true"></span><div><strong>${esc(title)}</strong><p>${esc(detail)}</p></div>${tag(status, status === "适用性未知" ? "gray" : "amber")}</div>`
  ).join("");
}

async function renderAdmin(host) {
  if (!roleHas("admin")) {host.innerHTML=pageHeading("ADMIN & DELIVERY","管理与交付",titles.admin[1])+`<div class="card card-pad">${emptyState("管理员权限受限","角色维护、规则变更和完整操作日志仅管理员可访问。","⚙")}<div class="form-footer"><button class="btn btn-primary" id="admin-login">登录管理员</button></div></div>`;$("admin-login").addEventListener("click",()=>openLogin());return;}
  const requestToken = state.token;
  const [users, rule, metrics] = await Promise.all([
    api("/admin/users"), api("/admin/scoring-config").then(config => ({ config }), error => ({ error: error.message })),
    api("/admin/metrics"),
  ]);
  if (state.page !== "admin" || state.token !== requestToken || !roleHas("admin")) return;
  host.innerHTML=pageHeading("ADMIN & DELIVERY","管理与交付",titles.admin[1]) + renderAdminInsights(metrics) + `<div class="spacer-20"></div><div class="grid grid-2">${renderAdminUsers(users)}${renderScoreConfig(rule.config, rule.error)}</div><div class="spacer-20"></div><div class="card card-pad"><div class="section-title-row"><div><h2>操作日志</h2><p>按对象或记录编号查找操作和审核记录。</p></div><div class="heading-actions"><button id="logs-load" class="btn btn-ghost">查看操作日志</button></div></div><div class="divider"></div><div class="section-title-row"><h2>交付检查清单</h2>${tag("NFR-10 / AT-15", "amber")}</div><div class="status-list"><div class="status-row"><span class="status-dot"></span><div><strong>本地运行</strong><p>FastAPI + SQLite + 浏览器原生前端；生产/云端使用环境变量连接服务和数据库。</p></div>${tag("可本地验证","green")}</div><div class="status-row"><span class="status-dot"></span><div><strong>AI服务配置</strong><p>未配置 LLM_BASE_URL、LLM_API_KEY 和 LLM_MODEL 时，系统使用规则抽取和证据模板。</p></div>${tag("按环境","gray")}</div>${renderDeliveryChecklist()}</div><section id="logs-panel" class="hidden" aria-labelledby="logs-title"><div class="divider"></div><h2 class="card-title" id="logs-title">审计记录</h2><form id="logs-form" style="margin-top:12px"><div class="form-grid"><div class="field"><label class="field-label" for="log-target-type">对象类型</label><select class="select" id="log-target-type" name="target_type"><option value="">全部类型</option><option value="experience">课程经验</option><option value="source">来源</option><option value="feedback">反馈</option><option value="user">用户</option><option value="system_setting">系统设置</option><option value="course">课程</option><option value="course_application">课程申请</option><option value="maintenance_candidate">维护候选</option></select></div><div class="field"><label class="field-label" for="log-target-id">对象 ID</label><input class="input" id="log-target-id" name="target_id" maxlength="80"></div><div class="field"><label class="field-label" for="log-operation-id">操作记录 ID</label><input class="input" id="log-operation-id" name="operation_id" type="number" min="1" step="1"></div><div class="field"><label class="field-label" for="log-limit">每类显示条数</label><select class="select" id="log-limit" name="limit"><option value="20">20</option><option value="100" selected>100</option><option value="500">500</option></select></div></div><div class="form-footer"><button class="btn btn-primary btn-inline" type="submit">查询审计记录</button></div></form><div id="logs-output" aria-live="polite"></div></section></div>`;
  bindAdminUserActions(host, users);
  bindScoreConfig(host, rule.config, requestToken);
  const logsForm = $("logs-form");
  const logsOutput = $("logs-output");
  const logTime = value => value ? esc(value.replace("T", " ").slice(0, 19)) + " UTC" : "未记录";
  let logRequest = 0;

  async function loadAuditLogs() {
    const request = ++logRequest;
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(logsForm)) {
      if (value.trim()) params.set(key, value.trim());
    }
    logsOutput.textContent = "正在读取审计记录…";
    try {
      const data = await api(`/admin/logs?${params}`);
      if (request !== logRequest || !logsOutput.isConnected) return;
      const operations = data.operation_logs;
      const reviews = data.review_logs;
      if (!operations.length && !reviews.length) {
        logsOutput.innerHTML = emptyState("未找到审计记录", "可调整对象类型、对象 ID 或操作记录 ID。");
        return;
      }
      const limitNotice = data.has_more.operation_logs || data.has_more.review_logs
        ? `<p class="small muted">列表仅显示每类最近 ${data.limit} 条匹配记录。可缩小查询范围或增加显示条数。</p>` : "";
      const operationTable = operations.length ? `<div class="subsection-title">操作日志（${operations.length}）</div><div class="table-wrap"><table class="data-table"><thead><tr><th>记录 ID</th><th>时间</th><th>操作者</th><th>动作</th><th>目标</th><th>结果</th><th>细节</th></tr></thead><tbody>${operations.map(row => `<tr><td>${esc(row.id)}</td><td>${logTime(row.created_at)}</td><td>${esc(row.actor_id ?? "系统")}</td><td>${esc(row.action)}</td><td>${esc(row.target_type)} #${esc(row.target_id)}</td><td>${esc(row.result === "success" ? "成功" : row.result)}</td><td><details><summary>查看细节</summary>${renderAuditOperationDetails(row)}</details></td></tr>`).join("")}</tbody></table></div>` : "";
      const reviewTable = reviews.length ? `<div class="subsection-title">审核记录（${reviews.length}）</div><div class="table-wrap"><table class="data-table"><thead><tr><th>时间</th><th>审核员</th><th>经验 ID</th><th>动作</th><th>理由</th></tr></thead><tbody>${reviews.map(row => `<tr><td>${logTime(row.created_at)}</td><td>${esc(row.reviewer_id)}</td><td>${esc(row.experience_id)}</td><td>${esc(row.action)}</td><td>${esc(row.reason || "未填写")}</td></tr>`).join("")}</tbody></table></div>` : "";
      logsOutput.innerHTML = limitNotice + operationTable + reviewTable;
    } catch (error) {
      if (request === logRequest && logsOutput.isConnected) {
        logsOutput.innerHTML = `<p class="notice danger">审计记录读取失败。${esc(error.message)} 请重新查询。</p>`;
      }
    }
  }

  $("logs-load").addEventListener("click", () => {
    $("logs-panel").classList.remove("hidden");
    logsForm.elements.target_type.focus();
    loadAuditLogs();
  });
  logsForm.addEventListener("submit", event => {
    event.preventDefault();
    loadAuditLogs();
  });
  mountCourseCatalog(host);
  mountWorkflowExceptions(host);
  mountMaintenance(host);
}

function openLogin(username) {
  if (username) $("login-username").value = username;
  $("login-error").textContent = "";
  $("login-dialog").showModal();
}
async function tryRestoreUser() {
  if (!state.token) return;
  const token = state.token;
  try {
    const user = await api("/auth/me");
    if (state.token === token) setUser(user, token);
  } catch (error) {
    if (state.token === token && error.status === 401) signOut();
  }
}

function signOut(persist = true) {
  setUser(null, "", persist && localStorage.getItem("campus_token") === state.token);
  void renderPage();
}

window.addEventListener("storage", event => {
  if (event.key === "campus_token" && state.token && event.newValue !== state.token) signOut(false);
});

// Global event wiring
$("main-nav").addEventListener("click", e => { const btn = e.target.closest("[data-view]"); if (btn) navigate(btn.dataset.view); });
$("login-open").addEventListener("click", () => openLogin());
$("logout-button").addEventListener("click", async () => {
  if (!changeExperienceAccount()) return;
  const token = state.token;
  const button = $("logout-button");
  button.disabled = true;
  try {
    await api("/auth/logout", {method: "POST"});
    if (state.token === token) signOut();
  } catch (error) {
    if (state.token !== token) return;
    if (error.status === 401) signOut();
    else toast("未能撤销会话，请检查网络后重试。", true);
  } finally {
    button.disabled = false;
  }
});
$("login-close").addEventListener("click", () => $("login-dialog").close());
$("login-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (state.user && !changeExperienceAccount()) return;
  const button = event.currentTarget.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    const result = await api("/auth/login", {method: "POST",
      body: {username: $("login-username").value.trim(), password: $("login-password").value}});
    const pending = state.user ? null : state.feedbackDraft;
    setUser(result.user, result.access_token);
    if (pending && pending.target_type === "source" && pending.category === "irrelevant_citation") {
      state.feedbackDraft = pending;
      state.page = "feedback";
    }
    $("login-password").value = "";
    $("login-dialog").close();
    await renderPage();
  } catch (error) {
    $("login-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
$("dismiss-banner").addEventListener("click", () => {
  state.dismissDemo = true;
  $("demo-banner").classList.add("hidden");
});
window.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("detail-dialog").open)$("detail-dialog").close();});

window.addEventListener("hashchange", () => {
  const link = takePasswordLink();
  if (link) openPasswordLink(link);
});

(async function init(){
  const passwordLink = takePasswordLink();
  try {
    const health = await api("/health");
    state.demoMode = health.demo_mode === true;
    $("mode-chip").classList.toggle("hidden", !state.demoMode);
  } catch (_) { $("page-content").innerHTML = `<div class="card card-pad"><h1>本地服务未启动</h1><p>请根据项目 README 在 backend 目录运行服务，然后刷新此页面。</p></div>`; return; }
  api("/auth/demo-accounts").then(data => {
    const panel = $("demo-login-choices");
    if (!data.local_demo_only || !data.accounts.length) return;
    const list = panel.querySelector(".quick-role-list");
    for (const account of data.accounts) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "quick-role";
      button.dataset.user = account.username;
      button.textContent = account.label;
      button.onclick = () => {
        $("login-username").value = account.username;
        $("login-password").focus();
      };
      list.append(button);
    }
    panel.hidden = false;
  }).catch(() => {});
  await tryRestoreUser(); renderHeader(); await renderPage();
  if (passwordLink) openPasswordLink(passwordLink);
})();
