const experienceDraftChanges = new Map();
const draftFieldNames = ["difficulty", "assignments", "assessment", "advice"];
let experienceCreateAttempt = null;
let experienceSaving = false;
let experienceLeaveDialog = null;

function focusExperienceSection(section) {
  if (!section?.isConnected) return;
  const heading = section.querySelector("h2[tabindex], h3[tabindex]") || section;
  heading.focus({preventScroll: true});
  const topbar = document.querySelector(".topbar");
  if (topbar) section.style.scrollMarginTop = (Math.ceil(topbar.getBoundingClientRect().height) + 24) + "px";
  section.scrollIntoView({block: "start", behavior: "instant"});
}

async function refreshExperienceEditor(host) {
  // No loading placeholder replaces the full page while saving. Build the
  // revised form and draft together, then move focus once they are ready.
  if (!host.isConnected || state.page !== "submit") return;
  const sequence = ++renderSequence;
  const token = state.token;
  await renderSubmit(host);
  if (sequence !== renderSequence || token !== state.token || !host.isConnected || state.page !== "submit") return;
  mountCourseApplicationEntry(host);
  applyPageSectionSurfaces(host);
  focusExperienceSection(host.querySelector("#draft-editor"));
}

function warnBeforeLeavingDraft(event) {
  event.preventDefault();
  event.returnValue = "";
}

function hasUnappliedExperienceImport() {
  const panel = document.querySelector("[data-experience-import]");
  return panel?.dataset.ocrUnapplied === "true" || panel?.dataset.transientFile === "true" || panel?.dataset.extracting === "true";
}

function syncExperienceUnloadWarning() {
  if (experienceSaving || experienceDraftChanges.size || experienceCreateAttempt || pendingExperienceAttachments.size || hasUnappliedExperienceImport()) {
    window.addEventListener("beforeunload", warnBeforeLeavingDraft);
  } else {
    window.removeEventListener("beforeunload", warnBeforeLeavingDraft);
  }
}

function clearExperienceDraftSession() {
  experienceDraftChanges.clear();
  pendingExperienceAttachments.clear();
  failedExperienceAttachments.clear();
  savedAttachmentOptions.clear();
  experienceCreateAttempt = null;
  state.draft = null;
  syncExperienceUnloadWarning();
}

function changeExperienceAccount() {
  if (experienceSaving) {
    toast("正在保存经验，请等待保存完成。");
    return false;
  }
  if ((experienceDraftChanges.size || experienceCreateAttempt || pendingExperienceAttachments.size || hasUnappliedExperienceImport()) &&
    !confirm("退出或切换账号会丢弃本页未保存的经验编辑及待上传文件。已保存的草稿仍可在我的记录中查看。确定继续吗？")) {
    return false;
  }
  clearExperienceDraftSession();
  return true;
}

function leaveExperienceEditor(next) {
  if (experienceSaving) {
    toast("正在保存经验，请等待保存完成。");
    return;
  }
  const key = state.draft?.id ?? "new";
  const retryPending = key === "new" && experienceCreateAttempt;
  if (!experienceDraftChanges.has(key) && !retryPending && !pendingExperienceAttachments.has(key) && !hasUnappliedExperienceImport()) {
    next();
    return;
  }
  if (experienceLeaveDialog?.open) return;
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card";
  dialog.setAttribute("aria-labelledby", "experience-leave-title");
  dialog.innerHTML = `<form method="dialog">
    <h2 id="experience-leave-title">经验还有未保存的编辑或文件</h2>
    <p>可以留在这里编辑，或把编辑和待上传文件暂留在当前页面会话中。刷新或关闭页面会清除这些内容。尚未追加的 OCR 结果不会保留。</p>
    ${retryPending ? "<p>上次保存结果尚未确认。服务器已保存的草稿仍可在我的记录中查看。</p>" : ""}
    <div class="result-actions">
      <button class="btn btn-primary" value="stay" autofocus>继续编辑</button>
      <button class="btn btn-ghost" value="keep">保留并离开</button>
      <button class="btn btn-ghost" value="discard">放弃并离开</button>
    </div>
  </form>`;
  dialog.addEventListener("close", () => {
    const choice = dialog.returnValue;
    dialog.remove();
    experienceLeaveDialog = null;
    if (choice === "discard") {
      experienceDraftChanges.delete(key);
      pendingExperienceAttachments.delete(key);
      failedExperienceAttachments.delete(key);
      if (key === "new") experienceCreateAttempt = null;
      syncExperienceUnloadWarning();
    }
    if (choice === "keep" || choice === "discard") next();
  });
  experienceLeaveDialog = dialog;
  document.body.append(dialog);
  dialog.showModal();
}

