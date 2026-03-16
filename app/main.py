from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect

from app.config import settings
from app.realtime import RealtimeSession, RealtimeSessionManager, append_audio_and_decide, transcribe_session
from app.service import get_model, prepare_runtime_env, resolve_model_source, transcribe_file

app = FastAPI(title='Qwen3 ASR API', version='0.1.0')
session_manager = RealtimeSessionManager()


async def _send_json(websocket: WebSocket, payload: dict[str, Any]) -> None:
    await websocket.send_text(json.dumps(payload, ensure_ascii=False))


async def _handle_realtime_command(
    websocket: WebSocket,
    session: RealtimeSession,
    payload: dict[str, Any],
) -> bool:
    message_type = payload.get('type')
    if message_type == 'start':
        async with session.lock:
            session.sample_rate = int(payload.get('sample_rate') or settings.realtime_default_sample_rate)
            session.language = payload.get('language') or settings.realtime_default_language
            session.context = payload.get('context') or ''
            session.return_time_stamps = bool(payload.get('return_time_stamps', False))
            session.audio_format = payload.get('audio_format') or 'pcm_s16le'
            session.channels = int(payload.get('channels') or 1)
            session.sample_width = int(payload.get('sample_width') or 2)
        await _send_json(
            websocket,
            {
                'type': 'started',
                'session_id': session.session_id,
                'client_id': session.client_id,
                'sample_rate': session.sample_rate,
                'channels': session.channels,
                'audio_format': session.audio_format,
                'commit_interval_ms': settings.realtime_commit_interval_ms,
                'silence_finalize_ms': settings.realtime_silence_finalize_ms,
                'vad_enabled': settings.realtime_vad_enabled,
            },
        )
        return False

    if message_type == 'commit':
        await _send_json(websocket, await transcribe_session(session, finalize=False))
        return False

    if message_type == 'finalize':
        await _send_json(websocket, await transcribe_session(session, finalize=True))
        return True

    if message_type == 'reset':
        async with session.lock:
            session.reset()
        await _send_json(websocket, {'type': 'reset', 'session_id': session.session_id})
        return False

    if message_type == 'ping':
        await _send_json(websocket, {'type': 'pong', 'session_id': session.session_id})
        return False

    raise ValueError(f'Unsupported message type: {message_type}')


@app.on_event('startup')
async def startup_event() -> None:
    prepare_runtime_env()
    if settings.preload_model:
        get_model()


@app.get('/health')
async def health() -> dict[str, Any]:
    model_source, local_only = resolve_model_source()
    return {
        'status': 'ok',
        'model': settings.model_name,
        'model_source': model_source,
        'local_files_only': local_only,
        'device': settings.device,
        'dtype': settings.dtype,
        'preloaded': settings.preload_model,
    }


@app.post('/v1/warmup')
async def warmup() -> dict[str, str]:
    get_model()
    return {'status': 'loaded'}


@app.post('/v1/realtime/sessions')
async def create_realtime_session(client_id: str | None = Query(default=None)) -> dict[str, Any]:
    session = await (session_manager.get_or_create_for_client(client_id) if client_id else session_manager.create())
    return {
        'session_id': session.session_id,
        'client_id': client_id,
        'ws_url': f'/v1/realtime/ws/{session.session_id}',
        'auto_ws_url': f'/v1/realtime/ws?client_id={client_id}' if client_id else None,
        'sample_rate': session.sample_rate,
        'audio_format': session.audio_format,
        'channels': session.channels,
        'ttl_seconds': settings.realtime_session_ttl_seconds,
    }


async def _run_realtime_websocket(websocket: WebSocket, session: RealtimeSession) -> None:
    current_nonce = session.connection_nonce
    await websocket.accept()
    await _send_json(
        websocket,
        {
            'type': 'ready',
            'session_id': session.session_id,
            'client_id': session.client_id,
        },
    )
    should_close = False

    try:
        while True:
            if session.connection_nonce != current_nonce:
                break
            message = await websocket.receive()
            if message.get('type') == 'websocket.disconnect':
                break
            if message.get('bytes') is not None:
                chunk = message['bytes']
                if not chunk:
                    continue
                auto_commit, auto_finalize = await append_audio_and_decide(session, chunk)
                if auto_finalize:
                    await _send_json(websocket, await transcribe_session(session, finalize=True))
                    continue
                if auto_commit:
                    await _send_json(websocket, await transcribe_session(session, finalize=False))
                continue
            if message.get('text') is not None:
                payload = json.loads(message['text'])
                should_close = await _handle_realtime_command(websocket, session, payload)
                if should_close:
                    break
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await _send_json(websocket, {'type': 'error', 'session_id': session.session_id, 'detail': str(exc)})
        except Exception:
            pass
    finally:
        if session.connection_nonce != current_nonce:
            return
        if should_close:
            await session_manager.remove(session.session_id)
            try:
                await websocket.close()
            except Exception:
                pass
        else:
            await session_manager.release(session.session_id, keep_alive_seconds=settings.realtime_session_ttl_seconds)


@app.websocket('/v1/realtime/ws/{session_id}')
async def realtime_websocket(websocket: WebSocket, session_id: str) -> None:
    try:
        session = await session_manager.acquire(session_id, allow_takeover=settings.realtime_takeover_enabled)
    except RuntimeError as exc:
        await websocket.close(code=4409, reason=str(exc))
        return
    if session is None:
        await websocket.close(code=4404, reason='Session not found')
        return
    await _run_realtime_websocket(websocket, session)


@app.websocket('/v1/realtime/ws')
async def realtime_websocket_auto(websocket: WebSocket) -> None:
    client_id = websocket.query_params.get('client_id') or 'default'
    session = await session_manager.get_or_create_for_client(client_id)
    session = await session_manager.acquire(session.session_id, allow_takeover=True)
    if session is None:
        await websocket.close(code=4404, reason='Session not found')
        return
    await _run_realtime_websocket(websocket, session)


@app.post('/v1/transcriptions')
async def transcribe(
    file: UploadFile = File(...),
    language: str | None = Form(default=None),
    prompt: str | None = Form(default=None),
    context: str | None = Form(default=None),
    return_time_stamps: bool | None = Form(default=None),
) -> dict[str, Any]:
    suffix = Path(file.filename or 'audio.wav').suffix or '.wav'
    include_timestamps = settings.return_timestamps if return_time_stamps is None else return_time_stamps

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            shutil.copyfileobj(file.file, tmp)
            temp_path = tmp.name

        return transcribe_file(
            temp_path,
            language=language,
            context=context if context is not None else (prompt or ''),
            return_time_stamps=include_timestamps,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        try:
            file.file.close()
        finally:
            if 'temp_path' in locals():
                Path(temp_path).unlink(missing_ok=True)
