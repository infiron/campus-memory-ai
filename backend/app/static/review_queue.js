const reviewQueueLabels = {
  pending_review: "待审核", published: "已发布管理", withdrawn: "已下架管理", rejected: "已拒绝管理"
};

function reviewTime(value) {
  return value ? new Date(`${value}Z`).toLocaleString("zh-CN", { hour12: false }) : "时间未记录";
}

function reviewSubmissionTime(experience) {
  return experience.submitted_at
    ? `提交审核时间 ${esc(reviewTime(experience.submitted_at))}`
    : `提交时间未记录 · 最近更新 ${esc(reviewTime(experience.updated_at))}`;
}

function reviewExperienceText(exp) {
  const hasSnapshot = exp.original_snapshot_kept && Boolean(exp.original_raw_text);
  const revised = hasSnapshot && exp.original_raw_text !== exp.raw_text;
  const currentLabel = revised ? "当前送审文本"
    : hasSnapshot ? "当前送审文本（与首次提交一致）" : "当前送审文本（首次提交原文未记录）";
  return `<div class="grid ${revised ? "grid-2 " : ""}review-texts">
    ${revised ? `<div class="policy-callout">
      <h3>首次提交原文</h3>
      <p>${esc(exp.original_raw_text)}</p>
    </div>` : ""}
    <div class="policy-callout">
      <h3>${currentLabel}</h3>
      <p>${esc(exp.raw_text)}</p>
    </div>
  </div>`;
}

function reviewExperienceMetadata(exp) {
  const attribution = value => value === "display_name" ? "显示账户昵称" : "匿名展示";
  const comparison = exp.metadata_comparison;
  const previous = comparison?.previous;
  const rows = [];
  if (previous && previous.course_id !== exp.course_id) {
    const course = value => [value.course_name, value.school].filter(Boolean).join(" · ");
    rows.push(["课程", course(previous), course(exp)]);
  }
  if (previous && previous.term !== exp.term) rows.push(["经历学期", previous.term, exp.term]);
  const previousDate = previous?.experience_date ?? null;
  if (previous && previousDate !== exp.experience_date) {
    rows.push(["经历日期", previousDate || "未知", exp.experience_date || "未知"]);
  }
  if (previous && previous.author_visibility !== exp.author_visibility) {
    rows.push(["公开署名", attribution(previous.author_visibility), attribution(exp.author_visibility)]);
  }
  return `<div class="review-metadata">
    <p class="small muted">公开署名：${attribution(exp.author_visibility)} · 经历日期：${esc(exp.experience_date || "未知")}</p>
    ${exp.status === "pending_review" ? '<p class="small muted">请核对经历日期与内容，再决定发布。日期未知时，时效性计 30 分。</p>' : ""}
    ${rows.length ? `<div class="policy-callout">
      <strong>${comparison.baseline === "published" ? "与上次发布相比" : "与首次提交相比"}</strong>
      <dl class="review-metadata-changes">
        ${rows.map(([field, before, after]) => `<dt>${field}</dt>
          <dd><span>修改前：${esc(before)}</span><span>现在：${esc(after)}</span></dd>`).join("")}
      </dl>
    </div>` : ""}
  </div>`;
}

function renderExperienceRevisionHistory(exp, open = false) {
  const groups = [
    { title: "下架与修订记录", entries: exp.withdrawal_history },
    { title: "拒绝与修订记录", entries: exp.rejection_history }
  ];
  const labels = { unpublish: "下架理由", reject: "拒绝理由", reopen_revision: "重新开启修订", reopen_rejected: "重新开启修订" };
  return groups.filter(group => group.entries?.length).map(group => `
    <details class="experience-revision-history" ${open ? "open" : ""}>
    <summary>${group.title}</summary>
    <ol class="experience-evidence-events">
      ${group.entries.map(entry => `<li>
        <strong>${labels[entry.action]}</strong>
        <span class="small muted">${esc(reviewTime(entry.created_at))}</span>
        <p>${esc(entry.reason)}</p>
      </li>`).join("")}
    </ol>
  </details>`).join("");
}

