# Codex Usage Overlay

[简体中文](../README.md) · [Contributing](../CONTRIBUTING.md) · [MIT](../LICENSE)

A local Windows overlay for the Codex desktop app. See estimated Credits for the current turn, uncached input (↑), output (↓), and the remaining 5-hour and 7-day allowances. Hover to inspect cached input, costs, and reset times. The UI is in Simplified Chinese.

![Compact overlay](compact.png)

## Windows x64 portable build

[Download ZIP](https://github.com/Wuyoutianxia/codex-usage-overlay/releases/latest/download/CodexUsageOverlay-Windows-x64.zip). Extract the entire folder and launch CodexUsageOverlay.exe. Keep _internal beside it. No Python installation required. This build is unsigned. Watch.cmd starts the optional background watcher.

## Run from source

With 64-bit Python 3.14 and Codex desktop installed, open PowerShell in the extracted repository.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

Bring Codex to the foreground. The overlay follows its window and hides when minimized or inactive. Drag to reposition. If automatic detection fails, use the ⋯ menu to bind a thread ID or rollout file. The optional [login watcher](../README.md#可选的登录自启) stays in the background after the overlay exits.

<img src="details.png" width="404" alt="Expanded view with synthetic data">

## Privacy and limits

Windows UI Automation provides visible title and selection information. The app queries the local SQLite index and reads usage events from the selected session under CODEX_HOME (default ~/.codex). No API key or telemetry. Never post real session files in issues.

Estimates use [local rates](../quota.py) and may differ from billing. Credits are not USD. Remaining percentages come from account snapshots and can lag. Restart after switching accounts. Changes to the desktop UI or log schema can break detection. This community project is independent of OpenAI.
