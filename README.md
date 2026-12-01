# 개인 맞춤형 공개 정보 통합 대시보드

초기 지원 정보원 선택 → 수집 → 본문 확인 → 관심 단어 분류 → 원문 이동 흐름을 구현한 Streamlit 과제입니다. 현재는 아래 8개 공개 정보원을 지원합니다. 다른 사이트는 수집 방식을 확인한 뒤 지원 목록에 추가할 수 있습니다.

## 교수님 실행 안내

이 폴더의 파일을 함께 받은 뒤, **인터넷에 연결된 컴퓨터에서 이 폴더를 PowerShell 터미널로 여세요.** Python 3.11 이상이 필요합니다. 아래 명령을 한 줄씩 실행하면 됩니다. 로컬 시연에는 별도 계정이나 API 키가 필요하지 않습니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:APP_LOCAL_DEMO = "1"
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

터미널에 표시된 `http://127.0.0.1:8501` 또는 `http://localhost:8501` 주소를 브라우저에서 여세요. 종료할 때는 실행 중인 터미널에서 `Ctrl+C`를 누릅니다. 첫 설치 이후에는 위 명령 중 마지막 두 줄만 실행하면 됩니다.

**시연 순서:** `관심 설정`에서 공통 관심 단어 `에너지, 연구, 인턴`을 저장합니다. `정보원 관리`의 초기 지원 목록에서 아래 두 정보원을 선택하고, 필요하면 사이트별로 다른 관심 단어를 저장한 뒤 `대시보드`를 열어 수집 결과와 원문 링크를 확인합니다.

- 에너지자원공학과 공지: `https://ere.snu.ac.kr/bbs/board.php?bo_table=sub5_1`
- 경기도 청년포털: `https://youth.gg.go.kr/gg/index.do`

첫 수집은 기준 목록이므로 기존 글에 “새 글” 표시가 붙지 않습니다. 이후 수집에서 처음 발견한 글부터 표시됩니다. 사이트 구조가 바뀌면 일부 주소는 수집 불가로 표시될 수 있습니다.

macOS·Linux에서는 `python3 -m venv .venv`를 실행한 뒤 `.venv/bin/python -m pip install -r requirements.txt`, `APP_LOCAL_DEMO=1 .venv/bin/python -m streamlit run streamlit_app.py` 순서로 실행합니다.
## 공개 배포 준비

1. GitHub 저장소에 코드와 `requirements.txt`를 올립니다. `.gitignore`에 지정된 로컬 DB·가상환경·실제 비밀 설정·기획서는 올리지 않습니다.
2. 외부 PostgreSQL 데이터베이스를 준비하고 접속 URL을 Streamlit 배포 Secrets의 `DATABASE_URL`에 설정합니다.
3. Auth0에서 **Regular Web Application**을 만들고, 아이디·비밀번호 방식의 Database Connection을 해당 앱에 연결합니다. 연결 설정의 **Requires Username**을 켜면 가입할 때 아이디와 이메일을 입력하고, 로그인할 때는 아이디 또는 이메일을 사용할 수 있습니다. 사용자가 직접 가입하도록 **Disable Sign Ups**는 끕니다. 이메일은 비밀번호 재설정에 사용되며, 이 앱은 메일함 접근 권한을 요청하지 않습니다. 해당 앱에 불필요한 소셜 로그인 연결은 활성화하지 않습니다.
4. Streamlit Community Cloud에서 저장소의 `streamlit_app.py`를 선택하고 Python 3.12로 배포합니다. 현재 앱의 주소는 `https://5s23g5yeldmp4fpsjy5aaf.streamlit.app/`입니다. Auth0 앱의 **Allowed Callback URLs**에 `https://5s23g5yeldmp4fpsjy5aaf.streamlit.app/oauth2callback`, **Allowed Logout URLs**에 `https://5s23g5yeldmp4fpsjy5aaf.streamlit.app/`를 등록합니다.
5. `.streamlit/secrets.toml.example`을 참고하여 Streamlit 배포 Secrets에 기존 `DATABASE_URL`을 유지하고 Auth0 앱의 **Domain**, **Client ID**, **Client Secret**을 `[auth]` 설정에 입력합니다. `server_metadata_url`은 `https://실제-Auth0-Domain/.well-known/openid-configuration` 형식이며, `redirect_uri`는 4번의 Callback URL과 정확히 같아야 합니다. `cookie_secret`은 긴 무작위 문자열로 설정합니다. 실제 비밀 값은 코드나 GitHub에 올리지 않습니다.
6. 테스트 계정 두 개로 각각 로그인하여 설정·수집 결과가 분리되는지, 로그아웃과 재방문 뒤 설정을 다시 불러오는지 확인합니다. 인증 또는 DB 설정이 없으면 앱은 사용자 데이터를 표시하지 않고 중단합니다.

