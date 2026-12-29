const courseStatuses = {draft:"草稿",pending_review:"待审核",returned:"退回修改",pending_admin:"待管理员确认",approved:"已通过",rejected:"已拒绝"};
function mayApplyForCourse() { return roleHas("ordinary_user"); }
function coursePanel(host, title, html, first = false) {
  const panel = document.createElement("section");
  panel.className = "card card-pad";
  panel.style.margin = "12px 0";
  panel.innerHTML = `<h2 class="card-title">${title}</h2>${html}`;
  const heading = first && host.querySelector(".page-heading");
  if (heading) heading.after(panel);
  else host.append(panel);
  return panel;
}
function courseFormFields(item = {}, admin = false) {
  const fields = [["school","所属学校",160],["name","课程名称",160],["code","课程编号（选填）",40],
    ["department","开课学院（选填）",160],["default_term","默认学期（如 2026秋）",80],["evidence_url","验证链接（选填）",2000]];
  return `<div class="form-grid">${fields.map(([key,label,max]) => `<label class="field"><span class="field-label">${label}</span>
    <input class="input" name="${key}" type="${key === "evidence_url" ? "url" : "text"}" maxlength="${max}" value="${esc(item[key] || "")}"></label>`).join("")}
    <label class="field span-2"><span class="field-label">验证说明</span><textarea class="textarea small" name="evidence_note" maxlength="2000" placeholder="填写可核查的课程大纲或课表出处，请勿包含私人联系方式。">${esc(item.evidence_note || "")}</textarea></label>
    <label class="field span-2"><span class="field-label">${admin ? "登记或修改理由" : "申请原因（选填）"}</span><input class="input" name="reason" maxlength="2000" value="${esc(admin ? "" : item.reason || "")}"></label></div>`;
}
const courseFormMessage = '<p class="small" role="status" data-course-error></p>';
function courseValues(form) { return Object.fromEntries(new FormData(form)); }
function bindCourseForm(form, task, setSaving = () => {}) {
  let saving = false;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (saving) return;
    saving = true;
    setSaving(true);
    const buttons = [...form.querySelectorAll("button")];
    const error = form.querySelector("[data-course-error]");
    for (const button of buttons) button.disabled = true;
    error.textContent = "";
    try { await task(event.submitter?.value); }
    catch (failure) { error.textContent = failure.message; }
    finally {
      saving = false;
      setSaving(false);
      for (const button of buttons) button.disabled = false;
    }
  });
}
function courseIdentityFields(form) {
  return Object.fromEntries(["school", "name", "code"].map(key => [key, form.elements[key].value.trim()]));
}

function useMatchingCourse(course) {
  const selector = document.querySelector('#submit-form select[name="course_id"]');
  if (selector) {
    if (selector.disabled) {
      toast("该经验的课程已固定。请新建经验来使用所选课程。", true);
      return;
    }
    if (![...selector.options].some(option => option.value === String(course.id))) {
      selector.add(new Option(`${course.name} · ${course.school}`, course.id));
    }
    selector.value = String(course.id);
    selector.dispatchEvent(new Event("change", { bubbles: true }));
    selector.focus();
    return;
  }
  state.draft = null;
  const retained = experienceDraftChanges.get("new");
  if (retained) retained.course_id = String(course.id);
  state.courseFromApplication = course;
  navigate("submit");
}

