# Prompt For Mac Agent

把下面整段发给 mac 端 agent，用来同步这次 Windows 服务端改动。

```text
我已经更新了 Windows 端的 Qwen3-ASR 实时转录服务，请你基于下面的新协议和新约束，修改当前 macOS 客户端代码。

一、Windows 端当前状态

1. 服务地址
- HTTP base: http://WINDOWS_IP:8000
- WebSocket base: ws://WINDOWS_IP:8000

2. 服务已经改成优先本地模型加载
- 不再依赖运行时在线访问 Hugging Face
- 服务启动时会预热模型
- 所以客户端不需要等待首次请求触发模型下载

3. 实时连接方案已经改变
旧方案：
- 先 POST /v1/realtime/sessions
- 再连接 ws://WINDOWS_IP:8000/v1/realtime/ws/{session_id}

新推荐方案：
- 直接连接：
  ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=YOUR_STABLE_CLIENT_ID

请把 mac 客户端改成优先使用新方案，不要再依赖每次创建新的 session_id。

二、client_id 规则

1. client_id 必须是稳定值
- 请在 mac 客户端首次启动时生成一个 UUID
- 持久化保存到 UserDefaults 或 Keychain
- 后续每次连接都复用同一个 client_id

2. WebSocket URL 固定为：
- ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=保存的固定值

3. 断线后：
- 直接重连同一个 URL
- 不要重新创建 session_id
- 不要要求用户手动更新任何 ID

三、WebSocket 行为

1. 连接成功后，服务端会先发：
{
  "type": "ready",
  "session_id": "...",
  "client_id": "固定值"
}

2. 收到 ready 后，客户端再发送：
{
  "type": "start",
  "sample_rate": 16000,
  "language": "Chinese",
  "channels": 1,
  "sample_width": 2,
  "audio_format": "pcm_s16le",
  "context": ""
}

3. 然后持续发送二进制音频块：
- 16kHz
- mono
- Int16 PCM little-endian
- 每 200ms 到 500ms 一个 chunk
- 直接发送 Data，不要 base64

四、服务端返回格式

主要消息：
- ready
- started
- partial
- final
- pong
- error

partial / final 中请继续使用这些字段：
- text
- final_text
- stable_partial_text
- unstable_partial_text
- vad.trailing_silence_ms

五、mac 客户端必须修改的点

请直接修改现有代码，目标是“最小用户操作、稳定商用接入”：

1. 删除或降级依赖 session_id 的主流程
- 不要让主连接流程依赖 POST /v1/realtime/sessions
- 如果保留该接口，只作为调试或兼容备用

2. 新增稳定 client_id 管理
- 例如 ClientIdentityStore
- 提供 getOrCreateClientID()

3. 修改 RealtimeASRService
- WebSocket URL 改成 /v1/realtime/ws?client_id=...
- 连接成功后等待 ready
- 收到 ready 再发 start

4. 修改重连逻辑
- 断线后重连同一个 WebSocket URL
- 保留指数退避，但不要因为 session_id 失效而中断整条链路

5. 保留并优化日志
- 打印 client_id
- 打印 ready / started / partial / final / error
- 打印重连次数和重连原因

六、实现要求

请直接输出可以在 Xcode 中替换的 Swift 代码，要求：

- 给出修改后的完整文件，而不是只给 diff
- 标注每个文件名
- 尽量沿用现有项目结构
- 如果要新增文件，也请明确文件名和用途

七、优先改动的模块

请优先检查并修改这些模块：

- RealtimeASRService
- WebSocket 管理逻辑
- session / reconnection 逻辑
- client identity 持久化逻辑
- ViewModel 中与连接状态相关的部分

八、目标结果

最终效果必须满足：

1. 用户不需要手动更新 session_id
2. App 重启后仍能稳定连接
3. 临时断线后会自动重连
4. 重连后继续使用同一个 client_id
5. 收到 ready 后自动发送 start
6. UI 继续显示 final / stable / unstable 三层文本

请先给出“需要修改的文件清单”，然后给出完整代码。
```