function readExperienceInputs(form, names) {
  return Object.fromEntries(names.map(name => [name, form.elements[name].value]));
}

function trackExperienceInputs(form, key, names) {
  const initial = readExperienceInputs(form, names);
  const changes = experienceDraftChanges.get(key) || {};
  for (const name of names) {
    if (Object.hasOwn(changes, name)) form.elements[name].value = changes[name];
  }
  const track = () => {
    const pending = experienceDraftChanges.get(key) || {};
    for (const name of names) {
      const current = form.elements[name].value;
      if (current === initial[name]) delete pending[name];
      else pending[name] = current;
    }
    if (Object.keys(pending).length) experienceDraftChanges.set(key, pending);
    else experienceDraftChanges.delete(key);
    syncExperienceUnloadWarning();
  };
  form.addEventListener("input", track);
  form.addEventListener("change", track);
  return initial;
}

function clearSavedExperienceInputs(key, names) {
  const changes = experienceDraftChanges.get(key);
  if (!changes) return;
  for (const name of names) delete changes[name];
  if (!Object.keys(changes).length) experienceDraftChanges.delete(key);
}

function createRequestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
}

function bindExperienceDraftWorkflow(host, experience) {
  const rawForm = host.querySelector("#submit-form");
  const fieldsForm = host.querySelector("#draft-edit-form");
  const rawStatus = rawForm.querySelector("[data-draft-status]");
  const key = experience?.id ?? "new";
  const rawNames = ["course_id", "term", "experience_date", "raw_text", "author_visibility"];
  const initial = trackExperienceInputs(rawForm, key, rawNames);
  if (fieldsForm) trackExperienceInputs(fieldsForm, key, draftFieldNames);
  if (experienceDraftChanges.has(key)) rawStatus.textContent = "已恢复当前页面会话中未保存的编辑。";

  if (!experience?.course_locked) {
    const courseSelect = rawForm.elements.course_id;
    const unavailable = !courseSelect.value && experienceDraftChanges.get(key)?.course_id;
    if (unavailable && !experienceCreateAttempt) {
      rawStatus.textContent = "原先选择的课程已不可用，请重新选择。原文与学期仍保留。";
    }
  }

  function showCreateRetry(detail = "") {
    for (const name of rawNames) rawForm.elements[name].disabled = true;
    rawForm.querySelectorAll("[data-experience-import] input, [data-experience-import] button, [data-experience-import] textarea, [data-experience-import] select")
      .forEach(control => { control.disabled = true; });
    rawForm.querySelector('[type="submit"]').textContent = "重试保存原文";
    rawStatus.textContent = `${detail ? detail + " " : ""}上次保存结果尚未确认，请重试以找回同一草稿。`;
  }
  if (!experience && experienceCreateAttempt) showCreateRetry();

  async function runSave(status, progress, action, onError) {
    if (experienceSaving) return;
    experienceSaving = true;
    const controls = [rawForm, fieldsForm].filter(Boolean).flatMap(form => [...form.elements])
      .filter(element => !element.disabled);
    for (const element of controls) element.disabled = true;
    status.textContent = progress;
    syncExperienceUnloadWarning();
    try {
      await action();
    } catch (error) {
      status.textContent = error.message;
      onError?.(error);
    } finally {
      for (const element of controls) element.disabled = false;
      experienceSaving = false;
      if (!experience && experienceCreateAttempt && rawForm.isConnected) showCreateRetry(status.textContent);
      syncExperienceUnloadWarning();
    }
  }

  rawForm.addEventListener("submit", event => {
    event.preventDefault();
    if (!checkExperienceImportReady(host)) return;
    const inputs = readExperienceInputs(rawForm, rawNames);
    const body = { ...inputs, course_id: Number(inputs.course_id), experience_date: inputs.experience_date || null };
    const retrying = Boolean(experienceCreateAttempt);
    runSave(rawStatus, "正在保存原文…", async () => {
      let response;
      if (experience) {
        response = await api(`/experiences/${experience.id}`, {
          method: "PATCH", body
        });
      } else {
        experienceCreateAttempt ??= {
          id: createRequestId(), body
        };
        response = await api("/experiences", {
          method: "POST", headers: { "Idempotency-Key": experienceCreateAttempt.id },
          body: experienceCreateAttempt.body
        });
      }
      const saved = response.experience;
      if (!saved?.id) throw new Error("服务器未返回草稿编号。");
      if (!experience) experienceCreateAttempt = null;
      clearSavedExperienceInputs(key, rawNames);
      if (!["draft", "returned"].includes(saved.status)) {
        pendingExperienceAttachments.delete(key);
        failedExperienceAttachments.delete(key);
        state.draft = null;
        toast(`#EXP-${saved.id} 已保存，请在我的记录查看当前状态。`);
        goToPage("mine");
        return;
      }
      state.draft = saved;
      let attachmentNote = "";
      try {
        if (pendingExperienceAttachments.has(key)) rawStatus.textContent = "原文已保存，正在同步审核附件…";
        await savePendingExperienceAttachment(key, saved.id);
      } catch (error) {
        attachmentNote = " 原文已保存，但附件上传失败：" + error.message + "。请在原始审核附件区域重试。";
      }
      const processingNote = !saved.ai_processed_at && !saved.demo_data ? "整理结果尚未保存。" : "";
      await refreshExperienceEditor(host);
      toast(`原文已保存 · #EXP-${saved.id}。${processingNote}${attachmentNote}`);
    }, error => {
      if (!experience && !retrying && error.status >= 400 && error.status < 500 &&
        ![408, 409, 425, 429].includes(error.status)) experienceCreateAttempt = null;
    });
  });

  if (!fieldsForm) return;
  const fieldStatus = fieldsForm.querySelector("[data-draft-status]");
  fieldsForm.querySelector("#save-draft").addEventListener("click", () => {
    if (!checkExperienceImportReady(host)) return;
    const body = readExperienceInputs(fieldsForm, draftFieldNames);
    runSave(fieldStatus, "正在保存字段…", async () => {
      const response = await api(`/experiences/${experience.id}`, { method: "PATCH", body });
      state.draft = response.experience;
      clearSavedExperienceInputs(key, draftFieldNames);
      await refreshExperienceEditor(host);
      toast("字段已保存。");
    });
  });

  fieldsForm.addEventListener("submit", event => {
    event.preventDefault();
    if (!checkExperienceImportReady(host)) return;
    if (pendingExperienceAttachments.has(key)) {
      fieldStatus.textContent = "还有未上传的原始附件，请保存原文、重试上传或取消待上传文件后再送审。";
      return;
    }
    const changed = rawNames.find(name => rawForm.elements[name].value !== initial[name]);
    if (changed) {
      fieldStatus.textContent = changed === "raw_text" ? "原文还有未保存的编辑，请先保存原文再送审。"
        : "课程、学期、经历日期或公开署名有未保存的修改，请先保存再送审。";
      rawForm.elements[changed].focus();
      return;
    }
    const body = {
      ...readExperienceInputs(fieldsForm, draftFieldNames),
      experience_date: initial.experience_date || null,
      confirm: true,
      publication_authorized: fieldsForm.elements.publication_authorized.checked
    };
    runSave(fieldStatus, "正在等待附件分析并提交审核…", async () => {
      await waitForAttachmentAnalysis(key);
      const { experience: submitted } = await api(`/experiences/${experience.id}/confirm`, { method: "POST", body });
      experienceDraftChanges.delete(key);
      state.draft = null;
      await renderPage();
      toast(`#EXP-${submitted.id} 已送审，未审核前不会公开。`);
    });
  });
}


