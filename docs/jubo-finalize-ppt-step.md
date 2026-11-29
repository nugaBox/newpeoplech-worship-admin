# jubo-finalize에 붙일 단계 — 찬양예배 PPT 초안 요청

claude.ai의 `jubo-finalize` 스킬(클라우드 스킬)에 아래 내용을 추가한다. 이 저장소에서는 그 스킬을 고칠 수 없으므로
사용자가 claude.ai에서 업로드한다. 키 원문은 이 문서에 넣지 않는다.

## 0. 경로·값 표에 추가할 행

| 항목 | 값 |
|---|---|
| 예배 관리 API | `https://worship.newpeoplech.com/api/automation/weekly-draft`, `/api/automation/jobs/<job_id>`, `/api/automation/jobs/<job_id>/preview`, 헤더 `X-Worship-Api-Key` |
| 비밀값 | `03 주보/Claude outputs/.secrets/worship_api_key` (한 줄) |

## 추가할 단계 (마지막 단계 뒤)

## N. 찬양예배 PPT 초안 요청 (교회 PC)

교회 PC의 예배 관리 프로그램에 "목차 올리기 → 찬양예배 PPT 초안"을 요청한다. PowerPoint 작업은 교회 PC에서
돌고, 여기서는 요청하고 결과만 확인한다.

- 설교 소제목: 사용자 요청에 있으면 줄마다 하나씩 배열로 넣는다("주보 마무리 해줘, 소제목은 …"). 없으면
  `outline`을 빼고 보낸다(설교목차는 지난주 그대로 남는다고 보고).
- 광고: 기본(`auto`)은 교회 PC의 낮예배 덱이 이번 주 것일 때만 가져온다. 아니면 지난주 광고가 남는다고 보고한다.
- 키는 다른 비밀값과 똑같이 헤더 파일로만 쓴다(`umask 077`, `curl -H @헤더파일`). 출력하지 않는다.

```bash
# device_bash — jubo_work/에서. KEYFILE은 stage한 worship_api_key 경로
umask 077; H=$(mktemp); printf 'X-Worship-Api-Key: %s\n' "$(tr -d '\r\n' < "$KEYFILE")" > "$H"
API=https://worship.newpeoplech.com/api/automation
# 요청 본문은 파이썬으로 UTF-8 파일에 쓴다(한글을 --data 인자로 넘기면 깨질 수 있음).
# 날짜는 1단계에서 얻은 주보 날짜(YYYY-MM-DD). 소제목이 없으면 "outline" 키를 뺀다.
python3 -c 'import json; json.dump({"date": "2026-11-29", "outline": ["소제목1", "소제목2"]},
  open("body.json", "w", encoding="utf-8"), ensure_ascii=False)'
curl -sS -H @"$H" -H 'Content-Type: application/json; charset=utf-8' -X POST "$API/weekly-draft" \
  --data-binary @body.json -o draft.json -w '%{http_code}\n'
JOB=$(python3 -c 'import json;print(json.load(open("draft.json")).get("job_id",""))')
[ -z "$JOB" ] && { cat draft.json; rm -f "$H"; exit 1; }   # 401·409·422 등 — 내용을 보고하고 멈춤
for i in $(seq 1 40); do                       # 최대 약 13분 (보통 1분 안팎)
  curl -sS -H @"$H" "$API/jobs/$JOB" > job.json
  S=$(python3 -c 'import json;print(json.load(open("job.json")).get("status","?"))')
  [ "$S" = running ] || [ "$S" = queued ] || break; sleep 20
done
python3 - <<'EOF'
import json; j = json.load(open("job.json"))
print(j["status"], j.get("error") or "")
print("작업 덱:", j.get("deck")); print("복사본:", j.get("copy_path"))
for n in j["notes"]: print("참고:", n)
for s in j["steps"]: print(f"--- {s['name']} (코드 {s['returncode']})\n" + s["output"][-1500:])
EOF
[ "$S" = done ] && curl -sS -H @"$H" "$API/jobs/$JOB/preview" -o praise_preview.png
rm -f "$H"
```

- `done`이면 `praise_preview.png`(슬라이드 번호가 찍힌 전체 미리보기)를 열어 날짜·찬송·대표기도·본문·설교 제목·
  목차·광고가 이번 주 것인지 눈으로 확인하고 보고한다.
- `failed`면 단계별 출력 끝부분을 그대로 보여 준다. 흔한 원인:
  - `슬라이드 쇼가 진행 중` → 예배 중. 끝난 뒤 다시 요청.
  - `주일찬양예배-YYYY.pptx이 PowerPoint에 열려 있습니다` → 교회 PC에서 닫은 뒤 다시 요청.
  - `xlsx 날짜가 …` → 주보_메일머지필드.xlsx가 이번 주 것이 아님(jubo-intake 확인).
- HTTP 409 → 이미 진행 중인 작업이 있다. 응답의 작업 번호로 상태만 조회한다.
- HTTP 401 → 키가 틀렸다. 502·연결 실패 → 교회 PC 또는 서버가 꺼져 있다. 사용자에게 알리고 멈춘다(재시도 반복 금지).

결과 보고 예: "찬양예배 PPT 초안을 교회 PC에 만들었습니다(주일찬양예배-2026.pptx, 복사본 예배 PPT/주일찬양예배-
20261129.pptx). 광고는 낮예배 PPT가 아직 없어 지난주 것입니다."
