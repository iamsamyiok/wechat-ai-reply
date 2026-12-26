# 架构

分层（依赖方向：presentation → application → domain ← infrastructure）：

- domain/models.py：Session/Message/ReplySuggestion/GenerationTask/UserPreference/ReplyRequest，消息去重指纹。
- domain/states.py：会话状态机枚举 + EditGuard 编辑保护（编辑中新结果排队）。
- application/coordinator.py：MessageCoordinator（授权→过滤→去重→连续合并 1.2s/上限 4s）、ReplyCoordinator（会话隔离、generation_id 过期丢弃、失败隔离）。
- infrastructure/database.py：SQLite，sessions/messages/generation_tasks/reply_suggestions/user_preferences/app_settings，外键+索引+schema_version 迁移；拒绝把 api_key 写入设置表。
- infrastructure/llm.py：httpx 直连 OpenAI-compatible /chat/completions（不用 openai SDK，减小打包体积）；结构化 JSON 三条校验+有限修复重试（默认 2 次）；LocalDemoProvider 为无 Key 时模板演示。
- infrastructure/credentials.py：keyring（Windows Credential Manager）；无后端降级仅内存并提示。
- infrastructure/wechat.py：WeChatAdapter 接口；DemoAdapter 模拟源；WxautoAdapter 可选依赖只读接入，无任何发送调用。
- presentation/：MainWindow（左导航 7 页）、ReplyWindow（置顶浮窗、三卡片、编辑保护、上下文折叠）、app.py（托盘、快捷键、QThreadPool 后台生成、800ms 轮询 tick、单例接入）。

线程：GUI 主线程不做网络/模型调用；生成走 QThreadPool，信号回 GUI。同一会话生成串行语义由 generation_id+过期丢弃保证，跨会话独立 runtime。
