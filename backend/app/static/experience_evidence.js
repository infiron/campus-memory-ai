function renderExperienceEvidence(exp, ownRecord = false) {
  const requests = exp.evidence_requests || [];
  if (!requests.length) return "";
  const latest = requests[requests.length - 1];
  const canReply = ownRecord && exp.status === "needs_more_evidence" && !latest.reply;
  return `<div class="experience-evidence">
    <details ${canReply || !ownRecord ? "open" : ""}>
      <summary>补证记录</summary>
      <ol class="experience-evidence-events">
        ${requests.map(request => `<li>
          <strong>${request.actor === "automated" ? "系统请求补充证据" : "审核员请求补充证据"}</strong>
          <span class="small muted">${esc(reviewTime(request.requested_at))}</span>
          <p>${esc(request.reason)}</p>
          ${request.reply ? `<strong>贡献者补充证据</strong>
            <span class="small muted">${esc(reviewTime(request.reply.submitted_at))}</span>
            <p>${esc(request.reply.description)}</p>` : ""}
        </li>`).join("")}
      </ol>
    </details>
    ${canReply ? `<form data-experience-evidence-reply="${latest.id}">
      <label class="field"><span class="field-label">补充证据</span>
        <textarea class="textarea" name="description" rows="3" required minlength="5" maxlength="3000"
          placeholder="请填写所需说明或可核查的出处，勿填写私人联系方式。"></textarea>
      </label>
      <div class="result-actions">
        <button class="btn btn-primary btn-inline" type="submit">提交补充证据</button>
      </div>
      <p class="small" role="status"></p>
    </form>` : ""}
  </div>`;
}

function bindExperienceEvidenceReplies(root) {
  const token = state.token;
  root.querySelectorAll("[data-experience-evidence-reply]").forEach(form => {
    const card = form.closest("[data-mine-experience]");
    const input = form.elements.description;
    const submit = form.querySelector("button");
    const status = form.querySelector('[role="status"]');
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const description = input.value.trim();
      if (description.length < 5) {
        status.textContent = "请填写至少 5 个字符的补充说明。";
        input.focus();
        return;
      }
      submit.disabled = true;
      input.readOnly = true;
      status.textContent = "正在保存补充证据…";
      try {
        const path = `/experiences/${card.dataset.mineExperience}/evidence-requests/${form.dataset.experienceEvidenceReply}/reply`;
        const { experience } = await api(path, { method: "POST", body: { description } });
        if (!form.isConnected || state.token !== token || state.page !== "mine") return;
        const container = card.parentElement;
        card.outerHTML = mineExperienceCard(experience);
        const updated = container.querySelector(`[data-mine-experience="${experience.id}"]`);
        bindMineExperienceActions(updated);
        const history = updated.querySelector(".experience-evidence details");
        history.open = true;
        history.querySelector("summary").focus();
        toast(experience.status === "pending_review" ? "补充证据已提交，经验已返回待审核。" : "补充证据已记录。");
      } catch (error) {
        if (form.isConnected && state.token === token) status.textContent = error.message;
      } finally {
        submit.disabled = false;
        input.readOnly = false;
      }
    });
  });
}
