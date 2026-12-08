function feedbackStatusTag(status) {
  return status === "pending" ? tag("待处理", "amber") : statusTag(status);
}

function renderFeedbackFollowup(feedback) {
  const form = feedback.can_supplement ? `
    <form class="grid feedback-supplement" data-feedback-supplement data-requested-at="${esc(feedback.handled_at)}">
      <label class="field"><span class="field-label">补充证据</span>
        <textarea class="textarea" name="description" rows="3" minlength="5" maxlength="3000"
          required placeholder="填写审核员需要的说明或可公开核查的出处。请勿填写私人联系方式。"></textarea>
      </label>
      <div class="result-actions"><button class="btn btn-primary btn-inline" type="submit">提交补充证据</button></div>
      <p class="small" data-supplement-status role="status"></p>
    </form>` : "";
  return `<details class="feedback-history" data-feedback-history>
    <summary>查看处理记录</summary>
    <div data-feedback-events role="status"></div>
  </details>${form}`;
}

function bindFeedbackFollowups(host) {
  const token = state.token;
  host.querySelectorAll("[data-feedback-history]").forEach(history => {
    const card = history.closest("[data-feedback-id]");
    const output = history.querySelector("[data-feedback-events]");
    const path = `/feedback/${card.dataset.feedbackId}`;
    let historyRequest = 0;
    let loaded = false;

    async function loadHistory() {
      const request = ++historyRequest;
      output.textContent = "正在读取处理记录…";
      try {
        const data = await api(`${path}/history`);
        if (request !== historyRequest || !history.isConnected || state.token !== token) return;
        output.innerHTML = data.results.length ? `<ol class="feedback-event-list">
          ${data.results.map(entry => {
            const label = entry.type === "supplement" ? "提交者补充证据" : entry.status === "needs_more_evidence"
              ? "审核员请求补充证据" : `审核员处理 · ${statusLabels[entry.status] || entry.status}`;
            const time = entry.created_at ? `${entry.created_at.replace("T", " ").slice(0, 19)} UTC` : "时间未记录";
            return `<li><strong>${esc(label)}</strong> <span class="small muted">${esc(time)}</span>
              <p class="feedback-event-text">${esc(entry.description)}</p></li>`;
          }).join("")}
        </ol>` : '<p class="small muted">还没有处理记录。</p>';
        loaded = true;
      } catch (error) {
        if (request !== historyRequest || !history.isConnected || state.token !== token) return;
        output.innerHTML = `<p class="small">${esc(error.message)}</p>
          <button class="btn btn-ghost btn-inline" type="button">重试读取</button>`;
        output.querySelector("button").addEventListener("click", loadHistory);
      }
    }

    history.addEventListener("toggle", () => {
      if (history.open && !loaded) loadHistory();
    });

    const form = card.querySelector("[data-feedback-supplement]");
    if (!form) return;
    const submit = form.querySelector('[type="submit"]');
    const input = form.elements.description;
    const status = form.querySelector("[data-supplement-status]");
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
        const result = await api(`${path}/supplements`, {
          method: "POST", body: { description, requested_at: form.dataset.requestedAt || null }
        });
        if (!form.isConnected || state.token !== token) return;
        if (result.status === "needs_more_evidence") {
          try {
            await renderFeedback(host);
            toast("之前的补充证据已记录，请查看新的补证请求。");
          } catch (error) {
            status.textContent = `之前的补充证据已记录。读取新的补证请求失败：${error.message}`;
          }
          return;
        }
        card.querySelector("[data-feedback-current-state]").innerHTML = feedbackStatusTag(result.status);
        form.remove();
        if (!["pending", "needs_more_evidence"].includes(result.status)) {
          card.querySelector("[data-feedback-review-actions]")?.remove();
          card.querySelector("[data-feedback-resolution-hint]")?.remove();
        }
        toast(result.status === "pending" ? "补充证据已提交，反馈已返回待处理。" : "补充证据已记录。");
        if (history.open) loadHistory();
        else {
          loaded = false;
          history.open = true;
        }
        history.querySelector("summary").focus();
      } catch (error) {
        if (form.isConnected && state.token === token) status.textContent = error.message;
      } finally {
        submit.disabled = false;
        input.readOnly = false;
      }
    });
  });
}
