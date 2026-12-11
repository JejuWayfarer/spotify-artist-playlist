# spotify-artist-playlist

특정 아티스트의 Spotify 전곡 플레이리스트를 초고속(1~3초)으로 생성하고 재생하는 순수 Python 표준 라이브러리 기반 CLI 및 에이전트 스킬입니다.

Ultra-fast (1-3s) pure Python stdlib CLI and agent skill that builds a complete, deduplicated, latest-first Spotify playlist for any artist and starts playback.

## 왜 빠른가? (Why It's Fast)

기존 MCP 도구로 아티스트의 수십 개 앨범을 순차 조회하면 수백 번의 라운드트립으로 30~60초 이상 소요됩니다.  
이 도구는 `~/.spotify-mcp/`의 기존 OAuth 자격 증명을 재사용하여 Spotify Web API를 직접 배치 호출합니다:
- `GET /artists/{id}/albums?limit=10` 병렬 페이지네이션
- `GET /albums?ids=...` (20개 앨범 단위 병렬 배치 조회 + 대형 앨범 트랙 병렬 페이지네이션)
- `POST /playlists/{id}/tracks` (100곡 단위 청크 추가)
- 스레드별 `http.client.HTTPSConnection` Keep-Alive 재사용 및 전역 429 `Retry-After` 백오프 게이트 (`_RateLimitGate`)

## 주요 기능 (Features)

- **전곡 수집**: 정규/싱글/컴필레이션 참여(`album,single,appears_on`) 트랙 전체 수집 후 대상 아티스트 트랙만 필터링
- **정교한 Inst 제외**: `(Inst.)`, `- Instrumental`, `(반주)` 등은 제외하되 `Instead`, `Instagram`, `Instinct` 등 일반 단어는 오탐하지 않음
- **스마트 중복 제거**:
  - ISRC 및 정규화된 제목(유니코드 `′` ↔ `'` 통일) 기준 중복 제거
  - `Live`, `Concert`, `Acoustic` 등 버전 태그는 별도 트랙으로 보존
  - 동일 곡이 여러 앨범(정규/OST/컴필)에 수록된 경우 가장 최신 발매일 버전 유지
- **최신순 정렬**: `release_date` 내림차순, 동일 앨범 내 `disc_number`/`track_number` 오름차순

## 요구 사항 (Requirements)

- Python 3.10+ (외부 패키지 의존성 없음, stdlib 전용)
- `~/.spotify-mcp/credentials.json` 및 `~/.spotify-mcp/.env` (Spotify MCP `whoami` 실행으로 사전 인증)

## 사용법 (CLI Usage)

```bash
# 기본: 검색 -> 플레이리스트 생성 -> 재생
python3 scripts/build_artist_playlist.py --artist "정승환" --json

# 특정 아티스트 ID 지정 & 커스텀 이름 & 재생 안 함
python3 scripts/build_artist_playlist.py --artist-id "4kL2..." --name "정승환 모음" --no-play

# 드라이 런 (플레이리스트 생성 없이 수록곡 수만 확인)
python3 scripts/build_artist_playlist.py --artist "윤하" --dry-run --json
```

### 옵션 목록

- `--artist <NAME>`: 검색할 아티스트명
- `--artist-id <ID>`: 정확한 Spotify 아티스트 ID
- `--name <TITLE>`: 플레이리스트 이름 지정
- `--no-play`: 플레이리스트 생성 후 재생 생략
- `--dry-run`: 플레이리스트를 생성하지 않고 필터/중복 제거 결과만 출력
- `--public` / `--private`: 공개 여부 설정 (기본값: `--private`)
- `--workers <N>`: 병렬 API 요청 워커 스레드 수 (기본값: `6`, 1 이상)
- `--json`: JSON 형식 출력

## 테스트 실행 (Running Tests)

```bash
python3 -m unittest discover -s tests -v
```
