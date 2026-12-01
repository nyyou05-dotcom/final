"""개인 맞춤형 공개 정보 통합 대시보드."""
import os
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st

from account_auth import Accounts, UsernameTaken
from classifier import deadline_status, terms
from collector import CollectionError, collect, validate_url
from storage import Database

st.set_page_config(page_title="공개 정보 통합 대시보드", page_icon="📌", layout="wide")

SOURCE_CATALOG = {
    "서울대 비교과": "https://extra.snu.ac.kr/ptfol/pgm/index.do",
    "경기도 청년포털": "https://youth.gg.go.kr/gg/index.do",
    "서울 청년몽땅정보통": "https://youth.seoul.go.kr/infoData/plcyInfo/ctList.do?key=2309150002",
    "링커리어": "https://linkareer.com/",
    "복지로": "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52005M.do",
    "고용24": "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do",
    "잡알리오": "https://job.alio.go.kr/mobile2021/home.do",
}
SOURCE_NAMES = {urlparse(url).hostname: name for name, url in SOURCE_CATALOG.items()}
RETIRED_SOURCE_URL = "https://ere.snu.ac.kr/bbs/board.php?bo_table=sub5_1"


def active_sources(sources):
    return [source for source in sources if source["url"] != RETIRED_SOURCE_URL]

def secret(name, default=""):
    try:
        return st.secrets.get(name, default)
    except (FileNotFoundError, KeyError):
        return default

def open_database():
    local_demo = os.getenv("APP_LOCAL_DEMO") == "1"
    if local_demo:
        host = urlparse(st.context.url).hostname
        if host not in ("localhost", "127.0.0.1"):
            st.error("로컬 체험 모드는 이 컴퓨터에서만 사용할 수 있습니다.")
            st.stop()
    elif not secret("DATABASE_URL"):
        st.error("배포 설정이 필요합니다. 외부 PostgreSQL 데이터베이스를 연결하세요.")
        st.stop()
    try:
        database = Database(
            database_url=secret("DATABASE_URL"),
            local_demo=local_demo,
            local_path=str(Path(__file__).with_name("local_demo.sqlite3")),
        )
    except Exception:
        st.error("저장소에 연결하지 못했습니다. 배포 설정을 확인하세요.")
        st.stop()
    return database, local_demo


db, local_demo = open_database()


def identity():
    if local_demo:
        st.warning("로컬 체험 모드: 계정이 연결되지 않습니다. 공개 배포에 사용하지 마세요.")
        return "local-demo"

    accounts = Accounts(db)
    if "account_id" not in st.session_state:
        st.title("공개 정보 통합 대시보드")
        login_tab, signup_tab = st.tabs(["로그인", "회원가입"])
        with login_tab:
            with st.form("login_form", clear_on_submit=True):
                login_name = st.text_input("아이디", max_chars=30)
                login_password = st.text_input("비밀번호", type="password", max_chars=128)
                st.caption("같은 아이디로 비밀번호를 5회 연속 잘못 입력하면 15분간 로그인이 제한됩니다.")
                login_clicked = st.form_submit_button("로그인", type="primary")
            if login_clicked:
                try:
                    account_id = accounts.login(login_name, login_password)
                except Exception:
                    st.error("로그인을 처리하지 못했습니다. 잠시 후 다시 시도하세요.")
                else:
                    if account_id:
                        st.session_state["account_id"] = account_id
                        st.rerun()
                    st.error("아이디 또는 비밀번호가 일치하지 않거나 로그인 제한 중입니다.")
        with signup_tab:
            with st.form("signup_form", clear_on_submit=True):
                signup_name = st.text_input("새 아이디", max_chars=30,
                    help="4~30자. 영문자와 숫자를 사용할 수 있으며, 기호는 밑줄(_)만 허용됩니다. 영문 대소문자는 구분하지 않습니다.")
                signup_password = st.text_input("새 비밀번호 (12자 이상)", type="password", max_chars=128)
                signup_confirm = st.text_input("비밀번호 확인", type="password", max_chars=128)
                signup_clicked = st.form_submit_button("회원가입")
            if signup_clicked:
                if signup_password != signup_confirm:
                    st.error("비밀번호 확인이 일치하지 않습니다.")
                else:
                    try:
                        account_id = accounts.register(signup_name, signup_password)
                    except (ValueError, UsernameTaken) as exc:
                        st.error(str(exc))
                    except Exception:
                        st.error("회원가입을 처리하지 못했습니다. 잠시 후 다시 시도하세요.")
                    else:
                        st.session_state["account_id"] = account_id
                        st.rerun()
        st.stop()
    if st.sidebar.button("로그아웃"):
        st.session_state.clear()
        st.rerun()
    with st.sidebar.expander("비밀번호 변경"):
        with st.form("change_password_form", clear_on_submit=True):
            current_password = st.text_input("현재 비밀번호", type="password", max_chars=128)
            new_password = st.text_input("새 비밀번호 (12자 이상)", type="password", max_chars=128)
            new_confirm = st.text_input("새 비밀번호 확인", type="password", max_chars=128)
            change_clicked = st.form_submit_button("비밀번호 변경")
        if change_clicked:
            if new_password != new_confirm:
                st.error("새 비밀번호 확인이 일치하지 않습니다.")
            else:
                try:
                    changed = accounts.change_password(st.session_state["account_id"], current_password, new_password)
                except ValueError as exc:
                    st.error(str(exc))
                except Exception:
                    st.error("비밀번호를 변경하지 못했습니다. 잠시 후 다시 시도하세요.")
                else:
                    st.success("비밀번호를 변경했습니다.") if changed else st.error("현재 비밀번호가 올바르지 않습니다.")
    return st.session_state["account_id"]


