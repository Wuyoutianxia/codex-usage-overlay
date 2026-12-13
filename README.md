# Codex Usage Overlay · Codex 用量浮窗

[English](docs/README.en.md) · [使用指南与估算规则](docs/guide.md) · [参与开发](CONTRIBUTING.md) · [MIT](LICENSE)

在 Windows 版 Codex 标题栏上查看本轮 Token、预估 Credits 和账户剩余额度。鼠标移上去展开消费明细，移开后收成一行。独立社区项目，与 OpenAI 无隶属关系。

![单行浮窗位于窗口控制按钮左侧](docs/compact.png)

## 能看到什么

- **本轮消耗**　↑ 是未缓存输入，↓ 是输出，Cr 是本轮标准 Credits 估算。每次模型请求的缓存输入单独计入。
- **账户余量**　5h 和 7d 表示剩余百分比。展开后可查看重置时间与快照更新时间。
- **历史和提醒**　从「⋯ → 历史对话消耗」查看当前日志分段的逐轮明细。橙色和红色提示高消耗、低命中或额度紧张。
- **窗口和会话**　切走或最小化时隐藏，恢复后显示。支持自动识别当前会话、手动固定、拖动定位和固定大小。

<img src="docs/details.png" alt="合成数据演示本轮输入、缓存和输出明细" width="404">

上图使用演示数据。缓存命中率 95.2% 表示输入中有 40,000 / 42,000 Token 命中缓存。缓存成本为 0.4 Cr，占本轮 2 Cr 的 20%。**命中率和费用占比是两个指标。**

## Windows x64 便携版

[下载最新版 ZIP](https://github.com/Wuyoutianxia/codex-usage-overlay/releases/latest/download/CodexUsageOverlay-Windows-x64.zip) · [发布说明与 SHA-256](https://github.com/Wuyoutianxia/codex-usage-overlay/releases/latest)

完整解压后双击 **CodexUsageOverlay.exe**，保留同目录的 `_internal` 文件夹。无需安装 Python。当前版本未签名。若已运行源码版，请先从浮窗菜单退出。

需要跟随 Codex 自动启动时，双击 **Watch.cmd**。要随 Windows 登录启动，按 Win+R 输入 `shell:startup`，放入 Watch.cmd 的快捷方式。删除快捷方式并重新登录即可停用。源码版和便携版监听器只选一个。

## 从源码运行

需要 Windows 桌面环境、已能正常对话的 Codex 桌面客户端和 64 位 Python 3.14。界面语言为简体中文。可[下载 ZIP](https://github.com/Wuyoutianxia/codex-usage-overlay/archive/refs/heads/main.zip) 并解压，在项目目录打开 PowerShell，或先用 Git 克隆。

```powershell
git clone https://github.com/Wuyoutianxia/codex-usage-overlay.git
cd codex-usage-overlay
```

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

把 Codex 切到前台并打开对话。首次使用时发一条消息，等客户端写入用量记录。以后双击 **start.cmd** 即可。只运行一个浮窗实例。

### 可选的登录自启

先完成上面的安装。在项目目录运行以下命令，向当前用户的启动文件夹添加快捷方式。下次登录起，轻量监听器每秒检查前台窗口，发现 Codex 后启动浮窗。也可以现在双击该快捷方式。

```powershell
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'CodexUsageWatch.lnk'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = (Resolve-Path '.venv\Scripts\pythonw.exe').Path
$shortcut.Arguments = '"' + (Resolve-Path 'watch_codex.pyw').Path + '"'
$shortcut.WorkingDirectory = $PWD.Path
$shortcut.Save()
```

关闭目标窗口时浮窗退出，监听器仍在后台。手动退出后可用 start.cmd 重开。按 Win+R 输入 `shell:startup`，删除 CodexUsageWatch.lnk 并重新登录即可停用。移动项目后需重新生成快捷方式。

## 数据来源与排障

程序通过 Windows UI Automation 获取窗口标题和选中标签，只读查询 `~/.codex/state_5.sqlite`，在本机解析所选会话的 JSONL 日志。支持 `CODEX_HOME`。无需 API Key，浮窗不上传对话或用量，只保存显示模式。日志可能含有完整对话，请勿上传。

| 现象 | 处理方法 |
| --- | --- |
| 一直等待识别或标题重复 | 打开侧栏，或在绑定菜单粘贴完整会话 ID、选择对应的 rollout 文件 |
| 余量显示过期或不随切换变化 | 余量取自最近的账户快照，等待新记录。切换账户后重启浮窗 |
| Cr 未知或样本不足 | 检查 [费率表](quota.py) 是否包含该模型。会员额度估算还需要同模型的历史样本 |
| 窗口遮挡按钮 | 拖动浮窗调整位置。不同缩放比例、客户端布局可能需要手动调整 |

客户端的索引结构、日志格式和窗口标签可能随版本变化。Credits 根据内置费率估算，单位不是美元，不能直接换算成会员额度。实际扣费以账户记录为准。详见[计算方法、命令行参数和离线回放](docs/guide.md)。

## 开源协议

项目代码采用 [MIT](LICENSE)。PySide6、Qt 和 comtypes 等依赖各自遵循其许可证。欢迎提交使用合成数据的改进和问题报告。
