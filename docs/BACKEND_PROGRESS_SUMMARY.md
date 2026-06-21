# Trend-to-Cart Backend Progress Summary

팀 공유용 백엔드 진행 상황 정리 문서입니다.



기존 구조에서는 트렌드 판단이 주로 `Z-score`에 의존했습니다.

다만 Z-score의 평균/표준편차 값이 실제 데이터셋 기반이 아니라 임시 상수였기 때문에, 신뢰도 높은 트렌드 판단 지표로 사용하기에는 한계가 있었습니다.

## 2. 변경된 핵심 방향

Z-score를 완전히 제거하지 않고, **보조 지표**로 남겼습니다.

대신 실제 트렌드 해석은 **Gemini LLM 기반 `ai_insight`**가 담당하도록 변경했습니다.

현재 백엔드 AI 파이프라인은 다음과 같습니다. 

// 이게 먼말이냐면 긁어온 데이터 early signal 인지 판단하는거 원래 z score 이란걸 썼는데 그게 아니라 gemini 호출해서 애가 긁어온 데이터에서 유의미한 데이터(네이버 쇼핑 api 사용할때 사용할 데이터)를 찾는걸로 바꿨다는거임.

```text
TikTok raw JSON
→ preprocess.py에서 표준 형식으로 정리
→ engagement_rate, collect_rate 등 feature 계산
→ Z-score 보조 계산
→ Gemini가 숨은 코스메틱 트렌드 추출
→ Gemini가 Naver 검색 키워드 생성
→ Naver Shopping API로 상품 검색
→ 검색된 상품 기반 Gemini 베트남어 리스팅 생성
→ JSON 응답 반환
```
// 이게 지금 시스템 흐름. 유저플로우가 아니라 우리 네비게이터에서 트렌드 칸에 표시할 우리 서비스 핵심데이터 뽑는 과정

## 3. Gemini 기반 트렌드 인사이트 추가

새로 추가된 `ai_insight`는 TikTok 데이터에서 아래 정보를 추출합니다.
//요 ai_insight 라는게 위에서 말한 틱톡에서 긁어온 데이터에서 유의미한 데이터 뽑는거
// 유의미한 데이터 뽑는데 아래에 있는 형식으로 뽑겠다는 말임

| Field | Description |
| --- | --- |
| `hidden_cosmetic_trend` | 숨은 코스메틱 트렌드 |
| `product_category` | 상품 카테고리 |
| `search_keyword_ko` | Naver 검색용 한국어 키워드 |
| `vietnamese_trend_keywords` | 베트남 트렌드 키워드 |
| `evidence_signals` | 판단 근거 |
| `early_signal_label` | `EARLY_SIGNAL` / `WATCH` / `NOT_RELEVANT` |
| `confidence` | 신뢰도 |
| `insight_summary_ko` | 한국어 인사이트 요약 |
| `generation_mode` | `gemini` / `fallback` |

예시:

```json
{
  "hidden_cosmetic_trend": "Skin Barrier Strengthening",
  "product_category": "skincare",
  "search_keyword_ko": "피부 장벽 강화",
  "early_signal_label": "EARLY_SIGNAL",
  "confidence": 0.9,
  "generation_mode": "gemini"
}
```


## 5. 프론트 연동용 API 추가

프론트 유저 플로우에 맞춰 MVP API를 추가했습니다.

//요거는 예원님만 보면 될 것 같습니다. 
//페이지별로 호출해야하는 핵심 api 들입니다.

```text
GET  /api/dashboard
GET  /api/trends/recommendations
GET  /api/trends/{product_id}/detail
POST /api/listings/generate
POST /api/process-trend
```

프론트 전달용 API 명세 문서도 추가했습니다.

```text
docs/FRONTEND_API_SPEC.md
```

## 7. 현재 지원하는 기능

### 7.1 서버 상태 확인

```text
GET /health
```

Naver/Gemini API 키가 로드됐는지 확인할 수 있습니다.

### 7.2 홈 대시보드 데이터 제공

```text
GET /api/dashboard
```

현재 Mock 기반으로 다음 데이터를 제공합니다.

```text
트렌드 포착률
Top 트렌드
급상승 SKU
```

### 7.3 개인화 추천 상품 제공

```text
GET /api/trends/recommendations
```

온보딩 값인 `category`, `budget`을 받아 Mock 상품 리스트를 필터링합니다.

예:

```text
/api/trends/recommendations?category=skincare&budget=under_1m
```

### 7.4 상품 상세 + 마진 계산

```text
GET /api/trends/{product_id}/detail
```

상품 상세 정보, 트렌드 근거, 마진 계산 결과를 반환합니다.

### 7.5 베트남어 Shopee 리스팅 생성

