# 测试报告（2026-12-26，Linux 开发环境）

命令：`QT_QPA_PLATFORM=offscreen python -m pytest -q`
结果：**32 passed**（核心 29 + GUI 3，GUI 用 offscreen 平台真实运行 PySide6）。

覆盖：数据库 CRUD/去重指纹/外键/偏好设置/密钥拒存/清理导出；未授权不处理；非文本与自己消息过滤；连续消息合并与最大等待；暂停；三条建议生成与风格顺序；多会话隔离不串线；generation 过期丢弃；编辑保护排队；模型失败隔离；AI 输出校验（空/非 JSON/数量错/空文本/未知风格）与修复重试；无 Key 报错；凭据存取；Demo 适配器标注与队列；wxauto 非 Windows 明确未连接；微信适配器源码无发送调用守卫；GUI 卡片复制/编辑保存保留原文/主控台 7 页与会话表。

# Windows 真机验证补充（2026-12-26，Windows Server RDP）

- **pytest（Windows）**：31 passed + 1 skipped（wxauto 专项），零失败——核心逻辑跨平台一致。
- **真实模型 API 联调 ✅（此前未验证项）**：内置渠道链（UI 未配置时自动生效）——Ark 火山方舟 `doubao-seed-2.1-turbo` 实测 test_connection + generate_replies，6.3 秒生成三条贴合语境、风格分明的建议（爬山大南山场景）；硅基流动 `Qwen/Qwen2.5-7B-Instruct` 为接棒档。密钥经 `embedded_keys_local.py`（git-ignored）/构建期注入，不进代码仓。
- **GUI 冒烟 ✅**：`--demo` 模式在 Windows 桌面运行 14 秒零异常零 traceback（PySide6 主控台 + 回复浮窗 + 托盘正常拉起）。
- **运行状态显示 ✅**：总览页新增 接收/去重/过滤 计数与「最近事件：N 秒前」，每 800ms 刷新；托盘 tooltip 同步模型与连接状态。
- **CI 多平台发布**：v0.2.0 tag 触发三平台 PyInstaller portable 构建（测试门禁通过才打包）。

## 未验证（不得冒充）
- 真实微信接入与验收：**本机未安装微信客户端（3.9.x/4.x 均无）**——wxauto 仅 3.9.x 且已停维护，微信 4.x 无合规只读方案；需在装有微信的机器上验收。
- GitHub Release 三平台产物：由 Actions 构建（本轮 tag 触发），产物完整性以 Release 页为准。
- 全局快捷键 pynput 在 Windows 的注册冲突情况、系统托盘的实际显示效果（RDP 抓屏受限，未做视觉确认）。

## 已知问题
1. 微信 4.x 真实接入未实现（见 docs/adr/0001）。
2. 消息指纹在无外部 ID 时，同发送者同秒同内容会误判重复（已在代码注明）。
3. 单条重新生成实际生成三条后替换对应风格一条（多耗一次完整生成）。
4. 上下文固定最近 20 条，未做 token 预算截断。
