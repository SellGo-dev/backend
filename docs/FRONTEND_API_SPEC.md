# Trend-to-Cart Frontend API Spec

프론트엔드 연동용 최종 MVP API 명세입니다.

현재 백엔드는 **로그인 없음 / DB 없음 / stateless API** 구조입니다. 온보딩 선택값과 관심 상품 상태는 프론트엔드의 `LocalStorage`에서 관리하고, 백엔드는 화면에 필요한 데이터와 AI 생성 결과를 JSON으로 반환합니다.

## Base URL

```text
http://127.0.0.1:8000
```

Swagger 문서:

```text
http://127.0.0.1:8000/docs
```

## 프론트 연결 우선순위

1차 MVP 화면 연결에 필요한 API:

```text
GET  /api/dashboard
GET  /api/trends/recommendations
GET  /api/trends/{product_id}/detail
POST /api/listings/generate
```

발표/검증용 AI 파이프라인 API:

```text
POST /api/process-trend
```

## 공통 값 약속

### Category

```text
skincare
makeup
hair_body
```

### Budget

```text
under_300k
under_1m
over_1m
```

### Product ID

현재 Mock 상품 ID:

```text
sku-001
sku-002
sku-003
sku-004
sku-005
```

## 전체 유저 플로우 기준 API 매핑

```text
온보딩 완료
→ 프론트가 category, budget, experience를 LocalStorage에 저장

홈 탭
→ GET /api/dashboard

트렌드/추천 탭
→ GET /api/trends/recommendations?category={category}&budget={budget}

상품 카드 클릭
→ GET /api/trends/{product_id}/detail

리스팅 탭 또는 리스팅 생성 버튼
→ POST /api/listings/generate
```

설정 탭은 백엔드 API 없이 프론트 `LocalStorage` 값을 표시하면 됩니다.

---

# 1. Health Check

## `GET /health`

백엔드 서버 상태와 Naver/Gemini API 키 로드 여부를 확인합니다.

## Response

```json
{
  "status": "ok",
  "naver_configured": true,
  "gemini_configured": true
}
```

## 프론트 사용 여부

필수 화면 API는 아닙니다. 개발 중 서버 연결 확인용으로 사용하면 됩니다.

---

# 2. Home Dashboard API

## `GET /api/dashboard`

홈 대시보드에 필요한 데이터를 반환합니다.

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

## 주요 필드

| Field | Description |
| --- | --- |
| `trend_capture_rate` | 트렌드 포착률 카드에 표시 |
| `top_trends` | 홈의 베트남 K-beauty 트렌드 리스트 |
| `rising_skus` | 급상승 SKU 리스트 |
| `id` | 상품 상세 API 호출에 사용 |
| `trend_status` | `EARLY_SIGNAL`, `PEAK`, `WATCH` |
| `growth_rate` | 성장률 |
| `trend_score` | 트렌드 점수 |
| `insight` | 상품/트렌드 설명 |

## 화면 연결

급상승 SKU 또는 상품 카드를 클릭하면 `id`를 사용해 상세 API를 호출합니다.

```text
GET /api/trends/sku-001/detail
```

---

# 3. Recommendations API

## `GET /api/trends/recommendations`

온보딩에서 선택한 카테고리와 예산을 기준으로 추천 상품 목록을 반환합니다.

현재는 MVP Mock 상품 데이터를 필터링합니다. Gemini/Naver 분석 결과를 추천 API에 직접 연결하는 것은 추후 작업입니다.

## Query Parameters

| Name | Type | Required | Example | Description |
| --- | --- | --- | --- | --- |
| `category` | string | No | `skincare` | 온보딩 관심 카테고리 |
| `budget` | string | No | `under_1m` | 온보딩 예산 구간 |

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

## 프론트 처리 예시

