# Fast Contact Router

가전제품 고객센터의 인바운드 전화를 고객 문의와 상담사의 전문 분야에 맞춰 연결하는 시스템입니다.

고객의 초기 문의를 Asterisk에서 녹음하고, 로컬 CPU의 Whisper로 전사합니다. Laya가 전사문을 읽어 세탁기·청소기·에어컨·기타/알 수 없음의 분류 확률을 반환하고 웹에 표시합니다. 문의 분류 후 해당 분야의 가상 상담사 내선으로 연결합니다.

- 작업 브랜치: `fast-contact-router`
- 현재 단계: 웹 소프트폰으로 문의하면 Asterisk가 고객 음성을 녹음하고 Whisper 전사 결과가 웹에 표시됩니다. Laya 분류 확률도 함께 표시하며 가상 상담사 연결까지 진행합니다.

이 설계는 이전 STT 실험 코드를 전제로 하지 않습니다.

## 로컬 실행

Docker Desktop 또는 Docker Engine과 Compose가 필요합니다. ARM64/AMD64 네이티브 이미지를 사용하며 GPU는 필요하지 않습니다.

```sh
python3 scripts/init_env.py
docker compose --profile laya up -d --build
docker compose ps
docker compose logs -f whisper
```

처음 시작하면 고정한 revision의 다국어 Whisper small을 다운로드합니다. 모델 로드가 끝나야 Whisper가 healthy가 됩니다. 캐시는 `whisper_models` named volume에 보존되며, 기존 `models/`의 다른 모델들은 사용하지 않습니다. 재시작 때도 캐시 확인을 위한 네트워크 접근이 있을 수 있습니다.

`.env`에는 무작위 ARI/SIP 비밀번호가 생성됩니다. 초기화 스크립트는 기존 파일을 덮어쓰지 않습니다. 비밀번호와 `.env`는 Git에 포함하지 않습니다.

| 서비스 | 로컬 주소 | 확인 |
| --- | --- | --- |
| 웹 소프트폰 | http://localhost:8080 | 브라우저 전화기 연결·문의 안내·문의 전사 |
| Whisper | http://127.0.0.1:8000 | `GET /health`, `POST /transcribe`, `/docs` |
| Asterisk ARI | http://127.0.0.1:8088/ari | 사용자 `router`, 비밀번호는 `.env`의 ARI_PASSWORD |
| SIP | 127.0.0.1:5060 / UDP | 사용자·인증 ID `1001`, 비밀번호는 `.env`의 SIP_PASSWORD |
| RTP | 127.0.0.1:10000–10019 / UDP | 로컬 음성 시험용 |

포트와 SIP의 광고 주소는 이 컴퓨터에서 사용하는 설정입니다. LAN 단말·외부 trunk를 연결하려면 바인딩, 광고 주소, 방화벽과 인증을 함께 조정해야 합니다.

## 웹 소프트폰으로 시험하기

