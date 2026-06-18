# Trend-to-Cart MVP API Spec

프론트엔드 연동을 위한 MVP API 명세입니다.

현재 백엔드는 로그인과 DB 없이 동작합니다. 온보딩 선택값과 관심 상품 상태는 프론트엔드의 `LocalStorage`에서 관리하고, 백엔드는 화면에 필요한 데이터를 반환하는 stateless API 역할을 합니다.

## Base URL

로컬 개발 기준:

```text
http://127.0.0.1:8000
```

Swagger 문서:

```text
http://127.0.0.1:8000/docs
```

## 공통 약속

### Category

온보딩 관심 카테고리와 상품 카테고리는 아래 문자열을 사용합니다.

```text
skincare
makeup
hair_body
```

### Budget

온보딩 예산 값은 아래 문자열을 사용합니다.

```text
under_300k
under_1m
over_1m
```

### Product ID

현재 MVP Mock 상품 ID입니다.

```text
sku-001
sku-002
sku-003
sku-004
sku-005
```

## 프론트 연결 우선순위

1차 MVP 유저 플로우 연결에 필요한 API:

```text
GET  /api/dashboard
GET  /api/trends/recommendations
GET  /api/trends/{product_id}/detail
POST /api/listings/generate
```

2차 데모 또는 백엔드 AI 파이프라인 검증용 API:

```text
POST /api/process-trend
```

## 전체 유저 플로우

```text
웰컴/온보딩
→ 프론트가 category, budget, experience를 LocalStorage에 저장
→ 홈 화면에서 /api/dashboard 호출
→ 트렌드 추천 탭에서 /api/trends/recommendations 호출
→ 상품 클릭 시 /api/trends/{product_id}/detail 호출
→ 리스팅 탭에서 /api/listings/generate 호출
```

---

# 1. Server Health

## `GET /health`

백엔드 서버 상태와 Naver/Gemini API 키 설정 여부를 확인합니다.

## Response

```json
{
  "status": "ok",
  "naver_configured": true,
  "gemini_configured": true
}
```

---

# 2. Home Dashboard

## `GET /api/dashboard`

홈 대시보드에 필요한 트렌드 포착률, Top 트렌드, 급상승 SKU 목록을 반환합니다.

## Request

Query parameter 없음.

## Response

```json
{
  "trend_capture_rate": 84.5,
  "trend_capture_label": "최근 30일 기준 Mock 포착률",
  "market": "Vietnam K-beauty",
  "top_trends": [
    {
      "id": "sku-001",
      "rank": 1,
      "name_en": "Glass Skin Serum",
      "name_ko": "글래스 스킨 세럼",
      "category": "skincare",
      "trend_status": "EARLY_SIGNAL",
      "growth_rate": 184.5,
      "trend_score": 92,
      "image_url": "https://placehold.co/400x400?text=Serum",
      "insight": "베트남 뷰티 콘텐츠에서 맑고 촉촉한 피부 표현 수요가 강하게 보입니다."
    }
  ],
  "rising_skus": [
    {
      "id": "sku-001",
      "rank": 1,
      "name_en": "Glass Skin Serum",
      "name_ko": "글래스 스킨 세럼",
      "category": "skincare",
      "trend_status": "EARLY_SIGNAL",
      "growth_rate": 184.5,
      "trend_score": 92,
      "image_url": "https://placehold.co/400x400?text=Serum",
      "insight": "베트남 뷰티 콘텐츠에서 맑고 촉촉한 피부 표현 수요가 강하게 보입니다."
    }
  ]
}
```

## 프론트 사용 위치

- 홈 대시보드
- 트렌드 포착률 카드
- 실시간 K-Beauty 베트남 트렌드 리스트
- 급상승 SKU 리스트

## 클릭 플로우

급상승 SKU를 클릭하면 해당 상품의 `id`로 상세 API를 호출합니다.

```text
GET /api/trends/sku-001/detail
```

---

# 3. Personalized Recommendations

## `GET /api/trends/recommendations`

온보딩에서 선택한 카테고리와 예산을 기준으로 추천 상품 목록을 반환합니다.

## Query Parameters

| Name | Type | Required | Description |
| --- | --- | --- | --- |
| `category` | string | No | 온보딩 관심 카테고리 |
| `budget` | string | No | 온보딩 예산 구간 |

## Example Request

```text
GET /api/trends/recommendations?category=skincare&budget=under_1m
```

## Response