function showCourseMatches(output, result) {
  const notices = [];
  if (result.courses.length) {
    notices.push(`<p>请核对匹配的已启用课程。有相同编号或同校同名且缺少编号时，不能作为新课程送审。</p>
      <ul>${result.courses.map(course => `<li>${esc(course.name)} · ${esc(course.school)} · ${esc(course.code || "编号未注明")}
        （${course.match === "same_code" ? "同校同编号" : "同校同名，缺少编号"}）
        <button type="button" class="btn btn-ghost btn-inline" data-use-course="${course.id}">使用已有课程</button></li>`).join("")}</ul>`);
  }
  if (result.inactive_match) notices.push('<p>有匹配课程已停用，请联系管理员核实。</p>');
  if (result.pending_match) {
    const own = result.own_pending_codes.map(esc).join("、");
    notices.push(`<p>相同课程已有在途申请${own ? `。你的申请编号为 ${own}` : ""}，请等待处理。</p>`);
  }
  output.innerHTML = notices.join("") || "当前未发现匹配课程或在途申请。";
  for (const button of output.querySelectorAll("[data-use-course]")) {
    button.onclick = () => useMatchingCourse(result.courses.find(course => course.id === Number(button.dataset.useCourse)));
  }
}

let courseApplicationEditor;

function courseApplicationUnsaved() {
  const editor = courseApplicationEditor;
  return editor?.form.isConnected && (
    editor.saving || editor.createAttempt || editor.saved !== JSON.stringify(courseValues(editor.form))
  );
}

function clearCourseApplicationEditor() {
  courseApplicationEditor = null;
  syncExperienceUnloadWarning();
}

function leaveCourseApplicationEditor(next) {
  if (courseApplicationEditor?.saving) {
    toast("正在保存课程申请，请等待保存完成。");
    return;
  }
  if (!courseApplicationUnsaved()) {
    next();
    return;
  }
  const editor = courseApplicationEditor;
  confirmUnsavedForm("课程申请还有未保存的编辑", editor.createAttempt, () => {
    if (courseApplicationEditor !== editor) return;
    editor.panel.classList.add("hidden");
    editor.panel.replaceChildren();
    clearCourseApplicationEditor();
  }, next);
}

function openCourseApplication(panel, item = null, refresh = null) {
  leaveCourseApplicationEditor(() => showCourseApplication(panel, item, refresh));
}

