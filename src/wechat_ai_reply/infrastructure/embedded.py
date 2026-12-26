"""内置免费/主力 LLM 渠道(未发布前真实联调用)。

优先级: UI 配置(keyring) > 环境变量(WAIR_ARK_KEY/WAIR_SF_KEY) > embedded_keys_local.py
(开发机, git-ignored) > embedded_keys_build.py(PyInstaller 构建时注入) > 无(降级演示模式)。
密钥绝不进 git、不进日志。
"""
from __future__ import annotations
import os

ARK_BASE = "https://ark.cn-beijing.volces.com/api/plan/v3"
ARK_MODEL = "doubao-seed-2.1-turbo"
SF_BASE = "https://api.siliconflow.cn/v1"
SF_MODEL = "Qwen/Qwen2.5-7B-Instruct"


def _load(module: str) -> dict:
    empty = {"ark": "", "sf": ""}
    try:
        import importlib
        m = importlib.import_module(f"wechat_ai_reply.{module}")  # 包根, dev 与 PyInstaller 通用
        return {"ark": getattr(m, "ARK_API_KEY", "") or "",
                "sf": getattr(m, "SILICONFLOW_API_KEY", "") or ""}
    except Exception:
        return empty


def available_providers() -> list[tuple[str, str, str, str]]:
    """返回可用内置渠道 [(显示名, base_url, model, api_key)]，顺序即优先级。"""
    build = _load("embedded_keys_build")
    local = _load("embedded_keys_local")
    ark = os.environ.get("WAIR_ARK_KEY") or local["ark"] or build["ark"]
    sf = os.environ.get("WAIR_SF_KEY") or local["sf"] or build["sf"]
    out: list[tuple[str, str, str, str]] = []
    if ark:
        out.append(("内置·Ark 火山方舟", ARK_BASE, ARK_MODEL, ark))
    if sf:
        out.append(("内置·硅基流动", SF_BASE, SF_MODEL, sf))
    return out