```js
const category = localStorage.getItem("category");
const budget = localStorage.getItem("budget");

const response = await fetch(
  `http://127.0.0.1:8000/api/trends/recommendations?category=${category}&budget=${budget}`
);
const data = await response.json();
```

## 주요 필드

| Field | Description |
| --- | --- |
| `recommendations` | 추천 상품 카드 리스트 |
| `id` | 상세 페이지 이동 시 사용 |
| `name_ko` | 상품명 |
| `source_price_krw` | 매입가/소싱 가격 |
| `search_keyword_ko` | Naver 검색/리스팅 생성 참고 키워드 |
| `trend_keywords` | 트렌드 키워드 |
| `recommendation_reason` | 추천 이유 |

---

# 4. Product Detail + Margin API

## `GET /api/trends/{product_id}/detail`

특정 상품의 상세 정보, 트렌드 근거, 마진 계산 결과를 반환합니다.

## Path Parameters

| Name | Type | Required | Description |
| --- | --- | --- | --- |
| `product_id` | string | Yes | 상품 ID. 예: `sku-001` |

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

## 주요 필드

| Field | Description |
| --- | --- |
| `product` | 상품 기본 정보 |
| `hype_metrics` | 트렌드 근거/상세 분석 표시용 |
| `margin.recommended_price_vnd` | 권장 판매가 |
| `margin.expected_profit_vnd` | 예상 수익 |
| `margin.expected_margin_rate` | 예상 마진율 |

---

# 5. Listing Generation API

## `POST /api/listings/generate`

선택된 상품 정보를 받아 Shopee Vietnam에 올릴 베트남어 상품 리스팅을 생성합니다.

여기서 **리스팅**은 Shopee에 상품을 등록할 때 사용할 상품 제목, 설명, 해시태그를 의미합니다.

현재 이 API는 Naver 검색을 직접 수행하지 않습니다. 프론트가 넘긴 상품명과 매입가를 기준으로 리스팅과 마진을 생성합니다.

## Request Body

```json
{
  "product_name_ko": "글래스 스킨 세럼",
  "product_name_en": "Glass Skin Serum",
  "search_keyword_ko": "광채 세럼",
  "source_price_krw": 12000,
  "trend_text": "Mỹ phẩm Hàn Quốc đang được quan tâm trên TikTok",
  "trend_hashtags": ["myphamhan", "goclamdep", "kbeauty"]
}
```

## Request Fields

| Name | Type | Required | Description |
| --- | --- | --- | --- |
| `product_name_ko` | string | Yes | 한국어 상품명 |
| `product_name_en` | string | No | 영어 상품명 |
| `search_keyword_ko` | string | No | 검색/트렌드 키워드 |
| `source_price_krw` | number | No | 매입가. 기본값 `12000` |
| `trend_text` | string | No | 참고할 트렌드 문장 |
| `trend_hashtags` | string[] | No | 참고할 해시태그 |

## Response

```json
{
  "listing": {
    "title_vi": "글래스 스킨 세럼 Hàn Quốc - Dưỡng Da Căng Mướt, Sáng Khỏe Chuẩn Glass Skin",
    "description_vi": "Bạn đang tìm kiếm bí quyết sở hữu làn da căng bóng...",
    "hashtags": ["#myphamhan", "#goclamdep", "#kbeauty"],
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

## 주요 필드

| Field | Description |
| --- | --- |
| `listing.title_vi` | 베트남어 상품 제목 |
| `listing.description_vi` | 베트남어 상품 설명 |
| `listing.hashtags` | Shopee/TikTok Shop용 해시태그 |
| `listing.regulation_check_passed` | 규제어 필터 통과 여부 |
| `listing.generation_mode` | `gemini`면 실제 Gemini 생성, `mock`이면 fallback |
| `margin` | 매입가 기준 마진 계산 결과 |

## curl 테스트 예시

```bash
curl -X POST http://127.0.0.1:8000/api/listings/generate \
  -H "Content-Type: application/json" \
  -d '{
    "product_name_ko": "글래스 스킨 세럼",
    "product_name_en": "Glass Skin Serum",
    "search_keyword_ko": "광채 세럼",
    "source_price_krw": 12000,
    "trend_text": "Mỹ phẩm Hàn Quốc đang được quan tâm trên TikTok",
    "trend_hashtags": ["myphamhan", "goclamdep", "kbeauty"]
  }'
```

---

# 6. Raw Trend Pipeline API

## `POST /api/process-trend`

TikTok raw JSON을 받아 백엔드 AI 파이프라인을 한 번에 실행합니다.

이 API는 일반 화면 필수 API라기보다, 발표/검증용 API입니다.

실행되는 작업:

```text
TikTok raw JSON
→ 전처리
→ feature 계산
→ Z-score 보조 계산
→ Gemini 트렌드 인사이트 추출
→ Gemini가 Naver 검색 키워드 생성
→ Naver Shopping 실제 검색
→ 검색 상품 기반 Gemini 베트남어 리스팅 생성
```

## Request Body

`team3_raw_sample.json` 형식을 사용합니다.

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
    "z_score": -193.4858,
    "is_hot_trend": false,
    "scoring_method": "z_score_v1"
  },
  "ai_insight": {
    "hidden_cosmetic_trend": "Skin Barrier Strengthening",
    "product_category": "skincare",
    "search_keyword_ko": "피부 장벽 강화",
    "early_signal_label": "EARLY_SIGNAL",
    "confidence": 0.9,
    "generation_mode": "gemini"
  },
  "sourcing": {
    "keyword": "피부 장벽 강화",
    "product_name": "에스트라 세라마이드 인텐스 시트 마스크 1매, 1개",
    "lowest_price_krw": 260,
    "link": "https://search.shopping.naver.com/catalog/51929239348",
    "source": "naver_shopping"
  },
  "listing": {
    "title_vi": "Mặt Nạ Giấy AESTURA Ceramide Intense...",
    "description_vi": "Đúng là mỹ phẩm Hàn Quốc...",
    "hashtags": ["#AESTURA", "#MatNaCeramide"],
    "regulation_check_passed": true,
    "generation_mode": "gemini"
  }
}
```

## 성공 확인 기준

```text
ai_insight.generation_mode = gemini
sourcing.source = naver_shopping
listing.generation_mode = gemini
```

## curl 테스트 예시

```bash
curl -X POST "http://127.0.0.1:8000/api/process-trend" \
  -H "Content-Type: application/json" \
  --data @team3_raw_sample.json
