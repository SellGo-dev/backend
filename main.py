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
from pydantic import BaseModel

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

# ---------------------------------------------------------------------------
# 응답 스키마
# ---------------------------------------------------------------------------


class ZScoreResult(BaseModel):
    engagement_rate: float
    log_er: float
    z_score: float
    is_hot_trend: bool
    collect_rate: float
    scoring_method: str = "z_score_v1"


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


class ProcessTrendResponse(BaseModel):
    post_id: str
    preprocess_source: str
    features: TrendFeatures
    display: TrendDisplayMeta
    trend_analysis: ZScoreResult
    sourcing: SourcingResult
    listing: ListingResult


# ---------------------------------------------------------------------------
# 모듈 1: 트렌드 점수화 (현재 Z-Score — features 기반, 교체 용이)
# ---------------------------------------------------------------------------

POPULATION_MEAN_LOG_ER = 0.08
POPULATION_STD_LOG_ER = 0.02
Z_SCORE_HOT_THRESHOLD = 1.5


def calculate_z_score(log_er: float, mean: float = POPULATION_MEAN_LOG_ER, std: float = POPULATION_STD_LOG_ER) -> float:
    if std == 0:
        raise ValueError("표준편차는 0이 될 수 없습니다.")
    return (log_er - mean) / std


def score_trend(features: TrendFeatures) -> ZScoreResult:
    """향후 이 함수만 바꿔 percentile / ML / Gemini 점수 등으로 교체."""
    z = calculate_z_score(features.log_er)
    return ZScoreResult(
        engagement_rate=features.engagement_rate,
        log_er=features.log_er,
        z_score=round(z, 4),
        is_hot_trend=z >= Z_SCORE_HOT_THRESHOLD,
        collect_rate=features.collect_rate,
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


def run_sourcing_module(trend: NormalizedTrend) -> SourcingResult:
    keyword = extract_product_keyword(trend)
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
        text = (response.text or "").strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE)
        data = json.loads(text)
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
    sourcing = run_sourcing_module(trend)
    listing = run_listing_module(sourcing, trend)

    return ProcessTrendResponse(
        post_id=trend.post_id,
        preprocess_source=preprocessed.source,
        features=preprocessed.features,
        display=preprocessed.display,
        trend_analysis=analysis,
        sourcing=sourcing,
        listing=listing,
    )


# ---------------------------------------------------------------------------
# API 엔드포인트
# ---------------------------------------------------------------------------


@app.get("/health")
def health_check() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "naver_configured": settings.naver_configured,
        "gemini_configured": settings.gemini_configured,
    }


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
