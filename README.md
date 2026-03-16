# Qwen3-ASR Windows Service

这是 Windows 本地部署的 `Qwen/Qwen3-ASR-0.6B` 语音转录服务，供 macOS 和后续 Windows 客户端调用。

当前版本的关键点：

- 模型优先从本地快照加载，不依赖运行时访问 Hugging Face
- 服务启动时默认预热模型，避免第一条实时请求卡住
- 提供文件转录 API
- 提供实时转录 WebSocket API
- 推荐使用固定 `client_id` 的自动会话方案，不再需要频繁更换 `session_id`

## 当前推荐连接方案

最推荐给 mac 客户端使用的实时连接地址：

```text
ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=YOUR_STABLE_CLIENT_ID
```

说明：

- `client_id` 应该是客户端本地持久化保存的固定值
- 建议每台设备或每个安装实例一个固定 UUID
- 断线后直接重连同一个 URL
- 不需要每次都先创建新 session
- 这是当前最便捷、最适合商用接入的方案

## 快速开始

启动服务：

```powershell
cd D:\asr_model
.\start_api.ps1
```

检查服务：

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/health
```

预期重点字段：

- `model_source` 应该是本地路径
- `local_files_only` 应该是 `true`
- `preloaded` 应该是 `true`

## 主要接口

- `GET /health`
- `POST /v1/warmup`
- `POST /v1/transcriptions`
- `POST /v1/realtime/sessions?client_id=...`
- `WS /v1/realtime/ws/{session_id}`
- `WS /v1/realtime/ws?client_id=...`

## 推荐实时流程

推荐流程：

1. 客户端生成并保存固定 `client_id`
2. 直接连接：`ws://WINDOWS_IP:8000/v1/realtime/ws?client_id=固定值`
3. 收到 `ready` 后发送 `start`
4. 持续发送 `pcm_s16le / 16kHz / mono` 二进制音频块
5. 处理 `partial` / `final`
6. 断线后直接重连同一个 URL

## 文件说明

- `app/main.py`
- `app/realtime.py`
- `app/service.py`
- `app/config.py`
- `GUIDE_CN.md`
- `MAC_AGENT_PROMPT.md`

详细操作看 `GUIDE_CN.md`。
