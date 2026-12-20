function feedbackVerificationPanel(feedback) {
  const open = ["pending", "needs_more_evidence"].includes(feedback.status);
  return `<section class="policy-callout" data-feedback-verification="${feedback.id}">
    <h4>AI 反馈复核（合成试点）</h4>
    <button class="btn btn-ghost btn-inline" type="button" data-show-feedback-verification>查看复核报告</button>
    ${open ? '<button class="btn btn-ghost btn-inline" type="button" data-run-feedback-verification>运行复核</button>' : ""}
    <div role="status" data-feedback-verification-result></div></section>`;
}

function bindFeedbackVerification(host) {
  const token = state.token;
  const labels = {
    evidence_unavailable: "原引用依据不可用", version_unknown: "原引用版本未知",
    citation_only: "待定位准确原文", incorrect_quote: "引用原文不符",
    citation_scope_mismatch: "引用课程不匹配", scope_unresolved: "适用范围待确认",
    insufficient: "证据不足", irrelevant_evidence: "检索证据与主张不相关",
    historical_difference: "发现跨学期差异", comparable_contradiction: "发现同学期矛盾",
    learning_advice: "学习建议", subjective_experience: "个人体验",
    independent_support: "独立来源支持", source_support: "来源支持，独立性待核实",
    single_source_support: "单来源支持"
  };
  host.querySelectorAll("[data-feedback-verification]").forEach(panel => {
    const id = panel.dataset.feedbackVerification;
    const result = panel.querySelector("[data-feedback-verification-result]");
    const buttons = [...panel.querySelectorAll("button")];
    const path = `/feedback/${id}/verification`;
    function render(report) {
      const actions = (report?.governance || []).map(receipt => receipt.action === "request_evidence"
        ? "已自动发送补证请求。" : "发布依赖已失效，相关经验已暂停公开。").join(" ");
      if (!report || report.state !== "completed") {
        const messages = {stale: "复核依据已变更，请刷新后重试。", running: "复核进行中。",
          unavailable: "复核暂不可用，请继续人工处理。"};
        result.textContent = report ? [messages[report.state], actions].filter(Boolean).join(" ") : "暂无复核报告。";
        return;
      }
      result.innerHTML = `${actions ? `<p>${esc(actions)}</p>` : ""}<p><strong>${esc(labels[report.finding] || report.finding)}</strong>
        ${report.target.source_term ? ` · 来源适用学期 ${esc(report.target.source_term)}` : ""}</p>
        ${report.comparisons?.map(claim => `<div><p>${esc(labels[claim.finding] || claim.finding)}
          ${claim.shared_origin_warning ? " · 可能同源" : ""}</p>
          ${claim.evidence.filter(row => row.quote).map(row => `<p>来源 #${esc(row.source_id)} · ${esc(row.term)}
          · ${esc(row.quote)}</p>`).join("")}</div>`).join("") || ""}
        ${report.recommendation && !actions ? `<p>${esc(report.recommendation)}</p>
          <button class="btn btn-ghost btn-inline" type="button" data-copy-feedback-recommendation>填入补证理由</button>` : ""}`;
      result.querySelector("[data-copy-feedback-recommendation]")?.addEventListener("click", () => {
        const card = panel.closest("[data-feedback-id]");
        const note = card.querySelector("[data-feedback-note]");
        const action = card.querySelector("[data-feedback-state]");
        if (!note || !action) return;
        action.value = "needs_more_evidence";
        action.dispatchEvent(new Event("change"));
        note.value = report.recommendation;
        note.focus();
      });
    }
    buttons.forEach(button => {
      button.onclick = async () => {
        buttons.forEach(item => { item.disabled = true; });
        try {
          const report = button.hasAttribute("data-run-feedback-verification")
            ? await api(path, {method: "POST"}) : (await api(path)).report;
          if (panel.isConnected && state.token === token) render(report);
        } catch (error) {
          if (panel.isConnected && state.token === token) result.textContent = error.message;
        } finally {
          buttons.forEach(item => { item.disabled = false; });
        }
      };
    });
  });
}
