from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    DATABASE_URL: str
    DB_SSL: bool = False
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    SURNAME_ENCRYPTION_KEY: str
    REDIS_URL: str
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    FRONTEND_URL: str = "https://zzk.thesis-i.com"
    # create the demo patient (yevheniiorza@gmail.com) on startup — off by default so a deleted demo
    # record does not come back and does not receive reminder e-mails
    SEED_DEMO_PATIENT: bool = False

    # S3 / Consent files
    S3_BUCKET: str = ""
    S3_REGION: str = "eu-central-1"
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()