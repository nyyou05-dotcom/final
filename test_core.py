import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

from classifier import classify, deadline_from_text, eligibility_from_text
from collector import CollectionError, detail_matches_title, extract_bokjiro_detail, extract_detail, listing_url, parse_feed, parse_listing, parse_special_listing, validate_url
from storage import Database

class CoreTests(unittest.TestCase):
    def test_classification_and_metadata(self):
        self.assertEqual(classify("에너지 인턴 모집", "연구실 인턴", True, ["에너지"], [])[0], "관련")
        self.assertEqual(classify("에너지 인턴", "", False, ["에너지"], [])[0], "검토 필요")
        self.assertEqual(classify("일반 공지", "", False, ["에너지"], [])[0], "숨김")
        self.assertEqual(classify("에너지 인턴", "지원 제외", True, ["에너지"], ["제외"])[0], "숨김")
        policy_url = "https://youth.seoul.go.kr/infoData/plcyInfo/view.do?plcyBizId=1"
        policy_body = "신청자격에 대한 상세내용입니다. 취업상태를 포함합니다.\n취업상태\n제한없음\n청년몽땅 AI 정책 캘린더"
        self.assertEqual(classify("서울 러닝크루", policy_body, True, ["취업", "ai"], [], policy_url),
                         ("숨김", []))
        self.assertEqual(classify("AI 취업 특강", policy_body, True, ["취업", "ai"], [], policy_url)[0], "관련")
        text = "신청대상\n서울대학교 학부생\n신청기간\n2026.11.16.~2026.11.29."
        self.assertEqual(eligibility_from_text(text), "서울대학교 학부생")
        self.assertEqual(eligibility_from_text("학력정보\n학력무관\n응시자격\n전기기사 자격증 소지자"),
                         "전기기사 자격증 소지자")
        self.assertEqual(eligibility_from_text("지원자격\n경력\n관계없음\n학력\n학력무관"),
                         "경력: 관계없음 · 학력: 학력무관")
        self.assertEqual(deadline_from_text(text).isoformat(), "2026-11-29")
        self.assertEqual(deadline_from_text("사업신청기간\n20260301 ~ 20261130").isoformat(), "2026-11-30")
        self.assertEqual(deadline_from_text("Ο. 제출기한:\n2026. 11. 22.(일)").isoformat(), "2026-11-22")
        self.assertEqual(deadline_from_text("입주 신청 기간:\n2026.\n11. 23.(월) 10:00 ~ 2026.\n11. 27.(금) 18:00").isoformat(), "2026-11-27")
        self.assertEqual(deadline_from_text("신청기간 :\n2026. 11. 2.(월) 09:00 ~ 12. 1.(화) 18:00").isoformat(), "2026-12-01")
        self.assertEqual(deadline_from_text("공고기간\n26.11.24 ~ 26.11.30").isoformat(), "2026-11-30")
        self.assertEqual(deadline_from_text("신청기간:\n2026. 11. 24. ~ 2027. 1. 7.\n나.\n서류제출 기간:\n2026. 11. 24. ~ 2027. 1. 14.").isoformat(), "2027-01-07")
        self.assertEqual(deadline_from_text("신청기간 :\n2026. 11. 30.~ 12. 4.\n모집대상 :\n청년구직자\n근로기간: 2027. 1. 4. ~ 2028. 1. 3.").isoformat(), "2026-12-04")
        self.assertIsNone(deadline_from_text("접수기간\n2026.11.16\n~\n상시모집"))

    def test_feed_and_html(self):
        feed = b"<rss><channel><item><title>Energy internship</title><link>https://example.com/post/1</link><description>apply now</description></item></channel></rss>"
        items = parse_feed(feed, "https://example.com/rss")
        self.assertEqual(items[0]["title"], "Energy internship")
        html = '<html><body><nav><a href="/about">About us</a></nav><ul><li><a href="/notice/view/1">에너지 연구 인턴 모집</a></li></ul></body></html>'
        items = parse_listing(html, "https://example.com/notice")
        self.assertEqual(len(items), 1)

    def test_bokjiro_public_detail(self):
        detail = {"wlfareInfoNm": "청년 주거 지원", "wlfareInfoOutlCn": "주거비 지원",
                  "wlfareSprtTrgtCn": "만 19~34세 청년", "wlfareSprtBnftCn": "월세 지원"}
        html = "<script>cpr.core.Platform.INSTANCE.initParameter(" + json.dumps(
            {"initValue": {"dmWlfareInfo": json.dumps(detail, ensure_ascii=False)}},
            ensure_ascii=False) + ");</script>"
        body, target = extract_bokjiro_detail(html, "청년 주거 지원")
        self.assertIn("월세 지원", body)
        self.assertEqual(target, "만 19~34세 청년")
        detail["wlfareInfoNm"] = "청년 주거 지원 "
        padded_html = "<script>cpr.core.Platform.INSTANCE.initParameter(" + json.dumps(
            {"initValue": {"dmWlfareInfo": json.dumps(detail, ensure_ascii=False)}},
            ensure_ascii=False) + ");</script>"
        self.assertIn("월세 지원", extract_bokjiro_detail(padded_html, "청년 주거 지원")[0])
        self.assertIn("moveTWAT52005M.do", listing_url("https://www.bokjiro.go.kr/ssis-tbu/index.do"))
        private = {"cvlwlBizNm": "더하기의료비지원 복지사업", "bizPrpsCn": "의료비 지원",
                   "wlfareSprtTrgtCn": "장애인 및 저소득 가정", "wlfareInfoDtlCn": "진료비 지원"}
        private_html = "<script>cpr.core.Platform.INSTANCE.initParameter(" + json.dumps(
            {"initValue": {"dmCvlwlBiz": json.dumps(private, ensure_ascii=False)}},
            ensure_ascii=False) + ");</script>"
        body, target = extract_bokjiro_detail(private_html, "더하기의료비지원 복지사업")
        self.assertIn("진료비 지원", body)
        self.assertEqual(target, "장애인 및 저소득 가정")

    def test_board_detail_precedes_menu_content(self):
        html = ('<div class="content">공지사항</div><article id="bo_v">'
                '<header><h1 class="bo_v_tit">공모전 안내</h1></header>'
                '<div id="bo_v_con">제출기한: 2026. 11. 22.</div></article>')
        body = extract_detail(html)
        self.assertIn("공모전 안내", body)
        self.assertEqual(deadline_from_text(body).isoformat(), "2026-11-22")
        self.assertTrue(detail_matches_title("2027학년도 관악학생생활관 학부재학생 입주 신청 일정 안내",
                                             "2027학년도 관악학생생활관\n학부재학생\n입주 신청 일정을 안내드립니다."))
        self.assertFalse(detail_matches_title("2027학년도 관악학생생활관 학부재학생 입주 신청 일정 안내",
                                              "다른 공지의 상세 내용입니다."))
        self.assertTrue(detail_matches_title("생산직 직원 채용", "주식회사 에코쉘\n생산직 직원 채용\n지원자격"))
        board_html = ('<article id="bo_v"><span class="bo_v_tit">에너지 장학금 안내</span>'
                      '<div id="bo_v_con">제출기한: 2026. 11. 22.</div>'
                      '<div>다음글 AI 공모전</div></article>')
        self.assertNotIn("AI 공모전", extract_detail(board_html))

    def test_activity_detail_omits_community_and_related_posts(self):
        html = ('<div class="activity-detail-content"><section>공고 제목 접수기간 2026.11.20 ~ 2026.12.01</section>'
                '<article>공고 제목 본문 내용</article><section>댓글 AI 추천글</section></div>')
        body = extract_detail(html)
        self.assertIn("2026.12.01", body)
        self.assertNotIn("댓글 AI 추천글", body)
        listing = ('<a href="/activity/123#activityReply">Q 질문 A 답변</a>'
                   '<a href="/activity/123"><p class="lk-truncate">대학생 공모전 모집</p></a>')
        items = parse_special_listing(listing, "https://linkareer.com/")
        self.assertEqual([(item["title"], item["url"]) for item in items],
                         [("대학생 공모전 모집", "https://linkareer.com/activity/123")])
        self.assertEqual(extract_detail('<div class="content">AI 일자리추천</div>'
                                        '<div class="cont_wrap_area">생산직 직원 채용 지원자격</div>'),
                         "생산직 직원 채용 지원자격")

    def test_gyeonggi_listing_and_detail(self):
        listing = ('<a href="/gg/info/education-and-self-development.do?mode=view&amp;arcNo=12583">'
                   '<span>진행 교육·자기개발 2026.11.24 ~ 2026.11.27</span>'
                   '<div class="txt-area"><p>광명시 참여자 모집</p></div></a>'
                   '<a href="/gg/intro/notice.do?mode=view&amp;articleNo=10427" '
                   'title="자세히 보기"><span class="tit">경기 안심 부동산 안내</span>'
                   '<span class="date">2026.10.12</span></a>'
                   '<a href="/gg/intro/notice.do?mode=view&amp;articleNo=999" '
                   'title="새창열림"><img alt="광고" src="banner.png"></a>')
        items = parse_special_listing(listing, "https://youth.gg.go.kr/gg/index.do")
        self.assertEqual([item["title"] for item in items],
                         ["광명시 참여자 모집", "경기 안심 부동산 안내"])
        policy = ('<div id="cms-content"><div class="archive-policy-info">'
                  '<div class="fr-view">모집대상 광명시 청년 신청기간 2026.11.21 ~ 2026.11.27</div>'
                  '</div><div>관련 글 AI 추천</div></div>')
        self.assertNotIn("AI 추천", extract_detail(policy))
        image_notice = ('<div id="cms-content"><div class="b-content-box">'
                        '<div class="fr-view"><img src="poster.jpg"></div></div>'
                        '<div class="b-pager-box">다음글 AI 공모전</div></div>')
        self.assertEqual(extract_detail(image_notice), "")

    def test_url_rejects_private_address(self):
        with patch("collector.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 80))]):
            with self.assertRaises(CollectionError):
                validate_url("http://example.com")
        with patch("collector.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.215.14", 443))]):
            self.assertEqual(validate_url("https://example.com/a#top"), "https://example.com/a")

    def test_user_isolation_and_first_import(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Database(local_demo=True, local_path=str(Path(temp) / "test.sqlite3"))
            db.save_preferences("alice", "에너지", ["에너지"], [])
            db.add_source("alice", "https://example.com/notices")
            source = db.sources("alice")[0]
            item = {"title": "에너지 인턴", "url": "https://example.com/post/1", "body": "에너지 연구", "body_ok": True}
            db.save_posts("alice", source["id"], [item], ["에너지"], [])
            db.source_status("alice", source["id"], "성공")
            self.assertEqual(db.posts("alice")[0]["is_new"], 0)
            self.assertEqual(db.posts("bob"), [])
            item2 = {"title": "에너지 장학금", "url": "https://example.com/post/2", "body": "에너지 장학", "body_ok": True}
            db.save_posts("alice", source["id"], [item, item2], ["에너지"], [])
            self.assertEqual(next(x for x in db.posts("alice") if x["url"].endswith("/2"))["is_new"], 1)
            db.reclassify("alice", ["장학"], [])
            self.assertEqual(next(x for x in db.posts("alice") if x["url"].endswith("/1"))["relevance"], "숨김")
            db.save_source_rules("alice", source["id"], ["인턴"], [])
            db.reclassify("alice", ["장학"], [])
            self.assertEqual(next(x for x in db.posts("alice") if x["url"].endswith("/1"))["relevance"], "관련")
            self.assertEqual(next(x for x in db.posts("alice") if x["url"].endswith("/2"))["relevance"], "숨김")
            db.clear_source_rules("alice", source["id"])
            db.reclassify("alice", ["장학"], [])
            self.assertEqual(next(x for x in db.posts("alice") if x["url"].endswith("/1"))["relevance"], "숨김")
            db.save_posts("alice", source["id"], [item2], ["장학"], [])
            self.assertEqual([post["url"] for post in db.posts("alice")], [item2["url"]])
            db.source_status("alice", source["id"], "실패", "일시적 오류")
            self.assertEqual(db.posts("alice"), [])

if __name__ == "__main__":
    unittest.main()


