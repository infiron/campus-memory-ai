function openAccountStatusEditor(host, user) {
  const token = state.token;
  const enable = !user.active;
  const action = enable ? "启用账号" : "停用账号";
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card";
  dialog.setAttribute("aria-labelledby", "account-status-title");
  dialog.innerHTML = `
    <div class="dialog-head">
      <div><h2 id="account-status-title">${action}</h2><p>${esc(user.display_name)} · ${esc(user.username)}</p></div>
      <button class="icon-close" type="button" data-status-cancel aria-label="关闭">×</button>
    </div>
    <form class="grid">
      <p>${enable ? "启用后，该用户需要重新登录。" : "停用后，该用户无法登录，已有会话将失效。"}</p>
      <label class="field"><span class="field-label">变更理由</span>
        <textarea class="textarea" name="reason" required minlength="2" maxlength="2000" rows="3"></textarea>
      </label>
      <p class="small" role="status"></p>
      <div class="form-footer">
        <button class="btn btn-ghost" data-status-cancel type="button">取消</button>
        <button class="btn btn-primary" type="submit">确认${action}</button>
      </div>
    </form>`;
  const form = dialog.querySelector("form");
  const reason = form.elements.reason;
  const status = form.querySelector('[role="status"]');
  const save = form.querySelector('[type="submit"]');
  const cancelButtons = [...dialog.querySelectorAll("[data-status-cancel]")];
  let saving = false;

  cancelButtons.forEach(button => button.addEventListener("click", () => dialog.close()));
  dialog.addEventListener("cancel", event => {
    if (saving) event.preventDefault();
  });
  dialog.addEventListener("close", () => dialog.remove());
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (save.disabled) return;
    const explanation = reason.value.trim();
    if (explanation.length < 2) {
      status.textContent = "请填写至少 2 个字符的变更理由。";
      reason.focus();
      return;
    }
    save.disabled = true;
    saving = true;
    cancelButtons.forEach(button => { button.disabled = true; });
    reason.readOnly = true;
    status.textContent = "正在保存账号状态…";
    try {
      await api(`/admin/users/${user.id}/status`, {
        method: "PATCH", body: { active: enable, reason: explanation, expected_version: user.status_version }
      });
    } catch (error) {
      status.textContent = error.message;
      save.disabled = false;
      reason.readOnly = false;
      return;
    } finally {
      saving = false;
      cancelButtons.forEach(button => { button.disabled = false; });
    }
    if (!dialog.isConnected || state.token !== token || state.page !== "admin") return;
    try {
      await renderAdmin(host);
      toast(enable ? "账号已启用。" : "账号已停用。");
    } catch (error) {
      status.textContent = `账号状态已保存，列表刷新失败：${error.message}`;
    }
  });
  host.append(dialog);
  dialog.showModal();
}
