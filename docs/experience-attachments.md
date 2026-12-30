# 原始审核附件 / Private original review attachments

## 使用方式

1. 在“提交经验”填写课程、学期与原文（至少 8 字），使用统一的“文件与 OCR”区选择文件或拖放文件。
2. 默认“保留原文件”：选择文件后立即进入待保存列表，可选中某个文件进行 OCR，也可不识别直接保存。每条经验最多 3 个附件，每个 10 MiB，合计 20 MiB。
3. 若只需要导入文字，选择文件前切换为“仅导入文字”；提取并核对文字后点击“追加文字到经验原文”，原件不会保存。PDF 识别最多 10 页。
4. 点击“保存原文并整理”。系统依次保存原文与待上传附件，并自动定位到“AI 整理草稿”。在“原始审核附件”确认已保存待送审的文件；不需要再次选择或上传同一文件。
5. 如需补充文件，使用“管理文件 ↑”返回同一个文件区，再点击“保存修订”。上传失败的文件仍留在本页，可重试上传或取消待上传附件；未处理的 OCR 结果或未保存的附件不会被静默丢弃或送审。
6. 核对整理字段、勾选发布授权并提交审核。审核员在“审核工作台”的经验卡片查看、下载附件核对原文；贡献者可在“我的记录”下载自己的附件。

## 存储与权限

- 新建的 experience_attachments 数据表通过既有启动流程的 SQLAlchemy create_all 自动创建；无需额外 Python 库或 OCR 安装。不需要清除旧数据库。
- 文件保留在数据库中，不放入公开静态目录，不进入公开搜索、来源或 AI 问答。OCR 识别逻辑不变。
- 送审前仅原提交者可访问。送审后原提交者和具有对应审核/管理权限的账号可访问；已拒绝记录仅原提交者及管理员可访问。修订/退回期间原附件仅提交者可查看，重新送审后审核人员可访问。
- 送审前可移除未送审附件；一旦送审，历史附件不可移除，修订时可添加补充附件（共用 3 个上限）。原文件保存与送审状态关联，不能先确认再偷偷替换。
- 文件下载强制使用附件响应；上传采用大小、数量、文件名和基础格式校验，并非恶意软件扫描。数据库未新增静态加密/密钥管理。生产启用前需要独立审查恶意软件扫描、保留/删除策略、备份及存储容量，不要上传真实敏感信息到演示环境。
- 沿用 FILE_IMPORT_ENABLED；开发/测试默认开启，生产默认关闭新上传。已存附件仍受访问权限保护。
- 旧版本 OCR 临时解析时未保留的原文件无法恢复，需在新版本中重新上传。

## 本地验证

在仓库根目录运行（使用已安装 Python 依赖的环境）：

```powershell
python -m pytest -q backend/tests/test_experience_attachments.py backend/tests/test_file_import.py backend/tests/test_draft_recovery.py backend/tests/test_review_queue.py
```

可选 Chromium 浏览器验证（需 Playwright 和浏览器）：

```powershell
python scripts/test_file_import_browser.py --windows-ocr --attachments
```

Linux 测试本地 Tesseract 时省略 --windows-ocr；使用 --mock-windows --attachments --fail-first-attachment 可验证 Windows OCR UI 模拟结果和附件失败重试，不代表 Windows OCR 实机通过。加上 --mobile 验证窄屏布局。
