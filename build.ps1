$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = '.\.venv\Scripts\python.exe'
& $python -c "import comtypes.client as c; c.GetModule('UIAutomationCore.dll')"
if ($LASTEXITCODE) { throw 'UI Automation setup failed' }
& $python -m PyInstaller --noconfirm --windowed --onedir --noupx --specpath build --name CodexUsageOverlay --collect-submodules comtypes.gen --log-level WARN portable.py
if ($LASTEXITCODE) { throw 'PyInstaller failed' }
$out = 'dist\CodexUsageOverlay'
$licenses = "$out\licenses"
New-Item -ItemType Directory -Force $licenses | Out-Null
Copy-Item LICENSE,PORTABLE.txt,Watch.cmd -Destination $out
$base = & $python -c "import sys; print(sys.base_prefix)"
Copy-Item "$base\LICENSE.txt" "$licenses\Python.txt"
Copy-Item '.venv\Lib\site-packages\comtypes-1.5.0.dist-info\licenses\LICENSE.txt' "$licenses\comtypes.txt"
foreach ($id in 'LGPL-3.0-only','GPL-3.0-only') {
    Invoke-WebRequest "https://raw.githubusercontent.com/spdx/license-list-data/main/text/$id.txt" -OutFile "$licenses\$id.txt"
}
$zip = 'dist\CodexUsageOverlay-Windows-x64.zip'
tar.exe -a -cf $zip -C dist CodexUsageOverlay
if ($LASTEXITCODE) { throw 'Archive failed' }
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
"$hash  CodexUsageOverlay-Windows-x64.zip" | Set-Content "$zip.sha256" -Encoding ascii
