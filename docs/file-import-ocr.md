# 文件导入与 OCR（课程经验提交）

## 目的与范围

现有项目采用 FastAPI + SQLAlchemy + SQLite，前端为原生 HTML/CSS/JavaScript。现有投稿先保存原文，再由规则或已配置的对话模型整理，最后由贡献者确认、人工审核、授权发布；公开检索和引用式问答仅使用符合条件的已发布资料。

以下临时 OCR 导入路径扩展「提交经验 / 继续编辑经验」的输入方式，不替换既有 AI 核查、可信度评分或来源授权规则。临时提取本身不写数据库；私有附件分析与新增独立数据表见文末。此更新不修改 Phase 6A 的既有验收计数。

1. 贡献者选择本人有权使用的文件，点击「提取文字 / OCR」。
2. TXT 直接读取 UTF-8 文字；DOCX 提取正文和表格；PDF 逐页提取文字层，无文字层的页面进行 OCR；PNG/JPEG/WebP 由 Windows 内置 OCR 或 Tesseract 提取文字。
3. 用户查看可编辑的识别结果和隐私提示，对照原件修订后点击「追加文字到经验原文」。已有手写文字不会被覆盖。
4. 用户选定课程、学期等，手动保存原文。原有 AI 整理模式继续工作。
5. 用户确认整理字段与发布授权后才能送审；后续公开仍须遵循现有审核和发布规则。

OCR 不是事实核验，不意味着内容真实或有权公开。本次实现不保留、发布或者索引原始附件；只在用户明确选择保存后，所编辑的文字按现有原文保存规则进入系统。若将来需要保留原文件作为可追溯证据，须单独设计附件所有权、访问权限、授权记录、删除及来源版本策略。

## 本地 Windows 使用（无需额外 OCR 软件）

默认 `OCR_ENGINE=auto`：Windows 本地开发环境使用系统 OCR，Linux/macOS 使用 Tesseract。现有 Python 依赖不变。

1. 在 Windows PowerShell（5.1）中检查已有识别语言：

```powershell
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]::AvailableRecognizerLanguages
```

确认有 `zh-Hans-CN`（简体中文）与 `en-US`（英语）；缺少的语言可通过 Windows 语言设置安装，无需另装 OCR 软件。仅查看已有语言不需要管理员权限。
2. 在已有且不提交 Git 的 `backend/.env` 中增补（若相同配置已存在请修改原行）：

```dotenv
FILE_IMPORT_ENABLED=true
OCR_ENGINE=auto
```

3. 在项目目录运行 `run_local.bat`，登录贡献者账户，进入「提交经验」，选择「OCR 识别语言」和文件，再提取文字。Windows 引擎一次只按一种语言识别；中英混合资料需切换语言后复核。
4. Windows 本机可实际运行原生 OCR 测试：

```powershell
.\backend\.venv\Scripts\python.exe -B -m pytest -q backend/tests/test_file_import.py -k native_windows_ocr
```

Windows PowerShell 调用 WinRT 是本地原型兼容路径；[微软说明](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr) 对桌面程序的正式支持要求 MSIX 包身份。本路径尚需在目标 Windows 电脑验证实际识别。若系统限制该接口，可改用 Tesseract，不能声称 Windows 已完成验收。

### 可选 Tesseract（Windows / 其他系统）

