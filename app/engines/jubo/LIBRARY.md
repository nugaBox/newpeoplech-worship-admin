# jubo — 광주새백성교회 주보 자동화 라이브러리

한컴오피스 없이 주보 hwpx 완성본을 만든다. hwpx가 zip + XML이고, 템플릿의
메일머지 필드가 `<hp:t>{{F_날짜}}</hp:t>` 형태의 평문이기 때문에 가능하다.

이 라이브러리 하나가 기존 수작업 네 단계를 대체한다.

1. 주보_메일머지필드.xlsx 채우기
2. 한글 "메일머지 만들기"
3. `^` → `^l`, `\` → `^n` 찾아바꾸기
4. 콰이어트툰 그림 삽입

## 모듈

| 파일 | 하는 일 |
|---|---|
| `fields.py` | 65개 필드 정의, 값 정규화, 검증(주차·호수 연속성, 기도자 승계, 개행 기호) |
| `hwpx_merge.py` | ★ 템플릿 치환 + 문단 분리 + 그림 삽입 |
| `prev_bulletin.py` | 지난주 주보 hwpx/PDF에서 값 복원, 이번주 제안값 계산 |
| `xlsx_io.py` | 한글 메일머지용 xlsx 읽기/쓰기 |
| `pdf_tools.py` | 주보 PDF → 120dpi PNG |
| `cli.py` | 명령줄 도구 |

## 쓰는 법

```bash
python run.py prev "광주새백성교회_주보_2026.hwpx" --suggest --out 이번주.json
python run.py validate 이번주.json --prev "광주새백성교회_주보_2026.hwpx"
python run.py xlsx 이번주.json "주보_메일머지필드.xlsx"
python run.py build 이번주.json \
    --template "광주새백성교회_주보_2026_메일머지.hwpx" \
    --out      "광주새백성교회_주보_2026.hwpx" \
    --image    "1분 묵상/콰이어트툰/260816.png"
python run.py png "■ 새백성교회보/2026/20260816-1292.pdf" --dpi 120
python run.py publish 이번주.json
```

## 회귀 테스트

지난주 한글 산출물을 파이썬으로 재현해 본문이 문단 단위로 완전히 같은지 확인한다.
템플릿을 바꾸거나 코드를 고쳤으면 반드시 통과시킨다.

```bash
python tests/test_regression.py \
    --template  "광주새백성교회_주보_2026_메일머지.hwpx" \
    --reference "지난주_광주새백성교회_주보_2026.hwpx" \
    --image     "1분 묵상/콰이어트툰/260809.png"
```

2026-08-09(1291호) 기준 **244문단 완전 일치** 확인됨.

## hwpx 편집 규칙 (수정할 때 지킬 것)

- `^` → `<hp:lineBreak/>` 를 같은 `<hp:t>` 안에 넣는다
- `\` → `<hp:p>`를 나눈다. 첫 문단은 원본을 재사용해 메일머지 `fieldBegin`을 유지하고
  `fieldEnd`는 마지막 문단으로 옮긴다
- 텍스트를 고친 `<hp:p>`의 **직계** `<hp:linesegarray>`를 지운다. 원본 편집기의 줄 배치
  캐시라 남겨두면 새 텍스트가 옛 배치에 맞춰 깨진다. 하위 표 안쪽은 건드리지 않는다
- 그림은 `BinData/imageN.PNG` 추가 + `Contents/content.hpf` 매니페스트 등록 +
  `<hp:pic>` 삽입 세 가지가 모두 있어야 한다. 폭 11195 HWPUNIT 고정, `imgDim`은 픽셀 × 75

## 알려진 한계

- 한글이 메일머지 후 일부 필드의 누름틀을 지운다 (관측: `R_묵상말씀`, `R_행사4주`).
  그 필드는 `prev`로 복원되지 않으니 수동으로 채운다
- `R_C_예배명`·`R_C_인도설교`·`R_C_인도자`는 템플릿에 플레이스홀더가 없어 출력되지 않는다
- hwpx → PDF는 한컴오피스가 필요하다 (이 라이브러리 범위 밖)

## 리포 이식

`newpeoplech-worship-admin`의 `app/engines/`로 그대로 옮길 수 있다. 순수 파이썬이라
win32com이 필요 없고, 한글이 없는 PC에서도 주보 생성 API가 돈다.

## 의존성

`lxml`, `openpyxl`, `pillow`, `pypdf` — PDF→PNG에는 `pdftoppm`(poppler) 또는 `pymupdf`.
