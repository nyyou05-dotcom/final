import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from storage import Database


class AppAuthTests(unittest.TestCase):
    def test_signup_logout_and_login_on_site(self):
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Streamlit is not installed in this Python environment")
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "app.sqlite3")
            with patch("storage.Database", side_effect=lambda **_: Database(local_demo=True, local_path=path)):
                app = AppTest.from_file("streamlit_app.py", default_timeout=20)
                app.secrets["DATABASE_URL"] = "postgresql://test-only"
                app.run()
                self.assertFalse(app.exception)
                inputs = {item.label: item for item in app.text_input}
                inputs["새 아이디"].input("site_user")
                inputs["새 비밀번호 (12자 이상)"].input("private passphrase")
                inputs["비밀번호 확인"].input("private passphrase")
                next(button for button in app.button if button.label == "회원가입").click().run()
                self.assertFalse(app.exception)
                self.assertTrue(any(button.label == "로그아웃" for button in app.button))
                next(button for button in app.button if button.label == "로그아웃").click().run()
                self.assertFalse(app.exception)
                inputs = {item.label: item for item in app.text_input}
                inputs["아이디"].input("site_user")
                inputs["비밀번호"].input("private passphrase")
                next(button for button in app.button if button.label == "로그인").click().run()
                self.assertFalse(app.exception)
                self.assertTrue(any(button.label == "로그아웃" for button in app.button))

    def test_retired_source_is_not_collected_or_shown(self):
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Streamlit is not installed in this Python environment")
        retired_url = "https://ere.snu.ac.kr/bbs/board.php?bo_table=sub5_1"
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "app.sqlite3")
            db = Database(local_demo=True, local_path=path)
            db.add_source("legacy-user", retired_url)
            source = db.sources("legacy-user")[0]
            db.save_posts("legacy-user", source["id"], [{
                "title": "이전 학과 공지", "url": retired_url + "&wr_id=1",
                "body": "에너지 지원", "body_ok": True,
            }], ["에너지"], [])
            db.source_status("legacy-user", source["id"], "성공")
            with patch("storage.Database", side_effect=lambda **_: Database(local_demo=True, local_path=path)):
                with patch("collector.collect", side_effect=AssertionError("retired source was collected")):
                    app = AppTest.from_file("streamlit_app.py", default_timeout=20)
                    app.secrets["DATABASE_URL"] = "postgresql://test-only"
                    app.session_state["account_id"] = "legacy-user"
                    app.run()
                    self.assertFalse(app.exception)
                    self.assertFalse(any("이전 학과 공지" in item.value for item in app.markdown))
                    app.radio[0].set_value("정보원 관리").run()
                    self.assertFalse(app.exception)
                    self.assertNotIn("에너지자원공학과 공지", app.selectbox[0].options)
                    self.assertTrue(any("수집 중단" in item.value for item in app.markdown))


if __name__ == "__main__":
    unittest.main()

