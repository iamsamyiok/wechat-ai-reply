# 阶段0 复用审计（2026-12-26，公开页面核实，未克隆不明许可代码）

| 项目 | 仓库 | License | 维护 | 技术路线 | 结论 |
|---|---|---|---|---|---|
| wxauto | github.com/cluic/wxauto | Apache-2.0（LICENSE）；README 另声明「仅交流学习，禁止实际生产/商业用途」，与许可存在额外限制冲突 | 2025-10-28 已归档停维护，最终版 39.2.1 | Windows UIA，只支持微信 3.9.x；新版 wxautox4 需付费激活码 | **可选依赖适配**：只调用只读 API（GetSessionList/GetAllMessage/GetListenMessage），运行时检测；不复制源码、不打包分发其代码。微信 4.x 不可用是已知限制 |
| wechatauto-replica | github.com/fanyuantaier/wechatauto-replica | Apache-2.0，README 声明仅个人学习研究 | 活跃（v1.3.0.13，2026-12-22），作者声明开学后维护时间很少 | 微信 4.x：本地 SQLCipher 数据库解密读消息 + 扫描进程内存取图片密钥 + 写 Weixin.dll 激活 UIA 树 | **不采用**：数据库解密/内存扫描/改 DLL 违反本项目安全边界（不解密、不提取密钥、不 Hook/注入）。仅作技术背景参考 |
| whale_girl | github.com/Banan1cee/whale_girl | AGPL-3.0 | 2026-10 建仓，约 1.1k star | JS+WPF，AI 自动回复陪聊（含自动发送） | **仅设计参考**：AGPL 强 copyleft 且产品形态是自动发送，与本项目「只建议不发送」相反；不复制代码 |
| WeChatFerry | github.com/lich0821/WeChatFerry | — | 已归档 | Hook | 不采用（规格已排除） |

## 采用的成熟库（直接依赖）
PySide6（GUI/托盘）、httpx（OpenAI-compatible HTTP）、keyring（Windows Credential Manager）、pytest/pytest-qt、PyInstaller。pynput 为可选全局快捷键。

## 决策
微信接入做适配器接口 `WeChatAdapter`：`WxautoAdapter`（可选依赖，未装/非 Windows/微信未登录明确报未连接，只读、绝不发送）+ `DemoAdapter`（模拟消息源，明确标注，供无微信环境演示与测试）。真实微信 4.x 的合规只读接入目前无成熟开源方案，这是 V0.1 最大已知限制，需在 Windows 真机上按用户微信版本再评估。
