# jubo-finalize 확장 — 목차 등록 · PPT 초안 · 설교 원고 처리

상태: **설계안**. 아래 "교회 PC API" 중 `weekly-draft`·`jobs`만 구현돼 있고, 설교 원고 API(`sermons/*`)와
낮예배 PPT·참조 구역 반영은 사용자 확인 후 구현한다. 구현이 끝나면 맨 아래 "claude.ai에 붙여넣을 프롬프트"로
jubo-finalize 스킬을 고친다.

## 전체 흐름

```
주보 마무리 해줘 (맥/휴대폰의 Claude 데스크톱 앱)
 ├ 1~(기존) PDF · 인쇄용 hwpx · JPG · 홈페이지 · Mattermost
 ├ A. 목차 등록 + PPT 1차 초안 요청 ──────────────▶ 교회 PC: 목차 저장 → 낮예배·찬양예배 PPT 초안 (백그라운드)
 ├ B. 설교 원고 검색 (낮·찬양 제목으로) ───────────▶ 교회 PC: 설교 원고 폴더에서 후보 찾기
 │     └ 사용자 확인 ① "낮: ○○.hwp, 찬양: ○○.hwp 맞나요?"
 ├ C. 원고 준비 ──────────────────────────────────▶ 교회 PC: D:\설교 영상\YYYY\YYYYMMDD\ 에 hwpx로 복사, 본문 텍스트 반환
 ├ D. 참조구절 · 소제목 (sermon-reference-verses, sermon-outline-titles 규칙, 맥의 Claude가 텍스트로 수행)
 │     └ 사용자 확인 ② "소제목 몇 안으로 할까요?" (참조구절 목록도 같이 보여 줌)
 ├ E. 원고 hwpx 반영 (형광펜·소제목 굵게) ─────────▶ 교회 PC: hwpx 받기 → 맥에서 수정 → 올리기(백업 후 덮어씀)
 └ F. PPT 2차 반영 (설교목차·참조 구역) ───────────▶ 교회 PC: 낮예배·찬양예배 덱 다시 만들기 → 검증 → 미리보기
```

A는 B~E 동안 교회 PC에서 돌고(약 1분), F에서 소제목·참조구절까지 넣어 다시 만든다. 사용자 확인은 ①·② 두 번이다.

## 서로 맞물리는 지점

| 지점 | 내용 |
|---|---|
| 설교 제목 | 원고 검색 키 = 목차의 `R_A_설교제목`·`R_B_설교제목`. 원고 파일명은 다를 수 있다(예: 주보 "우리 꾸미지 말고 채우십시다" ↔ 원고 `228.꾸미지 말고 채우라.hwp`). 그래서 후보를 보여 주고 확인받는다. |
| 원고 파일명 | D:에는 `<주보 설교제목>.hwpx`와 손대지 않은 `<주보 설교제목>_원본.hwpx`를 둔다(기존 폴더 관례). |
| 본문 범위 | 참조구절 추출 때 제외할 설교 본문 = `R_A_본문`·`R_B_본문`. 원고 머리글과 다르면 목차 값을 우선하고 차이를 알린다. |
| 소제목 | 원고 hwpx에 굵게 넣은 다섯 소제목 = PPT `설교목차` 구역 슬라이드(소제목 수만큼, n번째 강조). 낮·찬양 따로. |
| 참조구절 | 원고 hwpx 형광펜 = PPT `참조` 구역 슬라이드(구절마다 한 장, 원고 순서). 본문은 교회 PC의 개역개정 데이터로 채운다. |
| 광고 | 찬양예배 광고 = 낮예배 덱 `광고` 구역. A에서 낮예배를 먼저 만들므로 같은 요청 안에서 해결된다(낮예배 광고 원본 규칙은 미정). |
| 실패 | 교회 PC 작업이 실패해도 주보 마무리(홈페이지·Mattermost)는 이미 끝났으므로 되돌리지 않는다. 실패 내용만 보고. |

## 교회 PC API (모두 헤더 `X-Worship-Api-Key`)

| 메서드 · 경로 | 상태 | 하는 일 |
|---|---|---|
| `POST /api/automation/weekly-draft` | 구현(찬양만) | 목차 등록 + PPT 초안. 확장 예정 본문: `{date, services:["day","praise"], outline_day, outline_praise, references_day, references_praise, upload_outline}` |
| `GET /api/automation/jobs/{id}` · `/preview` | 구현 | 상태·로그·미리보기 |
| `GET /api/automation/sermons/search?date=` | 예정 | 낮·찬양 설교 제목으로 원고 후보(경로·파일명·수정일·유사도) |
| `POST /api/automation/sermons/prepare` | 예정 | `{date, picks:{day, praise}}` → D:에 hwpx·_원본 생성(hwp는 한글로 변환), 원고 텍스트 반환 |
| `GET /api/automation/sermons/file?date=&service=` | 예정 | D:의 원고 hwpx 내려받기 |
| `PUT /api/automation/sermons/file?date=&service=` | 예정 | 수정한 hwpx 올리기(덮어쓰기 전 백업) |

