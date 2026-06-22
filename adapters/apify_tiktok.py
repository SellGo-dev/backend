"""Apify TikTok Scraper output을 내부 TikTok raw 형식으로 변환."""

from __future__ import annotations

import re
from typing import Any


_VIDEO_ID_RE = re.compile(r"/video/(\d+)")
_HASHTAG_RE = re.compile(r"#([^\s#]+)")


def normalize_apify_tiktok_post(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Apify의 납작한 key 형태를 preprocess_payload()가 이해하는 형태로 변환.

    예: "authorMeta.name" -> {"authorMeta": {"name": ...}}
    """
    text = str(raw.get("text") or raw.get("desc") or "")
    web_video_url = _first_str(raw, ["webVideoUrl", "web_video_url", "videoUrl"])
    post_id = _first_str(raw, ["id", "post_id"]) or _extract_video_id(web_video_url)

    normalized: dict[str, Any] = {
        "id": post_id,
        "text": text,
        "diggCount": _first_int(raw, ["diggCount", "likes", "like_count"]),
        "shareCount": _first_int(raw, ["shareCount", "shares"]),
        "playCount": _first_int(raw, ["playCount", "views", "view_count"]),
        "commentCount": _first_int(raw, ["commentCount", "comments"]),
        "collectCount": _first_int(raw, ["collectCount", "collect_count"]),
        "createTimeISO": _first_str(raw, ["createTimeISO", "created_at", "create_time_iso"]),
        "webVideoUrl": web_video_url,
        "isAd": _detect_ad(raw, text),
        "hashtags": _extract_hashtags(raw, text),
        "authorMeta": {
            "name": raw.get("authorMeta.name") or _nested_get(raw, "authorMeta", "name"),
            "avatar": raw.get("authorMeta.avatar") or _nested_get(raw, "authorMeta", "avatar"),
            "fans": raw.get("authorMeta.fans") or _nested_get(raw, "authorMeta", "fans"),
        },
        "musicMeta": {
            "musicName": raw.get("musicMeta.musicName") or _nested_get(raw, "musicMeta", "musicName"),
            "musicAuthor": raw.get("musicMeta.musicAuthor") or _nested_get(raw, "musicMeta", "musicAuthor"),
            "musicOriginal": raw.get("musicMeta.musicOriginal") or _nested_get(raw, "musicMeta", "musicOriginal"),
        },
    }

    return {key: value for key, value in normalized.items() if value is not None}


def _extract_video_id(url: str | None) -> str | None:
    if not url:
        return None
    match = _VIDEO_ID_RE.search(url)
    return match.group(1) if match else None


def _extract_hashtags(raw: dict[str, Any], text: str) -> list[str]:
    tags = raw.get("hashtags") or []
    if isinstance(tags, list) and tags:
        result: list[str] = []
        for tag in tags:
            if isinstance(tag, dict) and tag.get("name"):
                result.append(str(tag["name"]).strip().lstrip("#"))
            elif tag:
                result.append(str(tag).strip().lstrip("#"))
        return [tag for tag in result if tag]

    return [match.strip().lstrip("#") for match in _HASHTAG_RE.findall(text or "")]


def _detect_ad(raw: dict[str, Any], text: str) -> bool:
    if raw.get("isAd") or raw.get("is_ad") or raw.get("isSponsored"):
        return True
    lowered = (text or "").lower()
    return any(marker in lowered for marker in ["#ad", " hoptac", "hợptác", "hợp tác", "paid partnership"])


def _first_str(raw: dict[str, Any], keys: list[str]) -> str | None:
    for key in keys:
        value = raw.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _first_int(raw: dict[str, Any], keys: list[str], default: int = 0) -> int:
    for key in keys:
        value = raw.get(key)
        if value is not None:
            try:
                return int(float(value))
            except (TypeError, ValueError):
                return default
    return default


def _nested_get(raw: dict[str, Any], parent: str, child: str) -> Any:
    value = raw.get(parent)
    if isinstance(value, dict):
        return value.get(child)
    return None
