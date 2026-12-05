from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    data_dir: Path = Path('data')
    frontend_dir: Path = Path('frontend/dist')
    openai_api_key: str = ''
    openai_model: str = 'gpt-4.1-mini'
    allowed_origins: str = 'http://localhost:5173,http://127.0.0.1:5173'
    app_token: str = ''
    whoop_client_id: str = ''
    whoop_client_secret: str = ''
    whoop_redirect_uri: str = ''
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')


settings = Settings()