function reviewConfirmedFields(exp) {
  return `<div class="subsection-title">AI整理字段（贡献者已确认）</div><div class="grid grid-2"><div class="policy-callout">难点：${esc(exp.difficulty)}</div><div class="policy-callout">作业：${esc(exp.assignments)}</div><div class="policy-callout">考核：${esc(exp.assessment)}</div><div class="policy-callout">建议：${esc(exp.advice)}</div></div>`;
}

function reviewManagementCard(exp) {
  const reopening = exp.status !== "published";
  const action = { published: "unpublish", withdrawn: "reopen_revision", rejected: "reopen_rejected" }[exp.status];
  const history = exp.status === "withdrawn" ? exp.withdrawal_history : exp.rejection_history;
  const decision = exp.status === "withdrawn" ? "下架理由" : "拒绝理由";
  const reasonLabel = reopening ? "重新开启修订理由（必填）" : "下架理由（必填）";
  const buttonLabel = reopening ? "重新开启修订" : "下架";
  return `<div class="card card-pad review-card" data-review-id="${exp.id}" data-review-updated-at="${esc(exp.updated_at)}">
    <div class="section-title-row"><h2>${esc(exp.course_name)} · ${esc(exp.term)}</h2>${statusTag(exp.status)}</div>
    <div class="result-meta">#EXP-${exp.id} · 提交者 ${esc(exp.submitter_name)} · ${reviewSubmissionTime(exp)}</div>
    ${reviewExperienceMetadata(exp)}
    ${reviewExperienceText(exp)}${renderExperienceAttachments(exp)}
    ${reviewConfirmedFields(exp)}
    ${renderExperienceRevisionHistory(exp, reopening)}
    ${reopening && !history?.length && exp.review_reason ? `<p class="result-excerpt">${decision}：${esc(exp.review_reason)}</p>` : ""}
    ${renderExperienceEvidence(exp)}
    ${renderAIReviewControl(exp)}
    ${exp.reopen_block_reason ? `<p class="notice warning">${esc(exp.reopen_block_reason)}</p>` : `
      <label class="field"><span class="field-label">${reasonLabel}</span>
        <input class="input review-reason" maxlength="2000" required>
      </label>
      <div class="form-footer">
        <button class="btn ${reopening ? "btn-primary" : "btn-danger"} btn-inline" data-review-action="${action}">${buttonLabel}</button>
      </div>`}
  </div>`;
}

function reviewCard(exp) {
  if (exp.status !== "pending_review") return reviewManagementCard(exp);
  const recheck = exp.review_reason ? `<p class="notice warning">${esc(exp.review_reason)}</p>` : "";
  const resolution = exp.demo_data && roleHas("admin") ? `<label class="field">
    <span class="field-label">冲突解决依据（适用时）</span>
    <textarea class="textarea review-conflict-resolution" rows="2" maxlength="2000"></textarea>
    </label>` : "";
  return `<div class="card card-pad review-card" data-review-id="${exp.id}" data-review-updated-at="${esc(exp.updated_at)}"><div class="section-title-row"><div><h2 style="margin:0;font-size:15px">${esc(exp.course_name)} · ${esc(exp.term)}</h2><p>#EXP-${exp.id} · 提交者 ${esc(exp.submitter_name)} · ${reviewSubmissionTime(exp)}</p><p class="review-publication-authorization">${exp.publication_authorized_at ? `已确认发布授权 · ${esc(reviewTime(exp.publication_authorized_at))}` : "历史记录未留存发布授权声明"}</p></div>${statusTag(exp.status)}</div>${reviewExperienceMetadata(exp)}${reviewExperienceText(exp)}${renderExperienceAttachments(exp, false, true)}${renderExperienceRevisionHistory(exp, true)}${renderExperienceEvidence(exp)}${renderAIReviewControl(exp)}${recheck}${exp.privacy_warnings?.length?`<div class="notice warning" style="margin-top:10px"><span class="notice-icon">!</span><div>隐私检查提示：${esc(exp.privacy_warnings.join("、"))}。请先要求贡献者修订，系统会阻止直接发布。</div></div>`:""}${reviewConfirmedFields(exp)}<div class="form-grid" style="margin-top:14px"><div class="field"><label class="field-label">主张 / 主题组（通过时必填）</label><input class="input review-claim" placeholder="例如：线性代数-期末复习方法"></div><div class="field"><label class="field-label" for="review-reason-${exp.id}">处理理由（退回、拒绝、补证必填）</label><textarea id="review-reason-${exp.id}" class="textarea review-reason" rows="2" maxlength="2000"
        aria-describedby="review-reason-hint-${exp.id}" placeholder="说明审核结论、标记依据或需要补充的证据"></textarea>
      <div class="field-hint" id="review-reason-hint-${exp.id}" data-review-reason-hint aria-live="polite">通过时可选；勾选冲突或重大课程变化后必填。</div></div></div><div class="grid grid-2" style="margin-top:11px"><label class="checkline"><input type="checkbox" class="review-conflict">该主张存在尚未解决的实质性冲突（会降低一致性分并禁止“最可信参考”标签）</label><label class="checkline"><input type="checkbox" class="review-major-change">已知重大课程变化（时效分T=30，并限制适用范围）</label></div>${resolution}${claimReviewFields()}${qualityReviewFields()}<div class="form-footer"><button class="btn btn-success btn-inline" data-review-action="approve">通过并发布</button><button class="btn btn-ghost btn-inline" data-review-action="return">退回修改</button><button class="btn btn-ghost btn-inline" data-review-action="request_evidence">暂缓补证</button><button class="btn btn-danger btn-inline" data-review-action="reject">拒绝</button></div></div>`;
}