function showCourseApplication(panel, item, refresh) {
  if (!panel.isConnected) return;
  panel.classList.remove("hidden");
  panel.innerHTML = `<h3 class="card-title">${item ? "编辑 " + esc(item.application_code) : "申请新增课程"}</h3>
    <p class="card-subtitle">送审时需要学校、课程名及可核查的课程说明或链接。</p>
    <form>${courseFormFields(item || {})}${courseFormMessage}<div role="status" data-course-matches></div><div class="form-footer">
    <button type="button" class="btn btn-ghost" data-check-course>查找匹配课程</button>
    <button class="btn btn-ghost" value="draft">保存草稿</button><button class="btn btn-primary" value="submit">保存并提交审核</button></div></form>`;
  const form = panel.querySelector("form");
  const editor = {form, panel, saved: JSON.stringify(courseValues(form)), saving: false, createAttempt: null};
  courseApplicationEditor = editor;
  const output = form.querySelector("[data-course-matches]");
  const check = form.querySelector("[data-check-course]");
  let request = 0;
  async function checkMatches() {
    const id = ++request;
    const body = courseIdentityFields(form);
    output.textContent = "正在查找匹配课程…";
    const matches = await api("/course-applications/check-matches", { method: "POST", body });
    if (!form.isConnected || id !== request) return null;
    showCourseMatches(output, matches);
    return matches;
  }
  form.addEventListener("input", event => {
    syncExperienceUnloadWarning();
    if (["school", "name", "code"].includes(event.target.name)) {
      request++;
      output.textContent = "";
    }
  });
  check.onclick = async () => {
    check.disabled = true;
    try { await checkMatches(); }
    catch (error) { if (form.isConnected) output.textContent = error.message; }
    finally { check.disabled = false; }
  };
  bindCourseForm(form, async action => {
    if (experienceSaving) throw new Error("正在保存经验，请等待保存完成。");
    const body = courseValues(form);
    const payload = JSON.stringify(body);
    if (!item && editor.createAttempt && editor.createAttempt.payload !== payload) {
      throw new Error("上次保存结果未知。请还原原填写内容并重试，或先到我的记录核对草稿。");
    }
    if (action === "submit") {
      const matches = await checkMatches();
      if (!matches || matches.courses.length || matches.inactive_match || matches.pending_match) return;
    }
    if (item) {
      item = await api(`/course-applications/${item.id}`, {method:"PATCH",body:{...body,version:item.version}});
    } else {
      editor.createAttempt ??= {payload, key: createRequestId()};
      try {
        item = await api("/course-applications", {
          method: "POST", headers: {"Idempotency-Key": editor.createAttempt.key}, body
        });
        editor.createAttempt = null;
      } catch (error) {
        if (error.status === 422) editor.createAttempt = null;
        throw error;
      }
    }
    editor.saved = payload;
    if (action === "submit") item = await api(`/course-applications/${item.id}/submit`, {method:"POST",body:{version:item.version}});
    if (!panel.isConnected || courseApplicationEditor !== editor) return;
    toast(`${item.application_code} ${action === "submit" ? "已提交审核" : "已保存"}。`);
    if (refresh || action === "submit") {
      clearCourseApplicationEditor();
      if (refresh) await refresh();
      else navigate("mine");
    }
  }, saving => {
    editor.saving = saving;
    for (const control of form.querySelectorAll("input, textarea")) control.readOnly = saving;
    syncExperienceUnloadWarning();
  });
  panel.scrollIntoView({block:"nearest"});
}
function mountCourseApplicationEntry(host) {
  if (!mayApplyForCourse()) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn btn-ghost btn-inline";
  button.textContent = "找不到课程？申请新增课程";
  const field = host.querySelector('#submit-form select[name="course_id"]')?.parentElement;
  (field || host).append(button);
  const panel = coursePanel(host, "课程申请", "");
  panel.classList.add("hidden");
  button.onclick = () => panel.classList.contains("hidden") ? openCourseApplication(panel) : panel.scrollIntoView({block:"nearest"});
}
function courseProgress(item) {
  if (!Object.hasOwn(courseStatuses, item.status)) return '<p class="small muted">暂时无法显示审批进度。</p>';
  const stages = ["提交申请","课程审核","确认启用"];
  const blocked = ["returned","rejected"].includes(item.status);
  const index = blocked ? (item.decision_stage === "confirm" ? 2 : 1)
    : (({draft:0,pending_review:1,pending_admin:2,approved:3})[item.status] ?? -1);
  return `<div class="pill-list" aria-label="课程申请进度">${stages.map((stage,i) =>
    tag(stage + " · " + (i < index ? "已完成" : i === index ? (blocked ? courseStatuses[item.status] : "当前") : "待处理"),
        i < index ? "green" : i === index ? "amber" : "gray")).join("")}</div>`;
}
function courseApplicationDetails(item, showEvidence = false) {
  const times = [["提交", item.submitted_at], ["审核", item.reviewed_at], ["确认处理", item.decided_at]];
  const timeline = times.filter(([, date]) => date).map(([label, date]) => {
    const recorded = new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(date) ? date : `${date}Z`);
    const display = Number.isNaN(recorded.getTime()) ? "日期未注明" : recorded.toLocaleString("zh-CN", { hour12: false });
    return `<span>${label} ${esc(display)}</span>`;
  });
  const evidence = `<p class="result-excerpt">${esc(item.evidence_note || "无文字说明")}${item.reason ? " · 申请说明 " + esc(item.reason) : ""}</p>
    ${item.evidence_url ? `<a class="btn btn-ghost btn-inline" href="${esc(item.evidence_url)}" target="_blank" rel="noopener noreferrer">查看验证链接</a>` : ""}`;
  const linked = item.linked_course;
  return `<div class="result-top"><div><h3 class="result-title">${esc(item.name || "未命名课程")}</h3>
    <div class="result-meta">${esc(item.application_code)} · ${esc(item.school || "学校未注明")} · ${esc(item.code || "编号未注明")} · ${prettyDate(item.updated_at)}</div>
    </div>${tag(courseStatuses[item.status] || "未知状态，请联系管理员", item.status === "approved" ? "green" : "gray")}</div>
    ${courseProgress(item)}${workflowProgress(item.workflow_progress, item.linked_course?.active === false ? "来源已失效" : item.workflow_progress && item.status === "returned" ? "需要补证" : "")}
    <p class="small muted">${esc(item.department || "学院未注明")} · ${esc(item.default_term || "学期未注明")}</p>
    ${timeline.length ? `<p class="small muted">${timeline.join(" · ")}</p>` : ""}
    ${showEvidence ? evidence : `<details><summary>我的验证材料</summary>${evidence}</details>`}
    ${showEvidence && item.verification ? `<p class="small muted">核实依据 ${esc(item.verification)}</p>` : ""}
    ${item.decision_note ? `<p class="policy-callout">处理意见 ${esc(item.decision_note)}</p>` : ""}
    ${item.course_id ? `<p>正式课程 #${item.course_id}${linked ? ` · ${esc(linked.name)} · ${linked.active ? "已启用" : "已停用"}` : ""}</p>` : ""}`;
}
function mountMyCourseApplications(host) {
  const mayApply = mayApplyForCourse();
  if (!mayApply && !roleHas("reviewer", "admin")) return;
  const newApplication = '<div class="heading-actions"><button type="button" class="btn btn-ghost" data-new-course>申请新增课程</button></div>';
  const panel = coursePanel(host,"我的课程申请",`${mayApply ? newApplication : ""}
    <div class="card card-pad hidden" data-editor></div><div role="status" data-results></div>`);
  const editor = panel.querySelector("[data-editor]"), list = panel.querySelector("[data-results]");
  async function load() {
    list.textContent = "正在读取课程申请…";
    try {
      const {results} = await api("/course-applications/mine");
      if (!panel.isConnected) return;
      if (courseApplicationEditor?.panel !== editor) editor.classList.add("hidden");
      panel.classList.toggle("hidden", !mayApply && !results.length);
      list.innerHTML = results.length ? results.map(item => `<article class="result-item">${courseApplicationDetails(item)}
        ${mayApply && ["draft","returned"].includes(item.status) ? `<button type="button" class="btn btn-ghost" data-edit="${item.id}">继续填写申请</button>` : ""}</article>`).join("")
        : emptyState("暂无课程申请","目录缺少课程时，可提交核实申请。");
      for (const button of list.querySelectorAll("[data-edit]")) {
        button.onclick = () => openCourseApplication(editor, results.find(item => item.id === Number(button.dataset.edit)), load);
      }
    } catch (error) {
      if (!panel.isConnected) return;
      list.innerHTML = `<p>${esc(error.message)}</p><button type="button" class="btn btn-ghost" data-course-retry>重试课程申请</button>`;
      list.querySelector("[data-course-retry]").onclick = load;
    }
  }
  if (mayApply) panel.querySelector("[data-new-course]").onclick = () => openCourseApplication(editor, null, load);
  load();
}

