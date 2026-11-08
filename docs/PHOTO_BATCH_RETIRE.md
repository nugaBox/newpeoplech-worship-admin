# newpeoplech-photo-batch 폐기 기록

공동체 앨범 업로드는 이 프로젝트의 **교회 사진 관리** 메뉴(`/photos`)로 옮겼다.
업로드 로직은 `app/engines/photo_library.py`, `app/engines/album_api.py`에 있고, 실행 코드는 photo-batch 폴더를 참조하지 않는다.

## 옮겨 둔 기록 (`docs/photo-album/`, 2026-11-08)

| 파일 | 내용 |
|---|---|
| `photo-batch-PLAN.md` | photo-batch 진행 기록 원본 — Phase 1~7, 알려진 예외 케이스, 연도별 현황 |
| `report-2026-07-13.md` | 게시판 일괄 업로드 보고서 |
| `공동체 앨범.md` | 2010년~ 행사 목록(제목·행사일자) |
| `upload-log.json` | 행사별 업로드 이력 (`YYYY-MM-DD_행사명` → seq, 사진 수) |
| `board-audit.json` | 2026-11-01 게시판 전체 점검 결과 (게시글 304건과 로컬 폴더 비교) |

중복 판단은 게시판 조회가 기준이라 `upload-log.json`이 없어도 업로드 기능은 동작한다.

## 가져오지 않은 것

- Synology Photos 다운로드·폴더 정리 스크립트(Playwright), 관리자 화면 조작 스크립트 — 더 쓰지 않음
- `work-list.json`, `sync-log.json`, `selectors.json`, `docs/DOM_NOTES.md` — Synology 동기화용
- `_claude/` — 홈페이지 API 소스 사본과 점검 로그. 원본은 `web-app-newpeoplech/docs/api/`
- `.env`, `.auth/` — 계정 정보와 브라우저 로그인 세션

## 남은 정리

- API 키는 사용자 환경변수 `SIIRU_API_KEY`를 쓰므로 지우지 않는다.
- photo-batch `.env`의 Synology·게시판 비밀번호를 더 쓰지 않으면 변경을 검토한다.
- 스킬 `church-photo-album-upload`를 없애려면 Claude 스킬 설정에서 따로 제거한다.
- `web-app-newpeoplech/docs/api/bb-board-reg.md` §11의 호출 주체 설명을 이 메뉴로 고친다.