user_id = identity()

def refresh_sources(preferences):
    sources = active_sources(db.sources(user_id))
    if not sources:
        return
    db.clear_new_flags(user_id)
    with st.spinner(f"{len(sources)}개 정보원을 확인하는 중입니다…"):
        for source in sources[:10]:
            try:
                include, exclude = db.effective_terms(source, preferences)
                kind, items = collect(source["url"])
                db.save_posts(user_id, source["id"], items, include, exclude)
                db.source_status(user_id, source["id"], "성공")
            except CollectionError as exc:
                db.source_status(user_id, source["id"], "실패", str(exc))
            except Exception:
                db.source_status(user_id, source["id"], "실패", "수집 중 오류가 발생했습니다.")

def render_item(post):
    badges = []
    if post["is_new"]:
        badges.append("🆕 새 글")
    deadline_label = deadline_status(post["deadline"])
    if deadline_label:
        badges.append(deadline_label)
    st.markdown(f"#### {post['title']}")
    if badges:
        st.caption(" · ".join(badges))
    has_eligibility = bool(post["eligibility"] and post["eligibility"] != "원문 확인 필요")
    if has_eligibility:
        cols = st.columns(2)
        cols[0].write(f"**마감일** {post['deadline'] or '미확인'}")
        cols[1].write(f"**지원 대상·자격** {post['eligibility']}")
    else:
        st.write(f"**마감일** {post['deadline'] or '미확인'}")
    st.caption("출처: " + (urlparse(post["url"]).hostname or "미확인"))
    st.caption("일치 단어: " + (", ".join(post["matched_terms"]) or "확인되지 않음"))
    st.link_button("원문 보기", post["url"])
    st.divider()

preferences = db.preferences(user_id)
page = st.sidebar.radio("메뉴", ["대시보드", "정보원 관리", "관심 설정", "수집 상태"])
st.sidebar.caption("추출된 마감일과 지원 대상·자격은 참고용입니다. 신청 전 원문을 확인하세요.")

if page == "대시보드":
    st.title("내 공개 정보 대시보드")
    st.write("등록한 사이트의 새 공고와 관심 분야에 맞는 정보를 한곳에서 확인하세요.")
    sources = active_sources(db.sources(user_id))
    if sources and not st.session_state.get("visit_refreshed"):
        refresh_sources(preferences)
        st.session_state["visit_refreshed"] = True
    if st.button("정보 새로고침", type="primary"):
        refresh_sources(preferences)
        st.rerun()
    active_ids = {source["id"] for source in sources}
    posts = [post for post in db.posts(user_id) if post["source_id"] in active_ids]
    related = [p for p in posts if p["relevance"] == "관련"]
    review = [p for p in posts if p["relevance"] == "검토 필요"]
    hidden = len(posts) - len(related) - len(review)
    a, b, c = st.columns(3)
    a.metric("관련", len(related))
    b.metric("검토 필요", len(review))
    c.metric("추천에서 제외", hidden)
    st.caption("추천에서 제외: 수집했지만 관심 단어가 일치하지 않거나 제외어가 확인된 글입니다. 추천 목록에는 표시하지 않습니다.")
    if not sources:
        st.info("먼저 '정보원 관리'에서 초기 지원 정보원을 선택하세요.")
    elif not any(db.effective_terms(source, preferences)[0] for source in sources):
        st.info("'관심 설정'에서 공통 단어를 저장하거나 '정보원 관리'에서 사이트별 단어를 지정하세요.")
    if related:
        st.subheader("관련 결과")
        for post in related[:50]:
            render_item(post)
    else:
        st.info("현재 표시할 관련 결과가 없습니다. 정보원 상태와 관심 단어를 확인해 보세요.")
    with st.expander(f"검토 필요 · {len(review)}건"):
        st.caption("원문 전체를 읽지 못했지만 제목이나 공개 목록의 요약에서 관심 단어가 확인된 글입니다.")
        for post in review[:30]:
            render_item(post)