```

---

# 7. Error Response

상품 ID를 찾을 수 없는 경우:

```json
{
  "detail": "상품을 찾을 수 없습니다."
}
```

마진 계산 입력이 잘못된 경우:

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

# 8. 프론트 담당자 확인 필요 사항

1. 온보딩 값 저장 key와 API query 값 매칭
   - `category`: `skincare`, `makeup`, `hair_body`
   - `budget`: `under_300k`, `under_1m`, `over_1m`

2. 상품 카드 클릭 시 `product.id`를 상세 페이지로 넘길 수 있는지

3. 리스팅 생성 버튼에서 아래 값을 request body로 보낼 수 있는지
   - `product_name_ko`
   - `product_name_en`
   - `search_keyword_ko`
   - `source_price_krw`
   - `trend_text`
   - `trend_hashtags`

4. `image_url`은 현재 placeholder이므로 프론트 이미지 fallback 처리가 필요한지

5. `/api/process-trend`를 실제 화면에 붙일지, 발표용 백엔드 파이프라인 데모로만 둘지

---

# 9. 현재 API 구현상 주의점

1. `/api/trends/recommendations`는 현재 Mock 상품 데이터를 반환합니다.

2. `/api/listings/generate`는 Naver 검색을 직접 하지 않습니다. 선택된 상품/매입가를 받아 리스팅과 마진을 생성합니다.

3. `/api/process-trend`는 Naver API를 실제 호출합니다.

4. Gemini 생성이 실패하면 일부 API는 `generation_mode = "mock"` 또는 `fallback`으로 응답할 수 있습니다.

5. 대시보드의 `trend_capture_rate`는 현재 Mock 값입니다. 실제 hit rate 계산은 DynamoDB 저장 이후 구현 예정입니다.