## 사용 흐름

Auth0 화면에서 아이디·비밀번호로 가입 또는 로그인 → 공통 관심 단어 저장 → 초기 지원 정보원 선택과 정보원별 단어 설정 → 대시보드에서 수집·분류 결과 확인 → 원문 이동. 대시보드에는 각 정보원의 최근 성공한 수집에서 확인된 글만 표시합니다. 첫 수집은 기준 목록으로 저장하고, 다음 수집부터 새 글을 표시합니다. 상세 본문을 못 읽었지만 제목이나 공개 목록 요약에 관심 단어가 있으면 검토 필요로 둡니다. 관심 단어가 없거나 제외어가 있으면 추천 목록에서 제외합니다. 추출된 마감일과 지원 대상·자격은 참고용이며 자동 자격 판정은 하지 않습니다.

## 현재 범위와 확인할 사항

- 초기 지원 정보원: 서울대 비교과, 에너지자원공학과 공지, 경기도 청년포털, 서울 청년몽땅정보통, 링커리어, 복지로, 고용24, 잡알리오. 사용자는 이 목록에서 필요한 곳만 선택합니다.
- 다른 사이트는 현재 등록할 수 없습니다. 사이트별 목록·본문 구조를 확인하고 수집 규칙을 추가한 뒤 지원 목록을 확장할 수 있습니다.
- 제목·본문의 단순 단어 일치 규칙을 사용합니다. 문장 의미 분석이나 자격 자동 판정은 하지 않습니다.
- 사이트별 목록 구조가 달라 일부 공고를 놓칠 수 있습니다. 실제 시연 출처를 정한 뒤 목록 누락과 분류 결과를 원본과 대조해야 합니다.
- 배포 전 Auth0 로그인·회원가입, 외부 DB, 수집 가능 출처를 실제 계정과 환경에서 검증해야 합니다.

## 확인한 시연 후보

2026-11-25 기준 에너지자원공학과 공개 공지 목록(`https://ere.snu.ac.kr/bbs/board.php?bo_table=sub5_1`)에서 제목과 상세 본문 25건을 확인했습니다. 복지로 공개 목록의 25개 서비스에서도 상세 설명과 지원 대상을 읽었습니다. 서울대 비교과는 목록의 요약과 대상을 읽지만 상세 화면이 대기 절차로 연결되어 본문 전체를 안정적으로 읽지 못하므로 관심 단어가 포함된 글을 `검토 필요`로 표시합니다. 사이트 구조가 바뀌면 다시 점검해야 합니다.
경기도 청년포털(`https://youth.gg.go.kr/gg/index.do`)에서는 공개 목록 18건 중 17건의 상세 본문을 확인했습니다. 나머지 1건은 본문이 이미지로만 게시되어 제목만으로 판단하며 `검토 필요`로 표시합니다. 시연에서는 이 주소와 에너지자원공학과 공지 주소를 각각 등록하면 서로 다른 출처의 결과를 함께 볼 수 있습니다.


