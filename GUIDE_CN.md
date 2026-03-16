# 详细操作指南

## 1. 项目当前状态

这个项目现在已经改成适合真实客户端接入的版本，重点变化如下：

- 模型从本地快照加载，不再依赖运行时在线访问 Hugging Face
- 服务启动时自动预热模型
- 实时 WebSocket 支持两种方式：
  - 旧方式：`/v1/realtime/ws/{session_id}`
  - 新推荐方式：`/v1/realtime/ws?client_id=固定值`
- 推荐客户端使用固定 `client_id` 自动复用会话，而不是不断创建新 `session_id`

## 2. 你现在最推荐的连接方案

推荐 mac 客户端使用固定 `client_id`：

```text
ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=YOUR_STABLE_CLIENT_ID
```

为什么推荐这个方案：

- 断线重连最简单
- 客户端不需要频繁请求新 session
- 更适合商用接入
- 服务端已经支持自动复用该客户端会话

`client_id` 建议：

- 在 mac 首次安装或首次启动时生成 UUID
- 存到 `UserDefaults` 或 Keychain
- 后续每次启动都复用这个值

## 3. Windows 端如何启动

在 PowerShell 中执行：

```powershell
cd D:\asr_model
.\start_api.ps1
```

说明：

- 这个窗口会持续占用，这是正常的
- 它不会自动回到提示符
- 是否正常不看提示符，而看 `/health` 是否能访问

## 4. 如何确认服务真的正常

新开一个 PowerShell 窗口，执行：

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/health
```

你应该重点确认这些字段：

- `status` = `ok`
- `model_source` 是本地路径
- `local_files_only` = `true`
- `preloaded` = `true`

如果不是这样，说明服务还没启动到最新版本，或者没有重启成功。

## 5. Windows 当前关键配置

配置文件在 `.env`。

关键项如下：

- `ASR_MODEL_PATH`
  - 指向本地模型快照目录
- `ASR_LOCAL_FILES_ONLY=true`
  - 强制优先本地加载
- `ASR_PRELOAD_MODEL=true`
  - 启动时预热模型
- `ASR_REALTIME_SESSION_TTL_SECONDS=90`
  - 连接断开后保留会话 90 秒
- `ASR_REALTIME_TAKEOVER_ENABLED=true`
  - 允许新的连接接管旧连接

## 6. 实时接口说明

### 6.1 推荐方式：固定 client_id 自动连接

直接连接：

```text
ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=YOUR_STABLE_CLIENT_ID
```

连接后服务端先返回：

```json
{
  "type": "ready",
  "session_id": "...",
  "client_id": "YOUR_STABLE_CLIENT_ID"
}
```

然后客户端发送：

```json
{
  "type": "start",
  "sample_rate": 16000,
  "language": "Chinese",
  "channels": 1,
  "sample_width": 2,
  "audio_format": "pcm_s16le",
  "context": ""
}
```

### 6.2 兼容方式：先创建 session 再连接

创建 session：

```powershell
Invoke-RestMethod -Method POST -Uri "http://127.0.0.1:8000/v1/realtime/sessions?client_id=mac-main"
```

返回中会包含：

- `session_id`
- `ws_url`
- `auto_ws_url`

但这只是兼容保留。现在优先推荐直接用 `client_id` 连接 WebSocket。

## 7. 音频格式要求

实时音频块要求：

- `pcm_s16le`
- `16000 Hz`
- `mono`
- 每 `200ms - 500ms` 发送一个 chunk
- 发送二进制 `Data/bytes`
- 不要发 base64 字符串

## 8. 服务端返回哪些消息

主要会收到：

- `ready`
- `started`
- `partial`
- `final`
- `pong`
- `error`

第二版的重要字段：

- `text`
- `final_text`
- `stable_partial_text`
- `unstable_partial_text`
- `vad.trailing_silence_ms`

UI 建议：

- `final_text` 用正常文本显示
- `stable_partial_text` 用次强调样式显示
- `unstable_partial_text` 用更淡的样式显示

## 9. mac 端需要同步修改什么

你的 mac 客户端现在应该从旧方案切换到新方案。

### 旧方案

- `POST /v1/realtime/sessions`
- `ws://WINDOWS_IP:8000/v1/realtime/ws/{session_id}`

### 新方案

- 直接使用：`ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=固定值`

### 需要改的点

1. 不要把实时连接建立逻辑依赖在不断创建新的 `session_id` 上
2. 在客户端保存一个固定 `client_id`
3. 每次连接都用同一个 WebSocket URL
4. 断线时直接重连同一个 URL
5. 连接成功收到 `ready` 后，再发送 `start`
6. 如果收到 `error`，打印完整消息

## 10. mac 端推荐重连策略

建议策略：

1. App 启动时读取本地 `client_id`
2. 如果没有，就生成一个 UUID 并保存
3. WebSocket 永远连接：`ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=这个固定值`
4. 断线后指数退避重连
5. 重连成功后重新发送 `start`
6. 不需要刷新 `session_id`

## 11. 联调步骤

### 第一步

在 Windows 上启动服务。

### 第二步

在 Windows 上确认：

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/health
```

### 第三步

在 mac 上先只连 WebSocket，不发送音频，确认能收到 `ready`。

### 第四步

发送 `start`，确认收到 `started`。

### 第五步

再开始发麦克风 PCM 数据。

## 12. 如果 mac 连不上怎么查

### 12.1 查 Windows IP

```powershell
ipconfig
```

然后使用对应局域网 IP，不要用 `127.0.0.1`。

### 12.2 查防火墙

确认 8000 端口已放行。

### 12.3 查健康检查

如果 `/health` 都不通，就先不要查 WebSocket。

### 12.4 查是否还是旧客户端逻辑

如果 mac 端还在反复使用旧的 `session_id`，容易继续碰到握手失败或状态不一致。

## 13. 这次 Windows 端改了哪些内容

本次已同步到服务端的关键改动：

- 增加 `ASR_MODEL_PATH`
- 增加 `ASR_PRELOAD_MODEL`
- 增加 `ASR_REALTIME_TAKEOVER_ENABLED`
- 服务优先从本地快照目录加载模型
- 服务启动即预热模型
- 新增 `WS /v1/realtime/ws?client_id=...`
- 同一个 `client_id` 自动复用会话

## 14. 文档文件说明

当前只保留这几份有效文档：

- `README.md`
- `GUIDE_CN.md`
- `MAC_AGENT_PROMPT.md`

`XCODE_PROMPT.md` 只是一个简短提示入口，不再是主文档。