const aiReviewStates = {
  not_enrolled: "此版本未参加 AI 核查",
  queued: "待 AI 核查",
  running: "AI 核查中",
  completed: "AI 核查已完成",
  failed: "核查暂未完成",
  superseded: "核查结果已失效",
};

const aiReviewReasons = {
  privacy: "原文或确认字段可能含有个人信息，请检查后修订。",
  missing_details: "确认字段缺少可用细节。",
  insufficient: "没有发现可展示的原文对照片段，证据不足。",
  text_overlap: "发现相同的文字片段，供人工核对适用范围。",
  claims_ready: "已拆分原文主张并列出候选证据，供人工核对。",
  verification_finished: "已生成证据核验结果，供人工核对。",
  verification_unavailable: "核验暂不可用，仍可查看候选证据。",
  no_eligible_evidence: "已拆分原文主张，当前没有符合范围和用途的候选证据。",
  no_claims: "本次没有抽取到可展示的主张。",
  provider_timeout: "核查服务超时。",
  provider_error: "核查服务暂不可用。",
  invalid_output: "核查结果未通过格式或证据校验。",
  lease_expired: "上次核查中断。",
  submission_changed: "提交内容或状态已变更。",
  evidence_changed: "引用证据的版本或使用资格已变更。",
};

function renderAIReviewControl(exp) {
  if (!exp.ai_review_revision) return "";
  return `<section class="policy-callout" aria-label="AI 核查进度">
    <button class="btn btn-ghost btn-inline" type="button" data-ai-review="${exp.id}">查看 AI 核查进度</button>
    <div data-ai-review-panel aria-live="polite"></div>
  </section>`;
}


