"""
Trend-to-Cart FastAPI 백엔드

파이프라인: Raw JSON(팀원3) → 전처리 → Feature 추출 → 점수화 → 네이버 소싱 → 베트남 리스팅
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

import requests
from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from config import get_settings
from preprocess import (
    NormalizedTrend,
    PreprocessError,
    PreprocessResult,
    TrendDisplayMeta,
    TrendFeatures,
    preprocess_payload,
)
from adapters.apify_tiktok import normalize_apify_tiktok_post
from repositories.trend_signal_repository import TrendSignalRepository, TrendSignalRepositoryError
from services.apify_client import ApifyConfigurationError, collect_tiktok_posts

# ---------------------------------------------------------------------------
# FastAPI 앱
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Trend-to-Cart API",
    description="트렌드 분석 → 한국 소싱 → 베트남 리스팅 생성 파이프라인",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
        "https://sellgo-project.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# MVP Mock 데이터
# ---------------------------------------------------------------------------

KRW_TO_VND = 18.5
DEFAULT_INTERNATIONAL_SHIPPING_FEE_VND = 60_000
DEFAULT_LOCAL_HANDLING_FEE_VND = 15_000
DEFAULT_SHIPPING_FEE_VND = DEFAULT_INTERNATIONAL_SHIPPING_FEE_VND + DEFAULT_LOCAL_HANDLING_FEE_VND
DEFAULT_IMPORT_DUTY_RATE = 0.10
DEFAULT_VAT_RATE = 0.10
DEFAULT_SHOPEE_FEE_RATE = 0.15
DEFAULT_TARGET_MARGIN_RATE = 0.25
GEMINI_MODEL_NAME = "gemini-2.5-flash"
DEFAULT_PRODUCT_IMAGE_URL = "https://placehold.co/400x400?text=K-Beauty"

MVP_PRODUCTS: list[dict[str, Any]] = [
    {
        "id": "sku-001",
        "rank": 1,
        "name_en": "Glass Skin Serum",
        "name_ko": "글래스 스킨 세럼",
        "category": "skincare",
        "trend_status": "EARLY_SIGNAL",
        "growth_rate": 184.5,
        "trend_score": 92,
        "source_price_krw": 12_000,
        "image_url": "https://placehold.co/400x400?text=Serum",
        "search_keyword_ko": "광채 세럼",
        "trend_keywords": ["glass skin", "goclamdep", "myphamhan"],
        "insight": "베트남 뷰티 콘텐츠에서 맑고 촉촉한 피부 표현 수요가 강하게 보입니다.",
    },
    {
        "id": "sku-002",
        "rank": 2,
        "name_en": "Tone-up Sun Cream",
        "name_ko": "톤업 선크림",
        "category": "skincare",
        "trend_status": "PEAK",
        "growth_rate": 142.8,
        "trend_score": 88,
        "source_price_krw": 9_500,
        "image_url": "https://placehold.co/400x400?text=Sun+Cream",
        "search_keyword_ko": "톤업 선크림",
        "trend_keywords": ["tone up", "sun care", "daily makeup"],
        "insight": "고온다습한 날씨와 자연스러운 톤 보정 니즈가 같이 나타납니다.",
    },
    {
        "id": "sku-003",
        "rank": 3,
        "name_en": "Water Tint Lip",
        "name_ko": "워터 틴트 립",
        "category": "makeup",
        "trend_status": "EARLY_SIGNAL",
        "growth_rate": 121.2,
        "trend_score": 84,
        "source_price_krw": 7_800,
        "image_url": "https://placehold.co/400x400?text=Lip+Tint",
        "search_keyword_ko": "워터 립틴트",
        "trend_keywords": ["lip tint", "daily makeup", "natural look"],
        "insight": "데일리 메이크업과 자연스러운 혈색 표현 중심의 반응이 좋습니다.",
    },
    {
        "id": "sku-004",
        "rank": 4,
        "name_en": "Cica Calming Cream",
        "name_ko": "시카 진정 크림",
        "category": "skincare",
        "trend_status": "WATCH",
        "growth_rate": 96.4,
        "trend_score": 79,
        "source_price_krw": 11_500,
        "image_url": "https://placehold.co/400x400?text=Cica+Cream",
        "search_keyword_ko": "시카 진정 크림",
        "trend_keywords": ["cica", "calming", "sensitive skin"],
        "insight": "민감성 피부와 진정 케어 루틴이 반복적으로 언급됩니다.",
    },
    {
        "id": "sku-005",
        "rank": 5,
        "name_en": "Hair Essence Oil",
        "name_ko": "헤어 에센스 오일",
        "category": "hair_body",
        "trend_status": "WATCH",
        "growth_rate": 81.7,
        "trend_score": 75,
        "source_price_krw": 10_900,
        "image_url": "https://placehold.co/400x400?text=Hair+Oil",
        "search_keyword_ko": "헤어 에센스 오일",
        "trend_keywords": ["hair oil", "shine hair", "hair care"],
        "insight": "윤기 있는 헤어 루틴과 손상모 케어 콘텐츠에서 반응이 이어집니다.",
    },
]

# ---------------------------------------------------------------------------
# 응답/요청 스키마
# ---------------------------------------------------------------------------


class ZScoreResult(BaseModel):
    engagement_rate: float
    log_er: float
    z_score: float
    is_hot_trend: bool
    collect_rate: float
    scoring_method: str = "z_score_v1"


class AITrendInsight(BaseModel):
    hidden_cosmetic_trend: str
    product_category: str
    search_keyword_ko: str
    vietnamese_trend_keywords: list[str]
    evidence_signals: list[str]
    early_signal_label: str
    confidence: float
    insight_summary_ko: str
    generation_mode: str


class SourcingResult(BaseModel):
    keyword: str
    product_name: str
    lowest_price_krw: int
    link: str
    image_url: str | None = None
    source: str
    quality: dict[str, Any] | None = None


class ListingResult(BaseModel):
    title_vi: str
    description_vi: str
    hashtags: list[str]
    regulation_check_passed: bool
    generation_mode: str


class DashboardItem(BaseModel):
    id: str
    rank: int
    name_en: str
    name_ko: str
    category: str
    trend_status: str
    growth_rate: float
    trend_score: int
    image_url: str
    insight: str


class DashboardResponse(BaseModel):
    trend_capture_rate: float
    trend_capture_label: str
    market: str
    top_trends: list[DashboardItem]
    rising_skus: list[DashboardItem]


class RecommendationResponse(BaseModel):
    onboarding: dict[str, str | None]
    recommendations: list[dict[str, Any]]


class MarginResult(BaseModel):
    purchase_price_krw: int
    purchase_price_vnd: int
    shipping_fee_vnd: int
    international_shipping_fee_vnd: int
    local_handling_fee_vnd: int
    import_duty_rate: float
    import_duty_vnd: int
    vat_rate: float
    vat_vnd: int
    landed_cost_vnd: int
    shopee_fee_rate: float
    shopee_fee_vnd: int
    target_margin_rate: float
    recommended_price_vnd: int
    expected_profit_vnd: int
    expected_margin_rate: float


class ProductDetailResponse(BaseModel):
    product: dict[str, Any]
    hype_metrics: dict[str, Any]
    margin: MarginResult


class ListingGenerateRequest(BaseModel):
    product_name_ko: str = Field(..., examples=["글래스 스킨 세럼"])
    product_name_en: str | None = Field(default=None, examples=["Glass Skin Serum"])
    search_keyword_ko: str | None = Field(default=None, examples=["광채 세럼"])
    source_price_krw: int = Field(default=12_000, ge=100)
    trend_text: str | None = Field(default=None)
    trend_hashtags: list[str] = Field(default_factory=list)


class ListingGenerateResponse(BaseModel):
    listing: ListingResult
    margin: MarginResult


class ProcessTrendResponse(BaseModel):
    post_id: str
    preprocess_source: str
    features: TrendFeatures
    display: TrendDisplayMeta
    trend_analysis: ZScoreResult
    ai_insight: AITrendInsight
    sourcing: SourcingResult
    listing: ListingResult


class CollectTikTokRequest(BaseModel):
    hashtags: list[str] = Field(
        default_factory=lambda: ["myphamhanquoc", "goclamdep", "kbeauty"],
        description="Apify TikTok Scraper에 넘길 hashtag 목록",
    )
    limit: int | None = Field(default=None, ge=1, le=20, description="results_per_page의 호환 alias")
    results_per_page: int = Field(default=5, ge=1, le=20)
    proxy_country_code: str = Field(default="VN")
    skip_ads: bool = Field(default=True)
    save_to_dynamodb: bool = Field(default=True)


class CollectTikTokItemResult(BaseModel):
    post_id: str | None = None
    status: str
    error: str | None = None
    signal_id: str | None = None
    cluster_id: str | None = None
    cluster_size: int | None = None


class CollectTikTokResponse(BaseModel):
    requested: int
    collected: int
    clusters: int = 0
    processed: int
    saved: int
    failed: int
    items: list[CollectTikTokItemResult]


class LiveTrendsResponse(BaseModel):
    source: str
    count: int
    items: list[dict[str, Any]]


class TrendCard(BaseModel):
    company_name: str
    product_name: str
    image_url: str | None = None
    company_name_en: str
    product_name_en: str
    description: str
    growth_rate: float
    score: float
    source_item_id: str
    product_link: str | None = None
    trend_label: str | None = None


class TrendCardsResponse(BaseModel):
    source: str
    count: int
    cards: list[TrendCard]
    personalization: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# 모듈 1: 트렌드 분석 (Z-Score 보조 점수 + Gemini 인사이트)
# ---------------------------------------------------------------------------

POPULATION_MEAN_LOG_ER = 0.08
POPULATION_STD_LOG_ER = 0.02
Z_SCORE_HOT_THRESHOLD = 1.5


def calculate_z_score(log_er: float, mean: float = POPULATION_MEAN_LOG_ER, std: float = POPULATION_STD_LOG_ER) -> float:
    if std == 0:
        raise ValueError("표준편차는 0이 될 수 없습니다.")
    return (log_er - mean) / std


def score_trend(features: TrendFeatures) -> ZScoreResult:
    """숫자 기반 보조 지표. 최종 트렌드 해석은 AITrendInsight가 담당."""
    z = calculate_z_score(features.log_er)
    return ZScoreResult(
        engagement_rate=features.engagement_rate,
        log_er=features.log_er,
        z_score=round(z, 4),
        is_hot_trend=z >= Z_SCORE_HOT_THRESHOLD,
        collect_rate=features.collect_rate,
    )


TREND_INSIGHT_PROMPT_TEMPLATE = """You are a K-beauty trend analyst for Vietnamese social commerce.
Analyze this TikTok beauty post and extract the hidden cosmetic trend behind the raw signals.

