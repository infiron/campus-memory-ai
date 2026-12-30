// Pending File objects live only in this authenticated page session.
const pendingExperienceAttachments = new Map();
const failedExperienceAttachments = new Map();
const experienceAttachmentLimits = {max_files: 3, max_bytes: 10 * 1024 * 1024, max_total_bytes: 20 * 1024 * 1024};

function pendingAttachmentFiles(key) {
  return pendingExperienceAttachments.get(key) || [];
}

function stageExperienceAttachment(key, file, saved = [], limits = experienceAttachmentLimits) {
  const files = pendingAttachmentFiles(key);
  const existing = files.find(item => item === file || (item.name === file.name && item.size === file.size &&
    item.lastModified === file.lastModified && item.type === file.type));
  if (existing) return existing;
  if (files.length + saved.length >= limits.max_files) throw new Error("每条经验最多保留 3 个审核附件。可移除待保存附件，或使用仅导入文字模式。");
  if (files.reduce((sum, item) => sum + item.size, 0) + saved.reduce((sum, item) => sum + item.byte_size, 0) + file.size > limits.max_total_bytes) {
    throw new Error("审核附件合计不得超过 20 MB。");
  }
  pendingExperienceAttachments.set(key, [...files, file]);
  syncExperienceUnloadWarning();
  return file;
}

function removePendingExperienceAttachment(key, file) {
  const remaining = pendingAttachmentFiles(key).filter(item => item !== file);
  if (remaining.length) {
    pendingExperienceAttachments.set(key, remaining);
    if (failedExperienceAttachments.get(key)?.file === file) failedExperienceAttachments.set(key, {file:null, message:""});
  }
  else {
    pendingExperienceAttachments.delete(key);
    failedExperienceAttachments.delete(key);
  }
  syncExperienceUnloadWarning();
}

async function savePendingExperienceAttachment(key, draftId) {
  const files = pendingAttachmentFiles(key);
  if (!files.length) return;
  if (key !== draftId) {
    pendingExperienceAttachments.delete(key);
    pendingExperienceAttachments.set(draftId, [...files, ...pendingAttachmentFiles(draftId)]);
  }
  // Keep every not-yet-saved file for retry; already successful uploads are removed.
  for (const file of [...pendingAttachmentFiles(draftId)]) {
    try {
      await uploadExperienceAttachment(draftId, file);
      removePendingExperienceAttachment(draftId, file);
    } catch (error) {
      if (pendingAttachmentFiles(draftId).length) {
        failedExperienceAttachments.set(draftId, {file, message: file.name + "：" + error.message});
      }
      throw new Error(file.name + "：" + error.message);
    }
  }
  failedExperienceAttachments.delete(draftId);
}

async function uploadExperienceAttachment(id, file) {
  const type = experienceFileContentType(file);
  if (!type || !file.size || file.size > experienceAttachmentLimits.max_bytes) {
    throw new Error("请选择支持的非空文件，单个附件不得超过 10 MB。");
  }
  return api(`/experiences/${id}/attachments`, {
    method: "POST", body: file,
    headers: {"Content-Type": type, "X-Attachment-Name": encodeURIComponent(file.name)}
  });
}

function attachmentSize(bytes) {
  return bytes >= 1024 * 1024 ? (bytes / (1024 * 1024)).toFixed(1) + " MB" : Math.max(1, Math.ceil(bytes / 1024)) + " KB";
}

function experienceFileKind(filename) {
  const ext = filename.split(".").pop().toLowerCase();
  return ({png:"IMG", jpg:"IMG", jpeg:"IMG", webp:"IMG", docx:"DOC", pdf:"PDF", txt:"TXT"})[ext] || "FILE";
}

function makeAttachmentRow(filename, bytes, detail, pending = false) {
  const row = document.createElement("div");
  row.className = "experience-file-row";
  const icon = document.createElement("span");
  icon.className = "experience-file-kind";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = experienceFileKind(filename);
  const info = document.createElement("div");
  info.className = "experience-file-info";
  const name = document.createElement("strong");
  name.className = "experience-file-name";
  name.textContent = filename;
  const meta = document.createElement("div");
  meta.className = "experience-file-meta";
  const size = document.createElement("span");
  size.textContent = attachmentSize(bytes);
  const badge = document.createElement("span");
  badge.className = "experience-file-state" + (pending ? " is-pending" : "");
  badge.textContent = detail;
  meta.append(size, badge);
  info.append(name, meta);
  const actions = document.createElement("div");
  actions.className = "experience-file-actions";
  row.append(icon, info, actions);
  return {row, actions};
}

function makeAttachmentButton(label, callback, primary = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = primary ? "btn btn-primary experience-compact-btn" : "btn btn-ghost experience-compact-btn";
  button.textContent = label;
  button.onclick = callback;
  return button;
}

