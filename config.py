"""API 키 등 환경 변수 로드 (.env 파일)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# 프로젝트 루트의 .env 를 읽음 (실행 위치와 무관하게 동일 경로)
_ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(_ENV_PATH)


@lru_cache
def get_settings() -> "Settings":
    return Settings()


class Settings:
    """`.env` 에 넣을 외부 서비스 설정."""

    naver_client_id: str | None
    naver_client_secret: str | None
    gemini_api_key: str | None
    openai_api_key: str | None
    openai_trend_model: str
    openai_reasoning_effort: str
    apify_api_token: str | None
    apify_tiktok_actor_id: str
    aws_region: str
    dynamodb_trend_table: str | None

    def __init__(self) -> None:
        self.naver_client_id = _clean(os.getenv("NAVER_CLIENT_ID"))
        self.naver_client_secret = _clean(os.getenv("NAVER_CLIENT_SECRET"))
        self.gemini_api_key = _clean(os.getenv("GEMINI_API_KEY"))
        self.openai_api_key = _clean(os.getenv("OPENAI_API_KEY"))
        self.openai_trend_model = _clean(os.getenv("OPENAI_TREND_MODEL")) or "gpt-5.5"
        self.openai_reasoning_effort = _clean(os.getenv("OPENAI_REASONING_EFFORT")) or "high"
        self.apify_api_token = _clean(os.getenv("APIFY_API_TOKEN"))
        self.apify_tiktok_actor_id = _clean(os.getenv("APIFY_TIKTOK_ACTOR_ID")) or "clockworks/tiktok-scraper"
        self.aws_region = _clean(os.getenv("AWS_REGION")) or "ap-northeast-2"
        self.dynamodb_trend_table = _clean(os.getenv("DYNAMODB_TREND_TABLE"))

    @property
    def naver_configured(self) -> bool:
        return bool(self.naver_client_id and self.naver_client_secret)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def apify_configured(self) -> bool:
        return bool(self.apify_api_token)

    @property
    def dynamodb_configured(self) -> bool:
        return bool(self.dynamodb_trend_table)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None
