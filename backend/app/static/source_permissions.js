const sourceContentPermissions = new Set(["abstract_allowed", "full_text_allowed"]);

function permissionBasisFields(hint) {
  return `<div class="form-grid hidden" data-permission-basis-fields>
    <label class="field"><span class="field-label">授权方</span>
      <input class="input" name="permission_grantor" minlength="2" maxlength="200">
    </label>
    <label class="field"><span class="field-label">获准用途</span>
      <input class="input" name="permission_usage" minlength="2" maxlength="1000">
    </label>
    <label class="field span-2"><span class="field-label">可追溯的许可依据编号或链接</span>
      <input class="input" name="permission_reference" minlength="2" maxlength="2000">
    </label>
    <label class="field span-2"><span class="field-label">补充核查说明（可选）</span>
      <textarea class="textarea" name="permission_basis" rows="3" minlength="2" maxlength="1000"
        aria-describedby="permission-basis-${hint.id}"></textarea>
    </label>
    <p id="permission-basis-${hint.id}" class="small muted span-2">${hint.text}</p>
  </div>`;
}

function syncPermissionBasisFields(form, allowed, required) {
  const fields = form.querySelector("[data-permission-basis-fields]");
  fields.classList.toggle("hidden", !allowed);
  const controls = [...fields.querySelectorAll("input, textarea")];
  const hasInput = controls.some(field => field.value.trim());
  for (const field of fields.querySelectorAll("input")) field.required = allowed && (required || hasInput);
  for (const field of controls) field.disabled = !allowed;
}

function bindSourceCreationBasis(form) {
  const sync = () => {
    const allowed = sourceContentPermissions.has(form.elements.permission.value);
    syncPermissionBasisFields(form, allowed, allowed);
    form.elements.confirm_reviewed.required = allowed;
  };
  form.elements.permission.addEventListener("change", sync);
  form.querySelector("[data-permission-basis-fields]").addEventListener("input", sync);
  sync();
}

function renderPermissionRecord(source) {
  if (!Object.hasOwn(source, "permission_record")) return "";
  const record = source.permission_record;
  const pending = source.permission_review_required ? '<p class="small muted">历史许可待复核</p>' : "";
  if (!record) return pending;
  const verified = record.verified_at ? new Date(record.verified_at).toLocaleString("zh-CN") : "日期未记录";
  const verifier = record.verifier_name || (record.verified_by ? `#${record.verified_by}` : "核验人未记录");
  return `${pending}<details>
    <summary>查看许可依据</summary>
    ${record.evidence_id ? `<p class="small">授权方 ${esc(record.grantor)} · 获准用途 ${esc(record.usage)}
      <br>原始来源 ${esc(record.locator)}<br>许可凭证 ${esc(record.reference)}</p>` : ""}
    ${record.basis ? `<p class="small">${esc(record.basis)}</p>` : ""}
    <p class="small muted">核验人 ${esc(verifier)} · ${esc(verified)}</p>
    ${record.url ? `<a class="small" href="${esc(record.url)}" target="_blank" rel="noopener noreferrer">查看公开许可链接</a>` : ""}
  </details>`;
}

function openSourceRestorationDialog(host, source) {
  const externalContent = sourceContentPermissions.has(source.permission) && source.experience_id == null;
  const record = source.permission_record;
  const canReuse = Boolean(record?.evidence_id && !source.permission_review_required);
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card wide-dialog";
  dialog.setAttribute("aria-labelledby", "restore-link-title");
  dialog.innerHTML = `<div class="dialog-head"><div>
    <h2 id="restore-link-title">恢复失效链接</h2><p>${esc(source.title)}</p></div></div>
    <form class="grid">
      <div><a href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">打开原始链接</a>
        <p class="small">适用范围：${[source.school || "未指定学校", source.course_name || "未指定课程",
          source.term || "未指定学期", source.claim_group].map(esc).join(" · ")}</p>
        <p class="small">当前许可：${esc(permissionLabels[source.permission])}</p></div>
      ${externalContent ? `${renderPermissionRecord(source)}
        <label class="field"><span class="field-label">本次许可依据</span>
          <select class="select" name="basis_action" required>
            ${canReuse ? '<option value="">请选择</option><option value="reuse">已有记录仍然有效</option>' : ""}
            <option value="replace">登记新的许可依据</option>
          </select></label>
        ${permissionBasisFields({id: "restore", text: "请说明当前授权方、适用条款或可追溯的授权说明。"})}` : ""}
      <label class="field"><span class="field-label">恢复核查说明</span>
        <textarea class="textarea" name="reason" minlength="2" maxlength="2000" rows="2" required></textarea></label>
      <label class="checkline"><input type="checkbox" name="confirm_reviewed" required>
        我已打开原始链接，并核实适用范围及当前使用许可。</label>
      <p class="small" role="status"></p>
      <div class="form-footer"><button class="btn btn-ghost" type="button">取消</button>
        <button class="btn btn-primary" type="submit">恢复链接</button></div>
    </form>`;
  const form = dialog.querySelector("form");
  if (externalContent) {
    const sync = () => {
      const replace = form.elements.basis_action.value === "replace";
      syncPermissionBasisFields(form, replace, replace);
    };
    form.elements.basis_action.addEventListener("change", sync);
    sync();
  }
  form.querySelector('[type="button"]').addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const save = form.querySelector('[type="submit"]');
    if (save.disabled) return;
    const { reason, ...restoration } = Object.fromEntries(new FormData(form));
    restoration.confirm_reviewed = form.elements.confirm_reviewed.checked;
    restoration.expected_updated_at = source.updated_at;
    restoration.course_name = source.course_name;
    save.disabled = true;
    const status = form.querySelector('[role="status"]');
    status.textContent = "正在恢复链接…";
    try {
      await api(`/sources/${source.id}/link-status`, {method: "PUT", body: {link_status: "verified", reason, restoration}});
    } catch (error) {
      status.textContent = error.message;
      save.disabled = false;
      return;
    }
    toast("链接已恢复。");
    dialog.close();
    if (host.isConnected && state.page === "sources") {
      try {
        await renderSources(host);
      } catch (error) {
        toast(`链接已恢复，请刷新来源目录：${error.message}`, true);
      }
    }
  });
  host.append(dialog);
  dialog.showModal();
}