function bindCourseVerification(host, item, admin) {
  const root = `/course-applications/${item.id}`;
  const decision = host.parentElement.querySelector("[data-course-decision]");
  const token = state.token;
  const active = () => host.isConnected && token === state.token;
  const result = host.querySelector("[data-verification-result]");
  const error = host.querySelector("[data-verification-error]");
  const states = {recommend: "建议管理员确认", duplicate: "目录已有匹配课程",
    possible_duplicate: "可能重复", supplement: "建议补证", conflict: "存在冲突",
    stale: "核查依据已变更", unavailable: "核查暂不可用", running: "核查中", held: "待人工核查", executed: "已执行合成试点处理"};

  function render(data) {
    const report = data.report;
    if (decision?.dataset.verificationReport && (!report || report.state !== "recommend" ||
        Number(decision.dataset.verificationReport) !== report.id)) delete decision.dataset.verificationReport;
    result.innerHTML = `${report ? `<p><strong>${esc(states[report.state])}</strong> ${esc(report.reason || "")}</p>
      ${report.provider ? `<p class="small">模型 ${esc(report.provider.provider)} / ${esc(report.provider.model)}</p>` : ""}
      ${report.citations?.length ? `<p>已校验原文引用 ${esc(report.citations.length)} 条</p>` : ""}
      ${report.candidates?.length ? `<ul>${report.candidates.map(c => `<li>${esc(c.name)} · ${esc(c.code || "编号未注明")}</li>`).join("")}</ul>` : ""}
      ${admin && report.state === "recommend" && decision ? '<button type="button" class="btn btn-ghost" data-use-course-report>关联此建议</button>' : ""}
      ${report.state === "supplement" && decision ? '<button type="button" class="btn btn-ghost" data-copy-course-reason>填入补证理由</button>' : ""}` : "<p>暂无核查报告。</p>"}
      ${data.evidence.map(entry => `<details><summary>官方依据 #${entry.id} · ${entry.authorized_for_ai ? "已授权核查" : "仅人工查阅"}</summary>
        <p>${esc(entry.school)} · ${esc(entry.name)} · ${esc(entry.code || "编号未注明")}</p>
        <blockquote>${esc(entry.excerpt)}</blockquote><p>核实依据 ${esc(entry.verification_basis)}</p>
        <p>授权记录 ${esc(entry.authorization_reference)}</p>
        ${admin ? `<button type="button" class="btn btn-ghost" data-revoke-course-proof="${entry.id}">撤销此依据</button>` : ""}
      </details>`).join("")}`;
    result.querySelector("[data-use-course-report]")?.addEventListener("click", () => {
      decision.dataset.verificationReport = report.id;
      error.textContent = "已关联核查建议。管理员仍须复核并确认。";
    });
    result.querySelector("[data-copy-course-reason]")?.addEventListener("click", () => {
      decision.elements.reason.value = report.reason;
      decision.elements.reason.focus();
    });
    result.querySelectorAll("[data-revoke-course-proof]").forEach(button => {
      button.onclick = () => perform(button, async () => {
        const reason = prompt("请填写撤销官方依据的理由");
        if (!reason?.trim()) return;
        await api(root + "/official-evidence/" + button.dataset.revokeCourseProof + "/revoke",
                  {method: "POST", body: {reason}});
        await refresh();
        if (host.closest("[data-catalog]")) {
          host.closest("[data-catalog]").querySelector("[data-filter]").requestSubmit();
        }
      });
    });
  }

  async function refresh() {
    const data = await api(root + "/course-verification");
    if (active()) render(data);
  }

  async function perform(button, action) {
    button.disabled = true;
    error.textContent = "";
    try {
      await action();
    } catch (err) {
      if (active()) error.textContent = err.message;
    } finally {
      button.disabled = false;
    }
  }

  const read = host.querySelector("[data-show-course-report]");
  const run = host.querySelector("[data-run-course-report]");
  read.onclick = () => perform(read, refresh);
  if (run) run.onclick = () => perform(run, async () => {
    result.textContent = "正在核查…";
    const report = await api(root + "/course-verification", {method: "POST", body: {version: item.version}});
    if (active() && report.state === "executed") {
      const receipt = document.createElement("p");
      receipt.setAttribute("role", "status");
      receipt.textContent = report.reason;
      const article = host.closest("article");
      article.replaceChildren(article.querySelector(".result-title"), receipt);
    } else if (active()) await refresh();
  });
  const evidenceForm = host.querySelector("[data-course-official-form]");
  if (evidenceForm) evidenceForm.onsubmit = event => {
    event.preventDefault();
    const button = evidenceForm.querySelector("button");
    const body = Object.fromEntries(new FormData(evidenceForm));
    body.authorized_for_ai = evidenceForm.elements.authorized_for_ai.checked;
    perform(button, async () => {
      await api(root + "/official-evidence", {method: "POST", body});
      evidenceForm.reset();
      await refresh();
    });
  };
}