function renderExperienceAttachments(exp, editable = false) {
  return `<section class="experience-attachments" data-private-attachments="${exp.id}" data-attachment-editable="${editable}">
    <header class="experience-attachment-header">
      <div><h3>原始审核附件 <span class="experience-attachment-count" data-attachment-count></span></h3>
        <p>仅本人及有审核权限的人员可见，不会公开或进入 AI 问答。</p></div>
      <div class="experience-file-actions">
        <button class="btn btn-ghost experience-compact-btn" type="button" data-refresh-attachments>刷新</button>
        ${editable ? '<button class="btn btn-ghost experience-compact-btn" type="button" data-edit-attachments>管理文件 ↑</button>' : ""}
      </div>
    </header>
    <div class="experience-file-list" data-attachment-list role="status" aria-live="polite">正在读取附件…</div>
    ${editable ? '<div class="experience-file-list" data-pending-attachment></div>' : ""}
    <p class="experience-feedback" data-attachment-status aria-live="polite" role="status"></p>
  </section>`;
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
  return Promise.allSettled([...root.querySelectorAll("[data-private-attachments]")].map(panel => {
    const id = Number(panel.dataset.privateAttachments);
    const editable = panel.dataset.attachmentEditable === "true";
    const token = state.token;
    const current = () => panel.isConnected && state.token === token;
    const status = panel.querySelector("[data-attachment-status]");
    const list = panel.querySelector("[data-attachment-list]");
    const count = panel.querySelector("[data-attachment-count]");
    const pending = panel.querySelector("[data-pending-attachment]");
    let loading = false;
    let mutable = false;
    let busy = false;

    function notifyQueue() {
      root.dispatchEvent(new CustomEvent("experience:attachment-queue-changed"));
    }

    function updatePending() {
      if (!pending || !current()) return;
      pending.replaceChildren();
      const files = pendingAttachmentFiles(id);
      if (!files.length) return;
      const note = document.createElement("p");
      note.className = "experience-feedback";
      const failure = failedExperienceAttachments.get(id);
      const failed = Boolean(failure);
      note.textContent = failed ? (failure.message ? failure.message + "。 " : "") + "有附件尚未保存，请重试上传或取消待上传文件后再送审。"
        : "这些文件已在上方选择，请保存原文以同步附件。";
      if (failed) note.classList.add("experience-upload-error");
      pending.append(note);
      for (const file of files) {
        const {row, actions} = makeAttachmentRow(file.name, file.size, "待保存", true);
        const remove = makeAttachmentButton("取消待上传", () => {
          if (experienceSaving) return;
          removePendingExperienceAttachment(id, file);
          updatePending();
          notifyQueue();
          status.textContent = "已取消待上传附件。";
        });
        remove.disabled = busy;
        actions.append(remove);
        pending.append(row);
      }
      const retry = failed ? makeAttachmentButton("重试上传", () => mutate(async () => {
        await savePendingExperienceAttachment(id, id);
        status.textContent = "原始附件已保存。";
        toast("原始附件已保存。");
      }), true) : makeAttachmentButton("返回保存原文 ↑", () => focusExperienceSection(root.querySelector("#experience-original")));
      retry.disabled = !mutable || busy;
      const controls = document.createElement("div");
      controls.className = "experience-file-actions";
      controls.append(retry);
      pending.append(controls);
    }

    async function load() {
      if (!current() || loading) return;
      loading = true;
      try {
        const data = await api(`/experiences/${id}/attachments`);
        if (!current()) return;
        mutable = editable && data.can_upload;
        count.textContent = data.results.length;
        if (!editable) count.setAttribute("aria-label", data.results.length + " 个附件");
        list.replaceChildren();
        if (!data.results.length) {
          const empty = document.createElement("p");
          empty.className = "experience-attachment-empty";
          empty.textContent = "暂无原始附件";
          list.append(empty);
        }
        for (const file of data.results) {
          const {row, actions} = makeAttachmentRow(file.filename, file.byte_size, file.submitted ? "已送审" : "已保存待送审");
          const download = makeAttachmentButton("下载原文件", async () => {
            download.disabled = true;
            try { await downloadExperienceAttachment(id, file, current); }
            catch (error) { if (current()) status.textContent = error.message; }
            finally { if (current()) download.disabled = false; }
          });
          actions.append(download);
          if (mutable && !file.submitted) actions.append(makeAttachmentButton("移除附件", () => {
            if (confirm("移除此未送审的附件？")) mutate(async () => {
              await api(`/experiences/${id}/attachments/${file.id}`, {method: "DELETE"});
              status.textContent = "已移除附件。";
            });
          }));
          list.append(row);
        }
        if (editable) root.dispatchEvent(new CustomEvent("experience:attachments-loaded", {detail: data}));
      } catch (error) {
        if (current()) list.textContent = error.message;
      } finally {
        loading = false;
        updatePending();
      }
    }

    async function mutate(action) {
      if (!current() || busy || experienceSaving || !mutable) return;
      if (!checkExperienceImportReady(root)) return;
      busy = true;
      experienceSaving = true;
      syncExperienceUnloadWarning();
      const controls = [...panel.querySelectorAll("button")].filter(el => !el.disabled);
      controls.forEach(el => { el.disabled = true; });
      status.textContent = "正在保存附件…";
      try {
        await action();
      } catch (error) {
        if (current()) status.textContent = error.message;
      } finally {
        busy = false;
        if (current()) {
          await load();
          notifyQueue();
          updatePending();
        }
        experienceSaving = false;
        controls.forEach(el => { el.disabled = false; });
        syncExperienceUnloadWarning();
      }
    }

    panel.querySelector("[data-refresh-attachments]").onclick = () => {
      if (!busy) load();
    };
    panel.querySelector("[data-edit-attachments]")?.addEventListener("click", () => {
      focusExperienceSection(root.querySelector("[data-experience-import]"));
    });
    if (editable) root.addEventListener("experience:attachment-queue-changed", updatePending, {signal: experienceComposeEvents.signal});
    updatePending();
    return load();
  }));
}
