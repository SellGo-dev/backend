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
    """`.env` 에 넣을 값 — NAVER 2개 + GEMINI 1개."""

    naver_client_id: str | None
    naver_client_secret: str | None
    gemini_api_key: str | None

    def __init__(self) -> None:
        self.naver_client_id = _clean(os.getenv("NAVER_CLIENT_ID"))
        self.naver_client_secret = _clean(os.getenv("NAVER_CLIENT_SECRET"))
        self.gemini_api_key = _clean(os.getenv("GEMINI_API_KEY"))

    @property
    def naver_configured(self) -> bool:
        return bool(self.naver_client_id and self.naver_client_secret)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None
