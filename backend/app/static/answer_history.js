function mountAnswerHistory(host) {
  const launcher = host.querySelector("#qa-history-open");
  if (!launcher) return;
  const token = state.token;
  const page = state.page;
  host.insertAdjacentHTML("beforeend", `<dialog class="dialog-card qa-history-dialog" id="qa-history-dialog"
    aria-labelledby="qa-history-title">
    <div class="section-title-row">
      <h2 id="qa-history-title">历史问答</h2>
      <button class="btn btn-ghost btn-inline" type="button" data-close-history autofocus>关闭</button>
    </div>
    <div data-answer-history></div>
  </dialog>
  <dialog class="dialog-card" id="qa-history-delete-dialog" aria-labelledby="qa-history-delete-title"
    aria-describedby="qa-history-delete-description">
    <h2 id="qa-history-delete-title">永久删除这条问答？</h2>
    <p id="qa-history-delete-description">问题、回答和引用快照将被永久删除，无法恢复。已提交的反馈仍会保留。</p>
    <p class="small" role="alert" data-delete-error></p>
    <form class="result-actions" method="dialog">
      <button class="btn btn-ghost" type="submit" data-cancel-delete autofocus>取消</button>
      <button class="btn btn-danger" type="button" data-confirm-delete>永久删除</button>
    </form>
  </dialog>`);
  const dialog = host.querySelector("#qa-history-dialog");
  const body = dialog.querySelector("[data-answer-history]");
  const confirmation = host.querySelector("#qa-history-delete-dialog");
  const confirmDelete = confirmation.querySelector("[data-confirm-delete]");
  const cancelDelete = confirmation.querySelector("[data-cancel-delete]");
  const deleteError = confirmation.querySelector("[data-delete-error]");
  let sequence = 0;
  let deletion = null;

  function current(request) {
    return dialog.open && dialog.isConnected && state.token === token && state.page === page && request === sequence;
  }

  async function useQuestion(answer) {
    dialog.close();
    if (page !== "qa") await goToPage("qa");
    if (state.token !== token || state.page !== "qa") return;
    const question = $("qa-question");
    if (!question) return;
    const course = $("qa-course");
    const term = $("qa-term");
    const notice = $("qa-history-scope");
    const courseId = answer.course_id == null ? "" : String(answer.course_id);
    course.value = [...course.options].some(option => option.value === courseId) ? courseId : "";
    course.dispatchEvent(new Event("change"));
    if (answer.term && ![...term.options].some(option => option.value === answer.term)) {
      term.add(new Option(answer.term, answer.term));
    }
    term.value = answer.term || "";
    notice.textContent = courseId && !course.value ? "原课程当前不可用。请核对课程范围后再提问。" : "";
    question.value = answer.question;
    question.focus();
  }

  function renderSavedScore(citation) {
    const states = {
      verified: "历史评分与排序已复算",
      missing: "历史复算资料不足",
      inconsistent: "历史复算校验失败，以下为原记录",
      unscored: "此引用原记录未评分",
    };
    const date = citation.score_reference_date?.slice(0, 10);
    const metadata = [citation.rule_version, date && `评分日 ${date}`, citation.score_formula].filter(Boolean);
    const components = ["A", "S", "T", "D"].map(key => {
      const points = citation[`score_${key.toLowerCase()}`];
      return `${key} ${points ?? "—"}`;
    });
    return `<p class="small muted">${esc(states[citation.replay_status] || states.missing)}</p>
      ${metadata.length ? `<div class="small muted">${esc(metadata.join(" · "))}</div>` : ""}
      ${citation.credibility_score != null ? `<div class="small muted">${esc(components.join(" · "))}</div>` : ""}
      ${credibilityBadge(citation)}${credibilityRank(citation)}`;
  }

  function renderAnswer(answer, page, request) {
    const scope = [answer.course_name, answer.term].filter(Boolean).join(" · ");
    body.innerHTML = `<div class="result-actions">
      <button class="btn btn-ghost btn-inline" type="button" data-history-back>返回历史列表</button>
    </div>
    <h3 class="qa-history-question" tabindex="-1" data-history-focus>${esc(answer.question)}</h3>
    ${scope ? `<p class="small muted">${esc(scope)}</p>` : ""}
    ${answer.evidence_unavailable
      ? `<p class="notice warning" role="status">${esc(answer.answer)}</p>`
      : `<div class="qa-answer">${esc(answer.answer)}</div>`}
    ${answer.replacement_answer_id ? `<p><button class="btn btn-ghost btn-inline" type="button" data-history-replacement>查看关联的更正回答</button></p>` : ""}
    ${answer.citations.length ? `<h3 class="subsection-title">引用来源</h3>
      <ul class="qa-history-citations">${answer.citations.map((citation, index) => `<li>
        <button class="btn btn-link" type="button" data-history-source="${citation.source_id}">
          ${esc(citation.title)} · ${esc(citation.source_code)}
        </button>
        ${citation.citation_use === "supplement" ? tag("补充参考", "amber") : ""}
        ${citation.scope_note ? `<p class="small muted">${esc(citation.scope_note)}</p>` : ""}
        ${scorePill(citation.credibility_score, citation.credibility_grade)}
        ${renderSavedScore(citation)}
        ${citation.timeliness ? `<div class="small muted">T ${citation.score_t} · ${esc(timelinessText(citation.timeliness))}</div>`
          : citation.score_t != null ? `<div class="small muted">T ${citation.score_t} · 日期依据未保存</div>` : ""}
        ${qualityScoreDetails(citation.quality_breakdown)}
        <button class="btn btn-ghost btn-inline" type="button" data-history-report="${index}">报告引用问题</button>
      </li>`).join("")}</ul>` : ""}
    <div class="result-actions">
      <button class="btn btn-primary" type="button" data-use-history-question>使用原问题</button>
      <button class="btn btn-ghost" type="button" data-delete-history-answer>永久删除</button>
    </div>`;
    body.querySelector("[data-history-back]").addEventListener("click", () => load(page));
    body.querySelector("[data-history-replacement]")?.addEventListener("click", () => load(page, answer.replacement_answer_id));
    body.querySelector("[data-use-history-question]").addEventListener("click", () => useQuestion(answer));
    body.querySelector("[data-delete-history-answer]").addEventListener("click", () => {
      deletion = { answer, page, request };
      deleteError.textContent = "";
      confirmation.showModal();
    });
    body.querySelectorAll("[data-history-report]").forEach(button => button.addEventListener("click", () => {
      if (current(request)) reportCitationIssue(answer, Number(button.dataset.historyReport));
    }));
    body.querySelectorAll("[data-history-source]").forEach(button => button.addEventListener("click", async () => {
      try {
        const source = await api(`/sources/${button.dataset.historySource}`);
        if (current(request)) showSourceDetail(source);
      } catch (error) {
        if (current(request)) toast(error.message, true);
      }
    }));
  }

  function renderList(data) {
    if (!data.count) {
      body.innerHTML = `<p role="status" tabindex="-1" data-history-focus>还没有历史问答。登录后提交的问题会显示在这里。</p>`;
      return;
    }
    body.innerHTML = `<p class="small muted" tabindex="-1" data-history-focus>${paginatedResultSummary(data, "")}</p>
      <ul class="qa-history-list">${data.results.map(item => `<li>
        <button class="btn btn-ghost qa-history-item" type="button" data-history-id="${item.id}">
          <span>${esc(item.question)}</span>
          <small>${esc([item.course_name, item.term, item.created_at ? prettyDate(item.created_at + "Z") : ""]
            .filter(Boolean).join(" · "))}</small>
        </button>
      </li>`).join("")}</ul>
      ${pageControls(data.page, data.total_pages, "历史问答分页")}`;
    body.querySelectorAll("[data-history-id]").forEach(button => button.addEventListener("click", () => {
      load(data.page, button.dataset.historyId);
    }));
    body.querySelectorAll("[data-page-number]").forEach(button => button.addEventListener("click", () => {
      load(Number(button.dataset.pageNumber));
    }));
  }

  async function load(page, answerId = null) {
    const request = ++sequence;
    body.innerHTML = '<p role="status">正在读取历史问答…</p>';
    try {
      const result = await api(answerId ? `/answers/${answerId}` : `/answers?page=${page}`);
      if (!current(request)) return;
      if (answerId) renderAnswer(result, page, request);
      else renderList(result);
      body.querySelector("[data-history-focus]").focus();
    } catch (error) {
      if (!current(request)) return;
      body.innerHTML = `<p class="notice danger" role="alert">${esc(error.message)}</p>
        <div class="result-actions">
          <button class="btn btn-ghost" type="button" data-history-retry>重试读取</button>
          ${answerId ? '<button class="btn btn-ghost" type="button" data-history-back>返回历史列表</button>' : ""}
        </div>`;
      const retry = body.querySelector("[data-history-retry]");
      retry.addEventListener("click", () => load(page, answerId));
      body.querySelector("[data-history-back]")?.addEventListener("click", () => load(page));
      retry.focus();
    }
  }

  confirmDelete.addEventListener("click", async () => {
    if (!deletion || confirmDelete.disabled) return;
    const { answer, page, request } = deletion;
    if (!current(request)) return;
    confirmDelete.disabled = cancelDelete.disabled = true;
    deleteError.textContent = "";
    try {
      await api(`/answers/${answer.id}`, { method: "DELETE" });
    } catch (error) {
      if (error.status !== 404) {
        deleteError.textContent = error.message;
        return;
      }
    } finally {
      confirmDelete.disabled = cancelDelete.disabled = false;
    }
    confirmation.close();
    if (!dialog.isConnected || state.token !== token) return;
    const output = host.querySelector("#qa-result");
    if (output.dataset.answerId === String(answer.id)) {
      delete output.dataset.answerId;
      output.innerHTML = emptyState("已删除历史回答", "提交新的问题后，这里会显示回答与引用。");
      const question = host.querySelector("#qa-question");
      if (question.value.trim() === answer.question.trim()) question.value = "";
    }
    toast("已永久删除这条问答。");
    if (current(request)) load(page);
  });
  confirmation.addEventListener("cancel", event => {
    if (confirmDelete.disabled) event.preventDefault();
  });
  confirmation.addEventListener("close", () => { deletion = null; });
  dialog.querySelector("[data-close-history]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    if (!dialog.open) body.replaceChildren();
  });
  launcher.addEventListener("click", () => {
    dialog.showModal();
    load(1);
  });
}
