from __future__ import annotations

import os
import tempfile
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any

import torch
from qwen_asr import Qwen3ASRModel

from app.config import settings


def _resolve_dtype(dtype_name: str) -> torch.dtype:
    mapping = {
        'float16': torch.float16,
        'fp16': torch.float16,
        'bfloat16': torch.bfloat16,
        'bf16': torch.bfloat16,
        'float32': torch.float32,
        'fp32': torch.float32,
    }
    normalized = dtype_name.strip().lower()
    if normalized not in mapping:
        raise ValueError(f'Unsupported ASR_DTYPE: {dtype_name}')
    return mapping[normalized]


def _model_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        'dtype': _resolve_dtype(settings.dtype),
        'device_map': settings.device,
        'max_inference_batch_size': settings.max_batch_size,
        'max_new_tokens': settings.max_new_tokens,
        'local_files_only': settings.local_files_only,
    }
    if settings.forced_aligner:
        kwargs['forced_aligner'] = settings.forced_aligner
        kwargs['forced_aligner_kwargs'] = {
            'dtype': _resolve_dtype(settings.dtype),
            'device_map': settings.device,
            'local_files_only': settings.local_files_only,
        }
    return kwargs


def prepare_runtime_env() -> None:
    if settings.hf_home:
        os.environ.setdefault('HF_HOME', settings.hf_home)
    if settings.modelscope_cache:
        os.environ.setdefault('MODELSCOPE_CACHE', settings.modelscope_cache)


def _cached_snapshot_path(repo_id: str) -> str | None:
    repo_dir = 'models--' + repo_id.replace('/', '--')
    candidates = [
        Path.cwd() / 'cache' / repo_dir / 'snapshots',
        Path(settings.hf_home) / 'hub' / repo_dir / 'snapshots' if settings.hf_home else None,
        Path(settings.hf_home) / repo_dir / 'snapshots' if settings.hf_home else None,
    ]
    for base in candidates:
        if base is None or not base.exists():
            continue
        snapshots = sorted(item for item in base.iterdir() if item.is_dir())
        if snapshots:
            return str(snapshots[-1])
    return None


def resolve_model_source() -> tuple[str, bool]:
    if settings.model_path and Path(settings.model_path).exists():
        return settings.model_path, True
    if Path(settings.model_name).exists():
        return settings.model_name, True
    cached_snapshot = _cached_snapshot_path(settings.model_name)
    if cached_snapshot:
        return cached_snapshot, True
    return settings.model_name, settings.local_files_only


@lru_cache(maxsize=1)
def get_model() -> Qwen3ASRModel:
    prepare_runtime_env()
    model_source, local_only = resolve_model_source()
    kwargs = _model_kwargs()
    kwargs['local_files_only'] = local_only
    if local_only:
        os.environ.setdefault('HF_HUB_OFFLINE', '1')
        os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
    return Qwen3ASRModel.from_pretrained(model_source, **kwargs)


def serialize_result(result: Any, include_timestamps: bool) -> dict[str, Any]:
    payload = {
        'language': getattr(result, 'language', None),
        'text': getattr(result, 'text', None),
    }
    if include_timestamps:
        payload['time_stamps'] = [
            serialize_timestamp(item) for item in (getattr(result, 'time_stamps', None) or [])
        ]
    return payload


def serialize_timestamp(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    if hasattr(item, 'model_dump'):
        return item.model_dump()
    if hasattr(item, 'dict'):
        return item.dict()
    return {'value': str(item)}


def transcribe_file(
    file_path: str,
    *,
    language: str | None,
    context: str,
    return_time_stamps: bool,
) -> dict[str, Any]:
    model = get_model()
    result = model.transcribe(
        audio=file_path,
        language=language,
        return_time_stamps=return_time_stamps,
        context=context,
    )[0]
    return serialize_result(result, return_time_stamps)


def transcribe_pcm_bytes(
    *,
    audio_bytes: bytes,
    sample_rate: int,
    channels: int,
    sample_width: int,
    language: str | None,
    context: str,
    return_time_stamps: bool,
) -> dict[str, Any]:
    with tempfile.NamedTemporaryFile(delete=False, suffix='.wav') as tmp:
        temp_path = tmp.name
    try:
        with wave.open(temp_path, 'wb') as wav_file:
            wav_file.setnchannels(channels)
            wav_file.setsampwidth(sample_width)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(audio_bytes)
        return transcribe_file(
            temp_path,
            language=language,
            context=context,
            return_time_stamps=return_time_stamps,
        )
    finally:
        Path(temp_path).unlink(missing_ok=True)
