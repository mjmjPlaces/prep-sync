import os

import yt_dlp

# 수집할 타겟 채널/플레이리스트 목록
TARGET_URLS = [
    # 기존 타겟
    "https://www.youtube.com/playlist?list=PLQ8X53G5P_2mE2m7b05JbE9T5pEnkX_lG",  # 백종원 레시피 플레이리스트
    "https://www.youtube.com/@1mincook/videos",  # 1분요리 뚝딱이형 채널
    "https://www.youtube.com/@wtable/videos",  # 우리의식탁 채널
    # 추가 채널
    "https://www.youtube.com/@%EC%A7%91%EB%B0%A5%EC%97%B0%EC%A7%84%EC%9D%B4",  # 집밥연진이
    "https://www.youtube.com/@Nara_Gongju",
    "https://www.youtube.com/@larakitchen",
    "https://www.youtube.com/@yuda_table",
    "https://www.youtube.com/@user-eat_gulsya",
    "https://www.youtube.com/@mrs_macarons",
    "https://www.youtube.com/@wtable6077",
    "https://www.youtube.com/@%EB%A7%8C%EA%B0%9C%EC%9D%98%EB%A0%88%EC%8B%9C%ED%94%BC",  # 만개의레시피
    # 추가 플레이리스트
    "https://www.youtube.com/playlist?list=PLg2BLEVqgZxV3fGRjFyLxN87pv8Kku9nl",  # 신상출시 편스토랑 어남선생
    "https://www.youtube.com/playlist?list=PLg2BLEVqgZxX52MQHZzPDPkPO_5a7fDPh",  # 신상출시 편스토랑_2
    "https://www.youtube.com/playlist?list=PLgbB1gJhmG7BeMpdSHQ0Rwgz3fdJkUhVr",  # 집밥백선생1
    "https://www.youtube.com/playlist?list=PLgbB1gJhmG7CaECCxpprNkTvVjznpxsG3",  # 집밥백선생 시즌3
]

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 크롤링 제약 (옵션 A + B 동시 적용)
PLAYLIST_END = 200  # 옵션 A: URL당 최신/인기 영상 최대 200개
DATE_FROM = "20210101"  # 옵션 B: 업로드일 하한 (2021-01-01~)
DATE_TO = "20261231"  # 옵션 B: 업로드일 상한 (~2026-12-31)


def run_scraper():
    output_dir = os.path.join(PROJECT_ROOT, "raw_data", "youtube_recipes")
    os.makedirs(output_dir, exist_ok=True)

    ydl_opts = {
        "ignoreerrors": True,  # 에러 나도 다음 영상으로 계속 진행
        "skip_download": True,  # 용량 큰 영상은 다운로드 안 함
        "writesubtitles": True,  # 자막 추출
        "writeautomaticsub": True,  # 자동 생성 자막이라도 추출
        "subtitleslangs": ["ko"],  # 한국어만
        "playlistend": PLAYLIST_END,  # 옵션 A: URL당 최대 200개
        "daterange": yt_dlp.utils.DateRange(DATE_FROM, DATE_TO),  # 옵션 B: 최근 ~3년
        "outtmpl": f"{output_dir}/%(uploader)s_%(id)s.%(ext)s",
        "writeinfojson": True,  # 설명란(재료)이 포함된 메타데이터 저장
        # IP 차단 방지용 딜레이 (봇 탐지 완화)
        "sleep_interval": 3,  # 영상 하나 처리하고 기본 3초 대기
        "max_sleep_interval": 7,  # 최대 7초까지 랜덤하게 대기
    }

    print("[START] 취침 모드 크롤링을 시작합니다...")
    print(f"[PATH] 저장 경로: {output_dir}")
    print(f"[LIMIT] URL당 최대 {PLAYLIST_END}개 | 업로드 {DATE_FROM}~{DATE_TO}")

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        for url in TARGET_URLS:
            print(f"[{url}] 수집 시작...")
            ydl.download([url])

    print("[DONE] 모든 크롤링 작업이 완료되었습니다!")


if __name__ == "__main__":
    run_scraper()