function courseVerificationPanel(item, admin, {closed = false, suspended = false} = {}) {
  const fields = [["school", "官方学校", 160], ["name", "官方课程名", 160], ["code", "官方编号", 40],
    ["url", "官方记录地址", 2000], ["verification_basis", "独立核实依据", 500],
    ["authorization_reference", "授权记录", 500]];
  return `<section data-course-verification="${item.id}">
    <h4>AI 课程核查（合成试点）</h4>
    <button type="button" class="btn btn-ghost" data-show-course-report>查看核查报告</button>
    ${closed ? "" : '<button type="button" class="btn btn-ghost" data-run-course-report>运行课程核查</button>'}
    ${admin && (!closed || suspended) ? `<details><summary>登记独立核实的官方依据</summary>
      <form data-course-official-form class="form-grid">
      ${fields.map(([name, label, length]) => `<label class="field">${label}<input class="input" name="${name}"
       maxlength="${length}" ${name === "code" ? "" : "required"}></label>`).join("")}
      <label class="field">官方原文摘录<textarea class="textarea" name="excerpt" required maxlength="1200"></textarea></label>
      <label><input type="checkbox" name="authorized_for_ai"> 已确认获准用于 AI 核查</label>
      <button class="btn btn-ghost" type="submit">保存官方依据</button></form></details>` : ""}
    <p role="status" data-verification-error></p><div aria-live="polite" data-verification-result></div></section>`;
}

