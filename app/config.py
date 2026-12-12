"""환경 설정 및 경로 검증."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.path_settings import get_resolved_path, init_path_db

ROOT_DIR = Path(__file__).resolve().parent.parent

load_dotenv(ROOT_DIR / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    public_url: str = ""
    trust_proxy_headers: bool = True
    forwarded_allow_ips: str = "127.0.0.1"

    admin_username: str = "admin"
    # 이 PC(127.0.0.1)에서 직접 접속하면 로그인 없이 관리자로 처리 — 프록시 경유 접속은 제외
    auto_login_local: bool = True
    cookie_secure: bool = False

    siiru_api_base: str = "https://www.newpeoplech.com"
    siiru_api_key: str = ""

    # 외부(맥·휴대폰 Claude)에서 /api/automation/* 만 부를 수 있는 키. 헤더 X-Worship-Api-Key.
    automation_api_key: str = ""

    # 설교 원고 자동화(/api/automation/sermons/*) — 원고 원본 루트(UNC). 안 열리면 로컬 동기화 폴더를 쓴다.
    sermon_source_dir: str = r"\\churchCloud\ARCHIVE\목사님 문서\설교 원고"
    sermon_source_fallback_dir: str = r"C:\Users\churchCom\Documents\churchCloud\목사님 문서\설교 원고"
    # 원고 검색에서 뺄 하위 폴더(루트 기준, 쉼표 구분)
    sermon_exclude_dirs: str = r"_설교원고정리,★원고 타이핑\설교 외 문서"
    # 그 주 원고 hwpx를 두는 곳: <루트>\YYYY\YYYYMMDD
    # 예배 PPT 날짜 복사본(주일낮예배-YYYYMMDD.pptx 등)도 같은 주 폴더에 둔다.
    sermon_video_root: str = "/Volumes/ARCHIVE/설교 자료/설교 영상" if sys.platform == "darwin" else r"D:\설교 영상"
    # 방송용 설교목차 PPT 폴더(설교목차-주일낮예배.pptx·설교목차-주일찬양예배.pptx). 예배 PPT를 만들 때
    # 소제목이 있으면 이 파일들도 그 자리에서 바꾼다(날짜 복사본 없음). 비우면 하지 않는다.
    broadcast_outline_dir: str = ("/Volumes/ARCHIVE/교회 문서/06 방송/설교목차" if sys.platform == "darwin"
                                  else r"C:\Users\churchCom\Documents\churchCloud\교회 문서\06 방송\설교목차")
    broadcast_outline_day: str = "설교목차-주일낮예배.pptx"
    broadcast_outline_praise: str = "설교목차-주일찬양예배.pptx"
    # OBS 방송 자막 글자 파일 폴더. 예배 PPT를 만들 때 주보 목차 값으로 <폴더>/오전·오후/*.txt를 쓴다.
    # OBS 텍스트 소스는 <폴더>/현재/*.txt를 읽고, 현재로 복사는 <폴더>/obs-start.ps1이 한다. 비우면 하지 않는다.
    obs_text_dir: str = ("/Volumes/ARCHIVE/교회 문서/06 방송/OBS" if sys.platform == "darwin"
                         else r"C:\Users\churchCom\Documents\churchCloud\교회 문서\06 방송\OBS")
    # 주차별 OBS 장면 모음: 이 장면 모음(OBS가 저장하는 JSON)을 본보기로 그 주 목차 값을 넣어
    # <SERMON_VIDEO_ROOT>/YYYY/YYYYMMDD/OBS/에 만들고, OBS 켜기 때 OBS 설정 폴더에 넣어 연다. 비우면 안 만든다.
    obs_scene_template: str = "" if sys.platform == "darwin" else str(
        Path(os.environ.get("APPDATA", "")) / "obs-studio" / "basic" / "scenes" / "예배_스트리밍_2027.json")
    obs_profile: str = "주일낮예배 스트리밍"  # OBS 프로파일 이름(--profile)
    obs_start_scene: str = "예배준비"  # OBS를 켤 때 처음 보일 장면
    obs_keep_weeks: int = 6  # OBS 설정 폴더에 남겨 둘 주차별 장면 모음 수(주차 폴더 원본은 지우지 않는다)
    # 설교 영상 타이틀 JPG: Photoshop 템플릿 PSD({year} 자리에 연도, 그 해 파일이 없으면 최근 연도).
    # 낮 예배 PPT를 만들 때 <SERMON_VIDEO_ROOT>/YYYY/YYYYMMDD/YYYYMMDD-주일낮예배 설교-Title.jpg로 저장한다. 비우면 안 만든다.
    sermon_title_psd: str = r"D:\설교 영상\(Footage)\{year}\{year}-주일낮예배 설교-Title.psd"
    # 제목이 이 글자 수(공백 포함) 이하면 "제목 1줄", 넘으면 "제목 2줄" 그룹
    sermon_title_line_chars: int = 14
    # 방송용 설교목차 글자 크기 상한(pt). 넘치면 2pt씩 줄인다(이 크기의 70%까지).
    broadcast_outline_max_pt: float = 66
    # 원고 색인(문서 첫머리의 제목·본문)을 다시 훑는 주기(분). 0이면 자동으로 훑지 않는다(refresh API로만).
    sermon_index_interval_minutes: int = 10

    # 예배 대시보드 창 (/dashboard) — Chrome --app 창 위치·크기
    # 모니터: "1280x1024"(해상도 일치) / "primary" / "1"·"DISPLAY1"(장치 번호)
    dashboard_monitor: str = "1280x1024"
    # "눈에 보이는" 창 크기(제목 표시줄 포함, 물리 px) — 2026-11-08 원본 해상도 캡처 실측값.
    # Windows의 보이지 않는 테두리(보통 좌·우·아래 7px)는 포함하지 않는다. 실행기가 창을 띄운 뒤
    # DWM으로 테두리를 재서 바깥 크기(SetWindowPos 값)를 자동 보정한다.
    dashboard_width: int = 843
    dashboard_height: int = 357
    # bottom-left / bottom-right / top-left / top-right — 작업 영역(작업표시줄 제외) 기준
    dashboard_anchor: str = "bottom-left"
    dashboard_always_on_top: bool = False
    # 비워 두면 Chrome → Edge 순으로 자동 탐색
    dashboard_browser: str = ""

    @property
    def hwp_template_path(self) -> Path:
        return get_resolved_path("hwp_template")

    @property
    def day_ppt_template_path(self) -> Path:
        return get_resolved_path("day_ppt_template")

    @property
    def hymn_ppt_dir(self) -> Path:
        return get_resolved_path("hymn_ppt_dir")

    @property
    def responsive_ppt_dir(self) -> Path:
        return get_resolved_path("responsive_ppt_dir")

    @property
    def output_dir(self) -> Path:
        return get_resolved_path("output_dir")

    def ensure_output_dir(self) -> Path:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return self.output_dir

    def validate_hwp_template(self) -> None:
        if not self.hwp_template_path.is_file():
            raise FileNotFoundError(
                f"주보 hwpx 템플릿을 찾을 수 없습니다: {self.hwp_template_path}"
            )

    def validate_day_ppt_template(self) -> None:
        if not self.day_ppt_template_path.is_file():
            raise FileNotFoundError(
                f"주일낮예배 PPT 템플릿을 찾을 수 없습니다: {self.day_ppt_template_path}"
            )

    def validate_hymn_dir(self) -> None:
        if not self.hymn_ppt_dir.is_dir():
            raise FileNotFoundError(
                f"찬송가 PPT 폴더를 찾을 수 없습니다: {self.hymn_ppt_dir}"
            )

    def validate_responsive_dir(self) -> None:
        if not self.responsive_ppt_dir.is_dir():
            raise FileNotFoundError(
                f"교독문 PPT 폴더를 찾을 수 없습니다: {self.responsive_ppt_dir}"
            )


settings = Settings()
init_path_db()
