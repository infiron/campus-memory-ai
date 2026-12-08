function mountAnswerHistory(host) {
  const launcher = host.querySelector("#qa-history-open");
  if (!launcher) return;
  const token = state.token;
  host.insertAdjacentHTML("beforeend", `<dialog class="dialog-card qa-history-dialog" id="qa-history-dialog"
    aria-labelledby="qa-history-title">
    <div class="section-title-row">
      <h2 id="qa-history-title">历史问答</h2>
      <button class="btn btn-ghost btn-inline" type="button" data-close-history autofocus>关闭</button>
    </div>
    <div data-answer-history></div>
  </dialog>`);
  const dialog = host.querySelector("#qa-history-dialog");
  const body = dialog.querySelector("[data-answer-history]");
  let sequence = 0;

  function current(request) {
    return dialog.open && dialog.isConnected && state.token === token && state.page === "qa" && request === sequence;
  }

  function useQuestion(answer) {
    const question = host.querySelector("#qa-question");
    const course = host.querySelector("#qa-course");
    const term = host.querySelector("#qa-term");
    const notice = host.querySelector("#qa-history-scope");
    const courseId = answer.course_id == null ? "" : String(answer.course_id);
    course.value = [...course.options].some(option => option.value === courseId) ? courseId : "";
    course.dispatchEvent(new Event("change"));
    if (answer.term && ![...term.options].some(option => option.value === answer.term)) {
      term.add(new Option(answer.term, answer.term));
    }
    term.value = answer.term || "";
    notice.textContent = courseId && !course.value ? "原课程当前不可用。请核对课程范围后再提问。" : "";
    question.value = answer.question;
    dialog.close();
    question.focus();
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
    ${answer.citations.length ? `<h3 class="subsection-title">引用来源</h3>
      <ul class="qa-history-citations">${answer.citations.map(citation => `<li>
        <button class="btn btn-link" type="button" data-history-source="${citation.source_id}">
          ${esc(citation.title)} · ${esc(citation.source_code)}
        </button>
        ${scorePill(citation.credibility_score, citation.credibility_grade)}
      </li>`).join("")}</ul>` : ""}
    <div class="result-actions">
      <button class="btn btn-primary" type="button" data-use-history-question>使用原问题</button>
    </div>`;
    body.querySelector("[data-history-back]").addEventListener("click", () => load(page));
    body.querySelector("[data-use-history-question]").addEventListener("click", () => useQuestion(answer));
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

  dialog.querySelector("[data-close-history]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    if (!dialog.open) body.replaceChildren();
  });
  launcher.addEventListener("click", () => {
    dialog.showModal();
    load(1);
  });
}