```text
POST /api/listings/generate
```

선택된 상품 정보를 기반으로 Gemini가 베트남어 상품 제목, 설명, 해시태그를 생성합니다.

동시에 매입가 기준 마진 계산 결과도 반환합니다.

### 7.6 TikTok raw data 기반 전체 AI 파이프라인

```text
POST /api/process-trend
```

TikTok raw JSON을 입력하면 아래 과정을 한 번에 실행합니다.

```text
전처리
→ feature 계산
→ Gemini 트렌드 인사이트 추출
→ Naver 상품 소싱
→ Gemini 리스팅 생성
```

### 7.7 베트남 화장품 규제어 필터링

규제어 사전은 현재 코드에 하드코딩되어 있습니다.

```text
điều trị
cam kết
chữa khỏi
100%
tức thì
thay thế thuốc
```

이 표현들을 Gemini 프롬프트에 금지어로 전달하고, 생성 결과에서도 검사합니다.

## 8. 추가 구현이 필요한 것

### 8.1 프론트와 실제 API 필드명 최종 합의

현재 백엔드 기준 API 명세는 작성되어 있습니다.

프론트가 실제 화면에서 사용하는 필드명과 맞춰야 합니다.

확인 필요:

```text
category 값
budget 값
상품 카드에서 사용할 필드
상품 상세 페이지 이동 방식
리스팅 생성 버튼에서 보낼 body 구조
```

### 8.2 추천 API와 Gemini/Naver 파이프라인 연결

현재 `/api/trends/recommendations`는 Mock 상품 데이터를 사용합니다.

Gemini가 분석한 결과가 추천 API에 직접 반영되지는 않습니다.

향후 구조:

```text
TikTok/Instagram 데이터 분석 결과
→ Gemini ai_insight
→ Naver 소싱 결과
→ 추천 상품 JSON으로 변환
→ /api/trends/recommendations에서 제공
```

### 8.3 Naver 소싱 품질 개선

현재 Naver API는 최저가 상품을 단순 선택합니다.

테스트 결과 너무 낮은 가격의 `시트 마스크 1매` 같은 상품이 선택될 수 있습니다.

개선 필요:

```text
가격 하한선 설정
카테고리 필터링
상품명 품질 필터링
1매/샘플 상품 제외
브랜드/정품 여부 필터
```

### 8.4 마진 계산 고도화

현재 마진 계산은 고정값 기반입니다.

```text
KRW_TO_VND = 18.5
배송비 = 35,000 VND
Shopee 수수료율 = 8%
목표 마진율 = 25%
```

향후 개선:

```text
실시간 환율 API 연동
카테고리별 Shopee 수수료
무게/수량 기반 배송비
프론트 입력값 기반 동적 계산
```

### 8.5 규제어 필터링 고도화

현재는 하드코딩 사전 기반입니다.

향후에는 규제어 발견 시 단순 검사뿐 아니라 문장을 안전하게 수정하는 단계가 필요합니다.

```text
규제어 탐지
→ 문장 대체
→ Gemini 재작성
→ 최종 검수
```

### 8.6 DynamoDB 저장

현재 백엔드는 stateless 구조라 분석 결과를 저장하지 않습니다.

향후 필요:

```text
분석된 트렌드 저장
early signal 기록
Naver 소싱 결과 저장
리스팅 생성 결과 저장
```

### 8.7 트렌드 포착률 계산

현재 대시보드의 트렌드 포착률은 Mock 값입니다.

향후 목표:

```text
과거에 EARLY_SIGNAL로 판단한 데이터 저장
→ 일정 기간 후 실제 성장 여부 확인
→ hit rate 계산
→ dashboard에 trend_capture_rate로 표시
```

### 8.8 TikTok / Instagram 데이터 수집

현재는 mock raw JSON 기반입니다.

실제 데이터 수집은 MVP 이후 작업입니다.

현실적인 선택지:

```text
Apify 같은 크롤링 플랫폼 사용
또는 별도 크롤러/스케줄러 구축
```

### 8.9 파일 구조 리팩토링

현재는 빠른 MVP 검증을 위해 `main.py`에 많은 로직이 들어 있습니다.

향후 분리 권장:

```text
routers/
services/
schemas/
data/
```

## 9. 한 줄 요약

현재 백엔드는 **Mock 프론트 API + Gemini 트렌드 분석 + Naver 소싱 + Gemini 베트남어 리스팅 생성**까지 실제로 동작 확인된 상태입니다.

다음 단계는 프론트 API 연동, 추천 로직의 real pipeline 연결, Naver 소싱 품질 개선, 그리고 DynamoDB 기반 트렌드 포착률 계산입니다.
