function mountAnswerVoting(resultHost, result) {
  const section = document.createElement("section");
  section.className = "card-pad";
  section.setAttribute("aria-label", "回答评价");
  resultHost.append(section);
  if (!result.can_vote) {
    section.innerHTML = '<p class="small muted">登录后提问，即可评价该次回答。</p>';
    return;
  }
  section.innerHTML = `
    <p id="answer-vote-label">这个回答有帮助吗？</p>
    <div class="result-actions" role="group" aria-labelledby="answer-vote-label">
      <button class="btn btn-ghost btn-inline" type="button" data-vote="helpful" aria-pressed="false">有帮助</button>
      <button class="btn btn-ghost btn-inline" type="button" data-vote="unhelpful" aria-pressed="false">没帮助</button>
    </div>
    <p class="small" role="status"></p>`;
  const buttons = [...section.querySelectorAll("[data-vote]")];
  const status = section.querySelector('[role="status"]');
  let submitting = false;
  buttons.forEach(button => button.addEventListener("click", async () => {
    if (submitting || button.getAttribute("aria-pressed") === "true") return;
    submitting = true;
    buttons.forEach(option => { option.disabled = true; });
    status.textContent = "正在保存评价…";
    try {
      const saved = await api(`/answers/${result.answer_id}/vote`, {
        method: "PUT", body: { vote: button.dataset.vote }
      });
      buttons.forEach(option => {
        const selected = option.dataset.vote === saved.vote;
        option.setAttribute("aria-pressed", String(selected));
        option.classList.toggle("btn-primary", selected);
        option.classList.toggle("btn-ghost", !selected);
      });
      status.textContent = "已保存评价，可以修改。";
    } catch (error) {
      status.textContent = `${error.message} 请重试。`;
    } finally {
      buttons.forEach(option => { option.disabled = false; });
      submitting = false;
    }
  }));
}

function renderAdminInsights(metrics) {
  const votes = metrics.answer_votes;
  const totals = [
    ["已发布经验", metrics.published_experiences],
    ["待审核经验", metrics.pending_review],
    ["有效许可来源", metrics.active_permitted_sources],
    ["反馈总数", metrics.feedback_total],
    ["待处理反馈", metrics.feedback_pending]
  ];
  const cards = totals.map(([label, count]) => `<div class="card metric-card">
    <div class="metric-top">${label}</div><div class="metric-value">${esc(count)}</div>
  </div>`).join("");
  const gapRows = metrics.knowledge_gaps.map(row => `<tr>
    <td>${esc(row.school || "—")}</td><td>${esc(row.course_name || "未归类")}</td>
    <td>${esc(row.term || "未归类")}</td><td>${esc(row.count)}</td>
  </tr>`).join("");
  const gaps = gapRows ? `<div class="table-wrap"><table class="data-table">
    <thead><tr><th scope="col">学校</th><th scope="col">课程</th><th scope="col">学期</th><th scope="col">证据不足次数</th></tr></thead>
    <tbody>${gapRows}</tbody>
  </table></div>` : '<p class="small muted">这段时间没有记录到证据不足的问答。</p>';
  const feedback = metrics.feedback_by_category.length
    ? `<ul class="small">${metrics.feedback_by_category.map(row =>
      `<li>${esc(feedbackCategoryLabels[row.category] || "其他")} · ${esc(row.count)} 条</li>`).join("")}</ul>`
    : '<p class="small muted">这段时间没有收到反馈。</p>';
  return `<section aria-label="管理统计">
    <div class="grid grid-3">${cards}</div>
    <p class="small muted">经验统计仅含已启用课程。待处理反馈包括待审核和待补充证据。</p>
    <div class="grid grid-2" style="margin-top:16px">
      <section class="card card-pad" aria-labelledby="admin-qa-votes">
        <h2 id="admin-qa-votes">AI 回答评价</h2>
        <p class="small muted">近 ${esc(metrics.window_days)} 天生成的回答</p>
        <ul class="small"><li>有帮助 · ${esc(votes.helpful)} 条</li><li>没帮助 · ${esc(votes.unhelpful)} 条</li>
          <li>未评价 · ${esc(votes.unrated)} 条</li></ul>
      </section>
      <section class="card card-pad" aria-labelledby="admin-feedback-summary">
        <h2 id="admin-feedback-summary">反馈分类</h2>
        <p class="small muted">近 ${esc(metrics.window_days)} 天收到的反馈</p>${feedback}
      </section>
    </div>
    <section class="card card-pad" style="margin-top:16px" aria-labelledby="admin-knowledge-gaps">
      <h2 id="admin-knowledge-gaps">知识缺口</h2>
      <p class="small muted">近 ${esc(metrics.window_days)} 天按课程和学期统计的证据不足次数。${esc(metrics.privacy_note)}</p>
      ${gaps}
    </section>
  </section>`;
}
