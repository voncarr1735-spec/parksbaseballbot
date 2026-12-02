# ⚾ Daily Baseball News Bot (KBO / MLB / NPB)

매일 **오전 7시 전(KST 06:53 예약)**에 KBO, MLB, NPB의 최근 주요 뉴스와 22개 구단+MLB 공식 유튜브를 자동 수집해 **텔레그램 브리핑 + 모바일 웹 대시보드(GitHub Pages)**로 제공하는 **100% 무료 GitHub Actions 자동화 봇**입니다.

- **모바일 웹 대시보드**: KBO / MLB / NPB 탭 + 한시적 **🔥 스토브리그 탭(2027 FA 총괄표 · 10개 구단 외국인·아시아쿼터 현황표)** + 52개 팀 응원 구단 필터 + 원터치 `⚡ 지금 수집`
- **기본 모드 (`GEMINI_API_KEY` 미설정)**: 리그별 최신 주요 뉴스 헤드라인 자동 번역 + 원문 링크 정리
- **AI 요약 모드 (`GEMINI_API_KEY` 설정 시)**: 한국어 + 영문(MLBTR·MLB.com) + 일본어(NPB) 기사를 통합 수집한 뒤 Gemini AI가 중복 제거·기사체 정제·3줄 핵심 브리핑 작성 및 FA/외국인 공식 계약 자동 반영

---

## GitHub Actions 배포 방법 (3분 설정)

### 1. GitHub 저장소 생성 및 푸시
**Public(공개) 저장소**를 사용하면 GitHub Actions 실행 시간과 GitHub Pages 웹 대시보드를 **무료 무제한**으로 이용할 수 있습니다. (봇 토큰·API 키는 GitHub Secrets로 안전하게 분리 관리됩니다.)

```bash
cd baseball-news-bot
git init
git add .
git commit -m "Initial baseball news bot"
git branch -M main
git remote add origin https://github.com/<본인아이디>/<저장소이름>.git
git push -u origin main
```

### 2. GitHub Secrets 등록
GitHub 저장소 페이지 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**에서 아래 값을 추가하세요.

| Secret 이름 | 필수 여부 | 설명 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | **필수** | `@BotFather`에서 발급받은 봇 토큰 |
| `TELEGRAM_CHAT_ID` | **필수** | 알림을 받을 본인의 텔레그램 Chat ID |
| `GEMINI_API_KEY` | 선택 | 설정하면 AI 핵심 요약 활성화 (Google AI Studio에서 발급) |

### 3. 수동 테스트 실행
1. GitHub 저장소 상단 **Actions** 탭 이동
2. 왼쪽 메뉴에서 **Daily Baseball News (KBO/MLB/NPB)** 클릭
3. 오른쪽 **Run workflow** 버튼 클릭 → 약 30초 후 텔레그램으로 메시지가 도착하면 완료!

> **참고**: GitHub Actions 무료 스케줄(`cron`)은 서버 혼잡도에 따라 지연될 수 있어, 가장 붐비는 정시(:00)를 피해 06:53에 예약되어 있습니다.
>
> **수집 속도**: 수집 직후 AI 없는 1차본을 먼저 게시(대시보드 약 20초 내 반영)하고, Gemini 정리본(3줄 브리핑 포함)을 이어서 게시합니다. 대시보드는 두 단계를 자동으로 따라가며 반영합니다.

---

## 로컬에서 테스트하기

```bash
pip install -r requirements.txt

# 텔레그램 전송 없이 수집 결과만 터미널에서 확인
python main.py --dry-run

# 실제 텔레그램 전송 테스트 (.env 파일 작성 후 실행)
cp .env.example .env
python main.py
```
