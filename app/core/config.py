from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URL: str
    JWT_SECRET_KEY: str
    JWT_ISSUER: str = "groupsapp"
    JWT_TTL_SECONDS: int = 3600
    ATTACHMENT_STORAGE_PATH: str = "./data/attachments"
    MAX_UPLOAD_BYTES: int = 52428800

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True)


settings = Settings()
