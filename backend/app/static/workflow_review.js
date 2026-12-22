const workflowNames = {experience: "经验", course_application: "课程申请", feedback: "反馈"};
const workflowReasons = {
  authorized_evidence_required: "需要管理员核实官方依据",
  verification_unavailable: "暂缓发布 · 核查服务暂不可用",
  verification_invalid_output: "暂缓发布 · 核查结果格式无效",
  evidence_conflict: "存在冲突",
  comparable_contradiction: "存在冲突",
  historical_difference: "不同学期的要求有差异",
  insufficient: "证据不足",
  evidence_unavailable: "来源已失效",
  scope_unresolved: "适用范围未确认",
  evidence_threshold_lost: "来源已失效",
  supplement_unchanged: "补证后仍存在同一缺项",
  supplement_limit: "已用完本次自动补证次数",
  automatic_request_used: "需复核补证后的材料",
  insufficient_independent_evidence: "证据不足",
  target_changed: "等待重新核查",
  authorization_changed: "授权已变更",
  provider_not_approved: "需要管理员确认核查结果"
};

function workflowProgress(progress, override = "") {
  if (!progress && !override) return "";
  const labels = {queued: "等待重新核查", running: "AI 核查中", completed: "核查通过",
    held: "管理员复核", stale: "等待重新核查", restored: "已恢复"};
  const label = override || labels[progress?.state];
  if (!label) return "";
  const detail = workflowReasons[progress?.reason];
  const suffix = progress?.state === "completed" && !override ? " · 发布或启用状态以当前记录为准" : "";
  return `<p class="small muted" data-workflow-progress>${esc(label)}${detail ? " · " + esc(detail) : ""}${suffix}</p>`;
}

function attachWorkflowPanel(host, title, load, render) {
  const token = state.token;
  const section = document.createElement("section");
  section.className = "card card-pad";
  section.hidden = true;
  section.innerHTML = `<h2>${esc(title)}</h2><div data-workflow-output></div>`;
  host.append(section);
  const current = () => section.isConnected && state.token === token;
  const output = section.querySelector("[data-workflow-output]");
  async function refresh() {
    try {
      const data = await load();
      if (current()) {
        section.hidden = false;
        render(output, data, refresh);
      }
    } catch (error) {
      if (current() && error.status !== 404) {
        section.hidden = false;
        output.innerHTML = `<p role="status">${esc(error.message)}</p><button type="button" class="btn btn-ghost">重试</button>`;
        output.querySelector("button").onclick = refresh;
      }
    }
  }
  refresh();
}

function bindWorkflowForm(form, submit) {
  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      await submit(Object.fromEntries(new FormData(form)));
    } catch (error) {
      form.querySelector("[role=status]").textContent = error.message;
    } finally {
      button.disabled = false;
    }
  };
}

function mountWorkflowAppeals(host) {
  attachWorkflowPanel(host, "我的申诉", () => api("/ai-workflow/appeals"), (output, data, refresh) => {
    output.innerHTML = data.appeals.map(row =>
      `<p>${esc(workflowNames[row.workflow])} #${esc(row.target_id)} ·
      ${row.outcome ? "申诉已处理" : "申诉处理中"} ${esc(row.outcome_reason || "")}
      · ${prettyDate(row.resolved_at || row.created_at)}</p>`).join("") +
      (data.decisions.length ? `<form data-workflow-appeal class="form-grid">
        <label class="field">原决定<select name="decision_id" class="select">
          ${data.decisions.map(row => `<option value="${esc(row.id)}">${esc(workflowNames[row.workflow])} #${esc(row.target_id)} · 决定 #${esc(row.id)}</option>`).join("")}
        </select></label>
        <label class="field">申诉理由<textarea class="textarea" name="reason" minlength="5" maxlength="1000" required></textarea></label>
        <button type="submit" class="btn btn-primary">提交申诉</button><p role="status"></p>
      </form>` : data.appeals.length ? "" : "<p>暂无可申诉的决定。</p>");
    const form = output.querySelector("form");
    if (form) bindWorkflowForm(form, async body => {
      await api("/ai-workflow/appeals", {method:"POST", body:{...body, decision_id:Number(body.decision_id)}});
      await refresh();
    });
  });
}

function mountWorkflowExceptions(host) {
  attachWorkflowPanel(host, "异常处理", () => api("/ai-workflow/exceptions"), (output, data, refresh) => {
    output.innerHTML = data.exceptions.map(row => `<article class="result-item">
      <h3>${esc(workflowNames[row.workflow])} #${esc(row.target_id)}</h3>
      <p>管理员复核 · ${esc(workflowReasons[row.reason] || "需要核对当前依据")}
        ${row.report_id ? " · 核查报告 #" + esc(row.report_id) : ""}</p>
      ${row.evidence.length ? `<p>当前依据 ${row.evidence.map(item => item.source_id
        ? "来源 #" + esc(item.source_id) : "官方依据 #" + esc(item.official_evidence_id)).join("、")}</p>` : ""}
      ${row.history.length ? `<p>操作记录 ${row.history.map(item => "#" + esc(item.id)).join("、")}</p>` : ""}
      <button type="button" class="btn btn-ghost btn-inline" data-exception-view="${row.workflow === "feedback" ? "feedback" : "review"}">
        ${row.restoration_available ? "查看恢复所需材料" : "打开审核入口"}</button></article>`).join("") +
      data.appeals.map(row => `<form data-appeal-id="${esc(row.id)}" class="form-grid policy-callout">
        <h3>申诉 #${esc(row.id)}</h3><p>原决定 #${esc(row.decision_id)} · ${esc(row.reason)}</p>
        <label class="field">处理结果<select class="select" name="outcome">
          <option value="upheld">维持原决定</option><option value="revalidation_needed">需要重新核查</option>
          <option value="restoration_review">建议复核恢复条件</option>
        </select></label>
        <label class="field">书面依据<textarea class="textarea" name="reason" minlength="5" maxlength="1000" required></textarea></label>
        <button type="submit" class="btn btn-primary">记录申诉结论</button><p role="status"></p>
      </form>`).join("");
    if (!output.innerHTML) output.textContent = "暂无需要复核的异常或申诉。";
    output.querySelectorAll("[data-exception-view]").forEach(button => {
      button.onclick = () => navigate(button.dataset.exceptionView);
    });
    output.querySelectorAll("form").forEach(form => bindWorkflowForm(form, async body => {
      await api(`/ai-workflow/appeals/${form.dataset.appealId}`, {method:"PATCH", body});
      await refresh();
    }));
  });
}
