# Asterisk Integration

## 프로젝트 개요

TTS(음성 합성)와 음성봇을 Asterisk와 연동해 활용하는 예제들을 모아 둔 저장소이다.
각 연동 사례는 별도 브랜치로 관리하며, 해당 브랜치에서 전체 구현 코드와 로컬 실행 방법을 확인할 수 있다.

## Fast Contact Router

- 브랜치: [`fast-contact-router`](https://github.com/NotableDeveloper/Asterisk-Integration/tree/fast-contact-router)

고객센터 인바운드 전화에서 고객의 초기 문의 음성을 분석해 전문 분야에 맞는 상담사 내선으로 자동 연결하는 PoC 프로젝트이다. GPU 없이 로컬 CPU 환경의 Docker Compose만으로 전체 통화 흐름을 재현할 수 있다.

### 시연 영상

https://github.com/user-attachments/assets/62bbc79d-e13e-4729-9a66-45f6b66e3a77

가전제품 고객센터(`appliances`) 시나리오에서 안내 음성 재생, 고객 문의 발화, Whisper 전사, Laya 분야 분류, 가상 상담사(`7101`) 연결 및 웹 화면 결과 표시까지의 전체 흐름을 보여준다.

<details>
<summary>처리 흐름 및 주요 구성 펼치기</summary>

### 처리 흐름

1. 웹 소프트폰(WebRTC / SIP.js) 또는 SIP 단말에서 시나리오를 선택해 대표 내선(`7000`)으로 발신한다.
2. Asterisk가 선택된 시나리오의 최초 안내 음원을 재생한 뒤, 기본 DSP로 첫 발화와 3초 연속 무음을 감지해 문의 음성을 녹음한다.
3. 로컬 CPU의 Whisper(`faster-whisper-small`, INT8)가 완료된 녹음 파일을 한국어로 전사한다.
4. 로컬 CPU의 Laya(`multilingual`)가 전사문과 시나리오별 분류 기준을 읽어 각 상담 분야와 기타/알 수 없음(`unknown`)의 확률을 계산한다.
5. Asterisk가 분류 결과를 조회해 해당 분야의 가상 상담사 내선으로 통화를 연결하고, 웹 소프트폰 화면에 전사문과 분야별 분류 확률을 표시한다.

### 주요 구성

- **시나리오 기반 일반화 구조 (`scenarios/`)**: 시나리오 정의(`scenario.json`)와 음원(`sounds/*.wav`)을 단일 원본으로 관리하며, 빌드 시 Asterisk 다이얼플랜과 Whisper 분류·라우팅 설정을 자동 생성한다. 컨테이너 재시작 없이 웹 소프트폰에서 시나리오를 즉시 전환할 수 있다.
- **지원 시나리오 (5종)**:
  - 가전제품 고객센터 (`appliances`): 세탁기, 청소기, 에어컨
  - 보험사 상품안내 (`insurance`): 자동차보험, 실손·건강보험, 여행자보험
  - 병원 진료예약 (`hospital`): 내과, 정형외과, 피부과
  - 마트 상품 안내 (`mart`): 신선식품, 생활용품, 가공식품·음료
  - 전자제품 기술상담 (`electronics`): 스마트폰, 노트북·PC, TV·모니터
- **서비스 구성**:
  - `asterisk`: Asterisk 20 기반 SIP/WebRTC 시그널링, 문의 녹음, 시나리오별 가상 상담사 내선 라우팅
  - `whisper`: FastAPI 기반 한국어 음성 전사, 시나리오 API(`/scenarios`), 비동기 분류 큐 및 라우팅 조회(`/routing/{call_id}`)
  - `laya`: 로컬 CPU 기반 다국어 문의 분야 분류 서비스
  - `webphone`: 시나리오 선택과 통화·전사·분류 확률 확인을 지원하는 브라우저 소프트폰
  - `recording-webphone`: 인식률 평가용 원음 WAV를 Asterisk 경유로 수집·재생하는 전용 녹음 웹 소프트폰

</details>
