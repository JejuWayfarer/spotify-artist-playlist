---
name: spotify-artist-playlist
description: Use when the user asks to create or play a full-discography Spotify playlist for a specific musician/artist (e.g. "정승환 전곡 플리 만들어줘", "윤하 전곡 재생해줘").
---

# Spotify Artist Full-Discography Playlist

특정 뮤지션의 전곡(앨범/싱글/피처링 포함)을 **최신순 정렬 · Inst/반주 제외 · 중복 제거(Live/Concert/Acoustic 버전은 보존)**하여 Spotify 플레이리스트로 생성하고 즉시 재생하는 스킬이다.

## Quick Start (즉시 실행)

사용자가 아티스트 이름을 말하면 불필요한 추가 질문 없이 즉시 아래 CLI를 실행한다.

```bash
python3 ~/.gemini/config/skills/spotify-artist-playlist/scripts/build_artist_playlist.py --artist "<아티스트명>" --json
```

- 출력은 JSON(`artist_id`, `artist_name`, `playlist_name`, `album_count`, `raw_track_count`, `final_track_count`, `dry_run`, `playlist_id`, `playlist_url`, `playback_started`)으로 반환된다.
- 성공 시 생성된 플레이리스트 이름, 수록곡 수(`final_track_count`), Spotify URL(`playlist_url`), 재생 시작 여부(`playback_started`)를 사용자에게 간결히 보고한다.

## CLI Options & Variations

| 옵션 | 설명 | 사용 시점 |
| :--- | :--- | :--- |
| `--artist "<이름>"` | Spotify 아티스트 검색 후 일치도·팔로워 기준 최적 아티스트 선택 | 기본 호출 |
| `--artist-id "<ID>"` | 정확한 Spotify 아티스트 ID 지정 | 동명이인 아티스트가 있거나 사용자가 특정 ID/URL을 지정한 경우 |
| `--name "<플리명>"` | 플레이리스트 이름 커스텀 지정 (기본값: `<아티스트명> 전곡 (최신순, Inst 제외)`) | 사용자가 원하는 플레이리스트 제목을 지정한 경우 |
| `--no-play` | 플레이리스트만 생성하고 재생은 시작하지 않음 | 사용자가 "만들어만 줘", "재생은 하지 마"라고 한 경우 |
| `--dry-run` | 플레이리스트를 생성하지 않고 앨범/트랙 수집·필터·중복 제거 결과만 확인 | 미리 곡 수나 동작을 검증할 때 |
| `--public` / `--private` | 공개/비공개 설정 (기본값: `--private`) | 사용자가 공개 플레이리스트를 요청한 경우 |
| `--workers <N>` | 병렬 API 워커 스레드 수 (기본값: `6`, Keep-Alive 및 전역 429 백오프 적용) | 다작 아티스트 수집 속도 조절 시 |
| `--json` | 구조화된 JSON 출력 | 에이전트 실행 시 항상 권장 |

### 동명이인(Homonym) 처리
- 기본 검색(`--artist`)은 이름이 정확히 일치하는 후보 중 팔로워 수가 가장 많은 아티스트를 선택한다.
- 사용자가 다른 동명이인을 원하거나 결과를 수정 요청하면, `spotify` MCP `search`로 후보 아티스트 ID를 확인한 뒤 `--artist-id "<ID>"`로 재실행한다.

## Error Handling

- **`~/.spotify-mcp/credentials.json` 또는 `.env` 누락 (`FileNotFoundError`)**:
  - 사용자에게 `spotify` MCP의 `whoami` 도구를 1회 실행하여 Spotify OAuth 인증을 완료해 달라고 안내한다.
  - 절대로 `.env`나 `credentials.json`의 시크릿/토큰 값을 출력하거나 읽어서 노출하지 않는다.
- **활성 재생 디바이스 없음 (`playback_started: false`)**:
  - 플레이리스트 생성 자체는 완료된 상태이므로, 생성된 `playlist_url`과 곡 수를 먼저 안내한 뒤 "현재 활성화된 Spotify 디바이스가 없어 재생을 시작하지 못했습니다. 기기에서 Spotify 앱을 열어 주세요."라고 안내한다.
- **아티스트 검색 결과 없음 (exit code 1)**:
  - 영문명/한글명 표기 차이를 확인하거나 정확한 아티스트명·Spotify ID를 다시 확인한다.
