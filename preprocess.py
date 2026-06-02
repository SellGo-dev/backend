"""
팀원 3 TikTok 크롤 JSON → 내부 표준 형식(NormalizedTrend) + 분석용 Feature 추출.

향후 Z-Score 대신 고도화된 점수 모델을 쓸 때는 extract_trend_features() 출력만 바꾸면 됨.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

PreprocessSource = Literal["team3_raw", "legacy"]


class NormalizedTrend(BaseModel):
    """파이프라인 내부 표준 형식."""

    post_id: str
    text: str
    likes: int = Field(ge=0)
    comments: int = Field(ge=0)
    shares: int = Field(ge=0)
    views: int = Field(gt=0)
    collect_count: int = Field(ge=0, default=0)
    is_ad: bool = False
    created_at: str | None = None
    search_hashtag: str | None = None
    hashtag_names: list[str] = Field(default_factory=list)
    author_fans: int | None = None
    web_video_url: str | None = None
    text_language: str | None = None


class TrendFeatures(BaseModel):
    """점수화/ML용 feature 벡터 (알고리즘 교체 시 이 레이어만 활용)."""

    engagement_rate: float
    log_er: float
    collect_count: int
    collect_rate: float
    comment_ratio: float
    hashtag_count: int
    search_hashtag: str | None = None
    author_fans: int | None = None
    is_ad: bool = False
    created_at: str | None = None
  # velocity 등은 createTimeISO 기반으로 추후 계산
    velocity_24h: float | None = None


class TrendDisplayMeta(BaseModel):
    """프론트 표시용 (팀원 3 코멘트 기준)."""

    id: str
    text: str
    hashtags: list[str]
    web_video_url: str | None = None


class PreprocessResult(BaseModel):
    normalized: NormalizedTrend
    features: TrendFeatures
    display: TrendDisplayMeta
    source: PreprocessSource


class PreprocessError(ValueError):
    """전처리 실패 (필드 누락, 광고 필터 등)."""


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _first_str(raw: dict[str, Any], keys: list[str]) -> str | None:
    for key in keys:
        val = raw.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _first_int(raw: dict[str, Any], keys: list[str], default: int = 0) -> int:
    for key in keys:
        if key in raw and raw[key] is not None:
            return _safe_int(raw[key], default)
    return default


def _extract_hashtag_names(raw: dict[str, Any]) -> list[str]:
    tags = raw.get("hashtags") or []
    names: list[str] = []
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, dict):
                name = tag.get("name")
                if name:
                    names.append(str(name).strip())
            elif tag:
                names.append(str(tag).strip().lstrip("#"))
    return names


def _extract_search_hashtag(raw: dict[str, Any]) -> str | None:
    sh = raw.get("searchHashtag")
    if isinstance(sh, dict):
        name = sh.get("name")
        if name:
            return str(name).strip()
    return _first_str(raw, ["search_hashtag", "searchHashtagName"])


def _extract_author_fans(raw: dict[str, Any]) -> int | None:
    author = raw.get("authorMeta")
    if isinstance(author, dict) and author.get("fans") is not None:
        return _safe_int(author["fans"], 0)
    return None


def is_team3_format(raw: dict[str, Any]) -> bool:
    return "diggCount" in raw or ("playCount" in raw and "id" in raw)


def is_legacy_format(raw: dict[str, Any]) -> bool:
    return "post_id" in raw and "likes" in raw


def normalize_team3_raw(raw: dict[str, Any]) -> NormalizedTrend:
    post_id = _first_str(raw, ["id", "post_id"])
    if not post_id:
        raise PreprocessError("팀원3 JSON에 'id' 필드가 없습니다.")

    text = _first_str(raw, ["text", "desc", "description"]) or ""
    likes = _first_int(raw, ["diggCount", "digg_count", "likes", "like_count"])
    comments = _first_int(raw, ["commentCount", "comment_count", "comments"])
    shares = _first_int(raw, ["shareCount", "share_count", "shares"])
    views = _first_int(raw, ["playCount", "play_count", "views", "view_count"], default=0)
    if views <= 0:
        raise PreprocessError(f"post_id={post_id}: playCount(조회수)가 0 이하라 ER 계산 불가")

    collect_count = _first_int(raw, ["collectCount", "collect_count"], default=0)
    is_ad = bool(raw.get("isAd") or raw.get("is_ad") or raw.get("isSponsored"))

    return NormalizedTrend(
        post_id=post_id,
        text=text,
        likes=likes,
        comments=comments,
        shares=shares,
        views=views,
        collect_count=collect_count,
        is_ad=is_ad,
        created_at=_first_str(raw, ["createTimeISO", "create_time_iso", "created_at"]),
        search_hashtag=_extract_search_hashtag(raw),
        hashtag_names=_extract_hashtag_names(raw),
        author_fans=_extract_author_fans(raw),
        web_video_url=_first_str(raw, ["webVideoUrl", "web_video_url", "videoUrl"]),
        text_language=_first_str(raw, ["textLanguage", "text_language"]),
    )


def normalize_legacy_raw(raw: dict[str, Any]) -> NormalizedTrend:
    post_id = _first_str(raw, ["post_id", "id"])
    if not post_id:
        raise PreprocessError("legacy JSON에 'post_id' 또는 'id'가 없습니다.")

    views = _first_int(raw, ["views", "playCount", "play_count"], default=0)
    if views <= 0:
        raise PreprocessError(f"post_id={post_id}: views가 0 이하입니다.")

    return NormalizedTrend(
        post_id=post_id,
        text=_first_str(raw, ["text", "desc"]) or "",
        likes=_first_int(raw, ["likes", "diggCount"]),
        comments=_first_int(raw, ["comments", "commentCount"]),
        shares=_first_int(raw, ["shares", "shareCount"]),
        views=views,
        collect_count=_first_int(raw, ["collect_count", "collectCount"]),
        is_ad=bool(raw.get("is_ad") or raw.get("isAd")),
        created_at=_first_str(raw, ["created_at", "createTimeISO"]),
        search_hashtag=_extract_search_hashtag(raw),
        hashtag_names=_extract_hashtag_names(raw) or _parse_hashtags_from_text(raw.get("text", "")),
        author_fans=_extract_author_fans(raw),
        web_video_url=_first_str(raw, ["web_video_url", "webVideoUrl"]),
    )


def _parse_hashtags_from_text(text: str) -> list[str]:
    return [t.lstrip("#") for t in re.findall(r"#\w+", text or "")]


def extract_trend_features(trend: NormalizedTrend) -> TrendFeatures:
    er = (trend.likes + trend.comments + trend.shares) / trend.views
    log_er = math.log(er + 0.0001)
    engagement_total = trend.likes + trend.comments + trend.shares
    comment_ratio = (trend.comments / engagement_total) if engagement_total > 0 else 0.0
    collect_rate = trend.collect_count / trend.views

    return TrendFeatures(
        engagement_rate=round(er, 6),
        log_er=round(log_er, 6),
        collect_count=trend.collect_count,
        collect_rate=round(collect_rate, 6),
        comment_ratio=round(comment_ratio, 6),
        hashtag_count=len(trend.hashtag_names),
        search_hashtag=trend.search_hashtag,
        author_fans=trend.author_fans,
        is_ad=trend.is_ad,
        created_at=trend.created_at,
        velocity_24h=None,
    )


def to_display_meta(trend: NormalizedTrend) -> TrendDisplayMeta:
    return TrendDisplayMeta(
        id=trend.post_id,
        text=trend.text,
        hashtags=trend.hashtag_names,
        web_video_url=trend.web_video_url,
    )


def preprocess_payload(
    raw: dict[str, Any],
    *,
    skip_ads: bool = False,
) -> PreprocessResult:
    """
    팀원3 크롤 JSON 또는 legacy TrendData 형식을 자동 판별해 정규화.
    skip_ads=True 이면 isAd 영상은 422 대신 PreprocessError 발생.
    """
    if is_team3_format(raw):
        normalized = normalize_team3_raw(raw)
        source: PreprocessSource = "team3_raw"
    elif is_legacy_format(raw):
        normalized = normalize_legacy_raw(raw)
        source = "legacy"
    else:
        raise PreprocessError(
            "지원하지 않는 JSON 형식입니다. 팀원3(id+diggCount+playCount) 또는 legacy(post_id+likes) 필요"
        )

    if skip_ads and normalized.is_ad:
        raise PreprocessError(f"post_id={normalized.post_id}: 광고 영상(isAd=true)은 skip_ads 설정으로 제외됨")

    features = extract_trend_features(normalized)
    display = to_display_meta(normalized)

    return PreprocessResult(
        normalized=normalized,
        features=features,
        display=display,
        source=source,
    )
