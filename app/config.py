from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    app_name: str = 'ELD Shift Hub'
    environment: str = 'development'
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'eld_shift_hub.db'}"

    telegram_bot_token: str = ''
    shared_work_chat_id: int | None = None

    openai_api_key: str = ''
    openai_model: str = 'gpt-5.6-luna'
    openai_transcription_model: str = 'gpt-4o-mini-transcribe'

    admin_username: str = 'admin'
    admin_password: str = 'change-me-now'

    uploads_dir: Path = BASE_DIR / 'data' / 'uploads'
    timezone: str = 'America/Chicago'

    @field_validator('telegram_bot_token', 'openai_api_key', 'admin_username', 'admin_password', mode='before')
    @classmethod
    def _strip_whitespace(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @property
    def ai_enabled(self) -> bool:
        return bool(self.openai_api_key)


settings = Settings()
settings.uploads_dir.mkdir(parents=True, exist_ok=True)
