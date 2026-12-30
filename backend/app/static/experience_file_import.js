const experienceImportTypes = {
  txt: "text/plain", md: "text/markdown", csv: "text/csv",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp"
};

function experienceFileContentType(file) {
  const extension = file.name.split(".").pop().toLowerCase();
  return Object.hasOwn(experienceImportTypes, extension) ? experienceImportTypes[extension] : null;
}

function renderExperienceFileImport() {
  return `<section class="experience-file-import" data-experience-import aria-labelledby="file-import-title" tabindex="-1">
    <header class="experience-upload-heading">
      <div><h3 id="file-import-title">文件与 AI 智能解析</h3><p>保存原文件后自动解析与辅助审核。在草稿的智能分析中核对并授权公开文字，审核通过后可用于检索及 AI 问答。</p></div>
      <span class="experience-private-tag">默认私有</span>
    </header>
    <fieldset class="experience-upload-modes">
      <legend class="experience-upload-legend">文件用途（选择文件前设置）</legend>
      <label><input type="radio" name="experience_file_mode" value="retain" checked>
        <span><strong>保留原文件</strong><small>保存后自动分析，OCR 可提前使用</small></span></label>
      <label><input type="radio" name="experience_file_mode" value="text">
        <span><strong>仅导入文字</strong><small>识别文字，不保存文件</small></span></label>
    </fieldset>
    <label class="experience-analysis-consent" data-analysis-opt-in-row>
      <input type="checkbox" data-analysis-opt-in disabled>
      <span><strong>保存后使用已配置的 AI 模型深度分析</strong><small data-analysis-opt-in-note>仅在勾选时发送附件提取文字及经验原文至管理员配置的模型；原文件不发送。不勾选则在本地解析和比对。</small></span>
    </label>
    <div class="experience-file-picker" data-file-picker>
      <span class="experience-upload-mark" aria-hidden="true">↑</span>
      <div class="experience-picker-copy"><strong>选择文件或拖放到这里</strong>
        <span id="experience-file-hint">PDF、PPTX、DOCX、XLSX、TXT、MD、CSV、图片</span></div>
      <input class="experience-file-input" id="experience-import-file" type="file" multiple
        aria-label="选择文件" aria-describedby="experience-file-hint" accept=".txt,.md,.csv,.docx,.pptx,.xlsx,.pdf,.png,.jpg,.jpeg,.webp" disabled>
      <label class="experience-picker-button" for="experience-import-file">＋ 选择文件</label>
    </div>
    <div class="experience-upload-meta"><span data-attachment-quota aria-live="polite">正在读取文件功能…</span>
      <span>请仅使用有权分享且不含敏感信息的文件。</span></div>
    <div class="experience-file-list" data-staged-files aria-live="polite"></div>
    <div class="experience-ocr-panel hidden" data-ocr-panel>
      <div class="experience-ocr-header"><div><h4>文字识别（可选）</h4><p data-ocr-filename></p></div>
        <button class="btn btn-ghost experience-compact-btn" type="button" data-clear-ocr-file>关闭识别</button></div>
      <div class="experience-ocr-controls">
        <div class="field hidden" data-ocr-language-field>
          <label class="field-label" for="experience-ocr-language">识别语言</label>
          <select class="select" id="experience-ocr-language"><option value="zh-Hans-CN">简体中文</option><option value="en-US">English</option></select>
        </div>
        <button class="btn btn-ghost" data-extract-file type="button">提取文字 / OCR</button>
      </div>
      <p class="field-hint">PDF 和课件全文解析不限制页数或字数。长文件、扫描件可能需要数分钟；推荐保留原文件，无需把全文复制到经验原文。</p>
      <div data-file-import-preview class="experience-ocr-preview hidden">
        <label class="field-label" for="experience-import-text">提取结果（请核对，可编辑）</label>
        <textarea class="textarea" id="experience-import-text" rows="5"></textarea>
        <p data-file-import-warnings class="field-hint"></p>
        <div class="experience-form-actions">
          <button class="btn btn-primary" type="button" data-apply-file>追加文字到经验原文</button>
          <button class="btn btn-ghost experience-compact-btn" type="button" data-discard-file>放弃本次提取</button>
        </div>
      </div>
    </div>
    <p class="experience-feedback" data-file-import-status role="status" aria-live="polite"></p>
  </section>`;
}