async function loadCourseReview(panel, stage) {
  const admin = roleHas("admin"), confirming = stage === "pending_admin";
  panel.textContent = "正在读取课程申请…";
  try {
    const {results} = await api(`/course-applications/queue?stage=${stage}`);
    if (!panel.isConnected) return;
    panel.innerHTML = results.length ? results.map(item => {
      const candidates = item.candidates || (item.candidate ? [item.candidate] : []);
      const activeMatches = candidates.filter(course => course.active);
      const button = (text,value,style="ghost") => `<button class="btn btn-${style}" name="action" value="${value}">${text}</button>`;
      return `<article class="result-item">${courseApplicationDetails(item,true)}
        ${candidates.length ? `<ul class="notice warning">${candidates.map(course => `<li>已有课程 #${course.id} · ${esc(course.name)} · ${esc(course.code || "编号未注明")} · ${course.active ? "启用" : "停用"}</li>`).join("")}</ul>` : ""}
        ${item.course_verification_pilot ? courseVerificationPanel(item, admin) : ""}
        ${item.applicant_id !== state.user?.id ? `<form data-course-decision="${item.id}" style="margin-top:12px">
          ${confirming ? "" : '<label class="field"><span class="field-label">核实依据</span><textarea name="verification" class="textarea small" maxlength="2000"></textarea></label>'}
          <label class="field"><span class="field-label">处理理由（退回、拒绝和直接确认时必填）</span><input class="input" name="reason" maxlength="2000"></label>
          ${activeMatches.length && admin ? `<label class="field"><span class="field-label">关联已有课程</span>
            <select class="select" name="existing_course_id"><option value="">核对后选择课程</option>
              ${activeMatches.map(course => `<option value="${course.id}">#${course.id} · ${esc(course.name)} · ${esc(course.code || "编号未注明")}</option>`).join("")}
            </select></label>` : ""}
          ${admin && item.course_verification_pilot ? '<label><input type="checkbox" name="course_verification_exception"> 人工例外：已核对冲突或失效建议</label>' : ""}
          ${courseFormMessage}<div class="form-footer">
          ${confirming ? "" : button("核实通过","verify","primary")}
          ${admin && (!candidates.length || activeMatches.length) ? button(confirming ? "确认启用" : "例外直接核实并确认", confirming ? "approve" : "direct_approve","primary") : ""}
          ${button("退回修改","return")}${button("拒绝","reject")}</div></form>` : '<p class="small muted">本人申请由其他有权限的人员处理。</p>'}</article>`;
    }).join("") : emptyState("暂无待处理的课程申请","新申请会显示在对应的审核阶段。");
    for (const host of panel.querySelectorAll("[data-course-verification]")) {
      const item = results.find(row => row.id === Number(host.dataset.courseVerification));
      bindCourseVerification(host, item, admin);
    }
    for (const form of panel.querySelectorAll("[data-course-decision]")) {
      const item = results.find(row => row.id === Number(form.dataset.courseDecision));
      bindCourseForm(form, async action => {
        if (!action) return;
        const body = courseValues(form);
        delete body.course_verification_exception;
        if (["approve", "direct_approve"].includes(action)) {
          if (form.elements.course_verification_exception?.checked) body.acknowledge_course_verification_exception = true;
          if (form.elements.existing_course_id && !body.existing_course_id) throw new Error("请先核对并选择要关联的课程。");
          if (!confirm(body.existing_course_id ? "确认关联所选的已启用课程？" : "确认将这门课程加入启用目录？")) return;
          if (body.existing_course_id) body.existing_course_id = Number(body.existing_course_id);
          else if (form.dataset.verificationReport) body.verification_report_id = Number(form.dataset.verificationReport);
        } else {
          delete body.existing_course_id;
        }
        await api(`/course-applications/${item.id}/decision`, {method:"POST",body:{...body,action,version:item.version}});
        toast("课程申请处理已保存。");
        if (panel.isConnected) await loadCourseReview(panel, stage);
      });
    }
  } catch(error) { if (panel.isConnected) panel.textContent = error.message; }
}
function mountCourseReview(host) {
  const panel = coursePanel(host,"课程申请审核",'<button type="button" class="btn btn-ghost" data-show-course-review>查看待审核课程</button><div data-review-output></div>');
  panel.querySelector("[data-show-course-review]").onclick = () => loadCourseReview(panel.querySelector("[data-review-output]"), "pending_review");
}

function mountCourseCatalog(host) {
  const panel = coursePanel(host, "课程管理", `<div class="heading-actions">
    <button type="button" class="btn btn-ghost" data-catalog-tab aria-pressed="true">正式课程目录</button>
    <button type="button" class="btn btn-ghost" data-confirm-tab aria-pressed="false">待确认课程申请</button></div>
    <div data-catalog><form class="form-grid" data-filter>
      <label class="field"><span class="field-label">学校</span><input class="input" name="school" maxlength="160"></label>
      <label class="field"><span class="field-label">课程名称或编号</span><input class="input" name="q" maxlength="160"></label>
      <label class="field"><span class="field-label">状态</span><select class="select" name="status"><option value="all">全部状态</option><option value="active">启用</option><option value="inactive">停用</option></select></label>
      <div class="heading-actions"><button class="btn btn-primary">查找课程</button><button type="button" class="btn btn-ghost" data-direct-course>直接登记课程</button></div></form>
    <div class="card card-pad hidden" data-editor></div><div role="status" data-results></div></div><div class="hidden" data-confirmations></div>`, true);
  const find = selector => panel.querySelector(selector);
  const filters = find("[data-filter]"), editor = find("[data-editor]"), display = find("[data-results]");
  const confirmTab = find("[data-confirm-tab]"), catalogTab = find("[data-catalog-tab]");
  let request = 0;

  function edit(item, toggle = false) {
    const title = toggle ? (item.active ? "停用课程" : "启用课程") : item ? "修改课程" : "直接登记课程";
    editor.classList.remove("hidden");
    editor.innerHTML = `<h3 class="card-title">${title}${item ? " · " + esc(item.name) : ""}</h3><form>
      ${toggle ? '<label class="field"><span class="field-label">处理理由</span><input class="input" name="reason" required minlength="2" maxlength="2000"></label>' : courseFormFields(item||{},true)}
      ${courseFormMessage}<div class="form-footer"><button class="btn btn-primary">${toggle ? "确认" + title : "确认保存"}</button></div></form>`;
    const form = editor.querySelector("form");
    bindCourseForm(form, async () => {
      const body = courseValues(form);
      const renamed = item && !toggle && body.name !== item.name;
      const prompt = toggle
        ? item.active ? "停用后，关联资料暂时退出公开入口，历史记录会保留。确认停用？"
          : "启用后，仍符合发布和许可条件的资料将恢复公开。确认启用？"
        : renamed ? "更名会更新目录和来源显示，保留课程 ID 与历史记录。课程版本会更新，关联的自动发布及核查结果可能需要重新验证。默认学期的变更保留已有记录的学期。确认更名？"
          : item ? "保存后课程版本会更新。默认学期的变更保留已有记录的学期。确认保存？"
            : "请确认所属学校、课程名称、编号及验证依据无误，再登记课程。";
      if (!confirm(prompt)) return;
      if (item) body.version = item.version;
      if (toggle) body.active = !item.active;
      const path = item ? `/admin/courses/${item.id}${toggle ? "/visibility" : ""}` : "/admin/courses";
      await api(path, {method:item ? "PATCH" : "POST",body});
      editor.classList.add("hidden");
      toast("课程资料已保存。");
      await load();
    });
    editor.scrollIntoView({block:"nearest"});
  }

  async function load() {
    const sequence = ++request;
    display.textContent = "正在读取课程目录…";
    try {
      const {results} = await api(`/admin/courses?${new URLSearchParams(new FormData(filters))}`);
      if (!panel.isConnected || sequence !== request) return;
      display.innerHTML = results.length ? results.map(item => `<article class="result-item"><div class="result-top"><div>
        <h3 class="result-title">${esc(item.name)}</h3><div class="result-meta">#${item.id} · ${esc(item.school)} · ${esc(item.code || "暂无编号")}
        · ${esc(item.default_term || "学期未注明")} · ${item.experience_count} 条经验 · ${item.source_count} 条来源</div></div>
        ${tag(item.active ? "启用" : "停用",item.active ? "green" : "gray")}</div><div class="result-actions">
        <button type="button" class="btn btn-ghost" data-edit-catalog="${item.id}">修改</button>
        <button type="button" class="btn btn-ghost" data-toggle-catalog="${item.id}">${item.active ? "停用" : "启用"}</button></div>
        ${item.synthetic_admission ? courseVerificationPanel({id: item.synthetic_admission.application_id},
          true, {closed: true, suspended: item.synthetic_admission.suspended}) : ""}</article>`).join("")
        : emptyState("未找到课程","可修改筛选条件或登记新课程。");
      for (const host of display.querySelectorAll("[data-course-verification]")) {
        bindCourseVerification(host, {id: Number(host.dataset.courseVerification)}, true);
      }
      for (const button of display.querySelectorAll("[data-edit-catalog],[data-toggle-catalog]")) {
        const item = results.find(row => row.id === Number(button.dataset.editCatalog || button.dataset.toggleCatalog));
        button.onclick = () => edit(item, Boolean(button.dataset.toggleCatalog));
      }
    } catch (error) { if (sequence === request) display.textContent = error.message; }
  }
  filters.onsubmit = e => { e.preventDefault(); load(); };
  find("[data-direct-course]").onclick = () => edit();
  function selectTab(confirmation) {
    find("[data-catalog]").classList.toggle("hidden", confirmation);
    find("[data-confirmations]").classList.toggle("hidden", !confirmation);
    confirmTab.setAttribute("aria-pressed", String(confirmation));
    catalogTab.setAttribute("aria-pressed", String(!confirmation));
    if (confirmation) loadCourseReview(find("[data-confirmations]"), "pending_admin"); else load();
  }
  confirmTab.onclick = () => selectTab(true);
  catalogTab.onclick = () => selectTab(false);
  load();
}
