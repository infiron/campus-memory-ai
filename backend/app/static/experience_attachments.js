// Files explicitly selected for retention stay in memory only until the draft
// is saved; a failed upload remains visibly pending and blocks final submission.
const pendingExperienceAttachments = new Map();

function stageExperienceAttachment(key, file) {
  const previous = pendingExperienceAttachments.get(key);
  if (previous && previous !== file && !confirm("替换当前待保存的原始附件？")) return false;
  pendingExperienceAttachments.set(key, file);
  syncExperienceUnloadWarning();
  return true;
}

async function savePendingExperienceAttachment(key, draftId) {
  const file = pendingExperienceAttachments.get(key);
  if (!file) return;
  if (key !== draftId) {
    pendingExperienceAttachments.delete(key);
    pendingExperienceAttachments.set(draftId, file);
  }
  await uploadExperienceAttachment(draftId, file);
  pendingExperienceAttachments.delete(draftId);
  syncExperienceUnloadWarning();
}

async function uploadExperienceAttachment(id, file) {
  const type = experienceImportTypes[file.name.split(".").pop().toLowerCase()];
  if (!type || !file.size || file.size > 10 * 1024 * 1024) {
    throw new Error("请选择支持的非空文件，单个附件不得超过 10 MB。");
  }
  return api(`/experiences/${id}/attachments`, {
    method: "POST", body: file,
    headers: {"Content-Type": type, "X-Attachment-Name": encodeURIComponent(file.name)}
  });
}

function renderExperienceAttachments(exp, editable = false) {
  return `<section class="policy-callout" style="margin-top:14px" data-private-attachments="${exp.id}" data-attachment-editable="${editable}">
    <h3>原始审核附件</h3>
    <p class="field-hint">仅原贡献者与有权审核的人员可查看。即使经验发布，附件也不会公开或进入 AI 问答。</p>
    <div data-attachment-list role="status" aria-live="polite">正在读取附件…</div>
    <button class="btn btn-ghost btn-inline" type="button" data-refresh-attachments>刷新附件</button>
    ${editable ? `<div data-attachment-upload class="hidden" style="margin-top:12px">
      <label class="field"><span class="field-label">选择原始文件（无需重新 OCR）</span>
        <input type="file" class="input" data-original-file accept=".txt,.docx,.pdf,.png,.jpg,.jpeg,.webp">
      </label>
      <p class="field-hint">每条经验最多 3 个附件，单个 ≤ 10 MB，合计 ≤ 20 MB。请仅提交有权分享且不含敏感个人信息的文件。已送审附件保留作为审核记录。</p>
      <button type="button" class="btn btn-primary btn-inline" data-add-attachment>添加审核附件</button>
      <div data-pending-attachment></div>
    </div>` : ""}
    <p data-attachment-status aria-live="polite" role="status"></p>
  </section>`;
}

function attachmentSize(bytes) {
  return bytes >= 1024 * 1024 ? (bytes / (1024 * 1024)).toFixed(1) + " MB" : Math.max(1, Math.ceil(bytes / 1024)) + " KB";
}

