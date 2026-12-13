# jubo-finalize 확장 — 목차 등록 · 예배 PPT 초안 · 설교 원고 처리

상태: **구현·시험 완료 (2026-11-30)**. 11/29(1307호)를 정답으로 외부 주소(`worship.newpeoplech.com`)에서
API 키로 아래 흐름을 그대로 돌려(`dry_run`) 확인했다 — 낮·찬양 자동 구역 17개가 사람이 만든 덱과 글자·그림까지
같았고, 실제 덱과 D: 원고는 바뀌지 않았다. 맨 아래 "claude.ai에 붙여넣을 프롬프트"로 jubo-finalize 스킬을 고친다.

## 전체 흐름

```
주보 마무리 해줘 (맥/휴대폰의 Claude 데스크톱 앱)
 ├ 1~(기존) PDF · 인쇄용 hwpx · JPG · 홈페이지 · Mattermost
 ├ A. 목차 등록 + PPT 1차 초안 ───────────▶ 교회 PC: 목차 저장 → 낮·찬양 자리 덱(절기·헌신이면 그 덱) 초안·저장 (약 1분)
 ├ B. 설교 원고 검색 ──────────────────────▶ 교회 PC: 원고 폴더에서 낮·찬양 설교 제목으로 후보
 │     └ 확인 ① "이 원고 맞나요?"
 ├ C. 원고 준비 ──────────────────────────▶ 교회 PC: D:\설교 영상\YYYY\YYYYMMDD\주일낮예배_<제목>.hwpx·주일찬양예배_<제목>.hwpx, 원고 텍스트
 ├ D. 소제목 · 참조구절 (맥의 Claude가 원고 텍스트로)
 │     └ 확인 ② "소제목 몇 안? 참조구절 이대로?"
 ├ E. 원고 hwpx 반영(형광펜·소제목 굵게) ──▶ 교회 PC: 내려받기 → 수정 → 올리기(백업 후)
 └ F. PPT 2차 반영 ────────────────────────▶ 교회 PC: 설교목차·참조 구역까지 다시 만들기 → 검증 → 미리보기
(나중에) 낮예배 광고를 손본 뒤 "찬양예배 광고 맞춰줘" ─▶ 찬양 자리만 다시, 광고를 낮예배 덱에서
```

## 시험에서 확인한 규칙

| 항목 | 규칙 |
|---|---|
| 덱 고르기 | `R_A_예배명`이 있으면 `예배 PPT\절기예배\<절기>-YYYY.pptx`, `R_B_예배명`이 "○○ 헌신예배"면 `예배 PPT\헌신예배\○○-YYYY.pptx`. 없으면 주일낮/주일찬양 + 경고. |
| 저장 | 주일낮·주일찬양: `■ PPT\주일낮예배-YYYY.pptx`·`주일찬양예배-YYYY.pptx` 덮어쓰기 + `■ PPT\예배 PPT\<이름>-YYYYMMDD.pptx` 복사본. 절기·헌신: 그 덱 제자리 + 같은 폴더 `<이름>-YYYYMMDD.pptx`. 결과의 `results.<day|praise>.deck`·`copy`로 보고. |
| 원고 소제목 | 원고에 이미 소제목이 있으면(`** 소제목` 또는 `1. 소제목` 줄) 그것이 PPT 설교목차와 같다(11/29 낮 4개·찬양 5개 모두 일치). 그때는 그 소제목을 1순위로 제안한다. 없을 때만 sermon-outline-titles 규칙으로 3안. |
| 참조구절 | `"책 N장 M절"`(시편은 `"시편 90편 4절"`·`"시 90편 4~6절"`도 됨)이면 절 전체. 원고가 일부만 인용하면 `"책 N장 M절 :: … 인용 부분 …"`(절 번호는 넣지 않는다 — 자동 번호가 붙는다). 원고 순서대로. |
| 광고 | 기본은 그대로 둔다(낮예배 광고는 사람이 만든다). 나중에 `services:["praise"], ads:"require"`로 맞춘다. |
| 교독문 | 주보 번호와 본문 제목이 다르면 본문 제목으로 고르고 경고(11/29: 주보 97번 ≠ 요한복음 3장 → 77번). 보고에 그대로 전한다. |
| 소요 시간 | 1차·2차 초안 각각 약 1분, 원고 검색 4초, 준비 0.1초(이미 있음)~11초(hwp 변환). |

## 교회 PC API (모두 `https://worship.newpeoplech.com/api/automation`, 헤더 `X-Worship-Api-Key`)