## claude.ai에 붙여넣을 프롬프트

아래를 claude.ai에서 그대로 보내면 된다(스킬 편집 대화). 설교 원고 API가 구현된 뒤에 쓴다.

````text
jubo-finalize 스킬을 고쳐줘. 기존 단계(PDF·인쇄용 hwpx·JPG·홈페이지·Mattermost)는 그대로 두고,
마지막에 아래 "예배 PPT·설교 원고" 단계를 추가해. 기존 비밀값 규칙(헤더 파일, umask 077, 출력 금지)을 똑같이 따른다.

## 0. 경로·값 표에 추가
| 예배 관리 API | https://worship.newpeoplech.com/api/automation (헤더 X-Worship-Api-Key) |
| 비밀값 | 03 주보/Claude outputs/.secrets/worship_api_key (한 줄) |

## 공통 규칙
- 요청 본문 JSON은 python3로 UTF-8 파일에 쓰고 curl --data-binary @파일 로 보낸다(한글 인자 금지).
- 응답이 2xx가 아니면 본문의 detail을 그대로 보고하고 그 단계에서 멈춘다. 같은 요청을 반복하지 않는다.
  401=키 문제, 409=이미 진행 중(응답의 작업 번호로 상태만 조회), 502/연결 실패=교회 PC나 서버가 꺼짐.
- 작업형 요청(weekly-draft)은 job_id를 받아 GET /jobs/{id}를 20초 간격으로 최대 13분 조회한다.
  status가 queued/running이 아니면 멈춘다.
- 교회 PC 단계가 실패해도 앞의 주보 마무리 결과는 되돌리지 않는다.

## N. 예배 PPT 1차 초안 (목차 등록 포함)
1. POST /weekly-draft {"date": 주보 날짜 YYYY-MM-DD, "services": ["day","praise"]} — 소제목·참조구절 없이.
2. job_id를 기억하고 기다리지 말고 다음 단계로 간다(교회 PC에서 약 1분).

## N+1. 설교 원고 검색과 확인
1. GET /sermons/search?date=YYYY-MM-DD → 낮예배·찬양예배 각각 후보 목록.
2. 사용자에게 한 번에 묻는다. 예:
   "낮예배 '승리의 기쁨을 나누는 공동체' → 1) 이규현목사-이기는성도/…/14. 승리의 기쁨을 나누는 공동체.hwp
    찬양예배 '우리 꾸미지 말고 채우십시다' → 1) 이규현목사-수영로 금요철야/228.꾸미지 말고 채우라.hwp
    맞으면 '맞아', 다르면 번호나 파일명을 알려 주세요."
   후보가 없으면 그 예배는 원고 처리를 건너뛰고 이유를 알린다. 추측으로 고르지 않는다.

## N+2. 원고 준비
POST /sermons/prepare {"date":…, "picks": {"day": 경로, "praise": 경로}} → D:\설교 영상\YYYY\YYYYMMDD\에
<주보 설교제목>.hwpx와 _원본.hwpx가 생기고 원고 텍스트가 온다. 이미 있으면 덮어쓰지 않고 있는 파일을 쓴다(응답에 표시).

## N+3. 참조구절·소제목 (예배마다)
- sermon-reference-verses 스킬 규칙으로 참조구절 목록을 만든다. 제외할 설교 본문은 목차의 R_A_본문/R_B_본문.
- sermon-outline-titles 스킬 규칙으로 5단락과 소제목 3세트를 만든다.
- 사용자에게 한 번에 보여 주고 고르게 한다: 낮·찬양 각각 소제목 1~3안 + 참조구절 목록.
  "낮 2안, 찬양 1안"처럼 답하게 한다. 무응답이면 진행하지 않는다.

## N+4. 원고 hwpx 반영
- GET /sermons/file?date=&service=day|praise 로 hwpx를 받아, sermon-reference-verses(형광펜)와
  sermon-titles-to-hwpx(소제목 굵게) 규칙대로 고친 뒤 PUT /sermons/file 로 올린다. 원고 글자는 바꾸지 않는다.

## N+5. 예배 PPT 2차 반영
1. POST /weekly-draft {"date":…, "services":["day","praise"], "upload_outline": false,
   "outline_day": [...], "outline_praise": [...], "references_day": ["에스더 9장 4절", …], "references_praise": [...]}
2. done이면 GET /jobs/{id}/preview 로 미리보기를 받아 열어 보고 날짜·찬송·기도자·본문·설교 제목·
   설교목차(강조 위치)·참조구절·광고를 확인한다.
3. 보고: 작업 덱 2개 경로, 예배 PPT 복사본, 참고 사항(notes), 미리보기에서 본 이상한 점.
````
