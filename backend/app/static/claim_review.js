const claimScopeLabels = { term_specific: "指定学期", general_advice: "本课程跨学期一般建议" };
const claimOriginLabels = { independent: "已核实独立来源", shared: "与已核实来源同源", unverified: "独立性待核实" };

function agreementText(details) {
  if (!details) return "";
  const scope = details.scope === "general_advice" ? claimScopeLabels.general_advice : details.term;
  const origin = details.origin_status === "independent"
    ? `已核实的独立来源 ${details.verified_origins} 项` : claimOriginLabels[details.origin_status];
  const assessment = {current: "已核查的 AI 可信度评估", pending_revalidation: "AI 评估待重新核查",
    evidence_unavailable: "AI 评估依据已失效，等待重新核查"}[details.ai_assessment];
  return [details.claim, scope, origin, assessment, details.ai_conflict_resolved ? "已复核冲突处理依据" : "", details.merged_origin ? "同源合计一项" : "",
    details.official_fact ? "有效官方事实" : "",
    details.unresolved_conflict ? "存在实质性冲突" : ""].filter(Boolean).join(" · ");
}

function claimReviewFields(review = null, optional = false) {
  const options = (labels, selected) =>
    Object.entries(labels).map(([key, label]) => `<option value="${key}" ${key === selected ? "selected" : ""}>${label}</option>`).join("");
  return `<div class="policy-callout" data-claim-review style="margin-top:14px">
    ${optional ? '<label class="checkline"><input type="checkbox" data-claim-enable>同时核查主张范围和来源独立性</label>' : ""}
    <div data-claim-controls ${optional ? "hidden" : ""}>
      <div class="form-grid">
        <label class="field"><span class="field-label">主张适用范围</span>
          <select class="select" data-claim-scope>${options(claimScopeLabels, review?.scope || "term_specific")}</select>
        </label>
        <label class="field"><span class="field-label">来源独立性</span>
          <select class="select" data-claim-origin>${options(claimOriginLabels, review?.origin || "unverified")}</select>
        </label>
        <label class="field" data-claim-original-field><span class="field-label">原始来源 ID（同源时必填）</span>
          <input class="input" type="number" min="1" data-claim-original value="${esc(review?.original_source_id || "")}">
        </label>
        <label class="field span-2"><span class="field-label">核查依据（仅管理员及审核员可见）</span>
          <textarea class="textarea small" maxlength="1000" data-claim-basis>${esc(review?.basis || "")}</textarea>
        </label>
      </div>
      <p class="small muted">确认独立、同源或跨学期适用性时，请写明依据。考核、作业量等具体事实应按学期核查。待核实来源仅作单条参考。</p>
      <button type="button" class="btn btn-ghost btn-inline" data-claim-suggest>查找可能相关的来源</button>
      <div data-claim-matches aria-live="polite"></div>
    </div>
  </div>`;
}

function readClaimReview(panel) {
  if (!panel || panel.querySelector("[data-claim-enable]")?.checked === false) return null;
  const origin = panel.querySelector("[data-claim-origin]").value;
  return {
    scope: panel.querySelector("[data-claim-scope]").value,
    origin,
    original_source_id: origin === "shared" ? Number(panel.querySelector("[data-claim-original]").value) || null : null,
    basis: panel.querySelector("[data-claim-basis]").value.trim()
  };
}

