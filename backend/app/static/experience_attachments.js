// Pending File objects live only in this authenticated page session.
const pendingExperienceAttachments = new Map();
const failedExperienceAttachments = new Map();
const pendingAttachmentOptions = new WeakMap();
const savedAttachmentOptions = new Map();
const runningAttachmentAnalyses = new Map();
const attachmentAnalysisRequests = new Map();

async function waitForAttachmentAnalysis(id) {
  // The automatic queue runs sequentially and is scoped to this experience.
  const job = runningAttachmentAnalyses.get(id);
  if (job) await job;
  const requests = attachmentAnalysisRequests.get(id);
  if (requests) await Promise.allSettled([...requests]);
}

const experienceAttachmentLimits = {max_files: 10, max_bytes: 100 * 1024 * 1024, max_total_bytes: 300 * 1024 * 1024};

function pendingAttachmentFiles(key) {
  return pendingExperienceAttachments.get(key) || [];
}

function stageExperienceAttachment(key, file, saved = [], limits = experienceAttachmentLimits) {
  const files = pendingAttachmentFiles(key);
  const existing = files.find(item => item === file || (item.name === file.name && item.size === file.size &&
    item.lastModified === file.lastModified && item.type === file.type));
  if (existing) return existing;
  if (files.length + saved.length >= limits.max_files) throw new Error("每条经验最多保留 " + limits.max_files + " 个审核附件。可移除待保存附件。");
  if (files.reduce((sum, item) => sum + item.size, 0) + saved.reduce((sum, item) => sum + item.byte_size, 0) + file.size > limits.max_total_bytes) {
    throw new Error("审核附件合计不得超过 " + attachmentSize(limits.max_total_bytes) + "。");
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
      const stored = await uploadExperienceAttachment(draftId, file);
      savedAttachmentOptions.set(stored.id, pendingAttachmentOptions.get(file) || {});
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
  if (!type || !file.size) {
    throw new Error("请选择支持的非空文件。");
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

function renderExperienceAttachments(exp, editable = false, reviewing = false) {
  return `<section class="experience-attachments" data-private-attachments="${exp.id}" data-attachment-editable="${editable}" data-attachment-reviewing="${reviewing}" data-attachments-loaded="false">
    <header class="experience-attachment-header">
      <div><h3>原始审核附件 <span class="experience-attachment-count" data-attachment-count></span></h3>
        <p>附件默认私有。经贡献者授权及审核，文字可用于经验检索和 AI 问答；原文件另行授权并审核后方可预览及下载。 ${reviewing ? "有已授权附件时，请展开智能分析核对快照并勾选发布。" : ""}</p></div>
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
    const reviewing = panel.dataset.attachmentReviewing === "true";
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
      panel.dataset.attachmentsLoaded = "false";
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
        const automatic = [];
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
          const publicationBadge = document.createElement("span");
          publicationBadge.className = "experience-publication-state";
          function setPublication(status) {
            publicationBadge.dataset.publicationStatus = status || "private";
            publicationBadge.textContent = ({private:"仅审核", authorized:"已授权 · 待审核", approved:"已审核发布", restricted:"已审核 · 许可受限"})[status] || "仅审核";
          }
          setPublication(file.publication_status);
          row.querySelector(".experience-file-meta").append(publicationBadge);
          const analysis = makeAttachmentAnalysis(root, id, file, mutable, current, data.analysis_enabled, reviewing, setPublication);
          actions.append(analysis.toggle);
          list.append(row, analysis.panel);
          if (mutable && data.analysis_enabled && file.analysis_status === "not_analyzed") {
            automatic.push(analysis.auto);
          } else {
            savedAttachmentOptions.delete(file.id);
          }
        }
        const activeJob = runningAttachmentAnalyses.get(id);
        if (automatic.length && activeJob) {
          activeJob.finally(() => { if (current()) load(); });
        } else if (automatic.length) {
          const promise = (async () => {
            for (const analyze of automatic) {
              if (!current()) break;
              await analyze();
            }
          })();
          runningAttachmentAnalyses.set(id, promise);
          promise.finally(() => { if (runningAttachmentAnalyses.get(id) === promise) runningAttachmentAnalyses.delete(id); });
        }
        panel.dataset.attachmentsLoaded = "true";
        panel.dataset.authorizedCount = String(data.results.filter(file => file.publication_status === "authorized").length);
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

// Details are scoped to the authenticated panel and never put in browser storage.
function makeAttachmentAnalysis(root, id, file, editable, current, enabled, reviewing, setPublication) {
  const panel = document.createElement("section");
  panel.className = "experience-analysis hidden";
  panel.dataset.attachmentAnalysis = String(file.id);
  const endpoint = `/experiences/${id}/attachments/${file.id}/analysis`;
  let result = null, busy = false, opened = false, failure = "";
  const labels = {not_analyzed:"待解析", ready:"已分析", needs_review:"需人工核对"};
  const toggle = makeAttachmentButton((labels[file.analysis_status] || "查看") + " · 智能分析", async () => {
    opened = !opened;
    panel.classList.toggle("hidden", !opened);
    toggle.setAttribute("aria-expanded", String(opened));
    if (opened && !result && !busy) await request();
    else if (opened && (busy || !panel.hasChildNodes())) render();
  });
  toggle.setAttribute("aria-expanded", "false");
  const fieldLabels = {difficulty:"学习难点", assignments:"作业情况", assessment:"考核信息", advice:"备考建议"};
  const relations = {matching:"可能一致", possible_conflict:"可能存在差异", related:"相关，需确认", not_located:"未定位直接线索"};
  const modelNotes = {"configured-model-unavailable":"未配置模型，已使用本地规则。",
    "privacy-warning":"检测到可能的联系方式，未向模型发送文本；请人工核对。",
    "model-partial":"部分分段模型分析失败或达到配额/时间限制；其余部分保留本地摘要。可重试。",
    "model-fallback":"模型暂不可用或输出未通过校验，已使用本地全文摘录。"};

  function render() {
    if (!current()) return;
    const selectedReview = panel.querySelector("[data-review-publication]");
    const wasSelected = selectedReview?.checked;
    const selectedDigest = selectedReview?.dataset.publicationDigest;
    const selectedOriginal = panel.querySelector("[data-review-original-publication]");
    const wasOriginalSelected = selectedOriginal?.checked;
    const originalDigest = selectedOriginal?.dataset.originalDigest;
    const previousPreview = panel.querySelector(".experience-analysis-text");
    const edited = previousPreview?.value;
    const originalText = previousPreview?.dataset.originalText;
    const status = busy ? "分析中…" : failure ? "需重试" : labels[result?.status || file.analysis_status] || "智能分析";
    toggle.textContent = status + " · 智能分析";
    if (result?.publication) setPublication(result.publication.status);
    if (!opened) return;
    const data = result;
    const mode = data?.summary_mode === "configured-model" ? "配置模型" : "本地规则";
    const compareMode = data?.comparison_mode === "configured-model" ? "配置模型 + 规则" : "本地规则";
    panel.innerHTML = `<header class="experience-analysis-heading">
      <div><h4>附件智能分析</h4><p>全文分段分析、学习摘要与核对 · 不改变原文与审核结论</p></div>
      <span class="experience-analysis-badge">${esc(status)}</span></header>
      ${busy ? '<p class="experience-analysis-progress" role="status">正在按页或分段分析完整附件，请保持页面打开。长课件、视觉分析可能需要数分钟。</p>' : ""}
      ${failure ? `<p class="experience-upload-error" role="status">${esc(failure)}</p>` : ""}
      ${data?.status === "needs_review" ? `<p class="experience-upload-error">${esc(data.extraction?.error || "未识别到文字")} 原文件仍可下载，必要时切换语言并重试。</p>` : ""}
      ${data?.status === "not_analyzed" ? '<p class="experience-feedback">尚未解析此文件。可以直接解析已保存的文件，无需重新上传。</p>' : ""}
      ${data?.model_note ? `<p class="experience-feedback">${esc(modelNotes[data.model_note] || "本次采用本地规则。")}</p>` : ""}
      ${data?.document_summary ? renderDocumentSummary(data.document_summary, data.extraction) : ""}
      ${data?.visual_analysis ? renderDocumentVision(data.visual_analysis) : ""}
      ${data?.text ? `<div class="experience-analysis-content">
        <div class="experience-analysis-subtitle"><h5>附件内容整理</h5><span>${esc(mode)}</span></div>
        <div class="experience-analysis-grid">${Object.entries(fieldLabels).map(([key, label]) =>
          `<div><strong>${esc(label)}</strong><p>${esc(data.summary?.[key] || "未提及")}</p></div>`).join("")}</div>
        <div class="experience-analysis-subtitle"><h5>与经验原文比对</h5><span>${esc(compareMode)}</span></div>
        ${data.comparison_stale ? '<p class="field-hint">经验原文已修改，旧模型比对不再使用；当前显示重新计算的规则比对。</p>' : ""}
        <p class="field-hint">最多展示 12 段经验。匹配不证明真实性或独立来源；未匹配不代表错误。请核对原文件及适用学期。</p>
        <div class="experience-analysis-findings">${(data.findings || []).map(item => `<article class="experience-analysis-finding is-${esc(item.relation)}">
          <div class="experience-analysis-subtitle"><strong>${esc(relations[item.relation] || "需核对")}</strong></div>
          <p><b>经验原文：</b>${esc(item.claim)}</p><p><b>附件摘录：</b>${esc(item.excerpt || "未定位直接对应的文字")}</p></article>`).join("")}</div>
        <label class="field-label">提取文字（${editable ? "可核对、删改后引入原文" : "仅供审核核对"}）
          <textarea class="textarea experience-analysis-text" rows="5" ${editable ? "" : "readonly"}></textarea>
        </label>
        <p class="field-hint">${esc([...(data.extraction?.warnings || []), ...(data.extraction?.privacy_warnings || [])].join(" "))}</p>
        ${editable ? '<button class="btn btn-primary experience-compact-btn" type="button" data-analysis-append>追加核对后的文字到原文 ↑</button><p class="field-hint">追加后请再次保存原文并整理。只有确认送审并授权公开的经验内容才可能进入 AI 问答。</p>' : ""}
        </div>` : ""}
      ${data?.publication ? renderAttachmentPublication(data.publication, file, editable, reviewing) : ""}
      ${data?.can_analyze || (failure && enabled && editable) ? `<div class="experience-analysis-controls">
        ${data?.ocr_languages?.length && /\\.(png|jpe?g|webp|pdf)$/i.test(file.filename) ? `<label class="field-label">OCR 语言<select class="select" data-analysis-language>
          <option value="zh-Hans-CN">简体中文</option><option value="en-US">English</option></select></label>` : ""}
        <button class="btn btn-ghost experience-compact-btn" type="button" data-analysis-retry>${data?.status === "ready" ? "重新解析" : "解析附件"}</button>
        </div>` : ""}
      ${editable && data?.can_model && (data?.text || data?.vision_configured) ? `<div class="experience-analysis-model">
        <label class="experience-analysis-consent"><input type="checkbox" data-analysis-consent ${data.model_configured ? "" : "disabled"}><span><strong>允许本次使用配置模型</strong><small>按照分段向管理员配置的模型发送完整提取文字和经验原文；请勿发送敏感信息。</small></span></label>
        ${data.vision_configured ? '<label class="experience-analysis-consent"><input type="checkbox" data-vision-consent><span><strong>同时分析 PDF 页面、图表和公式</strong><small>额外向已配置视觉模型发送每页渲染图片。图片可能包含 OCR 未发现的隐私，请检查原文件。可能消耗更多模型配额。</small></span></label>' : (/\.pdf$/i.test(file.filename) ? '<p class="field-hint">当前未启用视觉模型；可分析全文，但不能理解图表的具体内容。</p>' : "")}
        <button type="button" class="btn btn-primary experience-compact-btn" data-analysis-model ${data.model_configured ? "" : "disabled"}>AI 深度分析</button>
        ${data.model_configured ? "" : '<p class="field-hint">当前未配置模型，本地解析与规则比对仍可使用。</p>'}</div>` : ""}
      <p class="experience-feedback" data-analysis-note role="status" aria-live="polite"></p>`;
    const preview = panel.querySelector(".experience-analysis-text");
    if (preview) {
      preview.value = originalText === data.text && edited !== undefined ? edited : data.text;
      preview.dataset.originalText = data.text;
    }
    const reviewBox = panel.querySelector("[data-review-publication]");
    if (reviewBox && wasSelected && reviewBox.dataset.publicationDigest === selectedDigest) reviewBox.checked = true;
    const originalReviewBox = panel.querySelector("[data-review-original-publication]");
    if (originalReviewBox && wasOriginalSelected && originalReviewBox.dataset.originalDigest === originalDigest && reviewBox?.checked) originalReviewBox.checked = true;
    originalReviewBox?.addEventListener("change", () => {
      if (originalReviewBox.checked && reviewBox) reviewBox.checked = true;
    });
    reviewBox?.addEventListener("change", () => {
      if (!reviewBox.checked && originalReviewBox) originalReviewBox.checked = false;
    });
    panel.querySelector("[data-original-publication-authorize]")?.addEventListener("click", () => {
      if (experienceSaving || busy) return;
      if (!panel.querySelector("[data-original-publication-consent]")?.checked) {
        panel.querySelector("[data-publication-note]").textContent = "请先检查完整原文件及元数据，并确认公开下载授权。";
        return;
      }
      changePublication(true, true);
    });
    panel.querySelector("[data-original-publication-withdraw]")?.addEventListener("click", () => {
      if (experienceSaving || busy) return;
      if (confirm("撤回原文件公开授权？之后其他用户无法预览或下载此文件，已经授权发布的提取文字不受影响。")) changePublication(false, true);
    });
    panel.querySelector("[data-publication-authorize]")?.addEventListener("click", () => {
      if (experienceSaving || busy) return;
      if (!panel.querySelector("[data-publication-consent]")?.checked) {
        panel.querySelector("[data-publication-note]").textContent = "请先核对公开文字并确认授权声明。";
        return;
      }
      if (preview && preview.value !== data.text) {
        panel.querySelector("[data-publication-note]").textContent = "公开授权仅针对服务端原始提取文字。请先使用脱敏文件或恢复该提取文字后核对授权。";
        return;
      }
      if (data?.publication?.original?.status !== "private" && data?.publication?.original?.status &&
          !confirm("重新授权提取文字将撤回原文件公开授权，需再次授权原文件。确定继续？")) return;
      changePublication(true);
    });
    panel.querySelector("[data-publication-withdraw]")?.addEventListener("click", () => {
      if (experienceSaving || busy) return;
      if (confirm("撤回此附件的公开授权？文件仍保留在审核材料中；已公开的附件文字将退出检索及 AI 问答，原文件也将停止公开。")) changePublication(false);
    });
    const language = panel.querySelector("[data-analysis-language]");
    if (language) language.value = data.ocr_language || "zh-Hans-CN";
    panel.querySelector("[data-analysis-retry]")?.addEventListener("click", () => {
      if (editable && experienceSaving) return;
      if (preview && preview.value !== data.text && !confirm("重新解析会替换未追加的文字，确定继续？")) return;
      request({refresh:true, ocr_language:language?.value || null});
    });
    panel.querySelector("[data-analysis-model]")?.addEventListener("click", () => {
      if (experienceSaving) return;
      const note = panel.querySelector("[data-analysis-note]");
      if (!panel.querySelector("[data-analysis-consent]").checked) {
        note.textContent = "请先确认本次模型分析的授权说明。"; return;
      }
      if (experienceDraftChanges.get(id)?.raw_text !== undefined) {
        note.textContent = "请先保存修改后的经验原文，再使用模型比对。"; return;
      }
      request({use_model:true, use_vision:Boolean(panel.querySelector("[data-vision-consent]")?.checked)});
    });
    panel.querySelector("[data-analysis-append]")?.addEventListener("click", () => {
      const raw = root.querySelector("#submit-form [name=raw_text]");
      if (experienceSaving || !raw || raw.disabled || !preview) return;
      const note = panel.querySelector("[data-analysis-note]");
      if (!checkExperienceImportReady(root)) return;
      const text = preview.value.trim();
      if (!text) { note.textContent = "请先核对并保留需要导入的文字。"; return; }
      if (raw.value.includes(text)) { note.textContent = "这段文字已包含在原文中，无需重复追加。"; return; }
      const combined = raw.value.trim() ? raw.value + "\n\n" + text : text;
      if (Array.from(combined).length > 12000) { note.textContent = "经验简介最多 12000 字。请选取摘要；完整附件文字可单独授权检索，无需复制全文。"; return; }
      raw.value = combined;
      raw.dispatchEvent(new Event("input", {bubbles:true}));
      root.querySelector("[data-draft-status]").textContent = "附件文字已追加，请保存原文并整理。";
      focusExperienceSection(root.querySelector("#experience-original"));
      raw.focus({preventScroll:true});
    });
    if (busy) panel.querySelectorAll("button, input, select, textarea").forEach(el => {el.disabled = true;});
  }
  async function changePublication(authorize, original = false) {
    if (!current() || busy || experienceSaving) return;
    busy = true;
    if (editable) { experienceSaving = true; syncExperienceUnloadWarning(); }
    failure = "";
    render();
    try {
      const data = await api(endpoint.replace(/\/analysis$/, original ? "/original-publication" : "/publication"), {
        method:"PUT", body: original ? {authorize,
          expected_file_sha256:authorize ? result.publication.original.file_sha256 : null,
          expected_text_sha256:authorize ? result.publication.text_sha256 : null}
          : {authorize, expected_text_sha256:authorize ? result.publication.current_text_sha256 : null}
      });
      if (current()) {
        result.publication = data.publication;
        toast(original ? (authorize ? "已授权公开原文件，等待审核员核对完整文件。" : "原文件公开授权已撤回。")
          : (authorize ? "已保存附件公开授权，等待审核员确认发布。" : "附件公开授权已撤回。"));
      }
    } catch (error) {
      if (current()) failure = error.message;
    } finally {
      busy = false;
      if (editable) { experienceSaving = false; syncExperienceUnloadWarning(); }
      render();
    }
  }
  function request(options = null) {
    const promise = runRequest(options);
    if (options) {
      const requests = attachmentAnalysisRequests.get(id) || new Set();
      requests.add(promise);
      attachmentAnalysisRequests.set(id, requests);
      promise.finally(() => {
        requests.delete(promise);
        if (!requests.size && attachmentAnalysisRequests.get(id) === requests) attachmentAnalysisRequests.delete(id);
      });
    }
    return promise;
  }
  async function runRequest(options = null) {
    if (!current() || busy) return;
    busy = true; failure = ""; render();
    try {
      const data = await api(endpoint, options ? {method:"POST", body:options} : {});
      if (current()) {
        result = data;
        if (data.retry_error) failure = data.retry_error + " 已保留上次解析结果。";
      }
    } catch (error) {
      if (current()) failure = error.message + "。可刷新或重试，原文件不会丢失。";
    } finally {
      busy = false;
      render();
    }
  }
  return {toggle, panel, auto: async () => {
    const options = savedAttachmentOptions.get(file.id) || {};
    savedAttachmentOptions.delete(file.id);
    await request(options);
  }};
}


function renderDocumentSummary(summary, extraction) {
  const coverage = summary.total_chunks || 0;
  const modelCount = summary.model_chunks || 0;
  const isModel = summary.mode === "model-all";
  const mode = isModel ? "AI 全文摘要" : summary.mode === "model-partial" ? "AI + 本地摘录" : "本地全文摘录";
  const legacy = extraction?.version !== 2;
  return `<section class="document-study-summary">
    <div class="experience-analysis-subtitle"><h5>全文学习摘要</h5><span>${esc(mode)}</span></div>
    <div class="document-study-stats">
      <div><strong>${Number(extraction?.pages || summary.total_sections).toLocaleString()}</strong><small>${extraction?.format?.includes("presentation") ? "幻灯片" : extraction?.format?.includes("spreadsheet") ? "工作表" : "解析单元 / 页"}</small></div>
      <div><strong>${Number(summary.text_characters).toLocaleString()}</strong><small>完整提取字符</small></div>
      <div><strong>${modelCount}/${coverage}</strong><small>AI 摘要分段</small></div>
    </div>
    ${legacy ? '<p class="field-hint">这是旧版提取结果。请点击重新解析，以处理全部页数和文字。</p>' : ""}
    <p class="document-study-overview">${esc(summary.overview)}</p>
    <p class="field-hint">${isModel ? "已对所有分段生成 AI 学习摘要；生成内容可能出错，请核对原件。" : "本地摘录遍历全部已提取文字；未经过模型的分段仅为代表性摘录，不是语义总结。"} ${summary.unreadable_sections?.length ? "文字缺失或 OCR 不完整：" + esc(summary.unreadable_sections.join("、")) + "。" : ""}</p>
    ${summary.visual_sections ? `<p class="field-hint">发现 ${summary.visual_sections} 个含图片或矢量图形的解析单元；仅检测图形对象不代表已理解图表。</p>` : ""}
    <details class="document-study-details"><summary>查看各分段知识点（${coverage} 段）</summary>
      ${(summary.sections || []).map(row => `<article class="document-study-section"><header><strong>${esc(row.range)}</strong><small>${row.mode === "model" ? "AI 摘要" : "本地摘录"}</small></header>
      ${row.points?.length ? '<ul>' + row.points.map(point => '<li>' + esc(point) + '</li>').join("") + '</ul>' : '<p>未提取到文字。</p>'}</article>`).join("")}
    </details>
  </section>`;
}

function renderDocumentVision(visual) {
  const label = {complete:"全部页面已分析", partial:"部分页面已分析", "provider-unavailable":"视觉模型不可用或配额不足",
    "privacy-warning":"检测到隐私信息，未发送", "render-failed":"PDF 页面渲染失败", unavailable:"未配置视觉模型"}[visual.status] || "需人工核对";
  return `<section class="document-study-summary document-vision-summary">
    <div class="experience-analysis-subtitle"><h5>PDF 图表与页面视觉分析</h5><span>${esc(label)}</span></div>
    <p><strong>${visual.analyzed_pages} / ${visual.total_pages} 页</strong> · AI 视觉学习笔记，不作为公开引用证据。</p>
    ${visual.overview ? '<p class="document-study-overview">' + esc(visual.overview) + '</p>' : ""}
    ${visual.pages?.length ? `<details class="document-study-details"><summary>查看逐页图表与内容分析</summary>
    ${visual.pages.map(row => `<article class="document-study-section"><header><strong>第 ${row.page} 页</strong></header><p>${esc(row.summary)}</p>
        ${row.uncertain ? '<small>需核对：' + esc(row.uncertain) + '</small>' : ""}</article>`).join("")}</details>` : ""}
  </section>`;
}


function renderAttachmentPublication(publication, file, editable, reviewing) {
  const status = publication.status;
  const label = ({private:"仅审核 · 未授权公开", authorized:"已授权 · 待审核确认", approved:"已审核发布 · 受来源许可约束", restricted:"已审核 · 当前不可公开"})[status] || "仅审核";
  const original = publication.original || {};
  const originalLabel = ({private:"原文件私有", authorized:"已授权 · 待审核", approved:"已公开 · 可下载", restricted:"已审核 · 当前不可公开"})[original.status] || "原文件私有";
  const changed = publication.current_text_sha256 && publication.text_sha256 &&
    publication.current_text_sha256 !== publication.text_sha256;
  return `<section class="experience-publication-panel">
    <div class="experience-analysis-subtitle"><h5>文件公开与知识库</h5><span>${esc(label)}</span></div>
    <p class="field-hint">仅经授权和人工审核的文件名及提取文字可以公开检索和供 AI 引用。原文件须另行明确授权审核。附件与本条经验属于同一来源。</p>
    ${publication.authorized_text ? `<div class="experience-publication-snapshot">
      <strong>已授权的公开文字（审核使用此快照）</strong>
      <div class="experience-publication-text">${esc(publication.authorized_text)}</div>
      <small>授权时间：${esc(prettyDate(publication.authorized_at))}</small>
      </div>` : ""}
    ${changed ? '<p class="notice warning">当前重新识别的文字与已授权快照不同。公开范围不会自动改变；如需更新，贡献者须重新授权并送审。</p>' : ""}
    ${editable && publication.can_authorize ? `<label class="experience-analysis-consent">
      <input type="checkbox" data-publication-consent><span><strong>我已核对当前完整提取文字及文件名，有权公开并用于 AI 问答</strong><small>确认不包含隐私、个人联系方式或未授权的课程资料；同意在审核通过后公开提取文字（包括被配置模型引用）。</small></span>
      </label><button type="button" class="btn btn-primary experience-compact-btn" data-publication-authorize>${status === "private" ? "授权公开附件文字" : "重新授权当前提取文字"}</button>` : ""}
    ${editable && publication.privacy_warnings?.length ? `<p class="experience-upload-error">${esc(publication.privacy_warnings.join("、"))}。请改用脱敏文件；不可授权当前文字。</p>` : ""}
    ${reviewing && publication.can_review ? `<label class="experience-analysis-consent experience-review-publish">
      <input type="checkbox" data-review-publication value="${file.id}" data-publication-digest="${esc(publication.text_sha256)}"><span><strong>已核对授权快照，随经验发布该附件文字</strong><small>确认有权使用、无敏感内容且适用范围准确。未勾选则保持私有。</small></span>
      </label>` : ""}
    ${reviewing && status === "private" ? '<p class="field-hint">贡献者未授权公开；审核员只能将此附件用于私有审核。</p>' : ""}
    ${publication.can_withdraw ? '<button type="button" class="btn btn-ghost experience-compact-btn" data-publication-withdraw>撤回附件公开授权</button>' : ""}
    <div class="experience-original-publication">
      <div class="experience-analysis-subtitle"><h5>原文件公开 / 下载</h5><span>${esc(originalLabel)}</span></div>
      <p class="field-hint">默认仅审核可见。授权后且审核员确认发布，所有可查看此经验的用户可下载完整文件，图片可预览。请先检查图片、文档隐藏内容及元数据，确保有权分享且不含隐私。</p>
      ${editable && original.can_authorize && original.status === "private" ? `<label class="experience-analysis-consent">
        <input type="checkbox" data-original-publication-consent><span><strong>我已核对完整原文件及元数据，授权公开预览及下载</strong><small>公开的是上传时的原始文件，而不只是 OCR 文字。</small></span></label>
        <button type="button" class="btn btn-primary experience-compact-btn" data-original-publication-authorize>授权公开原文件</button>` : ""}
      ${editable && !original.can_authorize && status === "private" ? '<p class="field-hint">请先授权公开附件文字，再授权原文件。</p>' : ""}
      ${reviewing && original.can_review ? `<label class="experience-analysis-consent experience-review-publish">
        <input type="checkbox" data-review-original-publication value="${file.id}" data-original-digest="${esc(original.file_sha256)}"><span><strong>已核对完整原文件，同意公开预览及下载</strong><small>请先下载原文件人工核对，包括图片与元数据；勾选同时选择发布附件文字。</small></span></label>` : ""}
      ${reviewing && original.status === "private" ? '<p class="field-hint">贡献者未授权原文件公开；即使文字发布，原件仍仅审核可见。</p>' : ""}
      ${original.can_withdraw ? '<button type="button" class="btn btn-ghost experience-compact-btn" data-original-publication-withdraw>撤回原文件公开授权</button>' : ""}
    </div>
    <p class="experience-feedback" data-publication-note role="status" aria-live="polite"></p>
  </section>`;
}
