# PyInstaller spec — 在 Windows 上运行: pyinstaller WeChatAIReplyAssistant.spec
# 多平台: hiddenimports 按 OS 参数化; 构建时注入内置密钥(WAIR_EMBED_KEYS=1 + ARK/SF 环境变量, 密钥不进 git)
import os
import sys
sys.path.insert(0, "src")

# 构建期内置密钥: WAIR_EMBED_KEYS=1 时从环境变量生成模块(embedded_keys_build.py 已 git-ignore)
if os.environ.get("WAIR_EMBED_KEYS") == "1":
    with open("src/wechat_ai_reply/embedded_keys_build.py", "w", encoding="utf-8") as f:
        f.write("# generated at build time; do not commit\n")
        f.write(f"ARK_API_KEY = {os.environ.get('ARK_API_KEY', '')!r}\n")
        f.write(f"SILICONFLOW_API_KEY = {os.environ.get('SILICONFLOW_API_KEY', '')!r}\n")

if sys.platform == "win32":
    hi = ["keyring.backends.Windows", "pynput.keyboard._win32"]
elif sys.platform == "darwin":
    hi = ["keyring.backends.macOS", "pynput.keyboard._darwin"]
else:
    hi = ["keyring.backends.SecretService", "pynput.keyboard._xorg"]

a = Analysis(
    ["src/wechat_ai_reply/main.py"],
    pathex=["src"],
    binaries=[],
    datas=[],
    hiddenimports=hi,
    hookspath=[],
    runtime_hooks=[],
    excludes=["wxauto"],  # 可选依赖不打包，避免其许可限制与体积问题
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name="WeChatAIReplyAssistant", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="WeChatAIReplyAssistant")