```json
{
  "onboarding": {
    "category": "skincare",
    "budget": "under_1m"
  },
  "recommendations": [
    {
      "id": "sku-002",
      "rank": 2,
      "name_en": "Tone-up Sun Cream",
      "name_ko": "톤업 선크림",
      "category": "skincare",
      "trend_status": "PEAK",
      "growth_rate": 142.8,
      "trend_score": 88,
      "source_price_krw": 9500,
      "image_url": "https://placehold.co/400x400?text=Sun+Cream",
      "search_keyword_ko": "톤업 선크림",
      "trend_keywords": ["tone up", "sun care", "daily makeup"],
      "insight": "고온다습한 날씨와 자연스러운 톤 보정 니즈가 같이 나타납니다.",
      "recommendation_reason": "고온다습한 날씨와 자연스러운 톤 보정 니즈가 같이 나타납니다. 온보딩에서 선택한 관심 카테고리와 일치합니다. 선택한 예산 구간에서 테스트 판매하기 좋은 가격대입니다."
    }
  ]
}
```

## 프론트 사용 위치

- 트렌드 / 제품 추천 탭
- 온보딩 값 기반 추천 리스트

## 프론트 처리 예시

```js
const category = localStorage.getItem("category");
const budget = localStorage.getItem("budget");

const response = await fetch(
  `http://127.0.0.1:8000/api/trends/recommendations?category=${category}&budget=${budget}`
);
const data = await response.json();
```

---

# 4. Product Detail + Margin

## `GET /api/trends/{product_id}/detail`

특정 상품의 상세 정보, 트렌드 근거, 마진 계산 결과를 반환합니다.

## Path Parameters

| Name | Type | Required | Description |
| --- | --- | --- | --- |
| `product_id` | string | Yes | 상품 ID |

## Query Parameters

| Name | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `purchase_price_krw` | number | No | 상품 Mock 가격 | 매입가 |
| `shipping_fee_vnd` | number | No | `35000` | 배송비 |
| `shopee_fee_rate` | number | No | `0.08` | Shopee 수수료율 |
| `target_margin_rate` | number | No | `0.25` | 목표 마진율 |

## Example Request

```text
GET /api/trends/sku-001/detail
```

매입가를 프론트에서 입력받는 경우:

```text
GET /api/trends/sku-001/detail?purchase_price_krw=12000&target_margin_rate=0.25
```

## Response

```json
{
  "product": {
    "id": "sku-001",
    "rank": 1,
    "name_en": "Glass Skin Serum",
    "name_ko": "글래스 스킨 세럼",
    "category": "skincare",
    "trend_status": "EARLY_SIGNAL",
    "growth_rate": 184.5,
    "trend_score": 92,
    "source_price_krw": 12000,
    "image_url": "https://placehold.co/400x400?text=Serum",
    "search_keyword_ko": "광채 세럼",
    "trend_keywords": ["glass skin", "goclamdep", "myphamhan"],
    "insight": "베트남 뷰티 콘텐츠에서 맑고 촉촉한 피부 표현 수요가 강하게 보입니다."
  },
  "hype_metrics": {
    "tiktok_mentions_7d": 12915,
    "mention_growth_rate": 184.5,
    "trend_score": 92,
    "early_signal_label": "EARLY_SIGNAL",
    "evidence_signals": [
      "growth_rate=184.5%",
      "trend_score=92",
      "keywords=glass skin, goclamdep, myphamhan"
    ],
    "insight_summary_ko": "베트남 뷰티 콘텐츠에서 맑고 촉촉한 피부 표현 수요가 강하게 보입니다."
  },
  "margin": {
    "purchase_price_krw": 12000,
    "purchase_price_vnd": 222000,
    "shipping_fee_vnd": 35000,
    "shopee_fee_rate": 0.08,
    "target_margin_rate": 0.25,
    "recommended_price_vnd": 383582,
    "expected_profit_vnd": 95896,
    "expected_margin_rate": 0.25
  }
}
```

## 프론트 사용 위치

- 급상승 SKU 클릭 후 상세 페이지
- 트렌드 상세 분석
- 상품 상세 내부 마진 계산기

---

# 5. Generate Vietnamese Listing

## `POST /api/listings/generate`

상품 정보를 받아 베트남어 Shopee 리스팅 문구와 마진 계산 결과를 반환합니다.

## Request Body

```json
{
  "product_name_ko": "글래스 스킨 세럼",
  "product_name_en": "Glass Skin Serum",
  "search_keyword_ko": "광채 세럼",
  "source_price_krw": 12000,
  "trend_text": "Mỹ phẩm Hàn Quốc...",
  "trend_hashtags": ["glassskin", "myphamhan", "goclamdep"]
}
```

## Request Fields

| Name | Type | Required | Description |
| --- | --- | --- | --- |
| `product_name_ko` | string | Yes | 한국어 상품명 |
| `product_name_en` | string | No | 영어 상품명 |
| `search_keyword_ko` | string | No | 네이버 검색/소싱 키워드 |
| `source_price_krw` | number | No | 매입가 |
| `trend_text` | string | No | 참고할 트렌드 문장 |
| `trend_hashtags` | string[] | No | 참고할 해시태그 |

## Response

```json
{
  "listing": {
    "title_vi": "Mỹ phẩm Hàn Quốc 광채 세럼 - Da sáng, kết cấu nhẹ",
    "description_vi": "Sản phẩm từ Hàn Quốc: 글래스 스킨 세럼. Phù hợp routine chăm sóc da hàng ngày. Tham khảo giá khoảng 12,000 KRW.",
    "hashtags": ["#myphamhan", "#kbeauty", "#skincare", "#goclamdep"],
    "regulation_check_passed": true,
    "generation_mode": "gemini"
  },
  "margin": {
    "purchase_price_krw": 12000,
    "purchase_price_vnd": 222000,
    "shipping_fee_vnd": 35000,
    "shopee_fee_rate": 0.08,
    "target_margin_rate": 0.25,
    "recommended_price_vnd": 383582,
    "expected_profit_vnd": 95896,
    "expected_margin_rate": 0.25
  }
}
```

## 프론트 사용 위치

- 리스팅 탭
- 상품 선택 후 리스팅 생성 버튼
- 베트남어 제목/설명/해시태그 결과 표시
- 권장 판매가 및 예상 수익 표시

---

# 6. Raw TikTok Mock Data Pipeline

## `POST /api/process-trend`

TikTok raw JSON을 받아 전처리, AI 트렌드 분석, Naver 소싱, 베트남어 리스팅 생성을 한 번에 실행합니다.

현재 MVP의 필수 화면 API라기보다는 백엔드 AI 파이프라인 검증 및 발표 데모용 API입니다.

## Request Body

```json
{
  "id": "7360668156622294279",
  "text": "Mỹ phẩm Hàn Quốc không phải lúc nào cũng hợp, nhưng mình thì rất hợp em này #goclamdep",
  "textLanguage": "vi",
  "createTimeISO": "2024-04-22T12:31:50.000Z",
  "isAd": false,
  "authorMeta": {
    "id": "6996900384061817882",
    "name": "giadinhhanna",
    "fans": 420800
  },
  "webVideoUrl": "https://www.tiktok.com/@giadinhhanna/video/7360668156622294279",
  "diggCount": 2658,
  "shareCount": 28,
  "playCount": 123100,
  "collectCount": 149,
  "commentCount": 84,
  "hashtags": [
    { "name": "goclamdep" },
    { "name": "dailyvlog" }
  ],
  "searchHashtag": {
    "name": "myphamhan",
    "views": 26800000
  }
}
```

## Response 핵심 구조

```json
{
  "post_id": "7360668156622294279",
  "preprocess_source": "team3_raw",
  "features": {
    "engagement_rate": 0.022502,
    "collect_rate": 0.00121
  },
  "trend_analysis": {
    "z_score": -193.0,
    "is_hot_trend": false,
    "scoring_method": "z_score_v1"
  },
  "ai_insight": {
    "hidden_cosmetic_trend": "General K-beauty discovery",
    "product_category": "skincare",
    "search_keyword_ko": "한국 화장품",
    "early_signal_label": "EARLY_SIGNAL",
    "confidence": 0.45,
    "insight_summary_ko": "AI가 트렌드 가능성을 감지했습니다.",
    "generation_mode": "gemini"
  },
  "sourcing": {
    "keyword": "한국 화장품",
    "product_name": "...",
    "lowest_price_krw": 12000,
    "link": "...",
    "source": "naver_shopping"
  },
  "listing": {
    "title_vi": "...",
    "description_vi": "...",
    "hashtags": ["#myphamhan"],
    "regulation_check_passed": true,
    "generation_mode": "gemini"
  }
}
```

---

# Error Response

상품 ID를 찾을 수 없는 경우:

```json
{
  "detail": "상품을 찾을 수 없습니다."
}
```

잘못된 마진 계산 입력인 경우:

```json
{
  "detail": "수수료율과 목표 마진율의 합은 1보다 작아야 합니다."
}
```

TikTok raw JSON 형식이 맞지 않는 경우:

```json
{
  "detail": "지원하지 않는 JSON 형식입니다. 팀원3(id+diggCount+playCount) 또는 legacy(post_id+likes) 필요"
}
```

---

# 프론트 담당자에게 확인 필요한 사항

1. 온보딩 `category`, `budget` 값을 위 문자열로 맞출 수 있는지
2. 상품 카드 클릭 시 `product.id`를 상세 페이지로 넘길 수 있는지
3. 리스팅 생성 버튼에서 `product_name_ko`, `source_price_krw`, `search_keyword_ko`를 body로 보낼 수 있는지
4. `image_url`은 현재 placeholder이므로 프론트에서 이미지 fallback 처리가 필요한지
5. `/api/process-trend`는 필수 화면 API가 아니라 발표용 AI 파이프라인 데모로 둘지