Your job is NOT to summarize the post literally.
Infer what kind of cosmetic product or beauty need a K-beauty seller could source.

The field "search_keyword_ko" is used directly in Naver Shopping.
It MUST be a concrete purchasable Korean cosmetic product keyword, not a broad trend phrase.
Good examples: "세라마이드 장벽 크림", "저자극 수분 젤크림", "약산성 클렌징폼", "히알루론산 앰플", "진정 토너 패드", "톤업 선크림", "립 틴트".
Bad examples: "한국 화장품", "스킨케어", "인생템", "추천템", "뷰티템", "K뷰티", "데일리 스킨케어".
Do NOT suggest keywords that are likely to return samples, tester campaigns, classes, accessories, tools, pouches, cases, wristbands, chalk, holders, or non-cosmetic goods.
Prefer complete retail products suitable for resale on Shopee Vietnam.

Raw post:
- Text: {text}
- Hashtags: {hashtags}
- Search hashtag: {search_hashtag}
- Language: {text_language}
- Views: {views}
- Likes: {likes}
- Comments: {comments}
- Shares: {shares}
- Collects: {collect_count}
- Author fans: {author_fans}
- Is ad: {is_ad}
- Engagement rate: {engagement_rate}
- Collect rate: {collect_rate}
- Comment ratio: {comment_ratio}

