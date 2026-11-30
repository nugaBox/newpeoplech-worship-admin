"""환경 설정 및 경로 검증."""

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
    sermon_video_root: str = r"D:\설교 영상"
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
