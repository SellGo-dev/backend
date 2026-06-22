"""Apify TikTok Scraper 호출 클라이언트."""

from __future__ import annotations

from typing import Any

from config import get_settings


DEFAULT_TIKTOK_HASHTAGS = [
    "myphamhanquoc",
    "goclamdep",
    "kbeauty",
]


class ApifyConfigurationError(RuntimeError):
    """Apify 설정이 없을 때 발생."""


def collect_tiktok_posts(
    *,
    hashtags: list[str] | None = None,
    results_per_page: int = 5,
    proxy_country_code: str = "VN",
) -> list[dict[str, Any]]:
    """
    Apify TikTok Scraper Actor를 실행하고 default dataset item 목록을 반환.

    처음에는 API Gateway timeout을 피하기 위해 results_per_page를 작게 유지한다.
    """
    settings = get_settings()
    if not settings.apify_api_token:
        raise ApifyConfigurationError("APIFY_API_TOKEN이 설정되어 있지 않습니다.")

    from apify_client import ApifyClient

    run_input = {
        "commentsPerPost": 0,
        "excludePinnedPosts": False,
        "hashtags": hashtags or DEFAULT_TIKTOK_HASHTAGS,
        "maxFollowersPerProfile": 0,
        "maxFollowingPerProfile": 0,
        "maxRepliesPerComment": 0,
        "proxyCountryCode": proxy_country_code,
        "resultsPerPage": results_per_page,
        "scrapeRelatedVideos": False,
        "shouldDownloadAvatars": False,
        "shouldDownloadCovers": False,
        "shouldDownloadMusicCovers": False,
        "shouldDownloadSlideshowImages": False,
        "shouldDownloadVideos": False,
        "topLevelCommentsPerPost": 0,
    }

    client = ApifyClient(settings.apify_api_token)
    run = client.actor(settings.apify_tiktok_actor_id).call(run_input=run_input)
    dataset_id = _read_dataset_id(run)
    if not dataset_id:
        return []

    result = client.dataset(dataset_id).list_items()
    return [dict(item) for item in getattr(result, "items", [])]


def _read_dataset_id(run: Any) -> str | None:
    if run is None:
        return None
    if isinstance(run, dict):
        return run.get("defaultDatasetId") or run.get("default_dataset_id")
    return getattr(run, "default_dataset_id", None) or getattr(run, "defaultDatasetId", None)