function bindReviewDecisions(resultsHost, refreshQueue) {
  const token = state.token;
  resultsHost.querySelectorAll(".review-card").forEach(card => {
    const buttons = card.querySelectorAll("[data-review-action]");
    if (!buttons.length) return;
    const reasonInput = card.querySelector(".review-reason");
    const conflict = card.querySelector(".review-conflict");
    const majorChange = card.querySelector(".review-major-change");
    const hint = card.querySelector("[data-review-reason-hint]");
    const claimPanel = card.querySelector("[data-claim-review]");
    const claimInput = card.querySelector(".review-claim");
    bindClaimReviewFields(claimPanel, () => ({
      experience_id: Number(card.dataset.reviewId), claim_group: claimInput.value.trim()
    }));

    function updateReasonRequirement() {
      const needsReason = conflict.checked || majorChange.checked;
      reasonInput.required = needsReason;
      reasonInput.removeAttribute("aria-invalid");
      hint.textContent = needsReason
        ? "已勾选审核标记。请说明标记依据及为何仍可发布。"
        : "通过时可选；勾选冲突或重大课程变化后必填。";
    }
    if (hint) {
      conflict.addEventListener("change", updateReasonRequirement);
      majorChange.addEventListener("change", updateReasonRequirement);
      reasonInput.addEventListener("input", () => reasonInput.removeAttribute("aria-invalid"));
      updateReasonRequirement();
    }

    async function submitDecision(event) {
      const button = event.currentTarget;
      const id = card.dataset.reviewId;
      const action = button.dataset.reviewAction;
      const reopening = ["reopen_revision", "reopen_rejected"].includes(action);
      const reason = reasonInput.value.trim();
      const claimGroup = (card.querySelector(".review-claim")?.value || "").trim();
      const unresolvedConflict = !!conflict?.checked;
      const majorCourseChange = !!majorChange?.checked;
      if (action !== "approve" && !reason) {
        toast(reopening ? "重新开启修订必须填写理由。" : "退回、拒绝、下架或暂缓补证必须填写理由。", true);
        return;
      }
      if (action === "approve" && claimGroup.length < 2) {
        toast("请填写该记录支持的具体主张/主题组。", true);
        return;
      }
      if (action === "approve" && (unresolvedConflict || majorCourseChange) && !reason) {
        toast("带审核标记发布时，请填写标记依据和通过理由。", true);
        reasonInput.setAttribute("aria-invalid", "true");
        reasonInput.focus();
        return;
      }
      const attachmentPanel = card.querySelector("[data-private-attachments]");
      if (action === "approve" && attachmentPanel && attachmentPanel.dataset.attachmentsLoaded !== "true") {
        toast("请先等审核附件读取完成，或点击附件区域刷新。", true);
        return;
      }
      const publicAttachmentIds = action === "approve" ? [...card.querySelectorAll("[data-review-publication]:checked")].map(el => Number(el.value)) : [];
      const publicOriginalIds = action === "approve" ? [...card.querySelectorAll("[data-review-original-publication]:checked")].map(el => Number(el.value)) : [];
      if (publicOriginalIds.some(id => !publicAttachmentIds.includes(id))) {
        toast("原文件公开须同时选择对应的附件文字。", true);
        return;
      }
      const authorizedCount = Number(attachmentPanel?.dataset.authorizedCount || 0);
      const approvedMessage = publicAttachmentIds.length ? `确定审核通过并公开该经验及已勾选的 ${publicAttachmentIds.length} 份附件文字，并公开 ${publicOriginalIds.length} 份原文件供预览及下载？其余原文件保持私有。`
        : authorizedCount ? `此经验有 ${authorizedCount} 份已授权附件，尚未勾选发布。本次仅公开经验原文，附件仍私有。确定继续？`
        : "确定审核通过并公开该经验？";
      const confirmation = {
        approve: approvedMessage, return: "确定退回该经验？", reject: "确定拒绝该经验？",
        request_evidence: "确定要求贡献者补充证据？收到回复后，经验会自动返回待审核。",
        unpublish: "确定下架？此经验将不再用于公开检索、评分或新的问答。"
      };
      const prompt = reopening ? "确定重新开启修订？原贡献者可以编辑草稿，重新审核通过前经验仍不公开。" : confirmation[action];
      if (!confirm(prompt)) return;
      buttons.forEach(control => { control.disabled = true; });
      try {
        await api(`/experiences/${id}/review`, { method: "POST", body: {
          action, reason, claim_group: claimGroup, expected_updated_at: card.dataset.reviewUpdatedAt,
          unresolved_conflict: unresolvedConflict,
          major_course_change: majorCourseChange,
          public_attachment_ids: publicAttachmentIds,
          public_original_attachment_ids: publicOriginalIds,
          conflict_resolution: action === "approve" ? card.querySelector(".review-conflict-resolution")?.value.trim() : undefined,
          claim_review: action === "approve" ? readClaimReview(claimPanel) : null,
          quality_review: action === "approve" ? readQualityReview(card) : null,
        } });
        if (resultsHost.isConnected && token === state.token) {
          const message = reopening ? "已重新开启修订，原贡献者可以编辑草稿。"
            : action === "request_evidence" ? "已请求贡献者补充证据。" : (action === "approve" && publicAttachmentIds.length ? "已发布经验及 " + publicAttachmentIds.length + " 份授权附件文字。" : "审核结果已记录。");
          const originalMessage = action === "approve" && publicOriginalIds.length ? " " + publicOriginalIds.length + " 份授权原文件也已公开。" : "";
          toast(message + originalMessage);
          await refreshQueue();
          // The dashboard badge is shared, but refreshing it must not turn a
          // committed review into an apparent failure.
          try {
            const dashboard = await api("/dashboard");
            if (token === state.token && state.page === "review") {
              const count = document.getElementById("review-count");
              if (count) count.textContent = dashboard.pending_review ?? "—";
            }
          } catch (_) { /* keep the successful review result */ }
        }
      } catch (error) {
        if (resultsHost.isConnected && token === state.token) toast(error.message, true);
      } finally {
        buttons.forEach(control => { control.disabled = false; });
      }
    }
    buttons.forEach(button => button.addEventListener("click", submitDecision));
  });
}

