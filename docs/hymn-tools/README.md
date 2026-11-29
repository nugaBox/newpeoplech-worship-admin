# 찬송가 PPT 파일 정리 도구 (2025-09)

2025년 9월 찬송가 PPT 645곡을 `찬NNN_제목.ppsx` 형식으로 정리할 때 쓴 일회성 스크립트다.
교독문 PPT 정리(체크리스트 5번)에 다시 쓸 수 있어 보관한다. 이 프로젝트의 앱 코드와는 관계없다.

당시 순서 (대상: `C:\Users\churchCom\Documents\praise`):

1. `rename_hymn.py` — `100장_미리암과 여인들이_새찬송가악보_PPT.pptx` → `찬100_미리암과여인들이.pptx`
   (제목 공백 제거, 윈도우 금칙문자 제거)
2. `pad_hymn_numbers.py` — 번호 자리수 맞추기 (`찬1_` → `찬001_`). `--width 3`, `--include-ppsx`
3. `ooxml_slideshow_toggle.py --to-ppsx` — pptx → ppsx 전환. PowerPoint 없이 `[Content_Types].xml`만 바꾼다.
   645곡 모두 성공했다.

세 스크립트 모두 `--root <폴더> --dry-run`으로 먼저 결과를 확인하고, 실행하면 CSV 로그를 남긴다.

LibreOffice로 변환하던 `ppt_batch_convert.py`/`_v2.py`는 일부 파일에서 실패해 3번 방식으로 바꿨으므로 보관하지 않았다.