| 메서드 · 경로 | 하는 일 |
|---|---|
| `POST /weekly-draft` | 본문 `{date, services:["day","praise"], outline_day, outline_praise, references_day, references_praise, upload_outline(기본 true), ads("skip" 기본·"require"·"auto"), dry_run(기본 false)}` → 202 `{job_id}` |
| `GET /jobs/{id}` | `status`(queued·running·done·failed), `notes`, `results.<day/praise>`{kind, deck, copy_path, preview, warnings, ok, error}, `steps`(로그) |
| `GET /jobs/{id}/preview?service=day|praise` | 전체 슬라이드 미리보기 PNG(번호 표시) |
| `GET /sermons/search?date=` | `day`·`praise`: `{title, reference, candidates:[{path, name, folder, score, doc_title, doc_reference}], prepared:[D: 작업본]}` |
| `POST /sermons/prepare` | `{date, picks:{day, praise}}` → `{day:{file, original_file(늘 null — _원본 안 만듦), existing, text, notes}, praise:{…}, errors:{}}`. 파일명 `주일낮예배_<제목>.hwpx`/`주일찬양예배_<제목>.hwpx`(제목의 `^`는 띄어쓰기, `\ / : * ? " < > |` 제거). 예전 주의 `<제목>.hwpx`도 찾는다 |
| `GET`·`PUT /sermons/file?date=&service=day|praise` | 원고 작업본 hwpx 내려받기·올리기(처음 올릴 때만 `<작업본>_백업.hwpx`로 백업 — 응답 `backup`, `_백업`·예전 `_원본`은 못 바꿈) |

## 키를 새로 발급하려면 (발급 사이트는 없다)

키는 임의 문자열이고 서버는 `.env`의 `AUTOMATION_API_KEY`와 비교만 한다. 교회 PC에서 한 줄이면 된다.

```
cd C:\Users\churchCom\Documents\Develop\newpeoplech-worship-admin
.venv\Scripts\python.exe scripts\rotate_automation_key.py
```

- 새 키를 `.env`와 `.env`의 `AUTOMATION_KEY_FILES`에 적힌 파일들(맥이 읽는 NAS `…\03 주보\_Claude outputs\.secrets\worship_api_key` 포함)에 쓰고 서버를 다시 띄운다. 맥의 스킬은 같은 NAS 파일을 읽으므로 따로 할 일이 없다.
- 예배·PPT 작업 중에는 `--no-restart`로 하고 나중에 재시작한다(재시작해야 새 키가 적용된다).
- 키가 유출됐다고 의심되면 바로 실행한다. 키는 화면에 출력되지 않는다.

## claude.ai에 붙여넣을 프롬프트

claude.ai에서 스킬 편집 대화에 아래를 그대로 보낸다.

````text
jubo-finalize 스킬을 고쳐줘. 기존 단계(PDF·인쇄용 hwpx·JPG·홈페이지·Mattermost)는 그대로 두고,
그 뒤에 아래 "예배 PPT·설교 원고" 단계를 추가해. 기존 비밀값 규칙(헤더 파일, umask 077, 출력 금지)을 똑같이 따른다.
트리거 설명에 "찬양예배 광고 맞춰줘"도 추가해.

## 0. 경로·값 표에 추가
| 예배 관리 API | https://worship.newpeoplech.com/api/automation (헤더 X-Worship-Api-Key) |
| 비밀값 | 03 주보/_Claude outputs/.secrets/worship_api_key (한 줄) |

## 예배 PPT·설교 원고 — 공통 규칙
- 교회 PC(예배 관리 프로그램)에 API로 요청한다. PowerPoint·한글·D: 드라이브는 교회 PC에만 있다.
- 키 헤더 파일: umask 077; H=$(mktemp); printf 'X-Worship-Api-Key: %s\n' "$(tr -d '\r\n' < "$KEYFILE")" > "$H"
  모든 호출은 curl -sS -H @"$H" … 로, 끝나면 rm -f "$H". 키를 출력하지 않는다.
- 요청 본문 JSON은 python3로 UTF-8 파일에 쓰고 curl -H 'Content-Type: application/json; charset=utf-8'
  --data-binary @파일 로 보낸다(한글을 --data 인자로 넘기면 깨진다).
- 2xx가 아니면 응답 detail을 그대로 보고하고 그 단계에서 멈춘다. 같은 요청을 반복하지 않는다.
  401=키 문제, 409=이미 진행 중(응답의 작업 번호로 상태만 조회), 502·연결 실패=교회 PC나 서버가 꺼짐.
- 작업형 요청(weekly-draft)은 202의 job_id로 GET /jobs/{id}를 15초 간격, 최대 10분 조회한다.
  status가 queued·running이 아니면 멈춘다. done이어도 results.<day|praise>.warnings와 notes를 모두 보고한다.
- 교회 PC 단계가 실패해도 앞의 주보 마무리 결과는 되돌리지 않는다.
- 주보 날짜(1단계의 YYYYMMDD)를 YYYY-MM-DD로 쓴다.

## N. 목차 등록 + 예배 PPT 1차 초안
1. POST /weekly-draft {"date": 날짜, "services": ["day","praise"]}
   (목차 등록 포함. 주보에 절기·헌신예배가 있으면 교회 PC가 그 덱을 고른다. 광고는 지난번 그대로 둔다.)
2. job_id를 기억하고 기다리지 말고 N+1로 간다(약 1분).

