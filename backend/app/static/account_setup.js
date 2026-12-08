function takePasswordSetupToken() {
  const fragment = new URLSearchParams(window.location.hash.slice(1));
  if (!fragment.has("setup")) return null;
  const token = fragment.get("setup");
  history.replaceState(history.state, "", window.location.pathname + window.location.search);
  return token;
}

function accountSetupDialog(title) {
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card";
  dialog.setAttribute("aria-labelledby", "account-setup-title");
  dialog.innerHTML = `<div class="dialog-head"><h2 id="account-setup-title">${title}</h2>
    <button class="icon-close" type="button" aria-label="关闭" data-setup-close>×</button></div>
    <div data-setup-content></div>`;
  dialog.addEventListener("click", event => {
    if (event.target.closest("[data-setup-close]")) dialog.close();
  });
  return dialog;
}

function showIssuedSetupLink(content, result) {
  const url = new URL(window.location.pathname, window.location.origin);
  url.hash = new URLSearchParams({ setup: result.setup_token }).toString();
  const expiry = new Date(result.expires_at).toLocaleString("zh-CN");
  content.innerHTML = `<div class="grid">
    <p>账号 <strong>${esc(result.user.username)}</strong> 待设置密码。请仅把链接交给这位用户。</p>
    <label class="field"><span class="field-label">一次性设置链接</span>
      <input class="input" type="text" readonly data-created-setup-link spellcheck="false">
    </label>
    <p class="small muted">有效期至 ${esc(expiry)}。关闭后，可在用户列表重新生成链接。</p>
    <p class="small" role="status"></p>
    <div class="form-footer"><button class="btn btn-ghost" type="button" data-copy-setup-link>复制链接</button>
      <button class="btn btn-primary" type="button" data-setup-close>完成</button></div>
  </div>`;
  const input = content.querySelector("[data-created-setup-link]");
  const status = content.querySelector('[role="status"]');
  const copy = content.querySelector("[data-copy-setup-link]");
  input.value = url.href;
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(input.value);
      status.textContent = "设置链接已复制。";
    } catch (_) {
      input.select();
      status.textContent = "请手动复制已选中的设置链接。";
    }
  });
  input.focus();
  input.select();
}

function openAdminSetupDialog(host, user = null) {
  const token = state.token;
  const dialog = accountSetupDialog(user ? "重新生成设置链接" : "新建账号");
  const content = dialog.querySelector("[data-setup-content]");
  const roles = Object.keys(roleLabels).filter(role => role !== "super_admin" &&
    (role !== "admin" || roleHas("super_admin")));
  content.innerHTML = `<form class="grid">
    ${user ? `<p>为 <strong>${esc(user.username)}</strong> 生成新链接后，旧链接会失效。</p>` : `
      <label class="field"><span class="field-label">用户名</span>
        <input class="input" name="username" required maxlength="80" autocomplete="off">
      </label>
      <label class="field"><span class="field-label">显示名（可选）</span>
        <input class="input" name="display_name" maxlength="120">
      </label>
      <fieldset><legend>分配角色</legend>
        ${roles.map(role => `<label class="checkline"><input type="checkbox" name="roles" value="${role}"
          ${role === "reader" ? "checked" : ""}> ${roleLabels[role]}</label>`).join("")}
      </fieldset>`}
    <p class="small" role="status"></p>
    <div class="form-footer">
      <button class="btn btn-ghost" type="button" data-setup-close>取消</button>
      <button class="btn btn-primary" type="submit">${user ? "确认生成链接" : "创建账号并生成链接"}</button>
    </div>
  </form>`;
  const form = content.querySelector("form");
  const status = form.querySelector('[role="status"]');
  let saving = false;
  let changed = false;
  dialog.addEventListener("cancel", event => {
    if (saving) event.preventDefault();
  });
  dialog.addEventListener("close", async () => {
    dialog.remove();
    if (changed && state.page === "admin" && state.token === token) {
      try {
        await renderAdmin(host);
      } catch (error) {
        toast(`设置链接已生成，列表刷新失败：${error.message}`, true);
      }
    }
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (saving) return;
    const data = new FormData(form);
    const body = user ? undefined : {
      username: data.get("username").trim(), display_name: data.get("display_name").trim(), roles: data.getAll("roles")
    };
    if (body && (!body.username || !body.roles.length)) {
      status.textContent = "请填写用户名并选择至少一个角色。";
      return;
    }
    saving = true;
    const controls = dialog.querySelectorAll("input, button");
    controls.forEach(control => { control.disabled = true; });
    status.textContent = "正在生成设置链接…";
    try {
      const result = await api(user ? `/admin/users/${user.id}/setup-link` : "/admin/users", { method: "POST", body });
      if (dialog.isConnected && state.token === token && state.page === "admin") {
        changed = true;
        dialog.querySelector("#account-setup-title").textContent = "分享设置链接";
        showIssuedSetupLink(content, result);
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      saving = false;
      controls.forEach(control => { control.disabled = false; });
    }
  });
  host.append(dialog);
  dialog.showModal();
}

function openPasswordSetup(token) {
  const dialog = accountSetupDialog("设置密码");
  const content = dialog.querySelector("[data-setup-content]");
  content.innerHTML = `<form class="grid">
    <label class="field"><span class="field-label">新密码（至少 14 个字符）</span>
      <input class="input" type="password" name="password" autocomplete="new-password" required minlength="14" maxlength="256">
    </label>
    <label class="field"><span class="field-label">确认密码</span>
      <input class="input" type="password" name="confirmation" autocomplete="new-password" required maxlength="256">
    </label>
    <p class="small" role="status"></p>
    <div class="form-footer"><button class="btn btn-primary" type="submit">保存密码</button></div>
  </form>`;
  const form = content.querySelector("form");
  const status = form.querySelector('[role="status"]');
  const save = form.querySelector('[type="submit"]');
  dialog.addEventListener("cancel", event => {
    if (save.disabled) event.preventDefault();
  });
  dialog.addEventListener("close", () => dialog.remove());
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (save.disabled) return;
    const password = form.elements.password.value;
    if (password !== form.elements.confirmation.value) {
      status.textContent = "两次输入的密码不一致。";
      form.elements.confirmation.focus();
      return;
    }
    save.disabled = true;
    const close = dialog.querySelector("[data-setup-close]");
    close.disabled = true;
    status.textContent = "正在保存密码…";
    try {
      const result = await api("/auth/setup-password", { method: "POST", body: { token, password } });
      form.reset();
      dialog.close();
      $("login-password").value = "";
      openLogin(result.username);
      toast("密码已设置，请登录。");
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
      close.disabled = false;
    }
  });
  document.body.append(dialog);
  dialog.showModal();
}