从 [Tesseract 项目安装说明](https://tesseract-ocr.github.io/tessdoc/Installation) 安装 Tesseract 5.x 及 eng、chi_sim 语言包。用 `tesseract --list-langs` 核对。在 Windows 若未加入 PATH，可将 OCR_EXECUTABLE 指向实际 exe 路径：

```dotenv
FILE_IMPORT_ENABLED=true
OCR_ENGINE=tesseract
OCR_EXECUTABLE=C:\Program Files\Tesseract-OCR\tesseract.exe
OCR_LANGUAGES=chi_sim+eng
```

仅提取文字层的 TXT/DOCX/PDF 不需要 OCR 引擎。重新启动后端并刷新网页。

Linux 开发环境可由系统包管理器安装 Tesseract 及 eng/chi_sim 语言包，例如 Debian/Ubuntu 的 `tesseract-ocr`、`tesseract-ocr-eng`、`tesseract-ocr-chi-sim`，再运行现有启动脚本。macOS 也可使用可信包管理器安装对应引擎和语言包。

## API 与安全边界

- `GET /api/experiences/file-import`：贡献者查询是否启用及容量限制、OCR 引擎及 Windows 语言选项。
- `POST /api/experiences/file-import`：贡献者上传一个文件的原始二进制请求体（非 JSON / 非 multipart）；Content-Type 为下列类型之一，返回 `text`、`methods`、`pages`、`warnings`、`privacy_warnings`。methods 为 text、docx_text、pdf_text 或 ocr 的集合；pages 为 PDF 页数，其他格式为 1；OCR 使用 Windows 时可通过 ocr_language=zh-Hans-CN 或 en-US 选择语言，返回 ocr_engine / ocr_language。
- 类型：text/plain、application/pdf、application/vnd.openxmlformats-officedocument.wordprocessingml.document、image/png、image/jpeg、image/webp。
- 文件 ≤ 10 MiB；PDF ≤ 10 页；单图 ≤ 1600 万像素且每边 ≤ 6000；提取结果 ≤ 12000 字符，与原经验字数限制一致。超出时要求拆分，不静默截断。DOCX 正文 XML 解压 ≤ 4 MiB。
- 登录与贡献权限在后端检查；禁用时不能调用提取；一个服务进程仅允许一个正在处理的上传；请求读取、子进程和单次 OCR 均有超时。格式内容校验、无宏 DOCX、无 XML 外部实体、不解压至文件系统。密码保护、损坏、不支持类型等返回明确错误。
- 提取在一个受限输入与时间的独立本地解码进程中运行，不传递模型密钥和数据库配置，不使用 AI API，不存储附件、不写数据库、不将提取结果加入公开问答。提取响应为 private/no-store。
- 保存原文后，已有 AI 整理可能使用管理员配置的模型，遵循原有流程；请勿导入未获授权的私人内容。客户端预览及未追加内容离开页面即丢弃。

## 识别限制与部署

- 文字层 PDF 直接提取，不对其中的额外图片 OCR；无文字层的页才 OCR，空白页会提示。扫描精度取决于图片质量、字体和布局。表格、手写、公式和复杂版式不保证完整还原。
- DOCX 仅正文和表格，不从图片、页眉页脚或附件中提取。TXT 使用 UTF-8。暂不支持旧 DOC、PPT、XLSX、多帧图像和压缩包。
- 默认在 development/test 启用，其他环境默认关闭。现有 Dockerfile 未变更，不默认安装 Tesseract 系统包。生产部署前需要独立授权：审核原生文件解析器的安全性，采用非特权、资源受限、无网络的专用解码容器或等效隔离措施，并完成真实部署、压力、滥用与隐私评估；当前子进程不是 OS 级安全沙箱。多工作进程时应另设全局限流。
- 现有合成测试数据和 Phase 6A 验收状态保持不变；此次未运行真实模型服务及正式部署验收。

## 开发测试

使用独立的合成测试数据库，默认不调用模型供应商：

```powershell
.\backend\.venv\Scripts\python.exe -B -m pytest -q backend/tests/test_file_import.py backend/tests/test_draft_recovery.py backend/tests/test_acceptance.py
```

Tesseract 真实 OCR 测试在本机安装 Tesseract 与 eng 时执行；简体中文烟雾测试另需 chi_sim 和 `CAMPUS_TEST_CJK_FONT`（指向本机 CJK 字体文件）。没有相应依赖会跳过真实引擎测试。可在测试环境另行安装 Playwright 与 Chromium，运行浏览器烟雾脚本：

```powershell
.\backend\.venv\Scripts\python.exe -m pip install playwright
.\backend\.venv\Scripts\python.exe -m playwright install chromium
.\backend\.venv\Scripts\python.exe scripts/test_file_import_browser.py
```

详细验证结果以交付时的新增验证记录为准，不作为原 Phase 6A 验收表的行级证据。

## Windows OCR 兼容更新验证（2026-12-29）

- 基线：lim / 2f29c09b2f91519d55d9593d00c2247c65548925。
- Linux 合成测试：55 passed，2 skipped；两项跳过是仅 Windows 可执行的原生英语与简体中文 OCR 测试。真实 Tesseract OCR 回归通过。
- Chromium：真实 Tesseract 上传、预览、草稿保存流程通过；Windows OCR 语言切换、预览、追加和草稿保存流程采用模拟原生识别结果，通过。
- Windows 本机仍需执行上述 native_windows_ocr 测试与实际页面上传。尚未确认 WinRT 在目标未打包 PowerShell 进程中的运行兼容性；不代表已完成正式 Windows 或云端验收。
- 未修改 Phase 6A 验收计数，未调用云端模型，未推送 GitHub。

## 私有附件与 AI 智能分析（lim 更新）

在「提交经验」选择「保留原文件」后保存原文：文件只上传一次。后端从保存的原件读取内容，复用本地 TXT/DOCX/PDF/OCR 提取能力，自动生成私有附件内容整理与经验原文比对。草稿中的「智能分析」面板显示学习难点、作业、考核、备考建议、原文与附件摘录及识别警告。可编辑提取文字并点击「追加核对后的文字到原文」，再保存原文触发现有经验 AI 整理；不会自动把整份文档加入经验原文。

- 默认在本地解析，并按中英文关键词、完整片段匹配及可能的考核比例差异提供规则线索；未定位文字不代表经验错误。比对最多覆盖 12 段经验。
- 可在上传区勾选「保存后使用已配置的 AI 模型深度分析」，或草稿中单独授权「AI 深度分析」。仅向本项目已配置的对话模型发送提取文字和已保存的经验原文，不发送原文件。未配置模型、模型失败或索引不合法时使用本地规则；检测到可能的邮箱或电话时不调用模型。模型输出只允许引用服务端真实文字片段的索引，不允许生成新摘录。检测不是完整的隐私审查，不要上传敏感信息。
- 审核员在审核工作台同一附件卡片中查看分析、比对线索并下载原件；既有未解析附件可直接解析，不重复上传。原文修改后旧模型比对自动失效，展示当前原文的本地规则结果。
- 原始附件、普通提取结果与附件分析默认是私有审核材料；仅下一节所述经单独授权和人工审核的文件名与提取文字快照可进入公开检索和 AI 问答。附件不生成独立公开来源，不作为独立或官方证据；含送审附件的经验不走自动发布试点，仍须人工审核。
- 复用既有文件限制及 OCR 环境；最多 3 份附件，单份 10 MiB、合计 20 MiB。解析失败可切换 Windows OCR 语言、重新解析或由审核员直接核对原件。新增独立表 `experience_attachment_analyses`，正常启动时自动创建，不修改已有附件表，也不要求删除原有数据库。删除未送审附件同时删除其分析。
- API（均需登录）：`GET/POST /api/experiences/{experience_id}/attachments/{attachment_id}/analysis`。POST 接收可选 `ocr_language`、`refresh`、`use_model`；默认不调用模型，只有草稿/退回状态的原贡献者可显式授权模型使用。原件的下载与修改权限不变。

测试：`backend/tests/test_attachment_ai.py` 覆盖真实 TXT/DOCX/PDF/英文图片 OCR、权限、私有结果隔离、模型请求及安全回退（模拟模型）、原文更新、失败重试及删除；`scripts/test_file_import_browser.py --attachments` 验证单上传入口、自动分析、文字引入原文、审核比对及字节一致的下载。不需要额外 Python 依赖。Windows 原生 OCR 需在目标 Windows 系统实际验证；生产与真实模型服务需独立验收。

## 审核通过的附件文字进入经验检索和 AI 问答（lim 更新）

1. 贡献者在「提交经验」选择文件并保留原文件，点击「保存原文并整理」。草稿中展开附件的「智能分析」，确认完整提取文字、文件名、权利及隐私情况（解析失败可切换 OCR 语言重试）。
2. 在「文件公开与知识库」勾选授权声明，点击「授权公开附件文字」。此操作保存当时完整的提取文字快照；不需要将文字重复追加到经验原文。没有授权的文件继续作为私有审核附件。重新解析不自动改变已授权的快照；如需改变，须重新授权。
3. 完成经验发布授权并送审；审核员/管理员在审核工作台展开附件智能分析，核对授权快照，勾选「已核对授权快照，随经验发布该附件文字」，再点击「通过并发布」。没有勾选的附件不会公开。含附件的经验仍需人工审核。
4. 发布成功后，任何可公开访问经验的用户均可在「经验检索」按文件名、正文关键词、课程、学期或经验编号查找，结果显示命中文件和相应摘录；打开来源详情可查看已公开的附件文字。AI 问答可检索这部分文字，引用匹配的原文段落和文件名。已配置模型时沿用现有问答模型，未配置时沿用证据片段模板；不会把私有分析或未审核文件发送给问答模型。FI2 问答试点仍遵循原有演示数据限制。
5. 旧版本已发布的附件全部保持私有。原贡献者可从「我的记录 → 修订已发布经验」暂时将经验撤出公开检索，解析并授权附件、重新送审。原贡献者也可在智能分析中撤回授权，系统随即停止公开该附件文字与引用，并使相关历史问答的旧证据失效；原件及审核记录仍按原有私有权限保存；如需公开原文件，请参见下一节。

- 公开文字对象为经明确授权和审核的文件名与提取文字（沿用每份文字最多 12000 字的解析限制）。原始二进制文件默认私有，下一节的独立授权可公开原件；模型分析、未授权 OCR 结果和私有附件接口仍不公开。审核应核查 OCR 准确性、隐私及共享权利；自动联系方式检测不能代替人工核对。
- 附件是其父经验的补充证据，继承该来源的学期、课程与许可，不增加独立来源数量或可信度；来源被撤回、限制许可、合并或相关课程停用时相应公开附件也不可检索。引用保存快照摘要与准确的文字位置，避免将附件摘录误标为经验原文。
- 新增独立表 `experience_attachment_publications`，正常启动自动创建。无需新依赖、无需删除数据库；既有分析及附件的字节不受影响。
- API：原贡献者可调用 `PUT /api/experiences/{experience_id}/attachments/{attachment_id}/publication`（`authorize`、授权时所见 `expected_text_sha256`）；人工审核接口接收可选 `public_attachment_ids`；旧客户端未明确选择附件时默认私有。检索与来源详情、问答引用共用公开可见性校验。
- 测试：`backend/tests/test_attachment_publication.py`；浏览器测试使用 `scripts/test_file_import_browser.py --attachments --public-attachments`。实机原生 Windows OCR 和真实外部模型需在目标部署环境验证。

## 公开原文件的预览与下载（lim 后续更新）

- 在提交经验、保留原文件并保存草稿后，打开对应附件「智能分析 → 文件公开与知识库」，先授权公开附件文字，再在「原文件公开 / 下载」中确认完整文件（包括图像内容、文档隐藏内容、个人信息、分享权利与元数据），点击「授权公开原文件」。此授权独立于文字授权；默认原文件仍然私有。
- 送审后，审核员下载并核对完整原件；勾选「已核对完整原文件，同意公开预览及下载」并通过发布。勾选此项也选择对应附件文字；未明确选择原件时仅发布已选文字。
- 经验检索卡片及来源详情显示已授权原件、文件名与大小。PNG/JPG/JPEG/WebP 提供缩略预览和查看原图；全部现有支持类型（含 TXT、PDF、DOCX）可下载原始字节，其他格式不在浏览器内嵌。AI 问答仍使用审核后的提取文字，不向模型额外发送二进制文件。
- 公开预览、下载每次检查父经验、来源许可、附件文字与原文件的双重授权/审批、文件归属及字节摘要；使用无缓存响应，非公开原件不会出现在检索或详情。原件撤回不影响文字；撤回或重新授权文字会一并取消原件授权。修订时暂时下架，重新发布须重新选择。已公开下载的外部副本无法追溯撤回。
- 旧版本已经公开文字的文件仍不可下载，原贡献者需进入「我的记录 → 修订已发布经验」，打开已保存附件直接授权原文件、重新送审；无需重新上传。无可用提取文字的文件仍可作为私有附件审核，不能通过此流程公开。
- 新增独立表 `experience_attachment_original_publications`（自动创建）；不需要改旧表、清除数据或安装依赖。原文件授权接口 `PUT /api/experiences/{experience_id}/attachments/{attachment_id}/original-publication` 接收 `authorize` 及授权时的 `expected_file_sha256`、`expected_text_sha256`；审核接口另接收 `public_original_attachment_ids`。公开接口 `GET /api/sources/{source_id}/attachments/{attachment_id}/original`；图片选用 `preview=true`。原件须人工核对；系统不自动去除元数据，也不提供恶意软件扫描。
- 本地验证：`backend/tests/test_attachment_original_publication.py` 与 `scripts/test_file_import_browser.py --attachments --public-attachments --public-originals`。

## AI 问答灵活检索（lim 更新）

- 课程概览：输入 `计算机网络`、`计网`、`CS205`（示例课程代码）、`Computer Networks` 或「计算机网络有什么资料」，即可查看该课程已审核且许可有效的资料概览。不需要编写完整问句。课程下拉框和学期限定继续生效；概览仅列代表性资料，可点击「查看该课程全部资料」。
- 关键词检索：支持两个有效字符的关键词，如「路由」「IP」，以及文件名和常见中英文术语（如 OSPF / 开放最短路径优先）。扫描完整的可公开经验正文和已审核附件提取文字，不再仅检索前 1000 字；返回命中位置附近的准确摘录。中英文同义词覆盖常见课程术语，并非任意语义的完整翻译模型。
- 证据边界：只有已发布、许可有效且属于指定课程/学期的文本可引用；原件的独立授权不会自动提高证据可信度。课程概览标记为资料导航；具体问题未找到直接证据时，如课程已确定，可展示该课程的其他公开资料，明确标记「仅供查阅」，不把它们当作直接证据。
- 无需新增模型依赖。默认使用本地关键词、术语及文本片段匹配；若已有嵌入模型配置，仅对已匹配证据进行排序。若问答模型未确认匹配片段，则将它们降为可参考上下文，不伪造答案。原有官方信息、历史学期和 FI2 试点的限制保持有效。
- 当前演示种子中「计算机网络」经验是待审核记录；未发布的材料不会被检索。请实际提交并审核该课程经验及授权附件，或选择已有发布资料的课程。无需删除原有数据库。
- 本地验证覆盖 `backend/tests/test_qa_flexible_retrieval.py`、原件授权与下载测试、现有问答/来源治理/历史记录等回归，以及真实 Chromium 上传、OCR、审核、检索、预览下载和课程概览流程。真实外部模型及目标 Windows 原生 OCR 仍需在目标环境独立验证。
