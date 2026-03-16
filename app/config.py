from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file='.env',
        env_file_encoding='utf-8',
        case_sensitive=False,
        extra='ignore',
    )

    host: str = Field(default='0.0.0.0', alias='ASR_HOST')
    port: int = Field(default=8000, alias='ASR_PORT')

    model_name: str = Field(default='Qwen/Qwen3-ASR-0.6B', alias='ASR_MODEL_NAME')
    model_path: str | None = Field(default=None, alias='ASR_MODEL_PATH')
    device: str = Field(default='cuda:0', alias='ASR_DEVICE')
    dtype: str = Field(default='bfloat16', alias='ASR_DTYPE')
    max_batch_size: int = Field(default=8, alias='ASR_MAX_BATCH_SIZE')
    max_new_tokens: int = Field(default=512, alias='ASR_MAX_NEW_TOKENS')
    return_timestamps: bool = Field(default=False, alias='ASR_RETURN_TIMESTAMPS')
    forced_aligner: str | None = Field(default=None, alias='ASR_FORCED_ALIGNER')
    local_files_only: bool = Field(default=False, alias='ASR_LOCAL_FILES_ONLY')
    preload_model: bool = Field(default=True, alias='ASR_PRELOAD_MODEL')

    realtime_default_sample_rate: int = Field(default=16000, alias='ASR_REALTIME_SAMPLE_RATE')
    realtime_default_language: str | None = Field(default=None, alias='ASR_REALTIME_LANGUAGE')
    realtime_commit_interval_ms: int = Field(default=1000, alias='ASR_REALTIME_COMMIT_INTERVAL_MS')
    realtime_max_buffer_seconds: int = Field(default=120, alias='ASR_REALTIME_MAX_BUFFER_SECONDS')
    realtime_partial_window_seconds: int = Field(default=20, alias='ASR_REALTIME_PARTIAL_WINDOW_SECONDS')
    realtime_context_seconds: int = Field(default=2, alias='ASR_REALTIME_CONTEXT_SECONDS')
    realtime_min_segment_ms: int = Field(default=1200, alias='ASR_REALTIME_MIN_SEGMENT_MS')
    realtime_silence_finalize_ms: int = Field(default=1400, alias='ASR_REALTIME_SILENCE_FINALIZE_MS')
    realtime_vad_enabled: bool = Field(default=True, alias='ASR_REALTIME_VAD_ENABLED')
    realtime_vad_energy_threshold: int = Field(default=700, alias='ASR_REALTIME_VAD_ENERGY_THRESHOLD')
    realtime_vad_hangover_ms: int = Field(default=300, alias='ASR_REALTIME_VAD_HANGOVER_MS')
    realtime_session_ttl_seconds: int = Field(default=90, alias='ASR_REALTIME_SESSION_TTL_SECONDS')
    realtime_takeover_enabled: bool = Field(default=True, alias='ASR_REALTIME_TAKEOVER_ENABLED')

    hf_home: str | None = Field(default=None, alias='HF_HOME')
    modelscope_cache: str | None = Field(default=None, alias='MODELSCOPE_CACHE')


settings = Settings()