const aiReviewClaimCategoryLabels = {
  assessment_method: "考核方式", grade_weight: "成绩占比",
  assignment_requirement: "作业要求", lab_requirement: "实验要求", teaching_content: "教学内容",
  learning_difficulty: "学习难点", study_advice: "复习建议", other: "其他",
};

const aiReviewClaimScopeLabels = {
  term_specific: "限定学期", general_advice: "一般建议", personal: "个人感受", unresolved: "范围待确认",
};

const aiReviewClaimKindLabels = {fact: "可核查事实", subjective: "主观体验", advice: "学习建议", uncertain: "有待确认"};

const aiReviewEvidenceGroupLabels = {
  same_term: "同学期候选", historical: "历史学期参考",
  term_unverified: "学期未核实", general_advice: "已核查的通用建议",
};

const aiVerificationLabels = {
  independent_support: "已独立佐证",
  single_source_support: "有单一来源支持",
  source_support: "有来源支持 · 独立性待核实",
  conflict: "证据冲突",
  possible_conflict: "可能冲突 · 授课范围待确认",
  contradicted: "有证据与主张相反",
  insufficient: "证据不足",
  not_compared: "未进入事实核验",
};

const aiVerificationReasons = {
  scope_unresolved: "主张类型或适用范围不足以进行事实核验。",
  review_budget: "本次核验只覆盖了部分候选证据。",
  partial_evidence: "候选证据只涉及主张的一部分。",
  no_comparable_evidence: "当前缺少能直接比对的候选证据。",
};

function renderClaimVerification(result) {
  if (!result) return "";
  const stanceLabels = {supports: "支持", contradicts: "相反", partially_addresses: "部分涉及"};
  const citations = result.judgments.filter(item => item.quote).map(item =>
    `<li>${esc(stanceLabels[item.stance])} · 来源 #${esc(item.source_id)} · ${esc(aiReviewEvidenceGroupLabels[item.bucket])}
      <blockquote>${esc(item.quote)}</blockquote></li>`
  ).join("");
  const reason = aiVerificationReasons[result.reason];
  return `<h5>证据核验</h5><p><strong>${esc(aiVerificationLabels[result.verdict])}</strong></p>
    ${reason ? `<p>${esc(reason)}</p>` : ""}
    ${result.historical_difference ? "<p>历史学期存在差异，供比较。</p>" : ""}
    ${citations ? `<ul>${citations}</ul>` : ""}`;
}

