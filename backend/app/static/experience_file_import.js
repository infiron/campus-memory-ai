const experienceImportTypes = {
  txt: "text/plain", pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp"
};

function renderExperienceFileImport() {
  return `<section class="policy-callout hidden" data-experience-import style="margin-top:14px" aria-labelledby="file-import-title">
    <h3 id="file-import-title">文件导入 / OCR 文字识别</h3>
    <p class="field-hint" id="experience-file-hint">上传本人有权使用的 TXT、DOCX、PDF 或 PNG/JPEG/WebP 图片（单文件 ≤ 10 MB，PDF ≤ 10 页）。
    OCR 默认仅临时解析；选择“追加文字并保留原文件”时，文件将作为私有审核附件保存，仅本人和有权审核的人员可访问。识别结果需要核对，不会自动提交或发布。</p>
    <div class="field">
      <label class="field-label" for="experience-import-file">选择文件</label>
      <input class="input" id="experience-import-file" type="file" aria-describedby="experience-file-hint"
        accept=".txt,.docx,.pdf,.png,.jpg,.jpeg,.webp">
    </div>
    <div class="field hidden" data-ocr-language-field>
      <label class="field-label" for="experience-ocr-language">OCR 识别语言（图片 / 扫描 PDF）</label>
      <select class="select" id="experience-ocr-language">
        <option value="zh-Hans-CN">简体中文</option>
        <option value="en-US">English</option>
      </select>
      <p class="field-hint">使用 Windows 本地 OCR。对于中英文混合文件，可切换语言重新识别。</p>
    </div>
    <div class="result-actions">
      <button class="btn btn-ghost btn-inline" data-extract-file type="button">提取文字 / OCR</button>
    </div>
    <p data-file-import-status role="status" aria-live="polite"></p>
    <div data-staged-import class="hidden">
      <p data-staged-import-name></p>
      <button class="btn btn-ghost btn-inline" type="button" data-cancel-staged-import>取消待保存原文件</button>
    </div>
    <div data-file-import-preview class="hidden">
      <div class="field">
        <label class="field-label" for="experience-import-text">提取结果（可编辑）</label>
        <textarea class="textarea" id="experience-import-text" rows="5"></textarea>
      </div>
      <p data-file-import-warnings class="field-hint"></p>
      <div class="result-actions">
        <button class="btn btn-primary btn-inline" type="button" data-apply-file>追加文字到经验原文</button>
        <button class="btn btn-ghost btn-inline" type="button" data-apply-file-and-attach>追加文字并保留原文件</button>
        <button class="btn btn-ghost btn-inline" type="button" data-discard-file>清除提取结果</button>
      </div>
      <p class="field-hint">确认内容与授权后再保存原文。未追加的提取结果离开本页后将丢失。保存后沿用现有 AI 整理（可能使用管理员配置的模型）及人工审核流程。</p>
    </div>
  </section>`;
}