Return ONLY valid JSON with this exact shape:
{{
  "hidden_cosmetic_trend": "short English trend name",
  "product_category": "skincare | makeup | hair_body | other",
  "search_keyword_ko": "Korean Naver Shopping search keyword",
  "vietnamese_trend_keywords": ["keyword1", "keyword2"],
  "evidence_signals": ["signal1", "signal2", "signal3"],
  "early_signal_label": "EARLY_SIGNAL | WATCH | NOT_RELEVANT",
  "confidence": 0.0,
  "insight_summary_ko": "Korean explanation for the backend/frontend team"
}}
"""


def analyze_trend_with_ai(trend: NormalizedTrend, features: TrendFeatures) -> AITrendInsight:
    settings = get_settings()
    if settings.openai_configured:
        insight = _generate_trend_insight_with_openai(trend, features)
        if insight:
            return insight

    if settings.gemini_configured:
        insight = _generate_trend_insight_with_gemini(trend, features)
        if insight:
            return insight

    return _fallback_trend_insight(trend, features)


def _build_trend_insight_prompt(trend: NormalizedTrend, features: TrendFeatures) -> str:
    return TREND_INSIGHT_PROMPT_TEMPLATE.format(
        text=trend.text[:1000],
        hashtags=", ".join(trend.hashtag_names),
        search_hashtag=trend.search_hashtag or "",
        text_language=trend.text_language or "",
        views=trend.views,
        likes=trend.likes,
        comments=trend.comments,
        shares=trend.shares,
        collect_count=trend.collect_count,
        author_fans=trend.author_fans or "",
        is_ad=trend.is_ad,
        engagement_rate=features.engagement_rate,
        collect_rate=features.collect_rate,
        comment_ratio=features.comment_ratio,
    )


def _generate_trend_insight_with_openai(
    trend: NormalizedTrend,
    features: TrendFeatures,
) -> AITrendInsight | None:
    try:
        text = _generate_openai_text(_build_trend_insight_prompt(trend, features))
        data = _parse_json_object(text)
        if not data:
            return None

        return _trend_insight_from_dict(data, generation_mode="openai")
    except Exception as exc:
        print(f"❌ [OpenAI Trend Insight] 호출 실패: {exc}")
        return None


def _generate_trend_insight_with_gemini(
    trend: NormalizedTrend,
    features: TrendFeatures,
) -> AITrendInsight | None:
    try:
        text = _generate_gemini_text(_build_trend_insight_prompt(trend, features))
        data = _parse_json_object(text)
        if not data:
            return None

        return _trend_insight_from_dict(data, generation_mode="gemini")
    except Exception as exc:
        print(f"❌ [Gemini Trend Insight] 호출 실패: {exc}")
        return None


def _trend_insight_from_dict(data: dict[str, Any], *, generation_mode: str) -> AITrendInsight:
    return AITrendInsight(
        hidden_cosmetic_trend=str(data.get("hidden_cosmetic_trend") or "K-beauty interest"),
        product_category=str(data.get("product_category") or "other"),
        search_keyword_ko=str(data.get("search_keyword_ko") or "한국 화장품"),
        vietnamese_trend_keywords=_string_list(data.get("vietnamese_trend_keywords")),
        evidence_signals=_string_list(data.get("evidence_signals")),
        early_signal_label=str(data.get("early_signal_label") or "WATCH"),
        confidence=_bounded_float(data.get("confidence"), default=0.5),
        insight_summary_ko=str(data.get("insight_summary_ko") or "AI가 트렌드 가능성을 감지했습니다."),
        generation_mode=generation_mode,
    )


def _fallback_trend_insight(trend: NormalizedTrend, features: TrendFeatures) -> AITrendInsight:
    text = trend.text.lower()
    hashtags = [tag.lower() for tag in trend.hashtag_names]
    joined_tags = " ".join(hashtags)

    if re.search(r"serum|vitamin|비타민|세럼", text + " " + joined_tags, re.I):
        trend_name = "Lightweight serum routine"
        category = "skincare"
        keyword = "비타민 세럼"
    elif re.search(r"sun|uv|tone|톤업|선크림", text + " " + joined_tags, re.I):
        trend_name = "Tone-up sun care"
        category = "skincare"
        keyword = "톤업 선크림"
    elif re.search(r"lip|tint|립|틴트", text + " " + joined_tags, re.I):
        trend_name = "Daily lip tint"
        category = "makeup"
        keyword = "립 틴트"
    elif re.search(r"hair|헤어|toc", text + " " + joined_tags, re.I):
        trend_name = "Hair care routine"
        category = "hair_body"
        keyword = "헤어 에센스"
    else:
        trend_name = "General K-beauty discovery"
        category = "skincare"
        keyword = extract_product_keyword(trend)

    if features.collect_rate >= 0.001 or features.engagement_rate >= 0.03:
        label = "EARLY_SIGNAL"
    elif features.engagement_rate >= 0.015:
        label = "WATCH"
    else:
        label = "NOT_RELEVANT"

    evidence = [
        f"engagement_rate={features.engagement_rate}",
        f"collect_rate={features.collect_rate}",
    ]
    if trend.search_hashtag:
        evidence.append(f"search_hashtag={trend.search_hashtag}")
    if trend.hashtag_names:
        evidence.append(f"hashtags={', '.join(trend.hashtag_names[:5])}")

    return AITrendInsight(
        hidden_cosmetic_trend=trend_name,
        product_category=category,
        search_keyword_ko=keyword,
        vietnamese_trend_keywords=trend.hashtag_names[:5],
        evidence_signals=evidence,
        early_signal_label=label,
        confidence=0.45,
        insight_summary_ko=(
            "Gemini 호출이 불가능해 규칙 기반 fallback으로 판단했습니다. "
            f"현재 데이터에서는 '{keyword}' 계열 상품을 우선 소싱 후보로 볼 수 있습니다."
        ),
        generation_mode="fallback",
    )


# ---------------------------------------------------------------------------
# 모듈 2: 네이버 쇼핑 API
# ---------------------------------------------------------------------------

NAVER_SHOPPING_SEARCH_URL = "https://openapi.naver.com/v1/search/shop.json"
NAVER_MIN_VALID_PRICE_KRW = 3_000

NAVER_EXCLUDED_TITLE_KEYWORDS = [
    "체험단",
    "샘플",
    "샘플러",
    "테스터",
    "증정",
    "사은품",
    "랜덤",
    "예약",
    "예약상품",
    "클래스",
    "강의",
    "수업",
    "시향",
    "손목밴드",
    "헤어밴드",
    "분필",
    "초크",
    "홀더",
    "도구",
    "공병",
    "용기",
    "케이스",
    "파우치",
    "거울",
    "브러쉬",
    "스파츌라",
    "괄사",
    "마사지기",
    "속눈썹",
    "네일팁",
    "스티커",
    "1매",
    "1개입",
    "5g",
    "1g",
    "2ml",
    "5ml",
]

NAVER_COSMETIC_TITLE_KEYWORDS = [
    "크림",
    "세럼",
    "앰플",
    "토너",
    "로션",
    "에멀전",
    "에센스",
    "젤크림",
    "클렌징",
    "클렌저",
    "폼",
    "선크림",
    "선블록",
    "마스크팩",
    "팩",
    "패드",
    "립",
    "틴트",
    "쿠션",
    "파운데이션",
    "비비",
    "컨실러",
    "파우더",
    "블러셔",
    "토너패드",
    "수분",
    "진정",
    "장벽",
    "세라마이드",
    "히알루론산",
    "시카",
    "판테놀",
    "레티놀",
    "나이아신아마이드",
    "비타민",
    "콜라겐",
]

NAVER_PRICE_BONUS_MIN_KRW = 5_000
NAVER_PRICE_BONUS_MAX_KRW = 60_000

# 크롤 해시태그 → 한국어 쇼핑 검색어 (Gemini 미사용 시 fallback)
HASHTAG_KEYWORD_FALLBACK: dict[str, str] = {
    "myphamhan": "저자극 수분크림",
    "myphamhanquoc": "저자극 수분크림",
    "goclamdep": "진정 토너 패드",
    "skincare": "세라마이드 장벽 크림",
    "kbeauty": "세라마이드 장벽 크림",
}


def extract_product_keyword(trend: NormalizedTrend) -> str:
    """Gemini 우선, 없으면 searchHashtag / hashtags / text 휴리스틱."""
    settings = get_settings()
    if settings.gemini_configured:
        keyword = _extract_keyword_with_gemini(trend)
        if keyword:
            return keyword

    if trend.search_hashtag:
        mapped = HASHTAG_KEYWORD_FALLBACK.get(trend.search_hashtag.lower())
        if mapped:
            return mapped
        return trend.search_hashtag

    for tag in trend.hashtag_names:
        mapped = HASHTAG_KEYWORD_FALLBACK.get(tag.lower())
        if mapped:
            return mapped

    if re.search(r"serum|세럼|ampoule|앰플", trend.text, re.I):
        return "히알루론산 앰플"
    if re.search(r"cream|kem|크림|barrier|장벽|ceramide|세라마이드", trend.text, re.I):
        return "세라마이드 장벽 크림"
    if re.search(r"toner|토너|pad|패드", trend.text, re.I):
        return "진정 토너 패드"
    if re.search(r"cleanser|cleansing|클렌징", trend.text, re.I):
        return "약산성 클렌징폼"
    if re.search(r"sun|uv|선크림|chong nang|chống nắng", trend.text, re.I):
        return "톤업 선크림"
    if re.search(r"mỹ phẩm|my pham|화장품|skincare|k-beauty|kbeauty", trend.text, re.I):
        return "저자극 수분크림"

    return "저자극 수분크림"


def _extract_keyword_with_gemini(trend: NormalizedTrend) -> str | None:
    try:
        prompt = (
            "아래 베트남 TikTok 뷰티 게시물에서 네이버 쇼핑 검색에 쓸 "
            "한국어 상품 키워드 1개만 출력하세요. 다른 설명 없이 키워드만.\n\n"
            f"본문: {trend.text}\n"
            f"해시태그: {', '.join(trend.hashtag_names)}\n"
            f"검색 해시태그: {trend.search_hashtag or ''}"
        )
        keyword = _generate_gemini_text(prompt).strip().split("\n")[0].strip('"\' ')
        return keyword or None
    except Exception:
        return None


def fetch_naver_shopping_products(keyword: str) -> dict[str, Any]:
    settings = get_settings()

    if settings.naver_configured:
        headers = {
            "X-Naver-Client-Id": settings.naver_client_id,
            "X-Naver-Client-Secret": settings.naver_client_secret,
        }
        params = {"query": keyword, "display": 20, "sort": "sim"}
        try:
            response = requests.get(
                NAVER_SHOPPING_SEARCH_URL,
                headers=headers,
                params=params,
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
            items = data.get("items") or []
            if items:
                best = _select_best_naver_product(items, keyword)
                quality = _build_naver_sourcing_quality(items, best, keyword)
                return {
                    "keyword": keyword,
                    "product_name": _strip_html(best.get("title", keyword)),
                    "lowest_price_krw": _safe_price(best),
                    "link": best.get("link", ""),
                    "image_url": best.get("image") or "",
                    "source": "naver_shopping",
                    "quality": quality,
                }
        except requests.RequestException:
            pass

    return {
        "keyword": keyword,
        "product_name": f"[Mock] {keyword} 프리미엄",
        "lowest_price_krw": 12000,
        "link": "https://shopping.naver.com/mock/product",
        "image_url": DEFAULT_PRODUCT_IMAGE_URL,
        "source": "naver_shopping_mock",
        "quality": {
            "score": 0,
            "candidate_count": 0,
            "valid_candidate_count": 0,
            "filtered_out_count": 0,
            "selected_reason": "Naver API unavailable; returned mock sourcing result.",
        },
    }


def _select_best_naver_product(items: list[dict[str, Any]], keyword: str) -> dict[str, Any]:
    valid_items = [item for item in items if _is_valid_cosmetic_product(item, keyword)]
    candidates = valid_items or items
    return max(candidates, key=lambda item: _score_naver_product(item, keyword))


def _build_naver_sourcing_quality(
    items: list[dict[str, Any]],
    selected: dict[str, Any],
    keyword: str,
) -> dict[str, Any]:
    valid_items = [item for item in items if _is_valid_cosmetic_product(item, keyword)]
    selected_title = _strip_html(str(selected.get("title", "")))
    return {
        "score": _score_naver_product(selected, keyword),
        "candidate_count": len(items),
        "valid_candidate_count": len(valid_items),
        "filtered_out_count": max(0, len(items) - len(valid_items)),
        "selected_reason": _build_naver_selected_reason(selected, keyword),
        "selected_title": selected_title,
    }


def _build_naver_selected_reason(item: dict[str, Any], keyword: str) -> str:
    title = _normalized_title(item)
    price = _safe_price(item)
    reasons: list[str] = []

    if price >= NAVER_MIN_VALID_PRICE_KRW:
        reasons.append("valid price")
    if NAVER_PRICE_BONUS_MIN_KRW <= price <= NAVER_PRICE_BONUS_MAX_KRW:
        reasons.append("normal resale price range")
    if _contains_any(title, NAVER_COSMETIC_TITLE_KEYWORDS):
        reasons.append("cosmetic title keyword")
    if any(token in title for token in _keyword_tokens(keyword)):
        reasons.append("matched search keyword")
    if "본품" in title or "정품" in title:
        reasons.append("retail product signal")
    if not reasons:
        reasons.append("highest available score")

    return ", ".join(reasons)


def _is_valid_cosmetic_product(item: dict[str, Any], keyword: str) -> bool:
    title = _normalized_title(item)
    price = _safe_price(item)

    if price < NAVER_MIN_VALID_PRICE_KRW:
        return False
    if _contains_any(title, NAVER_EXCLUDED_TITLE_KEYWORDS):
        return False
    if not _contains_any(title, NAVER_COSMETIC_TITLE_KEYWORDS):
        return False

    return True


def _score_naver_product(item: dict[str, Any], keyword: str) -> int:
    title = _normalized_title(item)
    price = _safe_price(item)
    score = 0

    if price >= NAVER_MIN_VALID_PRICE_KRW:
        score += 20
    else:
        score -= 80

    if NAVER_PRICE_BONUS_MIN_KRW <= price <= NAVER_PRICE_BONUS_MAX_KRW:
        score += 15

    cosmetic_hits = sum(1 for word in NAVER_COSMETIC_TITLE_KEYWORDS if word in title)
    score += min(cosmetic_hits, 5) * 8

    keyword_tokens = _keyword_tokens(keyword)
    keyword_hits = sum(1 for token in keyword_tokens if token in title)
    score += keyword_hits * 12

    excluded_hits = sum(1 for word in NAVER_EXCLUDED_TITLE_KEYWORDS if word in title)
    score -= excluded_hits * 60

    if "세트" in title or "기획" in title:
        score += 5
    if "본품" in title or "정품" in title:
        score += 10

    return score


def _keyword_tokens(keyword: str) -> list[str]:
    return [token.strip().lower() for token in re.split(r"\s+", keyword) if len(token.strip()) >= 2]


def _contains_any(text: str, words: list[str]) -> bool:
    return any(word.lower() in text for word in words)


def _normalized_title(item: dict[str, Any]) -> str:
    return _strip_html(str(item.get("title", ""))).lower()


def _safe_price(item: dict[str, Any]) -> int:
    try:
        return int(item.get("lprice", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


def run_sourcing_module(trend: NormalizedTrend, keyword_override: str | None = None) -> SourcingResult:
    keyword = keyword_override or extract_product_keyword(trend)
    raw = fetch_naver_shopping_products(keyword)
    return SourcingResult(
        keyword=raw["keyword"],
        product_name=raw["product_name"],
        lowest_price_krw=raw["lowest_price_krw"],
        link=raw["link"],
        image_url=raw.get("image_url"),
        source=raw["source"],
        quality=raw.get("quality"),
    )


# ---------------------------------------------------------------------------
# 모듈 3: 리스팅 생성 + 규제 사전
# ---------------------------------------------------------------------------

VIETNAM_COSMETICS_BANNED_WORDS: list[dict[str, str]] = [
    {"vi": "điều trị", "ko": "치료"},
    {"vi": "cam kết", "ko": "약속/보장"},
    {"vi": "chữa khỏi", "ko": "완치/치유"},
    {"vi": "100%", "ko": "100% (절대적 효과)"},
    {"vi": "tức thì", "ko": "즉각/즉시"},
    {"vi": "thay thế thuốc", "ko": "약 대체"},
    {"vi": "trị mụn", "ko": "여드름 치료"},
    {"vi": "trắng bật tông", "ko": "즉각 미백/톤업 과장"},
    {"vi": "hết nám", "ko": "기미 완전 제거"},
    {"vi": "xóa nhăn", "ko": "주름 삭제"},
    {"vi": "hiệu quả vĩnh viễn", "ko": "영구 효과"},
]

LISTING_SYSTEM_PROMPT_TEMPLATE = """You are a Vietnamese e-commerce copywriter for cosmetics.
Write Shopee/TikTok Shop listing copy in natural Vietnamese.

