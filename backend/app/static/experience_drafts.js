const experienceDraftChanges = new Map();
const draftFieldNames = ["difficulty", "assignments", "assessment", "advice"];
let experienceCreateAttempt = null;
let experienceSaving = false;
let experienceLeaveDialog = null;

function warnBeforeLeavingDraft(event) {
  event.preventDefault();
  event.returnValue = "";
}

function syncExperienceUnloadWarning() {
  if (experienceSaving || experienceDraftChanges.size || experienceCreateAttempt) {
    window.addEventListener("beforeunload", warnBeforeLeavingDraft);
  } else {
    window.removeEventListener("beforeunload", warnBeforeLeavingDraft);
  }
}

function clearExperienceDraftSession() {
  experienceDraftChanges.clear();
  experienceCreateAttempt = null;
  state.draft = null;
  syncExperienceUnloadWarning();
}

function changeExperienceAccount() {
  if (experienceSaving) {
    toast("正在保存经验，请等待保存完成。");
    return false;
  }
  if ((experienceDraftChanges.size || experienceCreateAttempt) &&
    !confirm("退出或切换账号会丢弃本页未保存的经验编辑。已保存的草稿仍可在我的记录中查看。确定继续吗？")) {
    return false;
  }
  clearExperienceDraftSession();
  return true;
}

function leaveExperienceEditor(next) {
  if (experienceSaving) {
    toast("正在保存经验，请等待保存完成。");
    return;
  }
  const key = state.draft?.id ?? "new";
  const retryPending = key === "new" && experienceCreateAttempt;
  if (!experienceDraftChanges.has(key) && !retryPending) {
    next();
    return;
  }
  if (experienceLeaveDialog?.open) return;
  const dialog = document.createElement("dialog");
  dialog.className = "dialog-card";
  dialog.setAttribute("aria-labelledby", "experience-leave-title");
  dialog.innerHTML = `<form method="dialog">
    <h2 id="experience-leave-title">经验还有未保存的编辑</h2>
    <p>可以留在这里编辑，或把编辑暂留在当前页面会话中。刷新或关闭页面会清除这些编辑。</p>
    ${retryPending ? "<p>上次保存结果尚未确认。服务器已保存的草稿仍可在我的记录中查看。</p>" : ""}
    <div class="result-actions">
      <button class="btn btn-primary" value="stay" autofocus>继续编辑</button>
      <button class="btn btn-ghost" value="keep">保留并离开</button>
      <button class="btn btn-ghost" value="discard">放弃并离开</button>
    </div>
  </form>`;
  dialog.addEventListener("close", () => {
    const choice = dialog.returnValue;
    dialog.remove();
    experienceLeaveDialog = null;
    if (choice === "discard") {
      experienceDraftChanges.delete(key);
      if (key === "new") experienceCreateAttempt = null;
      syncExperienceUnloadWarning();
    }
    if (choice === "keep" || choice === "discard") next();
  });
  experienceLeaveDialog = dialog;
  document.body.append(dialog);
  dialog.showModal();
}

function readExperienceInputs(form, names) {
  return Object.fromEntries(names.map(name => [name, form.elements[name].value]));
}

function trackExperienceInputs(form, key, names) {
  const initial = readExperienceInputs(form, names);
  const changes = experienceDraftChanges.get(key) || {};
  for (const name of names) {
    if (Object.hasOwn(changes, name)) form.elements[name].value = changes[name];
  }
  const track = () => {
    const pending = experienceDraftChanges.get(key) || {};
    for (const name of names) {
      const current = form.elements[name].value;
      if (current === initial[name]) delete pending[name];
      else pending[name] = current;
    }
    if (Object.keys(pending).length) experienceDraftChanges.set(key, pending);
    else experienceDraftChanges.delete(key);
    syncExperienceUnloadWarning();
  };
  form.addEventListener("input", track);
  form.addEventListener("change", track);
  return initial;
}

function clearSavedExperienceInputs(key, names) {
  const changes = experienceDraftChanges.get(key);
  if (!changes) return;
  for (const name of names) delete changes[name];
  if (!Object.keys(changes).length) experienceDraftChanges.delete(key);
}

function createExperienceRequestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
}