// Before saving, never silently discard un-applied OCR or a transient selection.
function checkExperienceImportReady(host) {
  const panel = host.querySelector("[data-experience-import]");
  if (!panel) return true;
  const status = panel.querySelector("[data-file-import-status]");
  const message = panel.dataset.extracting === "true" ? "正在识别文字，请等待识别完成。"
    : panel.dataset.ocrUnapplied === "true" ? "识别结果尚未追加，请追加文字或放弃本次提取后再保存。"
    : panel.dataset.transientFile === "true" ? "仅导入文字的文件尚未处理，请识别并追加文字或关闭识别。"
    : "";
  if (!message) return true;
  status.textContent = message;
  focusExperienceSection(panel);
  return false;
}

async function bindExperienceFileImport(host, experience) {
  const form = host.querySelector("#submit-form");
  const panel = form?.querySelector("[data-experience-import]");
  if (!panel) return;
  const key = experience?.id ?? "new";
  const token = state.token;
  const current = () => form.isConnected && state.token === token;
  const raw = form.elements.raw_text;
  const fileInput = panel.querySelector("#experience-import-file");
  const drop = panel.querySelector("[data-file-picker]");
  const staged = panel.querySelector("[data-staged-files]");
  const quota = panel.querySelector("[data-attachment-quota]");
  const modes = [...panel.querySelectorAll('[name="experience_file_mode"]')];
  const languageField = panel.querySelector("[data-ocr-language-field]");
  const language = languageField.querySelector("select");
  const modelOptIn = panel.querySelector("[data-analysis-opt-in]");
  const ocrPanel = panel.querySelector("[data-ocr-panel]");
  const extract = panel.querySelector("[data-extract-file]");
  const status = panel.querySelector("[data-file-import-status]");
  const preview = panel.querySelector("[data-file-import-preview]");
  const text = preview.querySelector("textarea");
  const warnings = preview.querySelector("[data-file-import-warnings]");
  const close = panel.querySelector("[data-clear-ocr-file]");
  let limits;
  let attachmentLimits = experienceAttachmentLimits;
  let saved = [];
  let attachmentReady = !experience;
  let activeFile = null;
  let transient = false;
  let busy = false;

  const mode = () => modes.find(option => option.checked)?.value ?? "retain";
  const locked = () => experienceSaving || busy || raw.disabled || !current();
  const hasPreview = () => !preview.classList.contains("hidden");
  function clearPreview() {
    text.value = "";
    warnings.textContent = "";
    preview.classList.add("hidden");
    panel.dataset.ocrUnapplied = "false";
    syncExperienceUnloadWarning();
  }
  function closeOcr() {
    clearPreview();
    activeFile = null;
    transient = false;
    panel.dataset.transientFile = "false";
    ocrPanel.classList.add("hidden");
    syncExperienceUnloadWarning();
  }
  function canSwitch() {
    return !(hasPreview() || transient) || confirm("当前仅识别文件或提取结果尚未导入，确定放弃并继续？");
  }
  function setActive(file, textOnly = false) {
    clearPreview();
    activeFile = file;
    if (!textOnly && windowsOcr) language.value = pendingAttachmentOptions.get(file)?.ocr_language || language.value;
    transient = textOnly;
    panel.dataset.transientFile = String(transient);
    syncExperienceUnloadWarning();
    ocrPanel.classList.remove("hidden");
    panel.querySelector("[data-ocr-filename]").textContent = file.name + (transient ? " · 仅导入文字" : " · 已选作审核附件");
    renderQueue();
  }
  function refreshQuota() {
    const pending = pendingAttachmentFiles(key);
    const total = pending.reduce((n, file) => n + file.size, 0) + saved.reduce((n, file) => n + file.byte_size, 0);
    quota.textContent = `${pending.length + saved.length}/${attachmentLimits.max_files} 个审核附件 · ${total ? attachmentSize(total) : "0 KB"} / ${attachmentSize(attachmentLimits.max_total_bytes)}`;
  }
  function renderQueue() {
    if (!current()) return;
    const files = pendingAttachmentFiles(key);
    if (activeFile && !transient && !files.includes(activeFile)) closeOcr();
    staged.replaceChildren();
    for (const file of files) {
      const {row, actions} = makeAttachmentRow(file.name, file.size, "待保存", true);
      if (activeFile === file) row.classList.add("is-active");
      const identify = makeAttachmentButton(activeFile === file ? "当前识别" : "文字识别", () => {
        if (locked() || !canSwitch()) return;
        setActive(file);
        status.textContent = "";
      });
      identify.disabled = busy || activeFile === file || !limits?.enabled;
      const remove = makeAttachmentButton("移除", () => {
        if (locked() || (activeFile === file && hasPreview() && !canSwitch())) return;
        removePendingExperienceAttachment(key, file);
        renderQueue();
        host.dispatchEvent(new CustomEvent("experience:attachment-queue-changed"));
        status.textContent = "已移除待保存文件。";
      });
      remove.disabled = busy;
      actions.append(identify, remove);
      staged.append(row);
    }
    refreshQuota();
  }

  function chooseFiles(files) {
    if (locked() || !limits?.enabled || !files.length) return;
    if (!canSwitch()) return;
    const textOnly = mode() === "text";
    if (textOnly && files.length !== 1) {
      status.textContent = "仅导入文字模式每次请选择一个文件。";
      return;
    }
    if (!textOnly && !attachmentReady) {
      status.textContent = "请等待已保存附件读取完成，或切换到仅导入文字模式。";
      return;
    }
    let accepted = 0;
    let last;
    const issues = [];
    for (const file of files) {
      const type = experienceFileContentType(file);
      if (!type || !file.size || file.size > limits.max_bytes) {
        issues.push(file.name + "：请选择支持的非空文件，单个不能超过 " + attachmentSize(limits.max_bytes) + "。");
        continue;
      }
      try {
        last = textOnly ? file : stageExperienceAttachment(key, file, saved, attachmentLimits);
        if (!textOnly && last === file) pendingAttachmentOptions.set(file, {
          use_model: modelOptIn.checked, ocr_language: windowsOcr ? language.value : null
        });
        if (!textOnly && last !== file) issues.push(file.name + " 已在待保存列表中。");
        accepted++;
      } catch (error) { issues.push(file.name + "：" + error.message); }
    }
    if (accepted) {
      setActive(last, textOnly);
      host.dispatchEvent(new CustomEvent("experience:attachment-queue-changed"));
    }
    status.textContent = (accepted ? (textOnly ? "文件已选择，请提取文字。" : "文件已加入待保存列表。保存原文后自动解析附件，无需重复上传。") : "") +
      (issues.length ? " " + issues.join(" ") : "");
  }

  const events = experienceComposeEvents.signal;
  host.addEventListener("experience:attachments-loaded", event => {
    saved = event.detail.results;
    attachmentLimits = {max_files:event.detail.max_files, max_bytes:event.detail.max_bytes, max_total_bytes:event.detail.max_total_bytes};
    attachmentReady = Boolean(event.detail.can_upload);
    refreshQuota();
  }, {signal: events});
  host.addEventListener("experience:attachment-queue-changed", renderQueue, {signal: events});
  renderQueue();
  try {
    limits = await api("/experiences/file-import");
  } catch (_) {
    if (current()) status.textContent = "文件功能暂不可用，仍可手动填写经验。";
    return;
  }
  if (!current()) return;
  if (!limits.enabled) {
    fileInput.disabled = true;
    status.textContent = "当前未启用文件上传与文字识别。";
    return;
  }
  if (!experience || !attachmentReady) {
    attachmentLimits = {max_files: limits.max_files || experienceAttachmentLimits.max_files,
      max_bytes: limits.max_bytes, max_total_bytes: limits.max_total_bytes || experienceAttachmentLimits.max_total_bytes};
  }
  panel.querySelector("#experience-file-hint").textContent = "PDF、PPTX、DOCX、XLSX、TXT、MD、CSV、图片 · 单个 ≤ " + attachmentSize(limits.max_bytes);
  fileInput.disabled = raw.disabled;
  drop.classList.add("is-ready");
  renderQueue();
  const windowsOcr = limits.ocr_engine === "windows";
  modelOptIn.disabled = !limits.model_configured;
  modelOptIn.checked = Boolean(limits.model_configured && pendingAttachmentFiles(key).some(file => pendingAttachmentOptions.get(file)?.use_model));
  if (!limits.model_configured) panel.querySelector("[data-analysis-opt-in-note]").textContent =
    "当前未配置 AI 模型，将自动使用本地解析及规则比对。可在管理员配置模型后使用深度分析。";
  modelOptIn.addEventListener("change", () => {
    for (const file of pendingAttachmentFiles(key)) pendingAttachmentOptions.set(file, {
      ...pendingAttachmentOptions.get(file), use_model: modelOptIn.checked
    });
  });
  languageField.classList.toggle("hidden", !windowsOcr);
  language.addEventListener("change", () => {
    if (activeFile && !transient) pendingAttachmentOptions.set(activeFile, {...pendingAttachmentOptions.get(activeFile), ocr_language: language.value});
    clearPreview();
    status.textContent = "识别语言已切换，可重新提取文字。";
  });
  for (const radio of modes) radio.addEventListener("change", () => {
    fileInput.multiple = mode() === "retain";
    panel.querySelector("[data-analysis-opt-in-row]").classList.toggle("hidden", mode() !== "retain");
  });
  fileInput.addEventListener("change", () => {
    const files = [...fileInput.files];
    fileInput.value = "";
    chooseFiles(files);
  });
  drop.addEventListener("dragover", event => {
    event.preventDefault();
    if (!locked()) drop.classList.add("is-dragging");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("is-dragging"));
  drop.addEventListener("drop", event => {
    event.preventDefault();
    drop.classList.remove("is-dragging");
    if (!fileInput.disabled) chooseFiles([...event.dataTransfer.files]);
  });

  extract.addEventListener("click", async () => {
    if (locked() || !activeFile) return;
    const file = activeFile;
    const type = experienceFileContentType(file);
    clearPreview();
    busy = true;
    panel.dataset.extracting = "true";
    syncExperienceUnloadWarning();
    // Prevent changes to the active file or language during a request.
    const controls = [...panel.querySelectorAll("button,input,select,textarea")].filter(control => !control.disabled);
    controls.forEach(control => { control.disabled = true; });
    status.textContent = "正在提取文字，扫描件可能需要一些时间…";
    try {
      const endpoint = "/experiences/file-import" + (windowsOcr ? "?ocr_language=" + encodeURIComponent(language.value) : "");
      const result = await api(endpoint, {method: "POST", headers: {"Content-Type": type}, body: file});
      if (!current() || raw.disabled || activeFile !== file) return;
      text.value = result.text;
      const labels = {text: "纯文本", docx_text: "Word 正文", pptx_text:"PowerPoint 全部幻灯片", xlsx_text:"Excel 全部工作表", pdf_text: "PDF 文字层", ocr: result.ocr_engine === "windows" ? "Windows OCR" : "OCR"};
      status.textContent = "提取完成（" + result.text.length.toLocaleString() + " 字符）：" + result.methods.map(method => labels[method] || method).join(" + ") + "。请检查下方文字。";
      warnings.textContent = [...result.warnings, ...result.privacy_warnings.map(issue => "隐私提示：" + issue)].join(" ");
      preview.classList.remove("hidden");
      panel.dataset.ocrUnapplied = "true";
    } catch (error) {
      if (current()) status.textContent = error.message || "文字提取失败，可重试或直接保留原文件。";
    } finally {
      busy = false;
      panel.dataset.extracting = "false";
      syncExperienceUnloadWarning();
      if (current() && !raw.disabled) {
        controls.forEach(control => { control.disabled = false; });
        renderQueue();
        if (hasPreview()) text.focus({preventScroll:true});
      }
    }
  });

  panel.querySelector("[data-apply-file]").addEventListener("click", () => {
    if (locked()) return;
    const imported = text.value.trim();
    if (!imported) { status.textContent = "提取结果为空，请先检查文字。"; return; }
    const combined = raw.value.trim() ? raw.value + "\n\n" + imported : imported;
    if (Array.from(combined).length > (limits.max_experience_text || 12000)) {
      status.textContent = "经验简介最多 12000 字。请选取摘要或保留完整原文件；附件全文仍可检索，无需全部复制。";
      return;
    }
    raw.value = combined;
    raw.dispatchEvent(new Event("input", {bubbles:true}));
    const kept = !transient;
    closeOcr();
    renderQueue();
    status.textContent = kept ? "文字已追加，原文件仍在待保存列表中。" : "文字已追加，原文件不会保存。";
  });
  panel.querySelector("[data-discard-file]").addEventListener("click", () => {
    if (locked()) return;
    closeOcr();
    renderQueue();
    status.textContent = "已放弃本次提取，原有待保存附件不受影响。";
  });
  close.addEventListener("click", () => {
    if (locked() || !canSwitch()) return;
    closeOcr();
    renderQueue();
    status.textContent = "";
  });
}
