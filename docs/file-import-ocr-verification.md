# 文件导入与 OCR：本地验证记录

- 日期：2026-12-29
- 基线：`rey` / `3d0ee8c99ba69a0d54dd1c2706e946be7cf56fcd`
- 本次变更：贡献者文本导入、局部 OCR 子进程、原文编辑衔接与测试；未修改生产数据库或发布状态，未重新计算 Phase 6A 验收计数。
- 环境：Linux，Python 3.12.16，项目 requirements.txt 固定版本，Tesseract 5.5.0（eng 与 chi_sim），Chromium 158.0.8127.0。真实 OCR 输入为合成测试图片及扫描 PDF，并非真实课程材料。

## 已执行结果

```
python -B -m pytest -q backend/tests/test_file_import.py backend/tests/test_draft_recovery.py backend/tests/test_acceptance.py
49 passed, 1 warning in 16.77s
```

真实中英文 OCR 测试已运行而非跳过。一次 Starlette/AnyIO 既有依赖弃用警告，不影响测试结果。覆盖贡献者授权、禁用开关、文件和原文字数上限、恶意 XML、无效格式、多页 PDF、文字层 PDF、DOCX 正文/表格、PNG/JPEG/WebP 真实 OCR、中英文识别、识别服务缺失、超时恢复、预览不写数据库、原文保存、明确授权后送审、未经审核不公开、既有草稿恢复与常规验收。

```
python scripts/test_file_import_browser.py --server-python <backend-python>
PASS: Chromium file selection, invalid upload, real OCR, preview correction, append, draft save, no auto-publication.
```

浏览器烟雾测试使用单独的合成 SQLite 数据库和本地服务，未启用模型供应商。该测试确认实际页面上传非法文件时给出错误；成功上传图片后显示 OCR 文本，可编辑并追加到已有原文，原文保存后仅为草稿，不会默认勾选发布授权。

JavaScript 改动文件通过 Node.js 语法检查。

## 仍需执行

- 目标 Windows 电脑安装及语言包配置后的团队本地验证；不同图片质量、手写文字、公式和复杂版式的专项识别评估。
- 完整项目回归测试、目标浏览器/移动设备验收、正式 AI 服务和部署环境验收不在本次验证范围内。
- 生产部署前须进行独立资源隔离和安全评估，请参照文件导入指南。