const aiQualityStatusLabels = {
  passed: "内容检查通过", revision: "需复核此段内容", pending: "内容检查待完成",
};

function renderStructuredClaim(claim) {
  const scope = claim.scope;
  const reportedTerms = scope.reported_terms.join("、");
  const details = [
    aiReviewClaimScopeLabels[scope.type],
    scope.term ? "提交学期 " + scope.term : "",
    reportedTerms ? "原文提及 " + reportedTerms : "",
    scope.reason === "term_mismatch" ? "原文学期与提交范围需核对" : "",
    scope.reason === "term_unverified" ? "缺少可比较的标准学期" : "",
    scope.offering === "restriction_unverified" ? "原文限于特定班次或授课范围，待确认" : "",
  ].filter(Boolean).join(" · ");
  const evidence = Object.entries(aiReviewEvidenceGroupLabels).map(([bucket, label]) => {
    const passages = claim.evidence.filter(item => item.bucket === bucket);
    if (!passages.length) return "";
    return `<p><strong>${label}</strong></p><ul>${passages.map(item => `<li>
      来源 #${esc(item.source_id)}${item.term ? " · " + esc(item.term) : ""}
      ${item.offering_restricted ? " · 授课范围待确认" : ""}
      <blockquote>${esc(item.quote)}</blockquote>
      ${item.context !== item.quote ? `<details><summary>查看证据上下文</summary><p>${esc(item.context)}</p></details>` : ""}
    </li>`).join("")}</ul>`;
  }).join("");
  const status = claim.retrieval_status === "no_eligible_evidence" ? "当前无符合条件的候选证据。"
    : claim.retrieval_status === "not_compared" ? "此主张未进入事实比对。" : "";
  return `<li><strong>${esc(aiReviewClaimCategoryLabels[claim.category])} · ${esc(aiReviewClaimKindLabels[claim.kind])}</strong>
    <blockquote>${esc(claim.quote)}</blockquote>
    <p>${esc(details)}</p>
    ${claim.context ? `<details><summary>查看提交原文上下文</summary><p>${esc(claim.context)}</p></details>` : ""}
    ${claim.quality_status ? `<p>${esc(aiQualityStatusLabels[claim.quality_status])}</p>`
      : `${renderClaimVerification(claim.verification)}
      ${status ? `<p>${esc(status)}</p>` : `<h5>候选证据</h5>${evidence}`}`}
  </li>`;
}

const aiDecisionReasons = {
  mixed_verified: "事实主张、个人体验及学习建议已通过各自检查。",
  content_risk: "内容风险或未拆分的事实需要复核。",
  duplicate_risk: "可能存在搬用或同源证据，需要人工核查。",
  nonfactual_revision: "请核对课程相关性或补充具体可执行的建议。",
  publication_precondition: "当前经验不满足自动发布的前置条件。",
  privacy: "请人工核查可能的个人信息。",
  verification_unavailable: "核验暂不可用，转人工复核。",
  evidence_conflict: "证据相反或存在冲突，须人工核查。",
  full_fact_required: "全文须可核查，且只能包含一项事实主张。",
  scope_unresolved: "学期或授课范围待确认。",
  review_coverage: "本次核验未覆盖完整候选证据。",
  no_reviewed_context: "缺少可比较的课程资料，转人工复核。",
  automatic_request_used: "本轮已请求过补证，由审核员继续处理。",
  insufficient_independent_evidence: "现有独立来源不足，请补充获准使用的依据。",
  independent_threshold: "至少两个已核实的独立来源支持完整主张。",
  private_attachment_manual_review: "包含私有原始附件，须由审核员人工核对。",
};

