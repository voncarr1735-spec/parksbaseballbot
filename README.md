# ⚾ Daily Baseball News Bot (KBO / MLB / NPB)

대시보드의 **⚡ 지금 수집** 버튼을 누를 때만 KBO, MLB, NPB의 최근 주요 뉴스와 22개 구단+MLB 공식 유튜브를 수집해 **모바일 웹 대시보드(GitHub Pages)**로 보여주는 **100% 무료 GitHub Actions 봇**입니다. (예약 자동 수집 없음)

- **모바일 웹 대시보드**: KBO / MLB / NPB 탭 + 한시적 **🔥 스토브리그 탭(2027 FA 총괄표 · 10개 구단 외국인·아시아쿼터 현황표 · 현황·순위: 총액 순위·계약 타임라인·구단별 보강/유출)** + 52개 팀 응원 구단 필터 + 지난 방문 이후 새 기사·영상 `NEW` 표시 + 원터치 `⚡ 지금 수집`
- **스코어 · 기록지 · 순위**: 어제·오늘 경기 스코어 카드(KBO 공식 · MLB Stats API · 스포츠나비) → 카드를 누르면 이닝별 점수·R/H/E·승패세·결승타·홈런 요약과 공식 기록지 링크, `📊 순위 · 기록` 패널에서 팀 순위(최근 10경기·연속·홈/원정·득실 등)와 타자·투수 부문별 TOP 5
- **📈 기록실 (MLB · KBO)**: MLB는 브라우저가 MLB Stats API·Baseball Savant에서 바로 조회(세이버·Statcast·구종·타구 분포 포함), KBO는 수집 때 KBO 공식 기록실에서 10개 구단 전체 선수의 시즌 기록을 받아 `docs/kbo_stats.json`에 저장(시즌 중 6시간, 비시즌 일주일마다 갱신). 부문별 정렬·규정/전체/응원팀 보기·선수 검색·선수 카드(리그 백분위)
- **선수명 한글 표기**: MLB·NPB 선수 이름을 한글로 표시. NPB 일본인 선수는 스포츠나비의 이름 읽기(가나)를 외래어 표기법대로 변환하고, MLB·NPB 외국인 선수는 Gemini가 국내 언론 표기로 번역해 `docs/player_names_ko.json`에 저장합니다. 이름을 직접 고치려면 해당 줄의 `ko`를 바꾸고 `"manual": true`를 넣으세요.
- **기본 모드 (`GEMINI_API_KEY` 미설정)**: 리그별 최신 주요 뉴스 헤드라인 자동 번역 + 원문 링크 정리
- **AI 요약 모드 (`GEMINI_API_KEY` 설정 시)**: 한국어 + 영문(MLBTR·MLB.com) + 일본어(NPB) 기사를 통합 수집한 뒤 Gemini AI가 중복 제거·기사체 정제·3줄 핵심 브리핑 작성 및 FA/외국인 공식 계약 자동 반영

---

## GitHub Actions 배포 방법 (3분 설정)

### 1. GitHub 저장소 생성 및 푸시
**Public(공개) 저장소**를 사용하면 GitHub Actions 실행 시간과 GitHub Pages 웹 대시보드를 **무료 무제한**으로 이용할 수 있습니다. (API 키는 GitHub Secrets로 안전하게 분리 관리됩니다.)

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
| `GEMINI_API_KEY` | 선택 | 설정하면 AI 핵심 요약 활성화 (Google AI Studio에서 발급) |

### 3. 수동 테스트 실행
1. GitHub 저장소 상단 **Actions** 탭 이동
2. 왼쪽 메뉴에서 **Daily Baseball News (KBO/MLB/NPB)** 클릭
3. 오른쪽 **Run workflow** 버튼 클릭 → 약 20~40초 후 대시보드에 반영되면 완료! (평소에는 대시보드의 **⚡ 지금 수집** 버튼으로 실행)

> **참고**: 예약(cron) 자동 수집은 사용하지 않습니다. GitHub 무료 예약 실행은 수 시간씩 지연·누락되는 일이 잦아, 필요할 때 버튼으로 수집하는 방식으로 운영합니다.
>
> **수집 속도**: 수집 직후 AI 없는 1차본을 먼저 게시(대시보드 약 20초 내 반영)하고, Gemini 정리본(3줄 브리핑 포함)을 이어서 게시합니다. 대시보드는 두 단계를 자동으로 따라가며 반영합니다.

---

## 로컬에서 테스트하기

```bash
pip install -r requirements.txt

# 수집해서 docs/data.json만 갱신 (git 커밋·푸시 없음)
cp .env.example .env   # GEMINI_API_KEY를 넣으면 AI 정리까지 확인 가능
python main.py --dry-run
```