async function mountReviewQueue(host) {
  const form = host.querySelector("#review-filters");
  const resultsHost = host.querySelector("#experience-review-results");
  const tabs = host.querySelectorAll("[data-review-queue]");
  const courseSelect = form.elements.course_id;
  const token = state.token;
  let requestNumber = 0;
  let applied = { params: new URLSearchParams(), page: 1, queue: state.reviewQueue };

  function filterParams() {
    const params = new URLSearchParams();
    const term = form.elements.term.value.trim();
    const record = form.elements.experience_id;
    if (courseSelect.value) params.set("course_id", courseSelect.value);
    if (term) params.set("term", term);
    if (record.value.trim()) {
      const id = /^(?:#?EXP-)?(\d{1,19})$/i.exec(record.value.trim())?.[1];
      if (!id || /^0+$/.test(id)) {
        record.setCustomValidity("请输入有效的经验编号，例如 #EXP-12。");
        record.reportValidity();
        return null;
      }
      params.set("experience_id", id);
    }
    return params;
  }

  function populateCourses(courses) {
    const selected = courseSelect.value;
    const options = courses.map(course => new Option(
      `${course.name} · ${course.school}${course.code ? " · " + course.code : ""}${course.active ? "" : "（已停用）"}`,
      String(course.id)
    ));
    if (selected && !options.some(option => option.value === selected)) {
      options.push(new Option(courseSelect.selectedOptions[0]?.text || selected, selected));
    }
    courseSelect.replaceChildren(new Option("全部课程", ""), ...options);
    courseSelect.value = selected;
  }

  async function loadQueue(filters, focus = false) {
    if (!resultsHost.isConnected || token !== state.token || state.page !== "review") return;
    applied = filters;
    const sequence = ++requestNumber;
    const params = new URLSearchParams(filters.params);
    params.set("queue_status", filters.queue);
    params.set("page", String(filters.page));
    resultsHost.innerHTML = '<div class="card card-pad" role="status">正在读取审核队列…</div>';
    try {
      const data = await api(`/review/queue?${params}`);
      if (sequence !== requestNumber || !resultsHost.isConnected || token !== state.token) return;
      applied = { ...filters, page: data.page };
      populateCourses(data.courses);
      const summary = paginatedResultSummary(data, "共 0 条匹配记录");
      const queueTotal = data.total !== data.queue_total
        ? `<span>${esc(statusLabels[filters.queue])}共 ${data.queue_total} 条</span>` : "";
      const cards = data.count ? data.results.map(reviewCard).join("")
        : emptyState("没有匹配的审核记录", "可以调整课程、学期或经验编号。", "✓");
      resultsHost.innerHTML = `<div class="result-bar" id="review-summary" tabindex="-1" role="status">
        <strong>${summary}</strong>${queueTotal}
      </div><div class="grid">${cards}</div>${pageControls(data.page, data.total_pages, "审核队列分页")}`;
      bindReviewDecisions(resultsHost, () => loadQueue(applied));
      bindAIReviewControls(resultsHost);
      bindExperienceAttachments(resultsHost);
      if (focus) resultsHost.querySelector("#review-summary").focus();
      resultsHost.querySelectorAll("[data-page-number]").forEach(button => {
        button.addEventListener("click", () => {
          const latest = filterParams();
          if (!latest) return;
          const page = latest.toString() === filters.params.toString() ? Number(button.dataset.pageNumber) : 1;
          loadQueue({ params: latest, page, queue: filters.queue }, true);
        });
      });
    } catch (error) {
      if (sequence !== requestNumber || !resultsHost.isConnected || token !== state.token) return;
      resultsHost.innerHTML = `<div class="card card-pad">
        <div class="notice danger" role="alert">审核队列读取失败。${esc(error.message)}</div>
        <button class="btn btn-ghost" type="button" data-retry-review>重试读取</button></div>`;
      const retry = resultsHost.querySelector("[data-retry-review]");
      retry.addEventListener("click", () => loadQueue(filters, true));
      if (focus) retry.focus();
    }
  }

  form.elements.experience_id.addEventListener("input", () => form.elements.experience_id.setCustomValidity(""));
  form.addEventListener("submit", event => {
    event.preventDefault();
    const params = filterParams();
    if (params) loadQueue({ params, page: 1, queue: state.reviewQueue });
  });
  tabs.forEach(button => {
    button.addEventListener("click", () => {
      const params = filterParams();
      const queue = button.dataset.reviewQueue;
      if (!params || queue === state.reviewQueue) return;
      state.reviewQueue = queue;
      tabs.forEach(tab => tab.setAttribute("aria-pressed", String(tab === button)));
      loadQueue({ params, page: 1, queue });
    });
  });
  await loadQueue(applied);
}