STRICT RULES — never use these regulated phrases:
{banned_words_block}

Compliance and quality rules:
- Do not claim medical treatment, guaranteed results, instant transformation, permanent effects, or drug-like efficacy.
- Use cosmetic-safe language such as "hỗ trợ", "giúp", "mang lại cảm giác", "phù hợp với routine".
- The copy must match the Korean product name. Do not invent ingredients, brand claims, SPF, clinical results, or skin types unless implied by the product name or trend caption.
- If the product appears to be skincare, focus on texture, routine fit, hydration, soothing feel, or barrier-care positioning.
- Title must be under 120 Vietnamese characters.
- Description must be 120-220 Vietnamese words, natural for Shopee/TikTok Shop, with short readable paragraphs.
- Hashtags must be 6-10 Vietnamese/social-commerce tags and start with "#".

Product keyword: {keyword}
Korean product name: {product_name}
Price (KRW): {price_krw}
Trend caption (reference): {trend_text}
Trend hashtags (reference): {trend_hashtags}

Respond with ONLY valid JSON (no markdown):
{{"title_vi": "...", "description_vi": "...", "hashtags": ["#tag1", "#tag2"]}}
"""


def build_listing_system_prompt(
    keyword: str,
    product_name: str,
    price_krw: int,
    trend: NormalizedTrend,
) -> str:
    banned_block = "\n".join(
        f'- "{item["vi"]}" ({item["ko"]})' for item in VIETNAM_COSMETICS_BANNED_WORDS
    )
    return LISTING_SYSTEM_PROMPT_TEMPLATE.format(
        banned_words_block=banned_block,
        keyword=keyword,
        product_name=product_name,
        price_krw=price_krw,
        trend_text=trend.text[:500],
        trend_hashtags=", ".join(trend.hashtag_names),
    )


def contains_banned_words(text: str) -> list[str]:
    lowered = text.lower()
    return [item["vi"] for item in VIETNAM_COSMETICS_BANNED_WORDS if item["vi"].lower() in lowered]


def generate_listing(
    keyword: str,
    product_name: str,
    price_krw: int,
    trend: NormalizedTrend,
) -> ListingResult:
    settings = get_settings()
    system_prompt = build_listing_system_prompt(keyword, product_name, price_krw, trend)

    if settings.openai_configured:
        listing = _generate_listing_with_openai(system_prompt)
        if listing:
            combined = f"{listing.title_vi} {listing.description_vi}"
            violations = contains_banned_words(combined)
            listing.regulation_check_passed = len(violations) == 0
            listing.generation_mode = "openai"
            return listing

    if settings.gemini_configured:
        listing = _generate_listing_with_gemini(system_prompt)
        if listing:
            combined = f"{listing.title_vi} {listing.description_vi}"
            violations = contains_banned_words(combined)
            listing.regulation_check_passed = len(violations) == 0
            listing.generation_mode = "gemini"
            return listing

    title_vi = f"Mỹ phẩm Hàn Quốc {keyword} - Da sáng, kết cấu nhẹ"
    description_vi = (
        f"Sản phẩm từ Hàn Quốc: {product_name}. "
        f"Phù hợp routine chăm sóc da hàng ngày. "
        f"Tham khảo giá khoảng {price_krw:,} KRW."
    )
    hashtags = ["#myphamhan", "#kbeauty", "#skincare", "#goclamdep"]
    combined = f"{title_vi} {description_vi}"
    return ListingResult(
        title_vi=title_vi,
        description_vi=description_vi,
        hashtags=hashtags,
        regulation_check_passed=len(contains_banned_words(combined)) == 0,
        generation_mode="mock",
    )


def _generate_listing_with_openai(system_prompt: str) -> ListingResult | None:
    try:
        text = _generate_openai_text(system_prompt)
        data = _parse_json_object(text)
        if not data:
            return None
        return _listing_from_dict(data, generation_mode="openai")
    except Exception as exc:
        print(f"❌ [OpenAI Listing] 호출 실패: {exc}")
        return None


def _generate_listing_with_gemini(system_prompt: str) -> ListingResult | None:
    try:
        text = _generate_gemini_text(system_prompt)
        data = _parse_json_object(text)
        if not data:
            return None
        return _listing_from_dict(data, generation_mode="gemini")
    except Exception as exc:
        print(f"❌ [Gemini Listing] 호출 실패: {exc}")
        return None


def _listing_from_dict(data: dict[str, Any], *, generation_mode: str) -> ListingResult:
    hashtags = data.get("hashtags") or []
    if isinstance(hashtags, list):
        hashtags = [str(h) for h in hashtags if str(h).strip()]
    else:
        hashtags = []

    normalized_hashtags = [
        tag if tag.startswith("#") else f"#{tag.lstrip('#')}"
        for tag in hashtags
    ]

    return ListingResult(
        title_vi=str(data.get("title_vi", "")).strip(),
        description_vi=str(data.get("description_vi", "")).strip(),
        hashtags=normalized_hashtags[:10],
        regulation_check_passed=True,
        generation_mode=generation_mode,
    )


def run_listing_module(sourcing: SourcingResult, trend: NormalizedTrend) -> ListingResult:
    return generate_listing(
        keyword=sourcing.keyword,
        product_name=sourcing.product_name,
        price_krw=sourcing.lowest_price_krw,
        trend=trend,
    )


def run_pipeline(preprocessed: PreprocessResult) -> ProcessTrendResponse:
    trend = preprocessed.normalized
    analysis = score_trend(preprocessed.features)
    ai_insight = analyze_trend_with_ai(trend, preprocessed.features)
    sourcing = run_sourcing_module(trend, keyword_override=ai_insight.search_keyword_ko)
    listing = run_listing_module(sourcing, trend)

    return ProcessTrendResponse(
        post_id=trend.post_id,
        preprocess_source=preprocessed.source,
        features=preprocessed.features,
        display=preprocessed.display,
        trend_analysis=analysis,
        ai_insight=ai_insight,
        sourcing=sourcing,
        listing=listing,
    )


def _parse_json_object(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None

    return parsed if isinstance(parsed, dict) else None


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if item is not None]


def _bounded_float(value: Any, *, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, number))


def _generate_gemini_text(prompt: str) -> str:
    from google import genai

    settings = get_settings()
    if not settings.gemini_api_key:
        return ""

    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(
        model=GEMINI_MODEL_NAME,
        contents=prompt,
    )
    return response.text or ""


def _generate_openai_text(prompt: str) -> str:
    from openai import OpenAI

    settings = get_settings()
    if not settings.openai_api_key:
        return ""

    client = OpenAI(api_key=settings.openai_api_key)
    response = client.responses.create(
        model=settings.openai_trend_model,
        reasoning={"effort": settings.openai_reasoning_effort},
        input=prompt,
    )
    return getattr(response, "output_text", "") or ""


# ---------------------------------------------------------------------------
# API 엔드포인트
# ---------------------------------------------------------------------------


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": "Trend-to-Cart API",
        "status": "running",
        "docs": "/docs",
    }


@app.get("/health")
def health_check() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "naver_configured": settings.naver_configured,
        "gemini_configured": settings.gemini_configured,
        "openai_configured": settings.openai_configured,
        "openai_trend_model": settings.openai_trend_model,
        "openai_reasoning_effort": settings.openai_reasoning_effort,
        "apify_configured": settings.apify_configured,
        "dynamodb_configured": settings.dynamodb_configured,
        "dynamodb_trend_table": settings.dynamodb_trend_table,
    }


@app.get("/api/dashboard", response_model=DashboardResponse)
def get_dashboard() -> DashboardResponse:
    """홈 대시보드: 포착률, 베트남 K-beauty 트렌드, 급상승 SKU."""
    top_trends = [_to_dashboard_item(product) for product in MVP_PRODUCTS[:5]]
    rising_skus = [
        _to_dashboard_item(product)
        for product in sorted(MVP_PRODUCTS, key=lambda item: item["growth_rate"], reverse=True)
    ]

    return DashboardResponse(
        trend_capture_rate=84.5,
        trend_capture_label="최근 30일 기준 Mock 포착률",
        market="Vietnam K-beauty",
        top_trends=top_trends,
        rising_skus=rising_skus,
    )


@app.get("/api/trends/recommendations", response_model=RecommendationResponse)
def get_recommendations(
    category: str | None = Query(default=None, description="온보딩 관심 카테고리"),
    budget: str | None = Query(default=None, description="온보딩 예산 구간"),
) -> RecommendationResponse:
    """트렌드 탭: 온보딩 카테고리/예산 기반 추천 상품."""
    products = MVP_PRODUCTS

    if category:
        products = [product for product in products if product["category"] == category]

    max_price = _budget_to_max_price_krw(budget)
    if max_price:
        products = [product for product in products if product["source_price_krw"] <= max_price]

    recommendations = [
        {
            **product,
            "recommendation_reason": _build_recommendation_reason(product, category, budget),
        }
        for product in products
    ]

    return RecommendationResponse(
        onboarding={"category": category, "budget": budget},
        recommendations=recommendations,
    )


@app.get("/api/trends/{product_id}/detail", response_model=ProductDetailResponse)
def get_product_detail(
    product_id: str,
    purchase_price_krw: int | None = Query(default=None, ge=100),
    shipping_fee_vnd: int | None = Query(default=None, ge=0, description="총 물류/처리비. 지정하면 국제배송비+현지처리비 대신 사용"),
    international_shipping_fee_vnd: int = Query(default=DEFAULT_INTERNATIONAL_SHIPPING_FEE_VND, ge=0),
    local_handling_fee_vnd: int = Query(default=DEFAULT_LOCAL_HANDLING_FEE_VND, ge=0),
    import_duty_rate: float = Query(default=DEFAULT_IMPORT_DUTY_RATE, ge=0, lt=1),
    vat_rate: float = Query(default=DEFAULT_VAT_RATE, ge=0, lt=1),
    shopee_fee_rate: float = Query(default=DEFAULT_SHOPEE_FEE_RATE, ge=0, lt=1),
    target_margin_rate: float = Query(default=DEFAULT_TARGET_MARGIN_RATE, ge=0, lt=1),
) -> ProductDetailResponse:
    """상품 상세: 트렌드 근거 + 마진 계산 결과."""
    product = _find_mvp_product(product_id)
    base_price_krw = purchase_price_krw or int(product["source_price_krw"])

    return ProductDetailResponse(
        product=product,
        hype_metrics={
            "tiktok_mentions_7d": int(product["growth_rate"] * 70),
            "mention_growth_rate": product["growth_rate"],
            "trend_score": product["trend_score"],
            "early_signal_label": product["trend_status"],
            "evidence_signals": [
                f"growth_rate={product['growth_rate']}%",
                f"trend_score={product['trend_score']}",
                f"keywords={', '.join(product['trend_keywords'])}",
            ],
            "insight_summary_ko": product["insight"],
        },
        margin=calculate_margin(
            purchase_price_krw=base_price_krw,
            shipping_fee_vnd=shipping_fee_vnd,
            international_shipping_fee_vnd=international_shipping_fee_vnd,
            local_handling_fee_vnd=local_handling_fee_vnd,
            import_duty_rate=import_duty_rate,
            vat_rate=vat_rate,
            shopee_fee_rate=shopee_fee_rate,
            target_margin_rate=target_margin_rate,
        ),
    )


@app.post("/api/listings/generate", response_model=ListingGenerateResponse)
def create_listing(payload: ListingGenerateRequest) -> ListingGenerateResponse:
    """리스팅 탭: 소싱 상품을 베트남어 Shopee 리스팅으로 변환."""
    keyword = payload.search_keyword_ko or payload.product_name_ko
    trend = NormalizedTrend(
        post_id="manual-listing-request",
        text=payload.trend_text or f"{payload.product_name_ko} 관련 K-beauty 상품 리스팅 생성 요청",
        likes=1,
        comments=0,
        shares=0,
        views=1,
        hashtag_names=payload.trend_hashtags,
        search_hashtag=keyword,
    )

    listing = generate_listing(
        keyword=keyword,
        product_name=payload.product_name_ko,
        price_krw=payload.source_price_krw,
        trend=trend,
    )

    return ListingGenerateResponse(
        listing=listing,
        margin=calculate_margin(
            purchase_price_krw=payload.source_price_krw,
            shipping_fee_vnd=None,
            international_shipping_fee_vnd=DEFAULT_INTERNATIONAL_SHIPPING_FEE_VND,
            local_handling_fee_vnd=DEFAULT_LOCAL_HANDLING_FEE_VND,
            import_duty_rate=DEFAULT_IMPORT_DUTY_RATE,
            vat_rate=DEFAULT_VAT_RATE,
            shopee_fee_rate=DEFAULT_SHOPEE_FEE_RATE,
            target_margin_rate=DEFAULT_TARGET_MARGIN_RATE,
        ),
    )


@app.get("/api/trends/live", response_model=LiveTrendsResponse)
def get_live_trends(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    """DynamoDB에 저장된 최신 실제 trend signal 목록 조회."""
    try:
        repository = TrendSignalRepository()
        items = repository.get_latest_trend_signals(limit=limit)
    except TrendSignalRepositoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DynamoDB 조회 실패: {exc}") from exc

    return {
        "source": "dynamodb",
        "count": len(items),
        "items": items,
    }


@app.get("/api/trends/cards", response_model=TrendCardsResponse)
def get_trend_cards(
    limit: int = Query(default=100, ge=1, le=100),
    category: str | None = Query(default=None, description="온보딩 관심 카테고리: skincare | makeup | hair_body"),
    budget: str | None = Query(default=None, description="온보딩 예산: low | mid | high"),
    experience: str | None = Query(default=None, description="온보딩 판매 경험: beginner | intermediate | expert"),
) -> TrendCardsResponse:
    """프론트 추천 카드용으로 DynamoDB trend signal을 평탄화하고, 온보딩 값이 있으면 개인화 정렬."""
    return _build_trend_cards_response(
        limit=limit,
        category=category,
        budget=budget,
        experience=experience,
    )


@app.get("/api/trends/personalized-cards", response_model=TrendCardsResponse)
def get_personalized_trend_cards(
    limit: int = Query(default=100, ge=1, le=100),
    category: str | None = Query(default=None, description="온보딩 관심 카테고리: skincare | makeup | hair_body"),
    budget: str | None = Query(default=None, description="온보딩 예산: low | mid | high"),
    experience: str | None = Query(default=None, description="온보딩 판매 경험: beginner | intermediate | expert"),
) -> TrendCardsResponse:
    """온보딩 27개 페르소나를 반영한 추천 카드 목록."""
    return _build_trend_cards_response(
        limit=limit,
        category=category,
        budget=budget,
        experience=experience,
    )


def _build_trend_cards_response(
    *,
    limit: int,
    category: str | None,
    budget: str | None,
    experience: str | None,
) -> TrendCardsResponse:
    try:
        repository = TrendSignalRepository()
        items = repository.get_latest_trend_signals(limit=limit)
    except TrendSignalRepositoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DynamoDB 조회 실패: {exc}") from exc

    category_key = _normalize_persona_category(category)
    budget_key = _normalize_persona_budget(budget)
    experience_key = _normalize_persona_experience(experience)

    if category_key or budget_key or experience_key:
        items = sorted(
            items,
            key=lambda item: _personalized_item_score(
                item,
                category=category_key,
                budget=budget_key,
                experience=experience_key,
            ),
            reverse=True,
        )

    cards = _dedupe_trend_cards([_to_trend_card(item) for item in items])
    return TrendCardsResponse(
        source="dynamodb",
        count=len(cards),
        cards=cards,
        personalization={
            "category": category_key,
            "budget": budget_key,
            "experience": experience_key,
            "active": bool(category_key or budget_key or experience_key),
        },
    )


@app.post("/api/jobs/collect-tiktok", response_model=CollectTikTokResponse)
def collect_tiktok_job(payload: CollectTikTokRequest | None = Body(default=None)) -> CollectTikTokResponse:
    """
    Apify TikTok Scraper를 실행하고 각 post를 기존 Gemini/Naver 파이프라인에 태운 뒤 DynamoDB에 저장.

    EventBridge Scheduler가 1시간마다 호출할 endpoint.
    """
    request = payload or CollectTikTokRequest()
    results_per_page = request.limit or request.results_per_page
    try:
        raw_posts = collect_tiktok_posts(
            hashtags=request.hashtags,
            results_per_page=results_per_page,
            proxy_country_code=request.proxy_country_code,
        )
    except ApifyConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Apify 호출 실패: {exc}") from exc

    repository: TrendSignalRepository | None = None
    if request.save_to_dynamodb:
        try:
            repository = TrendSignalRepository()
        except TrendSignalRepositoryError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"DynamoDB 초기화 실패: {exc}") from exc

    collected_at = _utc_now_iso()
    item_results: list[CollectTikTokItemResult] = []
    processed = 0
    saved = 0
    preprocessed_posts: list[PreprocessResult] = []

    for raw_post in raw_posts:
        try:
            normalized_raw = normalize_apify_tiktok_post(raw_post)
            preprocessed_posts.append(preprocess_payload(normalized_raw, skip_ads=request.skip_ads))
        except Exception as exc:
            item_results.append(
                CollectTikTokItemResult(
                    status="failed",
                    error=f"preprocess failed: {exc}",
                )
            )

    clusters = _cluster_preprocessed_trends(preprocessed_posts)

    for cluster in clusters:
        signal_id: str | None = None
        representative = cluster["representative"]
        post_id = representative.normalized.post_id
        try:
            pipeline_result = run_pipeline(representative)
            processed += 1

            signal_item = _build_trend_signal_item(
                preprocessed=representative,
                pipeline_result=pipeline_result,
                collected_at=collected_at,
                cluster=cluster,
            )
            signal_id = signal_item["signal_id"]
            if repository:
                repository.save_trend_signal(signal_item)
                saved += 1

            item_results.append(
                CollectTikTokItemResult(
                    post_id=post_id,
                    status="saved" if repository else "processed",
                    signal_id=signal_id,
                    cluster_id=cluster["cluster_id"],
                    cluster_size=cluster["cluster_size"],
                )
            )
        except Exception as exc:
            item_results.append(
                CollectTikTokItemResult(
                    post_id=post_id,
                    status="failed",
                    error=str(exc),
                    signal_id=signal_id,
                    cluster_id=cluster["cluster_id"],
                    cluster_size=cluster["cluster_size"],
                )
            )

    failed = sum(1 for item in item_results if item.status == "failed")
    return CollectTikTokResponse(
        requested=results_per_page,
        collected=len(raw_posts),
        clusters=len(clusters),
        processed=processed,
        saved=saved,
        failed=failed,
        items=item_results,
    )


@app.post("/api/process-trend", response_model=ProcessTrendResponse)
def process_trend(
    payload: dict[str, Any],
    skip_ads: bool = Query(False, description="true면 isAd=true 광고 영상 제외"),
) -> ProcessTrendResponse:
    """
    팀원3 TikTok 크롤 JSON 또는 legacy TrendData JSON을 받아 파이프라인 실행.

    팀원3 필드 매핑:
    - id → post_id
    - diggCount → likes, commentCount → comments, shareCount → shares
    - playCount → views, collectCount → 구매의향 feature
    """
    print("\n==================================================")
    print("🚀 [API 호출] /api/process-trend 엔드포인트 요청을 받았습니다!")
    print(f"ℹ️ 광고 건너뛰기 설정(skip_ads): {skip_ads}")
    
    try:
        print("📦 [디버그 1] 데이터 전처리(Preprocess) 시작...")
        preprocessed = preprocess_payload(payload, skip_ads=skip_ads)
        print("✅ [디버그 1] 전처리 성공! 순도 높은 데이터로 정제되었습니다.")
    except PreprocessError as exc:
        print(f"❌ [디버그 에러] 전처리 실패 (데이터 양식 오류 또는 광고 영상 차단): {str(exc)}")
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    print("⚙️ [디버그 2] run_pipeline(전체 파이프라인) 안으로 진입합니다...")
    print("🚨 만약 터미널이 이 메시지 바로 다음 줄에서 멈춘다면, run_pipeline 내부의 외부 API가 범인입니다!")
    
    # 실제 네이버/Gemini가 동작하는 핵심 구간
    result = run_pipeline(preprocessed)
    
    print("🎉 [디버그 3] run_pipeline 성공적으로 탈출! 프론트로 결과를 반환합니다.")
    print("==================================================\n")
    return result


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _cluster_preprocessed_trends(preprocessed_posts: list[PreprocessResult]) -> list[dict[str, Any]]:
    grouped: dict[str, list[PreprocessResult]] = {}
    for preprocessed in preprocessed_posts:
        cluster_key = _trend_cluster_key(preprocessed)
        grouped.setdefault(cluster_key, []).append(preprocessed)

    clusters: list[dict[str, Any]] = []
    for cluster_key, members in grouped.items():
        representative = max(members, key=_representative_score)
        keywords = _cluster_keywords(members)
        clusters.append(
            {
                "cluster_id": cluster_key,
                "cluster_size": len(members),
                "representative": representative,
                "related_post_ids": [member.normalized.post_id for member in members],
                "cluster_keywords": keywords,
            }
        )

    return sorted(
        clusters,
        key=lambda cluster: (cluster["cluster_size"], _representative_score(cluster["representative"])),
        reverse=True,
    )


def _trend_cluster_key(preprocessed: PreprocessResult) -> str:
    trend = preprocessed.normalized
    text_and_tags = f"{trend.text} {' '.join(trend.hashtag_names)} {trend.search_hashtag or ''}".lower()
    bucket = _trend_bucket(text_and_tags)
    anchor = _cluster_anchor_keyword(trend, bucket)
    return f"{bucket}#{anchor}"


def _trend_bucket(text: str) -> str:
    if re.search(r"serum|세럼|ampoule|앰플|vitamin|비타민|hyaluronic|히알루론", text, re.I):
        return "serum_ampoule"
    if re.search(r"cream|kem|크림|gel|젤|barrier|장벽|ceramide|세라마이드|moistur", text, re.I):
        return "cream_moisturizer"
    if re.search(r"toner|토너|pad|패드", text, re.I):
        return "toner_pad"
    if re.search(r"cleanser|cleansing|클렌징|foam|폼", text, re.I):
        return "cleanser"
    if re.search(r"sun|uv|spf|선크림|chong nang|chống nắng", text, re.I):
        return "suncare"
    if re.search(r"lip|tint|립|틴트", text, re.I):
        return "lip_makeup"
    if re.search(r"hair|헤어|toc|tóc", text, re.I):
        return "hair_body"
    return "general_kbeauty"


def _cluster_anchor_keyword(trend: NormalizedTrend, bucket: str) -> str:
    if bucket != "general_kbeauty":
        return bucket

    candidates = [trend.search_hashtag or "", *trend.hashtag_names]
    priority_tokens = {
        "myphamhan",
        "myphamhanquoc",
        "kbeauty",
        "koreanskincare",
        "kbeautyskincare",
        "skincare",
        "goclamdep",
        "beauty",
        "reviewmyphamhan",
    }
    for candidate in candidates:
        normalized = _normalize_cluster_token(candidate)
        if normalized in priority_tokens:
            return normalized

    for candidate in candidates:
        normalized = _normalize_cluster_token(candidate)
        if normalized and normalized not in {"fyp", "viral", "xuhuong", "dailyvlog"}:
            return normalized[:32]
    return _trend_bucket(trend.text.lower())


def _normalize_cluster_token(value: str) -> str:
    normalized = re.sub(r"[^\w가-힣]+", "", (value or "").lower())
    return normalized


def _representative_score(preprocessed: PreprocessResult) -> float:
    features = preprocessed.features
    return (features.collect_rate * 3.0) + features.engagement_rate + (features.comment_ratio * 0.2)


def _cluster_keywords(members: list[PreprocessResult]) -> list[str]:
    counts: dict[str, int] = {}
    for member in members:
        values = [member.normalized.search_hashtag or "", *member.normalized.hashtag_names]
        for value in values:
            token = _normalize_cluster_token(value)
            if token and token not in {"fyp", "viral", "xuhuong"}:
                counts[token] = counts.get(token, 0) + 1

    sorted_tokens = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    return [token for token, _ in sorted_tokens[:10]]


def _build_trend_signal_item(
    *,
    preprocessed: PreprocessResult,
    pipeline_result: ProcessTrendResponse,
    collected_at: str,
    cluster: dict[str, Any] | None = None,
) -> dict[str, Any]:
    trend = preprocessed.normalized
    signal_id = f"tiktok#{trend.post_id}#{collected_at}"
    ai_insight = pipeline_result.ai_insight

    item = {
        "signal_id": signal_id,
        "source": "tiktok",
        "post_id": trend.post_id,
        "collected_at": collected_at,
        "post_created_at": trend.created_at,
        "text": trend.text,
        "web_video_url": trend.web_video_url,
        "author_name": None,
        "hashtags": trend.hashtag_names,
        "metrics": {
            "views": trend.views,
            "likes": trend.likes,
            "comments": trend.comments,
            "shares": trend.shares,
            "collect_count": trend.collect_count,
            "engagement_rate": pipeline_result.features.engagement_rate,
            "collect_rate": pipeline_result.features.collect_rate,
            "comment_ratio": pipeline_result.features.comment_ratio,
            "z_score": pipeline_result.trend_analysis.z_score,
        },
        "ai_insight": ai_insight.model_dump(),
        "early_signal_label": ai_insight.early_signal_label,
        "confidence": ai_insight.confidence,
        "product_category": ai_insight.product_category,
        "search_keyword_ko": ai_insight.search_keyword_ko,
        "sourcing": pipeline_result.sourcing.model_dump(),
        "listing": pipeline_result.listing.model_dump(),
        "pipeline_status": "completed",
        "created_by": "hourly_collector",
    }

    if cluster:
        item["cluster_id"] = cluster["cluster_id"]
        item["cluster_size"] = cluster["cluster_size"]
        item["related_post_ids"] = cluster["related_post_ids"]
        item["cluster_keywords"] = cluster["cluster_keywords"]

    return item


def _to_trend_card(item: dict[str, Any]) -> TrendCard:
    sourcing = item.get("sourcing") if isinstance(item.get("sourcing"), dict) else {}
    ai_insight = item.get("ai_insight") if isinstance(item.get("ai_insight"), dict) else {}

    product_name = _safe_str(sourcing.get("product_name")) or _safe_str(item.get("search_keyword_ko")) or "추천 상품"
    company_name = _extract_company_name(product_name)
    description = (
        _safe_str(ai_insight.get("insight_summary_ko"))
        or _safe_str(ai_insight.get("hidden_cosmetic_trend"))
        or _safe_str(item.get("search_keyword_ko"))
        or "트렌드 기반 추천 상품입니다."
    )

    score = _card_score(item)
    growth_rate = _card_growth_rate(item)

    return TrendCard(
        company_name=company_name,
        product_name=product_name,
        image_url=_safe_str(sourcing.get("image_url")) or DEFAULT_PRODUCT_IMAGE_URL,
        company_name_en=company_name,
        product_name_en=product_name,
        description=description,
        growth_rate=growth_rate,
        score=score,
        source_item_id=_safe_str(item.get("signal_id")) or _safe_str(item.get("post_id")) or "",
        product_link=_safe_str(sourcing.get("link")) or None,
        trend_label=_safe_str(item.get("early_signal_label")) or _safe_str(ai_insight.get("early_signal_label")) or None,
    )


def _dedupe_trend_cards(cards: list[TrendCard]) -> list[TrendCard]:
    seen: set[str] = set()
    deduped: list[TrendCard] = []

    for card in cards:
        key = _normalize_dedupe_key(card.product_name) or card.source_item_id
        if key in seen:
            continue
        seen.add(key)
        deduped.append(card)

    return deduped


def _normalize_persona_category(category: str | None) -> str | None:
    if not category:
        return None

    value = category.strip().lower()
    category_map = {
        "skincare": "skincare",
        "skin_care": "skincare",
        "기초스킨케어": "skincare",
        "스킨케어": "skincare",
        "makeup": "makeup",
        "메이크업": "makeup",
        "hair_body": "hair_body",
        "hairbody": "hair_body",
        "hair-body": "hair_body",
        "헤어바디": "hair_body",
        "헤어·바디": "hair_body",
        "헤어 바디": "hair_body",
    }
    return category_map.get(value)


def _normalize_persona_budget(budget: str | None) -> str | None:
    if not budget:
        return None

    value = budget.strip().lower()
    budget_map = {
        "low": "low",
        "under_300k": "low",
        "30만원 미만": "low",
        "~30": "low",
        "mid": "mid",
        "under_1m": "mid",
        "30~100만원": "mid",
        "30~100": "mid",
        "high": "high",
        "over_1m": "high",
        "100만원 이상": "high",
        "100~": "high",
    }
    return budget_map.get(value)


def _normalize_persona_experience(experience: str | None) -> str | None:
    if not experience:
        return None

    value = experience.strip().lower()
    experience_map = {
        "beginner": "beginner",
        "초보": "beginner",
        "입문": "beginner",
        "입문 단계": "beginner",
        "intermediate": "intermediate",
        "국내 판매 경험": "intermediate",
        "국내 판매 경험이 있음": "intermediate",
        "expert": "expert",
        "해외 판매 경험": "expert",
        "해외 판매 경험도 있음": "expert",
    }
    return experience_map.get(value)


def _personalized_item_score(
    item: dict[str, Any],
    *,
    category: str | None,
    budget: str | None,
    experience: str | None,
) -> float:
    ai_insight = item.get("ai_insight") if isinstance(item.get("ai_insight"), dict) else {}
    sourcing = item.get("sourcing") if isinstance(item.get("sourcing"), dict) else {}

    score = _card_score(item) + (_card_growth_rate(item) * 0.2)
    score += _persona_category_bonus(ai_insight, item, category)
    score += _persona_budget_bonus(sourcing, budget)
    score += _persona_experience_bonus(item, sourcing, experience)
    return score


def _persona_category_bonus(ai_insight: dict[str, Any], item: dict[str, Any], category: str | None) -> float:
    if not category:
        return 0.0

    item_category = (
        _normalize_persona_category(_safe_str(ai_insight.get("product_category")))
        or _normalize_persona_category(_safe_str(item.get("product_category")))
    )
    if item_category == category:
        return 40.0
    if item_category:
        return -25.0
    return 0.0


def _persona_budget_bonus(sourcing: dict[str, Any], budget: str | None) -> float:
    if not budget:
        return 0.0

    price = _safe_float(sourcing.get("lowest_price_krw"), default=0.0)
    if price <= 0:
        return 0.0

    if budget == "low":
        if price <= 15_000:
            return 30.0
        if price <= 30_000:
            return 10.0
        return -20.0

    if budget == "mid":
        if 10_000 <= price <= 50_000:
            return 25.0
        if price < 10_000:
            return -5.0
        return -10.0

    if budget == "high":
        if price >= 15_000:
            return 10.0
        return -5.0

    return 0.0


def _persona_experience_bonus(item: dict[str, Any], sourcing: dict[str, Any], experience: str | None) -> float:
    if not experience:
        return 0.0

    price = _safe_float(sourcing.get("lowest_price_krw"), default=0.0)
    confidence = _safe_float(item.get("confidence"), default=0.0)
    label = (_safe_str(item.get("early_signal_label")) or "").upper()
    has_image = bool(_safe_str(sourcing.get("image_url")))
    cluster_size = _safe_float(item.get("cluster_size"), default=1.0)

    if experience == "beginner":
        bonus = 0.0
        if 0 < price <= 30_000:
            bonus += 15.0
        if confidence >= 0.6:
            bonus += 8.0
        if label == "WATCH":
            bonus += 6.0
        if has_image:
            bonus += 4.0
        return bonus

    if experience == "intermediate":
        bonus = 8.0
        if 10_000 <= price <= 60_000:
            bonus += 10.0
        if confidence >= 0.65:
            bonus += 8.0
        if label in {"WATCH", "EARLY_SIGNAL"}:
            bonus += 8.0
        return bonus

    if experience == "expert":
        bonus = 10.0
        if label == "EARLY_SIGNAL":
            bonus += 25.0
        if cluster_size > 1:
            bonus += min(cluster_size, 5.0) * 4.0
        if confidence >= 0.7:
            bonus += 8.0
        return bonus

    return 0.0


def _normalize_dedupe_key(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _extract_company_name(product_name: str) -> str:
    cleaned = re.sub(r"^\[[^\]]+\]\s*", "", product_name).strip()
    cleaned = re.sub(r"^\([^)]+\)\s*", "", cleaned).strip()
    tokens = cleaned.split()
    if not tokens:
        return "Unknown"

    first = tokens[0].strip()
    if len(first) <= 1 and len(tokens) > 1:
        return tokens[1].strip()
    return first


def _card_score(item: dict[str, Any]) -> float:
    sourcing = item.get("sourcing") if isinstance(item.get("sourcing"), dict) else {}
    quality = sourcing.get("quality") if isinstance(sourcing.get("quality"), dict) else {}
    if quality.get("score") is not None:
        return float(quality.get("score") or 0)

    confidence = item.get("confidence")
    try:
        return round(float(confidence) * 100, 2)
    except (TypeError, ValueError):
        return 0.0


def _card_growth_rate(item: dict[str, Any]) -> float:
    metrics = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
    collect_rate = _safe_float(metrics.get("collect_rate"))
    engagement_rate = _safe_float(metrics.get("engagement_rate"))
    cluster_size = _safe_float(item.get("cluster_size"), default=1.0)

    growth = ((collect_rate * 3.0) + engagement_rate) * 1000
    if cluster_size > 1:
        growth *= 1 + min(cluster_size - 1, 5) * 0.1
    return round(growth, 2)


def _safe_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_float(value: Any, *, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_dashboard_item(product: dict[str, Any]) -> DashboardItem:
    return DashboardItem(
        id=product["id"],
        rank=product["rank"],
        name_en=product["name_en"],
        name_ko=product["name_ko"],
        category=product["category"],
        trend_status=product["trend_status"],
        growth_rate=product["growth_rate"],
        trend_score=product["trend_score"],
        image_url=product["image_url"],
        insight=product["insight"],
    )


def _find_mvp_product(product_id: str) -> dict[str, Any]:
    for product in MVP_PRODUCTS:
        if product["id"] == product_id:
            return product
    raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")


def _budget_to_max_price_krw(budget: str | None) -> int | None:
    if not budget:
        return None

    budget_map = {
        "under_300k": 8_000,
        "under_1m": 12_000,
        "over_1m": 20_000,
        "30만 미만": 8_000,
        "100만 미만": 12_000,
        "100만 이상": 20_000,
    }
    return budget_map.get(budget)


def _build_recommendation_reason(
    product: dict[str, Any],
    category: str | None,
    budget: str | None,
) -> str:
    reasons = [product["insight"]]

    if category and product["category"] == category:
        reasons.append("온보딩에서 선택한 관심 카테고리와 일치합니다.")
    if budget:
        reasons.append("선택한 예산 구간에서 테스트 판매하기 좋은 가격대입니다.")

    return " ".join(reasons)


def calculate_margin(
    purchase_price_krw: int,
    shipping_fee_vnd: int | None,
    international_shipping_fee_vnd: int,
    local_handling_fee_vnd: int,
    import_duty_rate: float,
    vat_rate: float,
    shopee_fee_rate: float,
    target_margin_rate: float,
) -> MarginResult:
    denominator = 1 - shopee_fee_rate - target_margin_rate
    if denominator <= 0:
        raise HTTPException(
            status_code=400,
            detail="수수료율과 목표 마진율의 합은 1보다 작아야 합니다.",
        )

    purchase_price_vnd = int(purchase_price_krw * KRW_TO_VND)
    effective_shipping_fee_vnd = (
        shipping_fee_vnd
        if shipping_fee_vnd is not None
        else international_shipping_fee_vnd + local_handling_fee_vnd
    )

    if shipping_fee_vnd is not None:
        international_shipping_fee_vnd = shipping_fee_vnd
        local_handling_fee_vnd = 0

    customs_base_vnd = purchase_price_vnd + international_shipping_fee_vnd
    import_duty_vnd = int(customs_base_vnd * import_duty_rate)
    vat_vnd = int((customs_base_vnd + import_duty_vnd) * vat_rate)
    landed_cost_vnd = purchase_price_vnd + effective_shipping_fee_vnd + import_duty_vnd + vat_vnd

    recommended_price_vnd = int(landed_cost_vnd / denominator)
    shopee_fee_vnd = int(recommended_price_vnd * shopee_fee_rate)
    expected_profit_vnd = recommended_price_vnd - landed_cost_vnd - shopee_fee_vnd

    return MarginResult(
        purchase_price_krw=purchase_price_krw,
        purchase_price_vnd=purchase_price_vnd,
        shipping_fee_vnd=effective_shipping_fee_vnd,
        international_shipping_fee_vnd=international_shipping_fee_vnd,
        local_handling_fee_vnd=local_handling_fee_vnd,
        import_duty_rate=import_duty_rate,
        import_duty_vnd=import_duty_vnd,
        vat_rate=vat_rate,
        vat_vnd=vat_vnd,
        landed_cost_vnd=landed_cost_vnd,
        shopee_fee_rate=shopee_fee_rate,
        shopee_fee_vnd=shopee_fee_vnd,
        target_margin_rate=target_margin_rate,
        recommended_price_vnd=recommended_price_vnd,
        expected_profit_vnd=expected_profit_vnd,
        expected_margin_rate=round(expected_profit_vnd / recommended_price_vnd, 4),
    )
