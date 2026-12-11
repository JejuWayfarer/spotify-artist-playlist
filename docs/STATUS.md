# Project Status (`spotify-artist-playlist`)

## 현재 상태
- **구현 완료 (Task 1 & Task 2)**:
  - `scripts/build_artist_playlist.py`: 순수 Python stdlib 기반 Spotify 전곡 플레이리스트 생성·중복제거·최신순 정렬·재생 CLI 구현 완료.
  - `tests/test_build_artist_playlist.py`: 단위 테스트 작성 및 통과 확인.
  - `SKILL.md`, `README.md`, `.gitignore`, `docs/STATUS.md` 작성 완료.
- **미완료**:
  - 커밋 및 원격 저장소 푸시 (필요 시).
  - `~/.gemini/config/skills/spotify-artist-playlist` 경로 연결/배포 확인.

---

## 5줄 핸드오프 브리프
- **완료 작업**: `build_artist_playlist.py` CLI 및 단위 테스트 구현, `SKILL.md`·`README.md`·`.gitignore`·`docs/STATUS.md` 문서화 완료.
- **다음 단일 작업**: 변경 사항 최종 검토 후 단일 커밋 생성 및 스킬 경로(`~/.gemini/config/skills/spotify-artist-playlist`) 연동 확인.
- **기각한 접근법과 이유**:
  - MCP 도구 순차 호출 방식: 앨범 수십 개 조회 시 수백 회 라운드트립으로 30~60초 지연이 발생해 배치 Web API 직접 호출로 대체.
  - 외부 라이브러리(`requests`/`spotipy`) 의존: 별도 venv 설치 없이 즉시 실행 가능하도록 Python 3.10+ stdlib만 사용.