function bindClaimReviewFields(panel, getContext) {
  if (!panel) return;
  const enable = panel.querySelector("[data-claim-enable]");
  const controls = panel.querySelector("[data-claim-controls]");
  const origin = panel.querySelector("[data-claim-origin]");
  const originalField = panel.querySelector("[data-claim-original-field]");
  const original = panel.querySelector("[data-claim-original]");
  const list = panel.querySelector("[data-claim-matches]");
  const button = panel.querySelector("[data-claim-suggest]");
  const context = () => ({ ...getContext(), scope: panel.querySelector("[data-claim-scope]").value });
  const sync = () => {
    controls.hidden = Boolean(enable && !enable.checked);
    originalField.hidden = origin.value !== "shared";
  };
  enable?.addEventListener("change", sync);
  origin.addEventListener("change", sync);
  sync();
  button.addEventListener("click", async () => {
    const request = context();
    const token = state.token;
    button.disabled = true;
    list.textContent = "正在查找相关来源…";
    try {
      const response = await api("/sources/claim-matches", { method: "POST", body: request });
      if (token !== state.token || !panel.isConnected) return;
      if (JSON.stringify(context()) !== JSON.stringify(request)) {
        list.textContent = "主张或范围已更改，请重新查找。";
        return;
      }
      const matches = response.results;
      list.innerHTML = matches.length ? `<ul>${matches.map(item => `<li>
        ${esc(item.source_code)} · ${esc(item.title)}${item.term ? " · " + esc(item.term) : ""}
        ${item.possible_same_origin ? " · 可能同源" : " · 同一主张范围"}
        ${item.can_link ? `<button type="button" class="btn btn-ghost btn-inline" data-claim-select="${item.id}">选为原始来源</button>` : ""}
      </li>`).join("")}</ul>` : '<p class="small muted">没有找到候选来源。请根据实际核查结果填写。</p>';
      list.querySelectorAll("[data-claim-select]").forEach(selection => selection.addEventListener("click", () => {
        if (JSON.stringify(context()) !== JSON.stringify(request)) {
          list.textContent = "主张或范围已更改，请重新查找。";
          return;
        }
        origin.value = "shared";
        original.value = selection.dataset.claimSelect;
        sync();
        original.focus();
      }));
    } catch (error) {
      if (token === state.token && panel.isConnected) list.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

function openSourceClaimReview(host, source) {
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card";
  dialog.setAttribute("aria-labelledby", "source-claim-review-title");
  dialog.innerHTML = `<div class="dialog-head"><div>
    <h2 id="source-claim-review-title">核查主张与来源</h2>
    <p>${esc(source.source_code)} · ${esc(source.course_name)} · ${esc(source.term || "学期未注明")}</p>
  </div></div>
  <form>
    <label class="field"><span class="field-label">具体主张 / 主题组</span>
      <input class="input" name="claim_group" required minlength="2" maxlength="180" value="${esc(source.claim_group || "")}">
    </label>
    ${claimReviewFields(source.claim_review)}
    ${qualityReviewFields(source.quality_review, source.experience_id == null)}
    <label class="checkline" style="margin-top:11px">
      <input type="checkbox" name="conflict" ${source.unresolved_conflict ? "checked" : ""}>存在尚未解决的实质性冲突
    </label>
    <div class="form-footer">
      <p class="small" role="status"></p>
      <button class="btn btn-ghost" type="button" data-claim-cancel>取消</button>
      <button class="btn btn-primary" type="submit">保存核查结果</button>
    </div>
  </form>`;
  const form = dialog.querySelector("form");
  const panel = form.querySelector("[data-claim-review]");
  const context = () => ({ source_id: source.id, claim_group: form.elements.claim_group.value.trim() });
  const token = state.token;
  const submit = form.querySelector("[type=submit]");
  const status = form.querySelector("[role=status]");
  bindClaimReviewFields(panel, context);
  dialog.querySelector("[data-claim-cancel]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled || token !== state.token) return;
    submit.disabled = true;
    status.textContent = "正在保存核查结果…";
    try {
      const result = await api(`/sources/${source.id}/claim-review`, { method: "PUT", body: {
        ...readClaimReview(panel), claim_group: context().claim_group, expected_updated_at: source.updated_at,
        unresolved_conflict: form.elements.conflict.checked, quality_review: readQualityReview(form)
      } });
      dialog.close();
      if (token === state.token && host.isConnected && state.page === "sources") {
        toast(result.message);
        await renderSources(host);
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
  document.body.append(dialog);
  dialog.showModal();
}