elif page == "정보원 관리":
    st.title("정보원 관리")
    st.write("현재 지원하는 공개 정보원 중 필요한 곳을 선택하세요. 다른 사이트는 수집 방식을 확인한 뒤 지원 목록에 추가할 예정입니다.")
    sources = db.sources(user_id)
    registered_hosts = {urlparse(source["url"]).hostname for source in sources}
    available = {name: url for name, url in SOURCE_CATALOG.items()
                 if urlparse(url).hostname not in registered_hosts}
    if available:
        with st.form("add_source"):
            selected_name = st.selectbox("추가할 정보원", list(available))
            added = st.form_submit_button("정보원 추가")
        if added:
            try:
                clean_url = validate_url(available[selected_name])
                if len(sources) >= 10:
                    st.error("정보원은 최대 10개까지 등록할 수 있습니다.")
                else:
                    db.add_source(user_id, clean_url)
                    st.session_state["visit_refreshed"] = False
                    st.rerun()
            except CollectionError as exc:
                st.error(str(exc))
    else:
        st.info("초기 지원 정보원을 모두 추가했습니다.")
    for source in db.sources(user_id):
        with st.container(border=True):
            if source["url"] == RETIRED_SOURCE_URL:
                st.write("**에너지자원공학과 공지 (수집 중단)**")
                st.caption(source["url"])
                st.warning("현재 수집 대상에서 제외되었습니다.")
                if st.button("삭제", key=f"delete_{source['id']}"):
                    db.delete_source(user_id, source["id"])
                    st.rerun()
                continue
            name = SOURCE_NAMES.get(urlparse(source["url"]).hostname)
            st.write(f"**{name}**" if name else "**이전에 등록한 정보원 (초기 지원 목록 밖)**")
            st.caption(source["url"])
            st.caption(f"상태: {source['status']} · 마지막 성공: {source['last_success'] or '없음'}")
            if source["error"]:
                st.warning(source["error"])
            effective_include, effective_exclude = db.effective_terms(source, preferences)
            st.caption("현재 적용 단어: " + (", ".join(effective_include) or "없음") +
                       (" · 사이트별 설정" if source["custom_rules"] else " · 공통 설정"))
            with st.expander("이 사이트의 관심 단어 설정"):
                with st.form(f"rule_{source['id']}"):
                    use_custom = st.checkbox("이 사이트에만 다른 단어 적용", value=source["custom_rules"])
                    include_text = st.text_input("포함어 (쉼표로 구분)", value=", ".join(effective_include))
                    exclude_text = st.text_input("제외어 (쉼표로 구분)", value=", ".join(effective_exclude))
                    saved = st.form_submit_button("이 사이트 설정 저장")
                if saved:
                    if use_custom:
                        db.save_source_rules(user_id, source["id"], terms(include_text), terms(exclude_text))
                    else:
                        db.clear_source_rules(user_id, source["id"])
                    db.reclassify(user_id, preferences["include_terms"], preferences["exclude_terms"])
                    st.success("이 사이트의 기존 결과도 다시 분류했습니다.")
                    st.rerun()
            if st.button("삭제", key=f"delete_{source['id']}"):
                db.delete_source(user_id, source["id"])
                st.rerun()

elif page == "관심 설정":
    st.title("관심 설정")
    st.write("여기에 저장한 단어는 모든 정보원에 기본 적용됩니다. 사이트별 단어는 '정보원 관리'에서 설정하세요.")
    st.session_state.setdefault("include_editor", ", ".join(preferences["include_terms"]))
    st.session_state.setdefault("exclude_editor", ", ".join(preferences["exclude_terms"]))
    st.text_input("핵심 단어·포함어·동의어 (쉼표로 구분)", key="include_editor")
    st.text_input("제외어 (쉼표로 구분)", key="exclude_editor")
    if st.button("설정 저장", type="primary"):
        include = terms(st.session_state["include_editor"])
        exclude = terms(st.session_state["exclude_editor"])
        db.save_preferences(user_id, "", include, exclude)
        db.reclassify(user_id, include, exclude)
        st.success("설정을 저장하고 기존 결과를 다시 분류했습니다.")
        st.rerun()

else:
    st.title("수집 상태")
    sources = active_sources(db.sources(user_id))
    if not sources:
        st.info("등록한 정보원이 없습니다.")
    for source in sources:
        with st.container(border=True):
            st.write(source["url"])
            st.write(f"**상태:** {source['status']}")
            st.write(f"**마지막 성공:** {source['last_success'] or '없음'}")
            if source["error"]:
                st.warning(source["error"])
    st.caption("수집에 실패한 정보원이 있는지 위의 상태를 확인하세요.")


