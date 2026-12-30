# 原始审核附件 / Private original review attachments

## 使用方式

1. 贡献者在“提交经验”选择文件，点击“提取文字 / OCR”。
2. 核对文字，点击“追加文字并保留原文件”。选择普通“追加文字到经验原文”只导入文字。
3. 点击“保存原文并整理”。在“AI 整理草稿”中的“原始审核附件”确认文件名称和已保存待送审状态。
4. 也可在已保存草稿内直接选择文件并点击“添加审核附件”，无需 OCR。每条经验最多 3 个附件，每个 10 MiB，合计 20 MiB。
5. 核对 AI 整理字段、勾选发布授权并提交审核。审核员在“审核工作台”的该经验卡片中查看并下载原始附件，核对原文。
6. 贡献者也可在“我的记录”下载自己的附件。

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

Linux 测试本地 Tesseract 时省略 --windows-ocr；使用 --mock-windows --attachments --fail-first-attachment 可验证 Windows OCR UI 模拟结果和附件失败重试，不代表 Windows OCR 实机通过。
