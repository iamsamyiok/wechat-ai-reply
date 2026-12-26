# Windows 打包脚本（在项目根目录运行）
# powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
$ErrorActionPreference = "Stop"
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -e ".[hotkeys,dev]"
.venv\Scripts\python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "测试未通过，停止打包" }
.venv\Scripts\python -m PyInstaller --noconfirm WeChatAIReplyAssistant.spec
Write-Host "完成: dist\WeChatAIReplyAssistant\WeChatAIReplyAssistant.exe"
Write-Host "演示运行: dist\WeChatAIReplyAssistant\WeChatAIReplyAssistant.exe --demo"