async function bindExperienceFileImport(host) {
  const form = host.querySelector("#submit-form");
  const panel = form?.querySelector("[data-experience-import]");
  if (!panel) return;
  const token = state.token;
  const current = () => form.isConnected && state.token === token;
  const raw = form.elements.raw_text;
  const fileInput = panel.querySelector("input");
  const languageField = panel.querySelector("[data-ocr-language-field]");
  const language = languageField.querySelector("select");
  const extract = panel.querySelector("[data-extract-file]");
  const status = panel.querySelector("[data-file-import-status]");
  const preview = panel.querySelector("[data-file-import-preview]");
  const text = preview.querySelector("textarea");
  const warnings = preview.querySelector("[data-file-import-warnings]");
  const staged = panel.querySelector("[data-staged-import]");
  function updateStaged() {
    const pending = pendingExperienceAttachments.get("new");
    staged.classList.toggle("hidden", Boolean(state.draft) || !pending);
    staged.querySelector("[data-staged-import-name]").textContent =
      pending ? "待保存原文件：" + pending.name + "。保存原文时上传。" : "";
  }
  staged.querySelector("[data-cancel-staged-import]").onclick = () => {
    if (experienceSaving) return;
    pendingExperienceAttachments.delete("new");
    syncExperienceUnloadWarning();
    updateStaged();
    status.textContent = "已取消保留原文件，提取的文字仍在经验原文中。";
  };
  updateStaged();
  let limits;
  let busy = false;

  function clearPreview() {
    text.value = "";
    warnings.textContent = "";
    preview.classList.add("hidden");
  }

  try {
    limits = await api("/experiences/file-import");
  } catch (_) {
    // Manual entry remains usable if the optional capability is unavailable.
    return;
  }
  if (!current() || !limits.enabled) return;
  panel.classList.remove("hidden");
  const windowsOcr = limits.ocr_engine === "windows";
  languageField.classList.toggle("hidden", !windowsOcr);
  language.addEventListener("change", () => {
    clearPreview();
    status.textContent = "已切换识别语言，请重新提取文字。";
  });

  fileInput.addEventListener("change", () => {
    clearPreview();
    status.textContent = "";
  });

  extract.addEventListener("click", async () => {
    if (!current() || busy || raw.disabled) return;
    const file = fileInput.files[0];
    if (!file) {
      status.textContent = "请先选择需要导入的文件。";
      fileInput.focus();
      return;
    }
    const type = experienceImportTypes[file.name.split(".").pop().toLowerCase()];
    if (!type || !file.size || file.size > limits.max_bytes) {
      status.textContent = "请选择支持的非空文件，大小不得超过 10 MB。";
      return;
    }
    clearPreview();
    busy = true;
    extract.disabled = true;
    fileInput.disabled = true;
    language.disabled = true;
    status.textContent = "正在提取文字，扫描件识别可能需要一些时间…";
    try {
      const endpoint = "/experiences/file-import" + (windowsOcr
        ? "?ocr_language=" + encodeURIComponent(language.value) : "");
      const result = await api(endpoint, {
        method: "POST", headers: {"Content-Type": type}, body: file
      });
      if (!current() || raw.disabled) return;
      text.value = result.text;
      const labels = {text: "纯文本", docx_text: "Word 正文", pdf_text: "PDF 文字层",
        ocr: result.ocr_engine === "windows" ? "Windows OCR" : "OCR"};
      status.textContent = "提取完成：" + result.methods.map(method => labels[method] || method).join(" + ") +
        "。请检查下方文字。";
      warnings.textContent = [...result.warnings, ...result.privacy_warnings.map(issue => "隐私提示：" + issue)].join(" ");
      preview.classList.remove("hidden");
      text.focus();
    } catch (error) {
      if (current()) status.textContent = error.message || "文件提取失败，请稍后重试。";
    } finally {
      busy = false;
      if (current() && !raw.disabled) {
        extract.disabled = false;
        fileInput.disabled = false;
        language.disabled = false;
      }
    }
  });

  function applyText(retainOriginal) {
    if (!current() || raw.disabled) return;
    const imported = text.value.trim();
    if (!imported) {
      status.textContent = "提取结果为空，请先检查文字。";
      return;
    }
    const combined = raw.value.trim() ? raw.value + "\n\n" + imported : imported;
    if (Array.from(combined).length > limits.max_text) {
      status.textContent = "经验原文合计不得超过 12000 字，请缩短提取结果或原文。";
      return;
    }
    if (retainOriginal) {
      const file = fileInput.files[0];
      if (!file || !stageExperienceAttachment(state.draft?.id ?? "new", file)) return;
      if (state.draft) {
        // Refresh the separate private attachment panel after staging.
        const pending = host.querySelector("[data-refresh-attachments]");
        pending?.click();
      } else updateStaged();
    }
    raw.value = combined;
    raw.dispatchEvent(new Event("input", {bubbles: true}));
    fileInput.value = "";
    clearPreview();
    status.textContent = retainOriginal ? "已追加文字并选定原始附件；保存原文后将上传附件。" : "已追加至经验原文，尚未保存。";
    raw.focus();
  }
  panel.querySelector("[data-apply-file]").addEventListener("click", () => applyText(false));
  panel.querySelector("[data-apply-file-and-attach]").addEventListener("click", () => applyText(true));

  panel.querySelector("[data-discard-file]").addEventListener("click", () => {
    if (!current() || raw.disabled) return;
    fileInput.value = "";
    clearPreview();
    status.textContent = "已清除提取结果。";
    fileInput.focus();
  });
}