function renderAIDecision(decision) {
  if (!decision) return "";
  const labels = {
    hold: "转人工复核",
    publish: decision.executed ? "已按合成试点规则发布" : "建议发布",
    request_evidence: decision.executed ? "已按合成试点规则请求补证" : "建议补充证据",
  };
  return `<p><strong>${esc(labels[decision.action])}</strong> · ${esc(aiDecisionReasons[decision.reason])}</p>`;
}

function renderStructuredClaimReview(review) {
  return `${renderAIDecision(review.decision)}<h4>原文主张与适用范围</h4>
    ${review.truncated ? "<p>部分原文超出本次抽取范围。</p>" : ""}
    ${renderUnresolvedQuotes(review)}
    ${review.claims.length ? `<ol>${review.claims.map(renderStructuredClaim).join("")}</ol>` : "<p>当前没有可展示的结构化主张。</p>"}`;
}


function renderUnresolvedQuotes(review) {
  const quotes = review.unresolved_quotes || [];
  return quotes.length ? `<p>以下原文片段需要进一步确认。</p><ul>
    ${quotes.map(quote => `<li><blockquote>${esc(quote)}</blockquote></li>`).join("")}</ul>` : "";
}

function renderContributorReview(review) {
  const claims = review.claims.map(claim => {
    const status = aiQualityStatusLabels[claim.quality_status] || aiVerificationLabels[claim.verdict] || "待核查";
    const reason = aiVerificationReasons[claim.reason];
    const links = claim.public_sources.map(source => {
      const label = source.stance === "supports" ? "支持来源" : "相反来源";
      return `<li><a href="/api/sources/${esc(source.id)}">${label} #${esc(source.id)}</a></li>`;
    }).join("");
    return `<li><strong>主张 ${esc(claim.id)} · ${esc(aiReviewClaimKindLabels[claim.kind])}</strong>
      <blockquote>${esc(claim.quote)}</blockquote><p>${esc(status)}</p>
      ${reason ? `<p>${esc(reason)}</p>` : ""}
      ${claim.supplement_requested ? "<p>请为此主张补充获准使用的依据。</p>" : ""}
      ${links ? `<ul>${links}</ul>` : ""}</li>`;
  }).join("");
  return `<details open><summary>我的主张核查结果</summary>${renderAIDecision(review.decision)}
    ${renderUnresolvedQuotes(review)}${claims ? `<ol>${claims}</ol>` : "<p>当前没有可展示的主张。</p>"}</details>`;
}

function renderAIReviewStatus(result) {
  const heading = esc(aiReviewStates[result.state] || "核查状态暂不可用");
  const note = aiReviewReasons[result.reason];
  const summary = `<p><strong>${heading}</strong>${note ? ` · ${esc(note)}` : ""}</p>`;
  if (result.contributor_review) return summary + renderContributorReview(result.contributor_review);
  if (!result.report) return summary;
  const scopeLabels = {same_term: "同学期", historical: "历史学期", general_advice: "通用建议", unknown: "学期未知"};
  const findings = result.report.findings.map(finding => `<li>来源 #${esc(finding.source_id)} · ${esc(scopeLabels[finding.scope] || "范围待确认")}<br>提交原文：${esc(finding.submission_quote)}<br>证据：${esc(finding.evidence_quote)}</li>`).join("");
  const content = result.report.claim_review ? renderStructuredClaimReview(result.report.claim_review)
    : findings ? `<ul>${findings}</ul>` : "";
  return `${summary}<details open><summary>AI 核查报告</summary><p>合成演示核查 · 修订 ${esc(result.revision)} · ${esc(result.policy_version)}</p>${content}</details>`;
}

const credibilityStates = {
  unavailable: "等待完整的 AI 核查",
  stale: "依据已变更，候选已失效",
  awaiting_confirmation: "等待逐项确认",
  confirmed: "候选已确认",
  conflict: "存在已确认的实质性冲突",
  held: "有待人工处理的问题",
  no_material_fact: "没有需计入一致性的事实",
};

