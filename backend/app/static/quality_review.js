const qualityReviewLabels = {
  attribution_basis: ["作者或机构核查依据", "指出能将作者或机构与该资料联系起来的出处。"],
  scenario_basis: ["具体情境核查依据", "指出已获准内容中的实际场合、任务或条件。"],
  actionable_basis: ["可操作细节核查依据", "指出已获准内容中可执行的步骤、条件或示例。"]
};

const qualityItemLabels = {
  locator: "可定位出处", attribution: "可追溯署名", source_type: "来源类型", permission: "使用许可",
  course: "明确课程", time: "经历学期或时间", scenario: "具体情境", actionable: "可操作细节"
};

const qualityReasons = {
  internal_record: "有效的站内记录", record_missing: "缺少有效站内记录",
  verified_link: "外链已核验", demo_locator: "规格中的合成样例", link_pending: "外链待核验",
  internal_account: "投稿账号可追溯", attribution_verified: "作者或机构已核查",
  attribution_missing: "缺少可追溯署名", attribution_pending: "署名待核查",
  type_known: "来源类型明确", type_unknown: "来源类型未确认",
  content_permitted: "当前许可允许使用内容", permission_missing: "内容许可不可用",
  course_known: "适用课程明确", term_known: "经历或适用学期明确",
  occurrence_known: "经历日期明确", time_missing: "缺少经历学期或适用时间",
  scenario_confirmed: "已核查具体情境", scenario_pending: "具体情境待核查", scenario_missing: "未获得具体情境分",
  actionable_confirmed: "已核查可操作细节", actionable_pending: "可操作细节待核查", actionable_missing: "未获得可操作细节分"
};

function qualityReviewFields(review = null, external = false) {
  const fields = Object.entries(qualityReviewLabels).filter(([item]) => external || item !== "attribution_basis");
  return `<details class="policy-callout" data-quality-review style="margin-top:14px">
    <summary>核查 S / D 评分依据</summary>
    <p class="small muted">每项得分需要单独填写依据。留空表示该项不加分，核查依据仅供授权人员查看。</p>
    <div class="form-grid">${fields.map(([item, [label, prompt]]) => `<label class="field span-2">
      <span class="field-label">${label}</span>
      <textarea class="textarea small" data-quality-item="${item}" maxlength="500" placeholder="${prompt}">${esc(review?.[item] || "")}</textarea>
    </label>`).join("")}</div>
  </details>`;
}

function readQualityReview(container) {
  const review = container.querySelector("[data-quality-review]");
  if (!review?.open) return null;
  return Object.fromEntries([...review.querySelectorAll("[data-quality-item]")].map(input => [
    input.dataset.qualityItem, input.value.trim()
  ]));
}

function qualityScoreDetail(components, label) {
  if (!components) return "";
  return `<details class="small"><summary>${label}</summary><ul>
    ${Object.entries(components).map(([item, result]) => `<li>
      ${esc(qualityItemLabels[item])} · ${esc(result.points)}/${esc(result.maximum)} · ${esc(qualityReasons[result.reason])}
    </li>`).join("")}
  </ul></details>`;
}

function qualityScoreDetails(breakdown) {
  return breakdown ? qualityScoreDetail(breakdown.traceability, "S 可追溯依据")
    + qualityScoreDetail(breakdown.completeness, "D 完整性依据") : "";
}
