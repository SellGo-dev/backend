"""
Trend-to-Cart FastAPI 백엔드

파이프라인: Raw JSON(팀원3) → 전처리 → Feature 추출 → 점수화 → 네이버 소싱 → 베트남 리스팅
"""

from __future__ import annotations

import json
import re
from typing import Any

import requests
from fastapi import FastAPI, HTTPException, Query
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
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# MVP Mock 데이터
# ---------------------------------------------------------------------------

KRW_TO_VND = 18.5
DEFAULT_SHIPPING_FEE_VND = 35_000
DEFAULT_SHOPEE_FEE_RATE = 0.08
DEFAULT_TARGET_MARGIN_RATE = 0.25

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
    source: str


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
    shopee_fee_rate: float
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
    if settings.gemini_configured:
        insight = _generate_trend_insight_with_gemini(trend, features)
        if insight:
            return insight

    return _fallback_trend_insight(trend, features)


def _generate_trend_insight_with_gemini(
    trend: NormalizedTrend,
    features: TrendFeatures,
) -> AITrendInsight | None:
    try:
        import google.generativeai as genai

        settings = get_settings()
        genai.configure(api_key=settings.gemini_api_key)
        model = genai.GenerativeModel("gemini-1.5-flash")
        prompt = TREND_INSIGHT_PROMPT_TEMPLATE.format(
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
        response = model.generate_content(prompt)
        data = _parse_json_object(response.text or "")
        if not data:
            return None

        return AITrendInsight(
            hidden_cosmetic_trend=str(data.get("hidden_cosmetic_trend") or "K-beauty interest"),
            product_category=str(data.get("product_category") or "other"),
            search_keyword_ko=str(data.get("search_keyword_ko") or "한국 화장품"),
            vietnamese_trend_keywords=_string_list(data.get("vietnamese_trend_keywords")),
            evidence_signals=_string_list(data.get("evidence_signals")),
            early_signal_label=str(data.get("early_signal_label") or "WATCH"),
            confidence=_bounded_float(data.get("confidence"), default=0.5),
            insight_summary_ko=str(data.get("insight_summary_ko") or "AI가 트렌드 가능성을 감지했습니다."),
            generation_mode="gemini",
        )
    except Exception:
        return None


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

# 크롤 해시태그 → 한국어 쇼핑 검색어 (Gemini 미사용 시 fallback)
HASHTAG_KEYWORD_FALLBACK: dict[str, str] = {
    "myphamhan": "한국 화장품",
    "goclamdep": "뷰티",
    "skincare": "스킨케어",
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

    if re.search(r"mỹ phẩm|my pham|화장품|skincare|serum|k-beauty|kbeauty", trend.text, re.I):
        return "한국 화장품"

    return "한국 화장품"


def _extract_keyword_with_gemini(trend: NormalizedTrend) -> str | None:
    try:
        import google.generativeai as genai

        settings = get_settings()
        genai.configure(api_key=settings.gemini_api_key)
        model = genai.GenerativeModel("gemini-1.5-flash")
        prompt = (
            "아래 베트남 TikTok 뷰티 게시물에서 네이버 쇼핑 검색에 쓸 "
            "한국어 상품 키워드 1개만 출력하세요. 다른 설명 없이 키워드만.\n\n"
            f"본문: {trend.text}\n"
            f"해시태그: {', '.join(trend.hashtag_names)}\n"
            f"검색 해시태그: {trend.search_hashtag or ''}"
        )
        response = model.generate_content(prompt)
        keyword = (response.text or "").strip().split("\n")[0].strip('"\' ')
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
        params = {"query": keyword, "display": 10, "sort": "asc"}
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
                cheapest = min(items, key=lambda item: int(item.get("lprice", 0) or 0))
                return {
                    "keyword": keyword,
                    "product_name": _strip_html(cheapest.get("title", keyword)),
                    "lowest_price_krw": int(cheapest.get("lprice", 0) or 0),
                    "link": cheapest.get("link", ""),
                    "source": "naver_shopping",
                }
        except requests.RequestException:
            pass

    return {
        "keyword": keyword,
        "product_name": f"[Mock] {keyword} 프리미엄",
        "lowest_price_krw": 12000,
        "link": "https://shopping.naver.com/mock/product",
        "source": "naver_shopping_mock",
    }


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
        source=raw["source"],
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
]

LISTING_SYSTEM_PROMPT_TEMPLATE = """You are a Vietnamese e-commerce copywriter for cosmetics.
Write Shopee/TikTok Shop listing copy in natural Vietnamese.

STRICT RULES — never use these regulated phrases:
{banned_words_block}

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


def _generate_listing_with_gemini(system_prompt: str) -> ListingResult | None:
    try:
        import google.generativeai as genai

        settings = get_settings()
        genai.configure(api_key=settings.gemini_api_key)
        model = genai.GenerativeModel("gemini-1.5-flash")
        response = model.generate_content(system_prompt)
        data = _parse_json_object(response.text or "")
        if not data:
            return None
        hashtags = data.get("hashtags") or []
        if isinstance(hashtags, list):
            hashtags = [str(h) for h in hashtags]
        return ListingResult(
            title_vi=str(data.get("title_vi", "")),
            description_vi=str(data.get("description_vi", "")),
            hashtags=hashtags,
            regulation_check_passed=True,
            generation_mode="gemini",
        )
    except Exception:
        return None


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
    shipping_fee_vnd: int = Query(default=DEFAULT_SHIPPING_FEE_VND, ge=0),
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
            shipping_fee_vnd=DEFAULT_SHIPPING_FEE_VND,
            shopee_fee_rate=DEFAULT_SHOPEE_FEE_RATE,
            target_margin_rate=DEFAULT_TARGET_MARGIN_RATE,
        ),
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
    shipping_fee_vnd: int,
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
    recommended_price_vnd = int((purchase_price_vnd + shipping_fee_vnd) / denominator)
    shopee_fee_vnd = int(recommended_price_vnd * shopee_fee_rate)
    expected_profit_vnd = recommended_price_vnd - purchase_price_vnd - shipping_fee_vnd - shopee_fee_vnd

    return MarginResult(
        purchase_price_krw=purchase_price_krw,
        purchase_price_vnd=purchase_price_vnd,
        shipping_fee_vnd=shipping_fee_vnd,
        shopee_fee_rate=shopee_fee_rate,
        target_margin_rate=target_margin_rate,
        recommended_price_vnd=recommended_price_vnd,
        expected_profit_vnd=expected_profit_vnd,
        expected_margin_rate=round(expected_profit_vnd / recommended_price_vnd, 4),
    )