const credibilityOutcomes = {
  assessed: "确认支持依据或证据不足",
  conflict: "确认存在未解决的冲突",
  dismissed_conflict: "确认相反证据不适用",
  unresolved: "适用范围或依据待确认",
};

function renderCredibilityCandidate(result) {
  const status = credibilityStates[result.state] || credibilityStates.unavailable;
  const score = result.score_a == null ? "" : ` · 一致性候选 A = ${esc(result.score_a)}`;
  let html = `<p tabindex="-1" data-ai-credibility-state><strong>${esc(status)}</strong>${score}</p>`;
  if (!result.claims) return html;
  if (result.current) {
    html += `<p>当前总分 ${esc(result.current.score)}（${esc(result.current.rule_version)}）
      ${result.score == null ? "" : ` · 合成候选总分 ${esc(result.score)}`}</p>
      <p>当前分项 · A ${esc(result.current.score_a)} · S ${esc(result.current.score_s)}
      · T ${esc(result.current.score_t)} · D ${esc(result.current.score_d)}</p>`;
  }
  if (result.quality_blocked) html += "<p>请先核查内容风险、未拆分事实或可能的转载。</p>";
  const suggestions = result.suggestions;
  const quotes = rows => rows.map(quote => `<blockquote>${esc(quote)}</blockquote>`).join("");
  html += `<details><summary>S / T / D 待核对依据</summary>
    <p>S 可追溯性 · ${suggestions.locator ? "已有站内来源" : "来源尚待发布"}
      ${suggestions.authorization_recorded ? " · 已记录发布授权" : ""}</p>
    <p>T 时效性 · 提交学期 ${esc(suggestions.term)}
      ${suggestions.reported_terms.length ? " · 原文 " + esc(suggestions.reported_terms.join("、")) : ""}
      ${suggestions.submitted_date ? " · 填报的经历日期 " + esc(suggestions.submitted_date) : ""}</p>
    <p>D 完整性 · 复核经历情境和可执行建议</p>
    ${quotes([...suggestions.scenario_quotes, ...suggestions.actionable_quotes])}
  </details>`;
  if (result.shared_origins.length) {
    html += `<p>可能同源，请核实：${esc(result.shared_origins.map(pair => pair.map(id => "#" + id).join(" / ")).join("、"))}</p>`;
  }
  for (const item of result.claims) {
    if (item.kind !== "fact") continue;
    html += `<p><strong>事实主张 ${esc(item.id)}</strong></p><blockquote>${esc(item.quote)}</blockquote>`;
    if (item.historical_difference) html += "<p>历史学期存在差异，供比较。</p>";
    if (!item.comparable) html += "<p>学期或授课范围待确认。</p>";
    if (item.opposition_ids.length) html += `<p>相反来源 ${esc(item.opposition_ids.map(id => "#" + id).join("、"))}</p>`;
    if (result.quality_blocked) continue;
    const saved = item.confirmation;
    const selected = saved?.outcome || (item.comparable && !item.opposition_ids.length ? "assessed" : "");
    const choices = Object.entries(credibilityOutcomes).map(([value, label]) =>
      `<option value="${value}"${value === selected ? " selected" : ""}>${label}</option>`).join("");
    const witnesses = item.support_ids.map(id => `<label><input type="checkbox" name="support" value="${id}"
      ${saved?.support_ids.includes(id) ? "checked" : ""}> 来源 #${id}</label>`).join(" ");
    html += `<form data-confirm-credibility="${esc(item.id)}" data-prior="${saved?.id || ""}">
      <fieldset><legend>确认事实主张 ${esc(item.id)}</legend>
      <label><input type="checkbox" name="material" ${saved?.material === false ? "" : "checked"}> 实质性主张</label>
      <p><label>核查结论 <select name="outcome" required><option value="">请选择</option>${choices}</select></label></p>
      ${witnesses ? `<p>确认支持来源</p><p>${witnesses}</p>` : "<p>当前没有可确认的支持来源。</p>"}
      <label>确认依据 <textarea class="textarea" name="basis" required minlength="2" maxlength="500" rows="2">${esc(saved?.basis || "")}</textarea></label>
      <button class="btn btn-ghost btn-inline" type="submit">保存主张确认</button>
      <p data-confirm-error role="alert"></p></fieldset></form>`;
  }
  if (result.activation) {
    html += `<form data-activate-credibility data-ids="${esc(result.activation.confirmation_ids.join(","))}"
      data-prior="${result.activation.prior_id || ""}">
      <button type="submit" class="btn btn-primary btn-inline">启用公开可信度评估</button>
      <p data-confirm-error role="alert"></p></form>`;
  }
  return html;
}

