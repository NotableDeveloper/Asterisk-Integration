# Fast Contact Router

## 프로젝트 개요

고객센터 인바운드 전화에서 고객의 초기 문의 음성을 분석해 전문 분야에 맞는 상담사 내선으로 자동 연결하는 PoC 시스템이다.

브라우저 소프트폰(또는 SIP 단말)으로 대표 내선 `7000`에 발신하면, Asterisk가 선택된 시나리오의 안내 음성을 재생한 뒤 고객 발화를 녹음한다. 녹음 파일은 로컬 CPU의 Whisper로 한국어 전사되며, Laya가 전사문과 시나리오별 분류 기준을 바탕으로 상담 분야 확률을 계산한다. 이후 Asterisk가 분류 결과에 해당하는 가상 상담사 내선으로 통화를 연결하고, 웹 화면에 전사문과 분야별 확률을 표시한다.

모든 시나리오 정의와 음원은 `scenarios/` 디렉터리에서 단일 원본으로 관리하며, 웹 소프트폰에서 컨테이너 재시작 없이 5개 시나리오를 즉시 전환할 수 있다.

| ID | 시나리오명 | 상담 분야 (내선) |
| --- | --- | --- |
| `appliances` (기본) | 가전제품 고객센터 | 세탁기(`7101`), 청소기(`7102`), 에어컨(`7103`) |
| `insurance` | 보험사 상품안내 | 자동차보험(`7111`), 실손·건강보험(`7112`), 여행자보험(`7113`) |
| `hospital` | 병원 진료예약 | 내과(`7121`), 정형외과(`7122`), 피부과(`7123`) |
| `mart` | 마트 상품 안내 | 신선식품(`7131`), 생활용품(`7132`), 가공식품·음료(`7133`) |
| `electronics` | 전자제품 기술상담 | 스마트폰(`7141`), 노트북·PC(`7142`), TV·모니터(`7143`) |

---

## 시스템 아키텍처

```mermaid
flowchart LR
    User["브라우저 / SIP 단말"] --> Webphone["webphone :8080"]
    Webphone -->|"WebRTC / SIP over WS"| Asterisk["asterisk :5060 / :8088"]
    Webphone -->|"GET /scenarios, /inquiries/{key}"| Whisper["whisper :8000"]
    Asterisk -->|"공유 볼륨 /inquiries WAV"| Whisper
    Whisper -->|"POST /v1/systemone"| Laya["laya :8090"]
    Asterisk -->|"GET /routing/{call_id}"| Whisper
    Asterisk -->|"분류 결과 내선 이동"| Agents["가상 상담사 7101–7143"]
    Scenarios["scenarios/ 설정·음원"] -.->|"빌드 시 반영"| Asterisk
    Scenarios -.->|"빌드 시 반영"| Whisper
```

### 서비스 구성

| 서비스 | 역할 | 로컬 포트 |
| --- | --- | --- |
| `asterisk` | SIP/WebRTC 시그널링, 시나리오 안내 재생, 3초 무음 감지 녹음, 가상 상담사 내선 라우팅 | `5060/udp`, `8088/tcp`, `10000–10019/udp` |
| `whisper` | `faster-whisper-small` CPU INT8 한국어 전사, `/scenarios`·`/inquiries/{key}`·`/routing/{call_id}` API 제공 | `8000/tcp` |
| `laya` | `multilingual` CPU 모델 기반 시나리오별 상담 분야 확률 분류 | `8090/tcp` |
| `webphone` | SIP.js 기반 브라우저 소프트폰, 런타임 시나리오 선택 및 전사·분류 확률 표시 | `8080/tcp` |
| `recording-webphone` | 인식률 평가용 원음 WAV를 Asterisk(`7200`) 경유로 수집·재생하는 녹음 웹 소프트폰 | `8081/tcp` |

### 통화 처리 흐름

1. 웹 소프트폰이 `X-Scenario`, `X-Inquiry-Key` 헤더와 함께 내선 `7000`으로 발신한다.
2. Asterisk가 `fcr/scenarios/<id>/greeting` 음원을 재생하고, 첫 발화 후 3초 연속 무음을 감지해 녹음 WAV를 공유 볼륨(`/inquiries`)으로 이동한다.
3. Whisper가 대기 WAV를 순차 전사하고, 비동기 분류 작업자가 Laya에 전사문과 해당 시나리오 기준을 전달해 분야별 확률을 산출한다.
4. Asterisk가 `/routing/{call_id}`를 조회해 해당 가상 상담사 내선으로 이동하며, 분류 실패·`unknown`·시간 초과 시 공용 실패 안내 후 종료한다.

---

## 빌드 방법

### 사전 요구 사항

- Docker Desktop 또는 Docker Engine + Docker Compose (ARM64 / AMD64 지원, GPU 불필요)
- Python 3 (최초 `.env` 생성 및 음원 재생성용)

### 빌드 및 실행

```sh
# 1. 로컬용 ARI/SIP 비밀번호(.env) 및 녹음 디렉터리 생성
python3 scripts/init_env.py
mkdir -p recordings

# 2. 전체 서비스 빌드 및 기동 (Laya 포함)
docker compose --profile laya up -d --build

# 3. 컨테이너 상태 확인
docker compose --profile laya ps
```

최초 기동 시 Whisper와 Laya 모델 캐시를 다운로드하므로 두 컨테이너가 `healthy` 상태가 될 때까지 잠시 대기한다. 모델 캐시는 Docker named volume(`whisper_models`, `laya_models`)에 유지된다.

- 웹 소프트폰: http://localhost:8080
- 녹음 웹 소프트폰: http://localhost:8081
- Whisper API 문서: http://127.0.0.1:8000/docs

### 시나리오 수정 후 재빌드

`scenarios/`의 설정이나 음원을 변경한 뒤에는 `asterisk`와 `whisper` 이미지를 다시 빌드한다.

```sh
# 필요 시 시나리오 안내 음원 재생성 (macOS Yuna 또는 Windows 한국어 TTS 지원)
python3 scripts/generate_prompts.py --scenario <scenario-id>

# 변경 사항 반영
docker compose --profile laya up -d --build asterisk whisper
```

### 중지 및 정리

```sh
docker compose --profile laya stop      # 컨테이너 중지 (모델 캐시 유지)
docker compose --profile laya down      # 컨테이너·네트워크 제거 (볼륨 유지)
docker compose --profile laya down -v   # 모델 캐시 및 Asterisk 영속 볼륨까지 삭제
```
