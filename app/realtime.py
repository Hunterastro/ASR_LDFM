from __future__ import annotations

import asyncio
import audioop
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.service import transcribe_pcm_bytes


@dataclass(slots=True)
class RealtimeSession:
    session_id: str
    sample_rate: int = settings.realtime_default_sample_rate
    language: str | None = settings.realtime_default_language
    context: str = ''
    return_time_stamps: bool = False
    audio_format: str = 'pcm_s16le'
    channels: int = 1
    sample_width: int = 2
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    committed_bytes: int = 0
    last_partial_text: str = ''
    stable_partial_text: str = ''
    final_text: str = ''
    last_voice_at_ms: int = 0
    trailing_silence_ms: int = 0
    segment_start_byte: int = 0
    total_bytes_received: int = 0
    finalized_segments: list[str] = field(default_factory=list)
    audio_bytes: bytearray = field(default_factory=bytearray)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    is_connected: bool = False
    disconnected_at: float | None = None
    connection_nonce: int = 0
    client_id: str | None = None

    def append_audio(self, chunk: bytes) -> None:
        self.audio_bytes.extend(chunk)
        self.total_bytes_received += len(chunk)
        self.updated_at = time.time()

    def reset(self) -> None:
        self.audio_bytes.clear()
        self.committed_bytes = 0
        self.last_partial_text = ''
        self.stable_partial_text = ''
        self.final_text = ''
        self.last_voice_at_ms = 0
        self.trailing_silence_ms = 0
        self.segment_start_byte = 0
        self.total_bytes_received = 0
        self.finalized_segments.clear()
        self.updated_at = time.time()

    def audio_duration_ms(self) -> int:
        bytes_per_second = self.bytes_per_second()
        if bytes_per_second <= 0:
            return 0
        return int(len(self.audio_bytes) * 1000 / bytes_per_second)

    def bytes_per_second(self) -> int:
        return self.sample_rate * self.channels * self.sample_width

    def bytes_for_ms(self, duration_ms: int) -> int:
        bytes_per_second = self.bytes_per_second()
        if bytes_per_second <= 0:
            return 0
        return int(bytes_per_second * duration_ms / 1000)

    def uncommitted_ms(self) -> int:
        if self.bytes_per_second() <= 0:
            return 0
        return int((len(self.audio_bytes) - self.committed_bytes) * 1000 / self.bytes_per_second())

    def segment_audio_bytes(self, finalize: bool) -> bytes:
        if not self.audio_bytes:
            return b''
        if finalize:
            start = max(0, self.segment_start_byte - self.bytes_for_ms(settings.realtime_context_seconds * 1000))
            return bytes(self.audio_bytes[start:])

        window_bytes = settings.realtime_partial_window_seconds * self.bytes_per_second()
        start = max(self.segment_start_byte, len(self.audio_bytes) - window_bytes)
        context_bytes = self.bytes_for_ms(settings.realtime_context_seconds * 1000)
        start = max(0, start - context_bytes)
        return bytes(self.audio_bytes[start:])

    def compose_text(self, incremental_text: str) -> str:
        prefix = ' '.join(part for part in self.finalized_segments if part).strip()
        if prefix and incremental_text:
            return f'{prefix} {incremental_text}'.strip()
        return prefix or incremental_text

    def trim_buffer(self) -> None:
        max_bytes = settings.realtime_max_buffer_seconds * self.bytes_per_second()
        keep_from = max(0, self.segment_start_byte - self.bytes_for_ms(settings.realtime_context_seconds * 1000))
        if len(self.audio_bytes) <= max_bytes and keep_from <= 0:
            return
        trim_to = max(0, len(self.audio_bytes) - max_bytes)
        trim_to = min(trim_to, keep_from)
        if trim_to <= 0:
            return
        self.audio_bytes = self.audio_bytes[trim_to:]
        self.segment_start_byte = max(0, self.segment_start_byte - trim_to)
        self.committed_bytes = max(0, self.committed_bytes - trim_to)


def _longest_common_prefix(left: str, right: str) -> str:
    size = min(len(left), len(right))
    idx = 0
    while idx < size and left[idx] == right[idx]:
        idx += 1
    return left[:idx].rstrip()


def _pcm_chunk_energy(chunk: bytes, sample_width: int) -> int:
    if not chunk:
        return 0
    try:
        return int(audioop.rms(chunk, sample_width))
    except audioop.error:
        return 0


def _update_vad_state(session: RealtimeSession, chunk: bytes) -> None:
    if not settings.realtime_vad_enabled:
        session.trailing_silence_ms = 0
        session.last_voice_at_ms = session.audio_duration_ms()
        return

    chunk_ms = int(len(chunk) * 1000 / session.bytes_per_second()) if session.bytes_per_second() else 0
    if chunk_ms <= 0:
        return
    energy = _pcm_chunk_energy(chunk, session.sample_width)
    if energy >= settings.realtime_vad_energy_threshold:
        session.last_voice_at_ms = session.audio_duration_ms()
        session.trailing_silence_ms = 0
    else:
        session.trailing_silence_ms += chunk_ms
        if session.trailing_silence_ms < settings.realtime_vad_hangover_ms:
            session.last_voice_at_ms = session.audio_duration_ms()


def _should_auto_finalize(session: RealtimeSession) -> bool:
    if not settings.realtime_vad_enabled:
        return False
    segment_ms = max(0, session.audio_duration_ms() - int(session.segment_start_byte * 1000 / session.bytes_per_second()))
    if session.last_voice_at_ms <= 0:
        return False
    if segment_ms < settings.realtime_min_segment_ms:
        return False
    return session.trailing_silence_ms >= settings.realtime_silence_finalize_ms


class RealtimeSessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, RealtimeSession] = {}
        self._client_sessions: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._cleanup_tasks: dict[str, asyncio.Task[None]] = {}

    async def create(self, client_id: str | None = None) -> RealtimeSession:
        session = RealtimeSession(session_id=uuid.uuid4().hex, client_id=client_id)
        async with self._lock:
            self._sessions[session.session_id] = session
            if client_id:
                self._client_sessions[client_id] = session.session_id
        return session

    async def get_or_create_for_client(self, client_id: str) -> RealtimeSession:
        async with self._lock:
            session_id = self._client_sessions.get(client_id)
            if session_id:
                session = self._sessions.get(session_id)
                if session is not None:
                    return session
            session = RealtimeSession(session_id=uuid.uuid4().hex, client_id=client_id)
            self._sessions[session.session_id] = session
            self._client_sessions[client_id] = session.session_id
            return session

    async def get(self, session_id: str) -> RealtimeSession | None:
        async with self._lock:
            return self._sessions.get(session_id)

    async def remove(self, session_id: str) -> None:
        async with self._lock:
            cleanup_task = self._cleanup_tasks.pop(session_id, None)
            session = self._sessions.pop(session_id, None)
            if session is not None and session.client_id:
                if self._client_sessions.get(session.client_id) == session_id:
                    self._client_sessions.pop(session.client_id, None)
        if cleanup_task is not None:
            cleanup_task.cancel()

    async def acquire(self, session_id: str, *, allow_takeover: bool) -> RealtimeSession | None:
        async with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if session.is_connected and not allow_takeover:
                raise RuntimeError('Session is already connected')
            cleanup_task = self._cleanup_tasks.pop(session_id, None)
            if cleanup_task is not None:
                cleanup_task.cancel()
            session.is_connected = True
            session.disconnected_at = None
            session.connection_nonce += 1
            session.updated_at = time.time()
            return session

    async def release(self, session_id: str, keep_alive_seconds: int) -> None:
        async with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return
            session.is_connected = False
            session.disconnected_at = time.time()
            existing_task = self._cleanup_tasks.pop(session_id, None)
            if existing_task is not None:
                existing_task.cancel()
            if keep_alive_seconds <= 0:
                if session.client_id and self._client_sessions.get(session.client_id) == session_id:
                    self._client_sessions.pop(session.client_id, None)
                self._sessions.pop(session_id, None)
                return
            self._cleanup_tasks[session_id] = asyncio.create_task(self._delayed_remove(session_id, keep_alive_seconds))

    async def _delayed_remove(self, session_id: str, keep_alive_seconds: int) -> None:
        try:
            await asyncio.sleep(keep_alive_seconds)
            async with self._lock:
                session = self._sessions.get(session_id)
                if session is None or session.is_connected:
                    return
                if session.client_id and self._client_sessions.get(session.client_id) == session_id:
                    self._client_sessions.pop(session.client_id, None)
                self._sessions.pop(session_id, None)
                self._cleanup_tasks.pop(session_id, None)
        except asyncio.CancelledError:
            return


async def transcribe_session(session: RealtimeSession, finalize: bool) -> dict[str, Any]:
    async with session.lock:
        if not session.audio_bytes:
            return {
                'type': 'final' if finalize else 'partial',
                'session_id': session.session_id,
                'text': '',
                'language': session.language,
                'audio_duration_ms': 0,
                'is_final': finalize,
            }

        segment_audio = session.segment_audio_bytes(finalize=finalize)
        result = await asyncio.to_thread(
            transcribe_pcm_bytes,
            audio_bytes=segment_audio,
            sample_rate=session.sample_rate,
            channels=session.channels,
            sample_width=session.sample_width,
            language=session.language,
            context=session.context,
            return_time_stamps=session.return_time_stamps,
        )
        incremental_text = (result.get('text') or '').strip()
        session.committed_bytes = len(session.audio_bytes)
        session.updated_at = time.time()

        if finalize:
            if incremental_text:
                session.finalized_segments.append(incremental_text)
            session.final_text = ' '.join(session.finalized_segments).strip()
            session.last_partial_text = ''
            session.stable_partial_text = ''
            session.segment_start_byte = len(session.audio_bytes)
            session.trailing_silence_ms = 0
            session.last_voice_at_ms = 0
            session.trim_buffer()
        else:
            stable_prefix = _longest_common_prefix(session.last_partial_text, incremental_text)
            if len(stable_prefix) >= len(session.stable_partial_text):
                session.stable_partial_text = stable_prefix
            session.last_partial_text = incremental_text

        text = session.final_text if finalize else session.compose_text(incremental_text)
        payload: dict[str, Any] = {
            'type': 'final' if finalize else 'partial',
            'session_id': session.session_id,
            'text': text,
            'language': result.get('language'),
            'audio_duration_ms': session.audio_duration_ms(),
            'is_final': finalize,
            'final_text': session.final_text,
            'stable_partial_text': session.compose_text(session.stable_partial_text),
            'unstable_partial_text': '' if finalize else incremental_text[len(session.stable_partial_text):].lstrip(),
            'vad': {
                'enabled': settings.realtime_vad_enabled,
                'trailing_silence_ms': session.trailing_silence_ms,
            },
        }
        if session.return_time_stamps:
            payload['time_stamps'] = result.get('time_stamps', [])
        return payload


async def append_audio_and_decide(session: RealtimeSession, chunk: bytes) -> tuple[bool, bool]:
    async with session.lock:
        session.append_audio(chunk)
        _update_vad_state(session, chunk)
        session.trim_buffer()
        should_commit = session.uncommitted_ms() >= settings.realtime_commit_interval_ms
        should_finalize = _should_auto_finalize(session)
        return should_commit, should_finalize
