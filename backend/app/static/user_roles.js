function displayAssignedRoles(roles) {
  return roles.map(role => roleLabels[role] || role).join("、") || "尚未选择";
}

function renderAdminUsers(users) {
  return `<section class="card card-pad">
    <div class="section-title-row"><h2>用户角色</h2>
      <button class="btn btn-primary btn-inline" type="button" data-create-account>新建账号</button>
    </div>
    <p class="card-subtitle">超级管理员可管理普通管理员的角色和账号状态。两类管理员均可启用或停用非管理员账号。</p>
    <div class="result-list">${users.results.map(user => `<article class="permission-row" data-role-account="${user.id}">
      <div><strong>${esc(user.display_name)}</strong><div class="small muted mono">${esc(user.username)}</div>
        <div>${user.active && user.password_setup_pending
      ? tag("待设置密码", "amber") : tag(user.active ? "已启用" : "已停用", user.active ? "green" : "gray")}</div>
      </div>
      <div class="pill-list">${user.roles.map(role => tag(roleLabels[role] || role)).join("")}</div>
      <div class="role-account-actions">
        <button class="btn btn-ghost btn-inline" type="button" data-edit-roles="${user.id}">修改角色</button>
        ${user.can_reissue_setup ? `<button class="btn btn-ghost btn-inline" type="button"
          data-reissue-setup="${user.id}">重新生成设置链接</button>` : ""}
        ${user.can_reset_password ? `<button class="btn btn-ghost btn-inline" type="button"
          data-reset-password="${user.id}">重置密码</button>` : ""}
        ${user.can_change_status ? `<button class="btn btn-ghost btn-inline" type="button"
          data-edit-account-status="${user.id}">${user.active ? "停用账号" : "启用账号"}</button>` : ""}
      </div>
    </article>`).join("")}</div>
  </section>`;
}

function bindAdminUserActions(host, users) {
  const byId = new Map(users.results.map(user => [String(user.id), user]));
  host.querySelector("[data-create-account]").addEventListener("click", () => openAdminSetupDialog(host));
  host.querySelectorAll("[data-reissue-setup]").forEach(button => {
    button.addEventListener("click", () => openAdminSetupDialog(host, byId.get(button.dataset.reissueSetup)));
  });
  host.querySelectorAll("[data-edit-roles]").forEach(button => {
    button.addEventListener("click", () => {
      openAdminRoleEditor(host, byId.get(button.dataset.editRoles));
    });
  });
  host.querySelectorAll("[data-reset-password]").forEach(button => {
    button.addEventListener("click", () => openAdminSetupDialog(host, byId.get(button.dataset.resetPassword), true));
  });
  host.querySelectorAll("[data-edit-account-status]").forEach(button => {
    button.addEventListener("click", () => {
      openAccountStatusEditor(host, byId.get(button.dataset.editAccountStatus));
    });
  });
}

function openAdminRoleEditor(host, user) {
  const token = state.token;
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card";
  dialog.setAttribute("aria-labelledby", "edit-role-title");
  const assigned = new Set(user.roles);
  const editable = new Set(user.editable_roles);
  const shown = Object.keys(roleLabels).filter(role => role !== "super_admin" || assigned.has(role));

  dialog.innerHTML = `
    <div class="dialog-head">
      <div><h2 id="edit-role-title">修改用户角色</h2><p>${esc(user.display_name)} · ${esc(user.username)}</p></div>
      <button class="icon-close" type="button" data-role-cancel aria-label="关闭">×</button>
    </div>
    <form class="grid">
      <fieldset>
        <legend>分配角色</legend>
        ${shown.map(role => `<label class="checkline">
          <input type="checkbox" name="roles" value="${role}"
            ${assigned.has(role) ? "checked" : ""} ${editable.has(role) ? "" : "disabled"}>
          ${roleLabels[role]}
        </label>`).join("")}
      </fieldset>
      ${editable.has("admin") ? "" : '<p class="small muted">管理员权限由超级管理员分配。</p>'}
      <div class="policy-callout">
        <p>当前角色 <strong>${esc(displayAssignedRoles(user.roles))}</strong></p>
        <p>保存后 <strong data-proposed-roles></strong></p>
      </div>
      <p class="small" role="status"></p>
      <div class="form-footer">
        <button class="btn btn-ghost" type="button" data-role-cancel>取消</button>
        <button class="btn btn-primary" type="submit">确认修改</button>
      </div>
    </form>`;
  const form = dialog.querySelector("form");
  const status = form.querySelector('[role="status"]');
  const preview = form.querySelector("[data-proposed-roles]");
  const save = form.querySelector('[type="submit"]');
  const boxes = [...form.querySelectorAll('[name="roles"]')];
  const cancelButtons = [...dialog.querySelectorAll("[data-role-cancel]")];
  let saving = false;

  function selectedRoles() {
    return boxes.filter(box => box.checked).map(box => box.value);
  }
  function updatePreview() {
    const selected = selectedRoles();
    preview.textContent = displayAssignedRoles(selected);
    save.disabled = !selected.length || (selected.length === assigned.size && selected.every(role => assigned.has(role)));
  }

  form.addEventListener("change", updatePreview);
  cancelButtons.forEach(button => {
    button.addEventListener("click", () => dialog.close());
  });
  dialog.addEventListener("cancel", event => {
    if (saving) event.preventDefault();
  });
  dialog.addEventListener("close", () => dialog.remove());
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (save.disabled) return;
    const body = { roles: selectedRoles(), expected_roles: user.roles };
    saving = true;
    save.disabled = true;
    boxes.forEach(box => { box.disabled = true; });
    cancelButtons.forEach(button => { button.disabled = true; });
    status.textContent = "正在保存角色…";
    let updated;
    try {
      updated = await api(`/admin/users/${user.id}/roles`, { method: "PATCH", body });
    } catch (error) {
      status.textContent = error.message;
      boxes.forEach(box => { box.disabled = !editable.has(box.value); });
      updatePreview();
      return;
    } finally {
      saving = false;
      cancelButtons.forEach(button => { button.disabled = false; });
    }
    if (!dialog.isConnected || token !== state.token || state.page !== "admin") return;
    if (updated.id === state.user?.id) setUser(updated);
    try {
      await renderAdmin(host);
      const adminChanged = assigned.has("admin") !== updated.roles.includes("admin");
      toast(user.password_setup_pending && adminChanged
        ? "角色已更新，请为该账号重新生成设置链接。"
        : "角色已更新并记录日志。");
    } catch (error) {
      status.textContent = `角色已保存，用户列表刷新失败：${error.message}`;
    }
  });
  updatePreview();
  host.append(dialog);
  dialog.showModal();
}