## N+1. 설교 원고 검색과 확인 ①
1. GET /sermons/search?date=날짜 → day·praise 각각 title, candidates(점수 순), prepared(이미 D:에 있는 작업본).
2. 사용자에게 한 번에 묻는다. 예:
   "낮예배 '승리의 기쁨을 나누는 공동체' → 1) 이규현목사-이기는성도\…\14. 승리의 기쁨을 나누는 공동체.hwp
    찬양예배 '우리 꾸미지 말고 채우십시다' → 1) 이규현목사-수영로 금요철야\228.꾸미지 말고 채우라.hwp
    맞으면 '맞아', 아니면 번호나 파일명을 알려 주세요."
   prepared가 있으면 "이미 D:에 준비된 원고가 있습니다(…)"도 함께 알린다.
   후보가 없거나 점수가 낮으면 그 예배는 원고 처리를 건너뛰고 이유를 알린다. 추측으로 고르지 않는다.

## N+2. 원고 준비
POST /sermons/prepare {"date": 날짜, "picks": {"day": 경로, "praise": 경로}}
→ D:\설교 영상\YYYY\YYYYMMDD\에 주일낮예배_<주보 설교제목>.hwpx·주일찬양예배_<주보 설교제목>.hwpx가 생기고(이미 있으면 그대로, existing:true — 예전 이름 <제목>.hwpx도 그대로 쓴다) 원고 text가 온다. _원본.hwpx는 만들지 않는다(original_file은 늘 null).
errors가 있으면 그 예배만 건너뛰고 보고한다.

## N+3. 소제목·참조구절과 확인 ② (예배마다, 원고 text로)
- 소제목: 원고에 이미 소제목 줄이 있으면("** 소제목" 또는 "1. 소제목" 형식의 줄) 그것을 "원고 소제목"으로 1순위 제안한다.
  없으면 sermon-outline-titles 스킬 규칙으로 5단락·소제목 3세트를 만든다.
- 참조구절: sermon-reference-verses 스킬 규칙으로 원고 순서대로 뽑는다(설교 본문 R_A_본문/R_B_본문은 제외).
  PPT용 형식: 절 전체면 "책 N장 M절", 원고가 일부만 인용하면 "책 N장 M절 :: … 인용 부분 …"(절 번호는 넣지 않음).
  시편은 "시편 N편 M절"로 쓴다(장도 받지만 슬라이드에는 편으로 나온다).
  항목에 ';'와 소제목에 '|'는 쓰지 않는다.
- N 단계 작업 결과(GET /jobs/{job_id})도 이때 확인해 함께 보고한다(실패면 그 내용).
- 사용자에게 한 번에 보여 주고 고르게 한다: 낮·찬양 각각 소제목 안 + 참조구절 목록. "낮 원고 소제목, 찬양 1안"처럼 답하게 한다.
  답이 없으면 N+4 이후를 하지 않는다.

## N+4. 원고 hwpx 반영
- GET /sermons/file?date=날짜&service=day|praise 로 작업본을 받아, 형광펜은 sermon-reference-verses, 소제목 굵게는
  sermon-titles-to-hwpx 규칙대로 고친 뒤 PUT /sermons/file?date=날짜&service=… (본문=파일 바이트,
  Content-Type: application/octet-stream)으로 올린다. 원고 글자는 바꾸지 않는다.
- 작업본은 서버가 예배 접두(주일낮예배_/주일찬양예배_, 없으면 예전 <제목>.hwpx)로 고른다. 백업은 처음 올릴 때만
  서버가 <작업본>_백업.hwpx로 만든다(응답 backup). _원본.hwpx는 만들거나 찾지 않는다.
- 작업본에 이미 굵은 소제목·형광펜이 있으면(사람이 먼저 했거나 원고에 원래 있음) 그 부분은 다시 넣지 않는다.

## N+5. 예배 PPT 2차 반영
1. POST /weekly-draft {"date": 날짜, "services": ["day","praise"], "upload_outline": false,
   "outline_day": [...], "outline_praise": [...], "references_day": [...], "references_praise": [...]}
2. done이면 GET /jobs/{id}/preview?service=day 와 ?service=praise 를 받아 열어 보고 확인한다:
   날짜, 찬송(경배·찬송1·찬송2·봉헌), 교독문, 대표기도(이름이 맞는 슬라이드만 보임), 본문·쪽수, 설교 제목·강해 표시,
   설교목차(소제목 수만큼, n번째 장에서 n번째 강조), 참조구절, 글자 넘침.
3. 보고:
   - 예배마다 쓴 덱 종류(results.*.kind: sunday_day·feast_day·sunday_praise·devotion)와 저장 경로(deck)·복사본(copy_path)
   - 경고 전부(특히 교독문 번호 불일치, 광고 그대로, 소제목·참조 없음)
   - 미리보기에서 본 이상한 점
   - "낮예배 광고는 직접 넣어 주세요. 넣은 뒤 '찬양예배 광고 맞춰줘'라고 하면 찬양예배에도 맞춥니다."

## 찬양예배 광고 맞춰줘 (따로 요청받았을 때)
POST /weekly-draft {"date": 이번 주일, "services": ["praise"], "upload_outline": false, "ads": "require"}
→ 찬양 자리 덱을 다시 만들며 광고를 낮예배 덱의 광고 구역에서 가져온다(설교목차·참조는 이미 들어간 이번 주 것 유지).
done이면 미리보기의 광고 부분을 확인하고 보고한다.
````