async function downloadExperienceAttachment(id, file, current) {
  if (!current()) return;
  const token = state.token;
  const response = await fetch(`${API}/experiences/${id}/attachments/${file.id}/download`, {
    headers: {Authorization: `Bearer ${token}`}, cache: "no-store"
  });
  if (!current()) return;
  if (!response.ok) {
    if (response.status === 401) signOut();
    throw new Error("无法下载附件，请刷新页面并检查权限。");
  }
  const blob = await response.blob();
  if (!current()) return;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = file.filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function bindExperienceAttachments(root) {
  root.querySelectorAll("[data-private-attachments]").forEach(panel => {
    const id = Number(panel.dataset.privateAttachments);
    const editable = panel.dataset.attachmentEditable === "true";
    const token = state.token;
    const current = () => panel.isConnected && state.token === token;
    const status = panel.querySelector("[data-attachment-status]");
    const list = panel.querySelector("[data-attachment-list]");
    const upload = panel.querySelector("[data-attachment-upload]");
    const input = panel.querySelector("[data-original-file]");
    const pending = panel.querySelector("[data-pending-attachment]");
    let loading = false;
    let mutable = false;
    let busy = false;

    function updatePending() {
      if (!pending) return;
      const file = pendingExperienceAttachments.get(id);
      pending.replaceChildren();
      if (!file) return;
      const message = document.createElement("p");
      message.textContent = "待保存的附件：" + file.name + "。请重试上传或移除后再送审。";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "btn btn-primary btn-inline";
      retry.textContent = "重试上传";
      retry.disabled = !mutable || busy;
      retry.onclick = () => mutate(async () => {
        await savePendingExperienceAttachment(id, id);
        status.textContent = "原始附件已保存。";
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-ghost btn-inline";
      remove.textContent = "取消待上传附件";
      remove.disabled = busy;
      remove.onclick = () => {
        if (experienceSaving) return;
        pendingExperienceAttachments.delete(id);
        syncExperienceUnloadWarning();
        updatePending();
        status.textContent = "已取消待上传附件。";
      };
      pending.append(message, retry, remove);
    }

    async function load() {
      if (!current() || loading) return;
      loading = true;
      try {
        const data = await api(`/experiences/${id}/attachments`);
        if (!current()) return;
        mutable = editable && data.can_upload;
        if (upload) upload.classList.toggle("hidden", !mutable && !pendingExperienceAttachments.has(id));
        if (input) input.disabled = !mutable;
        if (upload) upload.querySelector("[data-add-attachment]").disabled = !mutable;
        list.replaceChildren();
        if (!data.results.length) list.textContent = "暂无原始附件。";
        for (const file of data.results) {
          const row = document.createElement("div");
          row.className = "result-actions";
          const name = document.createElement("span");
          name.className = "small";
          name.style.overflowWrap = "anywhere";
          name.textContent = `${file.filename} · ${attachmentSize(file.byte_size)} · ${file.submitted ? "已送审" : "已保存待送审"}`;
          const download = document.createElement("button");
          download.className = "btn btn-ghost btn-inline";
          download.type = "button";
          download.textContent = "下载原文件";
          download.onclick = async () => {
            download.disabled = true;
            try { await downloadExperienceAttachment(id, file, current); }
            catch (error) { if (current()) status.textContent = error.message; }
            finally { if (current()) download.disabled = false; }
          };
          row.append(name, download);
          if (mutable && !file.submitted) {
            const remove = document.createElement("button");
            remove.className = "btn btn-ghost btn-inline";
            remove.type = "button";
            remove.textContent = "移除附件";
            remove.onclick = () => {
              if (confirm("移除此未送审的附件？")) mutate(async () => {
                await api(`/experiences/${id}/attachments/${file.id}`, {method: "DELETE"});
                status.textContent = "已移除附件。";
              });
            };
            row.append(remove);
          }
          list.append(row);
        }
      } catch (error) {
        if (current()) list.textContent = error.message;
      } finally {
        loading = false;
        if (current()) updatePending();
      }
    }

    async function mutate(action) {
      if (!current() || busy || experienceSaving || !mutable) return;
      busy = true;
      experienceSaving = true;
      syncExperienceUnloadWarning();
      const controls = [...panel.querySelectorAll("button, input")].filter(el => !el.disabled);
      controls.forEach(el => { el.disabled = true; });
      status.textContent = "正在保存附件…";
      try {
        await action();
        if (current()) await load();
      } catch (error) {
        if (current()) status.textContent = error.message;
      } finally {
        busy = false;
        experienceSaving = false;
        controls.forEach(el => { el.disabled = false; });
        if (current()) updatePending();
        syncExperienceUnloadWarning();
      }
    }

    panel.querySelector("[data-refresh-attachments]").onclick = () => {
      if (!busy) load();
    };
    upload?.querySelector("[data-add-attachment]").addEventListener("click", () => {
      const file = input.files[0];
      if (!file) {
        status.textContent = "请先选择需要随经验提交的原始文件。";
        return;
      }
      mutate(async () => {
        await uploadExperienceAttachment(id, file);
        input.value = "";
        status.textContent = "原始附件已保存，将随经验送审。";
      });
    });
    updatePending();
    load();
  });
}
