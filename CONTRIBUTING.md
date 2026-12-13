# 参与开发 · Contributing

请从 main 创建分支，每个 PR 解决一个问题。说明 Windows 版本、显示缩放、Python 版本、Codex 客户端版本、复现步骤、预期与实际行为。界面变更请附脱敏截图。

Use synthetic fixtures only. Never attach personal logs, SQLite databases, credentials, session IDs or conversation titles. Include reproduction steps and describe which checks you ran.

## 模块

- active.py、binding.py 负责标题匹配、索引查询和固定绑定。
- reader.py 增量读取 JSONL，usage.py 聚合轮次，quota.py 计算费用和提醒。
- windows.py 跟踪 Win32 窗口，overlay.py 提供 PySide6 界面，watch_codex.pyw 是可选监听器。

## 本地检查

构建 Windows x64 便携包时，在项目虚拟环境安装 PyInstaller 6.22.3 后运行 `.\build.ps1`。脚本会联网获取许可证文本，生成 dist 目录下的 ZIP 与 SHA-256 文件。

按 [README](README.md) 安装依赖，在 Windows 桌面环境运行。界面用例可能短暂弹窗。

```powershell
.\.venv\Scripts\python.exe replay.py tests/fixtures/demo.jsonl --thread-id demo01
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

修复解析问题时优先给出最小合成事件序列。修改模型费率时注明公开来源、计量单位与适用范围。提交前检查 git diff --cached，确保没有真实使用记录。