function bindExperienceDraftWorkflow(host, experience) {
  const rawForm = host.querySelector("#submit-form");
  const fieldsForm = host.querySelector("#draft-edit-form");
  const rawStatus = rawForm.querySelector("[data-draft-status]");
  const key = experience?.id ?? "new";
  const rawNames = ["course_id", "term", "experience_date", "raw_text", "author_visibility"];
  const initial = trackExperienceInputs(rawForm, key, rawNames);
  if (fieldsForm) trackExperienceInputs(fieldsForm, key, draftFieldNames);
  if (experienceDraftChanges.has(key)) rawStatus.textContent = "已恢复当前页面会话中未保存的编辑。";

  if (!experience?.course_locked) {
    const courseSelect = rawForm.elements.course_id;
    const unavailable = !courseSelect.value && experienceDraftChanges.get(key)?.course_id;
    if (unavailable && !experienceCreateAttempt) {
      rawStatus.textContent = "原先选择的课程已不可用，请重新选择。原文与学期仍保留。";
    }
  }

  function showCreateRetry(detail = "") {
    for (const name of rawNames) rawForm.elements[name].disabled = true;
    rawForm.querySelector('[type="submit"]').textContent = "重试保存原文";
    rawStatus.textContent = `${detail ? detail + " " : ""}上次保存结果尚未确认，请重试以找回同一草稿。`;
  }
  if (!experience && experienceCreateAttempt) showCreateRetry();

  async function runSave(status, progress, action, onError) {
    if (experienceSaving) return;
    experienceSaving = true;
    const controls = [rawForm, fieldsForm].filter(Boolean).flatMap(form => [...form.elements])
      .filter(element => !element.disabled);
    for (const element of controls) element.disabled = true;
    status.textContent = progress;
    syncExperienceUnloadWarning();
    try {
      await action();
    } catch (error) {
      status.textContent = error.message;
      onError?.(error);
    } finally {
      for (const element of controls) element.disabled = false;
      experienceSaving = false;
      if (!experience && experienceCreateAttempt && rawForm.isConnected) showCreateRetry(status.textContent);
      syncExperienceUnloadWarning();
    }
  }

  rawForm.addEventListener("submit", event => {
    event.preventDefault();
    const inputs = readExperienceInputs(rawForm, rawNames);
    const body = { ...inputs, course_id: Number(inputs.course_id), experience_date: inputs.experience_date || null };
    const retrying = Boolean(experienceCreateAttempt);
    runSave(rawStatus, "正在保存原文…", async () => {
      let response;
      if (experience) {
        response = await api(`/experiences/${experience.id}`, {
          method: "PATCH", body
        });
      } else {
        experienceCreateAttempt ??= {
          id: createExperienceRequestId(), body
        };
        response = await api("/experiences", {
          method: "POST", headers: { "Idempotency-Key": experienceCreateAttempt.id },
          body: experienceCreateAttempt.body
        });
      }
      const saved = response.experience;
      if (!saved?.id) throw new Error("服务器未返回草稿编号。");
      if (!experience) experienceCreateAttempt = null;
      clearSavedExperienceInputs(key, rawNames);
      if (!["draft", "returned"].includes(saved.status)) {
        state.draft = null;
        toast(`#EXP-${saved.id} 已保存，请在我的记录查看当前状态。`);
        goToPage("mine");
        return;
      }
      state.draft = saved;
      const processingNote = !saved.ai_processed_at && !saved.demo_data ? "整理结果尚未保存。" : "";
      await renderPage();
      toast(`原文已保存 · #EXP-${saved.id}。${processingNote}`);
    }, error => {
      if (!experience && !retrying && error.status >= 400 && error.status < 500 &&
        ![408, 409, 425, 429].includes(error.status)) experienceCreateAttempt = null;
    });
  });

  if (!fieldsForm) return;
  const fieldStatus = fieldsForm.querySelector("[data-draft-status]");
  fieldsForm.querySelector("#save-draft").addEventListener("click", () => {
    const body = readExperienceInputs(fieldsForm, draftFieldNames);
    runSave(fieldStatus, "正在保存字段…", async () => {
      const response = await api(`/experiences/${experience.id}`, { method: "PATCH", body });
      state.draft = response.experience;
      clearSavedExperienceInputs(key, draftFieldNames);
      await renderPage();
      toast("字段已保存。");
    });
  });

  fieldsForm.addEventListener("submit", event => {
    event.preventDefault();
    const changed = rawNames.find(name => rawForm.elements[name].value !== initial[name]);
    if (changed) {
      fieldStatus.textContent = changed === "raw_text" ? "原文还有未保存的编辑，请先保存原文再送审。"
        : "课程、学期、经历日期或公开署名有未保存的修改，请先保存再送审。";
      rawForm.elements[changed].focus();
      return;
    }
    const body = {
      ...readExperienceInputs(fieldsForm, draftFieldNames),
      experience_date: initial.experience_date || null,
      confirm: true,
      publication_authorized: fieldsForm.elements.publication_authorized.checked
    };
    runSave(fieldStatus, "正在提交审核…", async () => {
      await api(`/experiences/${experience.id}/confirm`, { method: "POST", body });
      experienceDraftChanges.delete(key);
      state.draft = null;
      await renderPage();
      toast("已送审，未审核前不会公开。");
    });
  });
}
