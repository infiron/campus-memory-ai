const maintenancePath = "/admin/maintenance/candidates";
const maintenanceKinds = {
  possible_duplicate: "疑似重复",
  expiry_review: "过期复核",
  unknown_date: "日期未知"
};
const maintenanceDecisions = {
  maintained: "维持现状",
  needs_more_evidence: "待补充证据",
  follow_up: "需要后续处理"
};

function mountMaintenance(host) {
  const panel = document.createElement("section");
  panel.className = "card card-pad";
  panel.style.marginTop = "16px";
  panel.setAttribute("aria-labelledby", "maintenance-title");
  panel.innerHTML = `
    <div class="section-title-row">
      <div>
        <h2 id="maintenance-title">来源维护候选</h2>
        <p>检查疑似重复、过期和日期未知的资料，核查后记录处理意见。</p>
      </div>
      <button class="btn btn-ghost" id="maintenance-run" type="button">生成维护候选</button>
    </div>
    <p data-maintenance-status class="small muted" role="status"></p>
    <div class="result-list" data-maintenance-results></div>`;
  host.append(panel);

  const generate = panel.querySelector("#maintenance-run");
  const status = panel.querySelector("[data-maintenance-status]");
  const results = panel.querySelector("[data-maintenance-results]");

  generate.addEventListener("click", async () => {
    generate.disabled = true;
    status.textContent = "正在生成维护候选…";
    try {
      const data = await api(maintenancePath);
      const displayed = data.has_more
        ? `仅展示前 ${data.limit} 条，其余候选未显示。`
        : data.results.length ? `共 ${data.results.length} 条候选。` : "本次未发现维护候选。";
      status.textContent = `已检查 ${data.sources_checked} 条来源。${displayed}${data.note}`;
      results.innerHTML = data.results.map(renderMaintenanceCandidate).join("");
      [...results.querySelectorAll("details")].forEach((details, index) => {
        bindMaintenanceDetails(details, data.results[index].candidate_id);
      });
    } catch (error) {
      const retained = results.childElementCount ? "仍显示上次结果。" : "";
      status.textContent = `生成候选失败。${retained}${error.message} 请重试。`;
    } finally {
      generate.disabled = false;
    }
  });
}

function renderMaintenanceCandidate(item) {
  const peer = item.other_source_id
    ? `<li>${esc(item.other_title)} · ${esc(item.other_source_code)}（ID ${esc(item.other_source_id)}）</li>`
    : "";
  const similarity = item.similarity == null ? "" : ` 相似度 ${(item.similarity * 100).toFixed(1)}%。`;
  return `<article class="result-item" data-candidate-id="${esc(item.candidate_id)}">
    <h3 class="result-title">${esc(maintenanceKinds[item.type])}</h3>
    <ul class="small">
      <li>${esc(item.title)} · ${esc(item.source_code)}（ID ${esc(item.source_id)}）</li>
      ${peer}
    </ul>
    <p class="small">${esc(item.reason)}${similarity}</p>
    <p class="small muted">候选编号 ${esc(item.candidate_id)}</p>
    <details>
      <summary>查看来源与复核记录</summary>
      <div data-maintenance-detail></div>
    </details>
  </article>`;
}

function bindMaintenanceDetails(details, candidateId) {
  const content = details.querySelector("[data-maintenance-detail]");
  const path = `${maintenancePath}/${encodeURIComponent(candidateId)}`;
  let loaded = false;
  let loading = false;
  details.addEventListener("toggle", () => {
    if (details.open && !loaded) loadDetails();
  });

  async function loadDetails() {
    if (loading) return;
    loading = true;
    content.innerHTML = '<p role="status" class="small muted">正在读取来源和复核记录…</p>';
    try {
      const data = await api(path);
      renderDetails(data);
      loaded = true;
    } catch (error) {
      content.innerHTML = `<p role="alert" class="small">${esc(error.message)}</p>
        <button type="button" class="btn btn-ghost btn-inline">重试</button>`;
      content.querySelector("button").addEventListener("click", loadDetails);
    } finally {
      loading = false;
    }
  }

  function renderDetails(data) {
    content.innerHTML = `
      <div class="result-actions">
        ${data.sources.map(source => `<button type="button" class="btn btn-ghost btn-inline" data-maintenance-source>查看 ${esc(source.source_code || source.title)}</button>`).join("")}
      </div>
      <h4>复核记录</h4>
      <div data-maintenance-history></div>
      <form class="grid">
        <label class="field"><span class="field-label">复核结果</span>
          <select class="select" name="decision" required>
            <option value="">选择复核结果</option>
            ${Object.entries(maintenanceDecisions).map(([key, label]) => `<option value="${key}">${label}</option>`).join("")}
          </select>
        </label>
        <label class="field"><span class="field-label">复核依据与处理意见</span>
          <textarea class="input" name="reason" rows="3" minlength="2" maxlength="2000" required></textarea>
        </label>
        <div class="result-actions"><button class="btn btn-primary btn-inline" type="submit">保存复核结果</button></div>
        <p data-maintenance-save-status class="small" role="status"></p>
      </form>`;
    content.querySelectorAll("[data-maintenance-source]").forEach((button, index) => {
      button.addEventListener("click", () => readSourceForAction(button, path, current => {
        const source = current.sources.find(item => item.id === data.sources[index].id);
        if (source) showSourceDetail(source, button);
      }));
    });
    const history = content.querySelector("[data-maintenance-history]");
    const form = content.querySelector("form");
    const save = form.querySelector("button[type=submit]");
    const status = form.querySelector("[data-maintenance-save-status]");

    const renderHistory = () => {
      history.innerHTML = data.reviews.length ? `<ul class="small">
        ${data.reviews.map(review => `<li><strong>${esc(maintenanceDecisions[review.decision])}</strong> · ${esc(new Date(review.created_at).toLocaleString("zh-CN"))} · 审核人 #${esc(review.actor_id)} · 日志 #${esc(review.id)}<br>${esc(review.reason)}</li>`).join("")}
      </ul>${data.has_more ? `<p class="small muted">仅显示最近 ${data.history_limit} 条复核记录。</p>` : ""}`
        : '<p class="small muted">还没有复核记录。</p>';
    };
    renderHistory();

    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (save.disabled) return;
      const body = Object.fromEntries(new FormData(form));
      body.reason = body.reason.trim();
      if (body.reason.length < 2) {
        status.textContent = "请填写至少 2 个字符的复核意见。";
        form.elements.reason.focus();
        return;
      }
      save.disabled = true;
      status.textContent = "正在保存复核结果…";
      try {
        const review = await api(`${path}/reviews`, {method: "POST", body});
        data.reviews.unshift(review);
        if (data.reviews.length > data.history_limit) {
          data.reviews.pop();
          data.has_more = true;
        }
        renderHistory();
        form.reset();
        status.textContent = "已保存复核记录。";
      } catch (error) {
        status.textContent = error.message;
      } finally {
        save.disabled = false;
      }
    });
  }
}