function bindCredibilityCandidate(host, experienceId, token) {
  const endpoint = "/experiences/" + experienceId + "/ai-credibility";
  const button = host.querySelector("[data-open-credibility]");
  const content = host.querySelector("[data-credibility-content]");
  const active = () => host.isConnected && state.token === token;
  function show(result, focus = false) {
    content.dataset.report = result.report_id || "";
    content.innerHTML = renderCredibilityCandidate(result);
    if (focus) content.querySelector("[data-ai-credibility-state]").focus();
  }
  button.addEventListener("click", async () => {
    button.disabled = true;
    content.textContent = "正在读取可信度候选…";
    try {
      const result = await api(endpoint);
      if (active()) show(result, true);
    } catch {
      if (active()) content.textContent = "暂时无法读取可信度候选，请重试。";
    } finally {
      button.disabled = false;
    }
  });
  content.addEventListener("submit", async event => {
    const form = event.target.closest("[data-confirm-credibility], [data-activate-credibility]");
    if (!form || !active()) return;
    event.preventDefault();
    const fields = new FormData(form);
    const save = form.querySelector("button[type=submit]");
    const note = form.querySelector("[data-confirm-error]");
    save.disabled = true;
    note.textContent = "";
    try {
      if (form.hasAttribute("data-activate-credibility")) {
        await api(endpoint + "/activation", {method: "POST", body: {
          report_id: Number(content.dataset.report), prior_id: Number(form.dataset.prior) || null,
          confirmation_ids: form.dataset.ids.split(",").map(Number),
        }});
        const updated = await api(endpoint);
        if (active() && form.isConnected) show(updated, true);
        return;
      }
      const result = await api(endpoint + "/" + form.dataset.confirmCredibility, {method: "PUT", body: {
        report_id: Number(content.dataset.report), prior_id: Number(form.dataset.prior) || null,
        material: fields.has("material"), outcome: fields.get("outcome"), basis: fields.get("basis"),
        support_ids: fields.getAll("support").map(Number),
      }});
      if (active() && form.isConnected) show(result, true);
    } catch (error) {
      if (active() && form.isConnected) note.textContent = error.message || "保存失败，请刷新后重试。";
    } finally {
      save.disabled = false;
    }
  });
}

function bindAIReviewControls(root) {
  const token = state.token;
  root.querySelectorAll("[data-ai-review]").forEach(button => {
    const panel = button.parentElement.querySelector("[data-ai-review-panel]");
    button.addEventListener("click", async () => {
      button.disabled = true;
      panel.textContent = "正在读取 AI 核查进度…";
      try {
        const result = await api("/experiences/" + button.dataset.aiReview + "/ai-review");
        if (!panel.isConnected || state.token !== token) return;
        panel.innerHTML = renderAIReviewStatus(result);
        if (result.credibility_pilot) {
          panel.insertAdjacentHTML("beforeend", `<section>
            <button class="btn btn-ghost btn-inline" type="button" data-open-credibility>查看可信度候选</button>
            <div data-credibility-content aria-live="polite"></div>
          </section>`);
          bindCredibilityCandidate(panel.lastElementChild, button.dataset.aiReview, token);
        }
        button.textContent = "刷新 AI 核查进度";
      } catch {
        if (panel.isConnected && state.token === token) panel.textContent = "暂时无法读取核查进度，请重试。";
      } finally {
        button.disabled = false;
      }
    });
  });
}