1. 이 컴퓨터의 Chrome에서 [웹 소프트폰](http://localhost:8080)을 엽니다. `http://127.0.0.1:8080`도 사용할 수 있습니다.
2. **전화기 연결**을 누릅니다. 내선 `1002`가 자동 등록되며 비밀번호를 직접 입력할 필요가 없습니다.
3. **문의 안내 테스트**를 누르고 마이크 권한을 허용합니다. 최초 안내가 끝난 후 말합니다. 말을 마치고 3초 동안 조용히 있으면 두 번째 안내를 듣습니다. 두 번째 안내 후 해당 분야 가상 상담사의 멘트를 듣고 통화가 종료되면 같은 화면의 **문의 전사 결과**에서 인식된 문장과 **상담 분야별 분류 확률**을 확인합니다. **마이크 끄기** 버튼으로 무음을 시험할 수도 있습니다.

마이크 입력 표시, 수신 음량, 통화 시간, 로컬 상태 기록을 제공합니다. 등록이나 마이크 접근이 실패하면 화면에서 다시 시도할 수 있습니다. 문의 분류 후 가상 상담사 안내를 듣고 통화가 종료됩니다.

프런트엔드는 SIP.js 0.21.2를 번들하여 외부 CDN 없이 제공합니다. Nginx가 동일 출처 `/ws`를 Asterisk에 전달하고, WebRTC의 DTLS-SRTP로 음성을 주고받습니다. 로컬 HTTP/WS 구성은 localhost의 마이크 사용을 전제로 하며 외부 공개용 HTTPS/WSS 배포는 아닙니다. Docker 내부 ICE 주소를 호스트의 `127.0.0.1`로 광고하며 기존 UDP 내선 `1001`도 유지합니다.

개발용 SIP 인증정보는 런타임의 `/config.json`에서 브라우저 메모리로 전달합니다. 저장소·번들·localStorage에 비밀번호를 넣지 않습니다. 서비스는 loopback에만 공개하고 허용 Host/Origin을 제한하며 설정 응답을 캐시하지 않습니다. 다른 호스트로 공개하려면 이 자동 로그인 방식을 먼저 변경해야 합니다. WebRTC 내선은 `.env`의 SIP_PASSWORD를 사용하며 한 화면에서 한 통화를 지원합니다. 탭을 닫을 때 연결 해제를 시도하고 비정상 종료 시 Asterisk의 RTP 무수신 제한(30초)이 남은 통화를 정리합니다.

웹 소프트폰 수정 후에는 `docker compose up -d --build webphone`을 실행합니다. 개발 검증에는 Node.js와 Chrome이 필요합니다.

```sh
cd webphone
npm ci
npm run build
npm test
```

브라우저 시험은 가상 마이크를 사용하여 실제 Asterisk SIP 등록·안내 음성 수신·문의 전사·음소거·종료·문의 안내 후 종료·마이크 거부·발신 취소·모바일 화면·로컬 접근 제한을 확인합니다. 실제 마이크와 스피커의 동작은 위 수동 시험으로 확인합니다.

## API 및 SIP 단말 시험

```sh
curl --fail http://127.0.0.1:8000/health
curl --fail -X POST http://127.0.0.1:8000/transcribe \
  -H 'Content-Type: audio/wav' --data-binary @/absolute/path/inquiry.wav
docker compose exec asterisk asterisk -rx 'core show version'
docker compose exec asterisk asterisk -rx 'pjsip show endpoints'
python3 scripts/smoke_test.py --audio /absolute/path/inquiry.wav
docker compose exec whisper python -m unittest discover -s tests -v
```

전사 API는 한국어를 고정하고 **16-bit PCM WAV, mono/stereo, 8–48kHz, 최대 120초·16MiB**를 받습니다. 응답은 `text`, `language`, `audio_seconds`, `processing_seconds`입니다. 단일 모델을 상주 로드하고 추론 중 다른 전사 요청은 429로 거절합니다. 별도 VAD 모델은 실행하지 않습니다. 업로드 음성은 메모리에서 처리하며 서비스가 파일로 보관하지 않습니다.

SIP softphone을 등록하고 `7000`을 누르면 아래 문의 안내 흐름을 실행합니다.

1. 응답 후 “안녕하세요. 무엇을 도와드릴까요? 상담이 가능한 항목은 '세탁기', '청소기', '에어컨' 입니다.” 재생.
2. 고객의 첫 발화를 기다립니다. 최초부터 조용하다는 이유로 연결 멘트를 재생하지 않습니다.
3. 첫 발화 감지 후 연속 3초 무음이면 “고객님의 문의 내용을 바탕으로 상담사를 연결해드리겠습니다. 잠시만 기다려주세요.” 재생. 3초 미만의 쉼 뒤 다시 말하면 무음 시간이 다시 계산됩니다. `#` 입력은 필요하지 않습니다.
4. 이후 통화를 유지하며 분류 결과를 조회합니다. 세탁기·청소기·에어컨으로 분류되면 해당 가상 상담사 내선으로 이동하고, 기타/알 수 없음·분류 실패·대기 초과에는 연결 실패 안내 후 종료합니다.

첫 발화 대기는 최대 30초이며, 첫 발화 이후 120초 동안 연속 3초 무음이 없으면 미완료로 종료합니다. 이런 시간 초과에는 연결 멘트를 재생하지 않습니다. 최초 멘트 재생 중 끼어들기는 지원하지 않습니다. 음성 감지는 Asterisk의 기본 DSP로 처리하므로 배경 소음도 발화로 감지될 수 있습니다.

두 음원은 `asterisk/sounds/*.wav`에 포함되어 있어 컨테이너에서 TTS를 실행하지 않습니다. 원문은 같은 폴더의 `.txt` 파일에 있습니다. macOS의 Yuna와 FFmpeg로 재생성하려면 `python3 scripts/generate_prompts.py`를 실행한 뒤 Asterisk 이미지를 다시 빌드합니다.

```sh
# Test dependencies only; these are not installed in the runtime containers.
python3 -m pip install -r scripts/requirements-test.txt
python3 scripts/test_prompt_flow.py
```

위 시험은 실제 Asterisk Local 채널에 합성 음성을 넣어 멘트 재생, 첫 발화 전 무음, 2초 중간 쉼, 마지막 발화 후 3초 무음, 무발화 종료를 확인합니다. SIP 단말과 실제 전화 잡음에 대한 시험은 별도로 필요합니다.

첫 안내 직후 Asterisk가 수신 음성 녹음을 시작합니다. 끝 묵음이 감지되면 녹음을 닫고 완성된 WAV를 공유 볼륨의 대기 파일로 원자적으로 이동한 뒤 두 번째 안내를 재생합니다. Whisper는 대기 파일을 순차 전사하고 처리한 WAV를 삭제합니다. 직접 업로드하는 API의 120초 제한과 별개로 통화 녹음에는 첫 발화 대기 시간도 포함됩니다.

웹 소프트폰은 통화마다 임의 키로 해당 결과만 조회합니다. 브라우저용 결과는 서버 메모리에서 5분간 조회할 수 있고, 현재 화면에는 다음 문의 또는 새로고침까지 표시됩니다. 조기 종료·무발화·시간 초과 녹음은 폐기합니다. Laya 분류와 가상 상담사 연결을 지원하며, 실제 상담사 예약·배정은 후속 단계입니다.

```sh
docker compose stop         # 컨테이너 정지, 모델 캐시 유지
docker compose down         # 컨테이너·네트워크 제거, volume 유지
```

`docker compose down -v`는 모델 캐시와 Asterisk의 영속 데이터를 삭제합니다.

## 기동 검증 기록

2026-11-18, ARM64 Docker Desktop 환경에서 Asterisk 20.6.0과 Whisper small CPU INT8의 healthy 상태 및 ARI 인증 응답을 확인했습니다. 기존 한국어 테스트 WAV(4.608초)의 첫 전사는 1.244초가 걸렸습니다. 이는 기동 확인용 단일 샘플이며 한국어 고객센터 정확도·동시 통화 성능의 평가 결과는 아닙니다.

## Laya 상담 분야 분류

완료된 통화 전사문을 `http://laya:8000/v1/systemone`에 전달합니다. `multilingual` 모델에 세탁기(`washer`), 청소기(`vacuum`), 에어컨(`aircon`), 기타/알 수 없음(`unknown`)을 선택지로 보내고, `answers.product.probabilities`를 백분율로 표시합니다. 네 선택지 사이의 상대적인 모델 예측이며, 정답률이나 실제 연결 결과가 아닙니다. 지원 외 제품이나 상담 대상이 불명확한 문의에는 `unknown`을 선택하도록 요청합니다. `unknown`도 정상 분류이며 네 항목의 확률을 모두 표시합니다. 이 경우 전문 상담사에게 연결하지 않고 기존 연결 실패 안내 후 종료합니다. 실제 상담사 배정의 정확도를 보장하지 않습니다. 현재는 가상 상담사 시연에만 사용합니다.

전사문은 먼저 공개하고 별도 작업자가 분류합니다. 분류 대기열은 16건, 대기 유효시간은 30초, HTTP 소켓 타임아웃은 10초입니다. 포화·분류 실패·빈 전사문도 전사 결과를 지우지 않습니다. 조회 응답의 `classification.status`는 `pending`, `done`, `failed`, `skipped` 중 하나이며, 완료 시 `product`, `probabilities`, `processing_seconds`를 제공합니다. 결과는 기존과 같이 메모리에 5분 보관하며 재시작하면 사라집니다. 직접 WAV를 올리는 `/transcribe` API는 전사 전용입니다.

Laya 없이 전사만 실행하려면 기존 `docker compose up -d --build`를 사용할 수 있습니다. 이 경우 분류 서비스가 없으면 화면에 분류 실패가 표시됩니다.

## 가상 상담사 세 명

웹 소프트폰의 **문의 안내 테스트**에서 문의를 말하면 분류된 분야의 가상 상담사로 자동 연결됩니다. Asterisk가 응답하고 고정 음원을 한 번 재생한 뒤 종료합니다. 별도 SIP 단말 등록이나 실행 중 TTS는 필요하지 않습니다.

| 내선 | 담당 | 음원 |
|---|---|---|
| 7101 | 세탁기 상담사 1번 | `asterisk/sounds/agent-washer.wav` |
| 7102 | 청소기 상담사 2번 | `asterisk/sounds/agent-vacuum.wav` |
| 7103 | 에어컨 상담사 3번 | `asterisk/sounds/agent-aircon.wav` |

고정 멘트는 “안녕하세요. {담당 분야} 상담을 담당하는 가상 상담사 {번호}번입니다. {담당 분야} 문의로 연결되었습니다. 지금은 연결 시험 중입니다. 감사합니다.”입니다. 원문은 같은 이름의 `.txt` 파일에 보관합니다.

음원 재생성: `python3 scripts/generate_prompts.py agent-washer agent-vacuum agent-aircon`

상담사는 `Local/7101@from-internal` 같은 내부 목적지로도 호출할 수 있습니다. 7000은 Laya가 선택한 분야에 따라 이 내선으로 이동합니다. 세 내선은 상담사 예약·대기열·동시 한 통화 제한을 모사하지 않습니다.

### 문의부터 가상 상담사 연결까지

7000 → 문의 녹음 → Whisper → Laya → 세탁기 7101 / 청소기 7102 / 에어컨 7103 → 고정 멘트 → 종료 순서입니다. 두 번째 안내가 끝난 뒤 Asterisk가 `/routing/{녹음 파일 ID}`를 조회하고, 허용된 내선 세 개 중 하나로 이동합니다. 서버에서 만든 녹음 ID를 사용하므로 웹 조회 키가 없는 통화도 분류할 수 있고, 웹 조회 키를 재사용해도 다른 통화의 연결 결과를 참조하지 않습니다.

분류 대기는 안내 종료 후 45초이며 각 HTTP 조회는 최대 2초의 제한을 둡니다. 분류 실패·빈 전사문·대기 초과에는 연결 실패 안내 후 종료합니다. 고객이 끊으면 다이얼플랜도 끝나므로 뒤늦게 분류가 완료되어도 새 전화를 걸지 않습니다. 별도 ARI 앱·상담사 예약·큐 배정은 사용하지 않습니다.

## 인식률 평가용 녹음 웹 소프트폰

[녹음 페이지](http://localhost:8081/)는 문의 테스트 화면과 별도로 기동합니다. **녹음 시작 → 마이크 허용 → ‘녹음 중’ 확인 → 발화 → 녹음 종료 및 저장** 순서로 사용합니다. 저장 목록에서 재생하고 WAV를 다운로드할 수 있습니다. 한 번에 최대 120초이며, 중간 무음은 종료 조건이 아닙니다. 학습·평가용 원음을 수집하는 기능으로, 자동 전사·라벨링·모델 학습은 실행하지 않습니다.

```sh
python3 scripts/init_env.py
mkdir -p recordings
docker compose up -d --build asterisk recording-webphone
```

- 주소: `http://localhost:8081` 또는 `http://127.0.0.1:8081` (이 컴퓨터에서 사용)
- SIP 계정: 1003, 전용 녹음 내선: 7200. 기존 문의 소프트폰의 1002와 분리되어 있습니다.
- 음성 경로: 브라우저 마이크 → WebRTC / G.711 → Asterisk 수신 음성 → WAV. 브라우저 원음을 직접 업로드하는 방식이 아닙니다.
- 형식: 8kHz, mono, PCM 16-bit WAV. 녹음에는 연결 직후의 짧은 무음도 포함될 수 있습니다.
- 저장 경로: 프로젝트 루트의 `recordings/`. Asterisk에는 `/recordings`로 읽기·쓰기 마운트하고, 녹음 웹에는 같은 디렉터리를 읽기 전용 마운트합니다.
- 녹음 중 파일은 `recordings/.pending/`에 두고, 통화 종료 시 WAV를 닫은 후 `recordings/`로 이동합니다. 완성된 녹음만 목록에 표시됩니다.
- 컨테이너 재생성이나 `docker compose down`으로 호스트의 녹음은 삭제되지 않습니다. 삭제하려면 호스트에서 해당 WAV를 직접 삭제합니다. 녹음 데이터는 Git 및 Docker 빌드 컨텍스트에서 제외합니다.
- 정상적인 탭 닫기·연결 종료에도 녹음을 마무리합니다. 비정상 네트워크 단절은 RTP 무수신 제한 후 마무리되므로 즉시 목록에 나타나지 않을 수 있습니다. Asterisk 강제 종료 시 `.pending/`의 미완성 파일은 자동 공개·삭제하지 않고 남겨 둡니다.
- 개발용 단일 녹음 계정을 사용하므로 녹음 페이지는 한 탭에서 사용합니다. 녹음 중에는 목록의 재생을 중지하여 스피커 소리가 녹음에 섞이지 않게 합니다.

녹음 기능 검증:

```sh
cd webphone
npm test -- recorder.spec.js
```

시험은 가상 마이크로 실제 Asterisk 녹음, 호스트 파일 저장, WAV 형식·음성 데이터, 재생·부분 다운로드, 모바일 레이아웃과 접근 제한을 확인합니다. 시험에서 만든 녹음만 정리하며 사용자의 녹음은 삭제하지 않습니다.
