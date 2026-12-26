from __future__ import annotations
import logging
log = logging.getLogger(__name__)
SERVICE = "WeChatAIReplyAssistant"

class CredentialStore:
    """API Key 存系统凭据库（Windows 上即 Credential Manager，经 keyring）。
    无可用后端时降级为仅内存，并通过 .backend_note 明确提示，绝不落盘明文。"""
    def __init__(self):
        self._memory: dict[str, str] = {}
        self._keyring = None
        self.backend_note = "仅内存（重启后需重新填写）"
        try:
            import keyring
            backend = keyring.get_keyring()
            # keyring 的 fail/null 后端不可用（priority<=0）
            if getattr(backend, "priority", 1) > 0 and "fail" not in type(backend).__module__.lower():
                self._keyring = keyring
                self.backend_note = f"系统凭据库：{type(backend).__name__}"
        except Exception as e:  # pragma: no cover
            log.warning("keyring unavailable: %s", type(e).__name__)

    @property
    def persistent(self) -> bool:
        return self._keyring is not None

    def set_api_key(self, key: str):
        if self._keyring:
            self._keyring.set_password(SERVICE, "api_key", key)
        else:
            self._memory["api_key"] = key

    def get_api_key(self) -> str | None:
        if self._keyring:
            try:
                return self._keyring.get_password(SERVICE, "api_key")
            except Exception:
                return self._memory.get("api_key")
        return self._memory.get("api_key")

    def delete_api_key(self):
        self._memory.pop("api_key", None)
        if self._keyring:
            try: self._keyring.delete_password(SERVICE, "api_key")
            except Exception: pass
