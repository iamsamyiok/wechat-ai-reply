# 微信 AI 回复建议助手 V0.1

Windows 桌面程序：授权会话收到新消息后，调用用户配置的 OpenAI-compatible 模型生成三条不同风格的回复建议，浮动窗口展示，用户编辑/复制后**自行回微信发送**。不自动发送，未授权会话不处理，无 Hook/注入/解密。

## 快速开始（Windows）
```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -e ".[hotkeys]"
python -m wechat_ai_reply.main --demo   # 演示模式（模拟消息，非真实微信）
python -m wechat_ai_reply.main          # 真实模式（需可选依赖 wxauto + 微信 3.9.x，见已知问题）
```
演示流程：主控台「会话管理」勾选授权+自动生成 → 输入模拟消息注入 → 回复浮窗出现三条建议 → 编辑/复制。
模型配置：主控台「模型配置」填 Base URL / API Key / Model，保存后测试连接；未配置时用本地演示生成器（模板建议，明确标注）。

## 打包 EXE（Windows）
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
# 产物 dist\WeChatAIReplyAssistant\WeChatAIReplyAssistant.exe
```

## 文档
- docs/user_guide.md 使用说明
- docs/architecture.md 架构
- docs/reuse/ 复用与许可证审计，docs/adr/0001-wechat-integration.md 接入决策
- docs/testing/test_report.md 测试报告与已知问题

## 已知限制（诚实声明）
- 真实微信接入依赖可选库 wxauto（已停维护、仅微信 3.9.x UIA 路线）；微信 4.x 无合规只读开源方案，未实现。
- 本版本在 Linux 开发环境完成并通过自动化测试；Windows exe 打包与真实微信验收需在 Windows 真机完成，未验证。