function openSourcePermissionDialog(host, source, button) {
  let origin = {button, token: state.token, sequence: renderSequence};
  function restoreFocus() {
    const previous = origin;
    origin = undefined;
    restoreSourceDialogFocus(previous);
  }
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card wide-dialog";
  dialog.setAttribute("aria-labelledby", "source-permission-title");
  const external = Object.hasOwn(source, "permission_record");
  dialog.innerHTML = `<div class="dialog-head"><div>
    <h2 id="source-permission-title">更新来源许可</h2><p>${esc(source.source_code)} · ${esc(source.title)}</p>
    </div><button class="icon-close" data-permission-close type="button" aria-label="关闭">×</button></div>
    <form class="grid">
      <label class="field"><span class="field-label">内容使用权限</span><select class="select" name="permission">
        ${Object.entries(permissionLabels).map(([key, label]) =>
          `<option value="${key}" ${key === source.permission ? "selected" : ""}>${label}</option>`).join("")}
      </select></label>
      <label class="field"><span class="field-label">变更理由</span>
        <textarea class="textarea" name="reason" rows="2" minlength="2" maxlength="2000" required></textarea>
      </label>
      <div class="grid hidden" data-content-permission>
        <label class="field"><span class="field-label">获准使用的正文 / 摘要</span>
          <textarea class="textarea" name="content_excerpt" rows="4" maxlength="12000"></textarea>
        </label>
        <label class="checkline"><input type="checkbox" name="confirm_reviewed">
          我已重新核查出处、范围和使用许可
        </label>
      </div>
      ${permissionBasisFields({ id: "edit", text: "首次授权、变更使用范围或替换获准内容时，填写授权方、许可条款或其他可追溯说明。请勿填写私人联系方式。" })}
      <p class="small" role="status"></p>
      <div class="form-footer"><button class="btn btn-ghost" data-permission-close type="button">取消</button>
        <button class="btn btn-primary" type="submit">保存许可</button></div>
    </form>`;
  const form = dialog.querySelector("form");
  const content = dialog.querySelector("[data-content-permission]");
  const save = form.querySelector('[type="submit"]');
  const status = form.querySelector('[role="status"]');
  const excerpt = form.elements.content_excerpt;
  const original = source.content_excerpt || "";
  excerpt.value = original;

  function sync() {
    const permission = form.elements.permission.value;
    const allowed = sourceContentPermissions.has(permission);
    const newGrant = source.permission !== permission || source.status !== "active" || excerpt.value.trim() !== original;
    content.classList.toggle("hidden", !allowed);
    excerpt.disabled = !allowed;
    excerpt.required = allowed;
    form.elements.confirm_reviewed.disabled = !allowed;
    form.elements.confirm_reviewed.required = allowed;
    syncPermissionBasisFields(form, external && allowed, external && allowed && newGrant);
  }

  form.elements.permission.addEventListener("change", () => {
    excerpt.value = form.elements.permission.value === source.permission ? original : "";
    form.elements.confirm_reviewed.checked = false;
    sync();
  });
  excerpt.addEventListener("input", sync);
  form.querySelector("[data-permission-basis-fields]").addEventListener("input", sync);
  dialog.querySelectorAll("[data-permission-close]").forEach(button => {
    button.addEventListener("click", () => dialog.close());
  });
  dialog.addEventListener("close", () => {
    dialog.remove();
    restoreFocus();
  });

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (save.disabled) return;
    const body = Object.fromEntries(new FormData(form));
    body.confirm_reviewed = form.elements.confirm_reviewed.checked;
    body.expected_updated_at = source.updated_at;
    save.disabled = true;
    status.textContent = "正在保存许可…";
    try {
      await api(`/sources/${source.id}/permission`, { method: "PUT", body });
    } catch (error) {
      status.textContent = error.message;
      save.disabled = false;
      return;
    }
    toast("来源许可已更新。");
    if (dialog.isConnected && state.page === "sources") {
      status.textContent = "许可已保存，正在刷新来源目录…";
      try {
        await renderSources(host);
      } catch (error) {
        status.textContent = `许可已保存。目录刷新失败：${error.message}`;
      }
    }
    if (!dialog.isConnected) restoreFocus();
  });

  sync();
  host.append(dialog);
  dialog.showModal();
}
