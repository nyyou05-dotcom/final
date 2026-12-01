import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from account_auth import Accounts, UsernameTaken, hash_password, verify_password
from storage import Database


class AccountTests(unittest.TestCase):
    def test_password_is_salted_and_never_stored_as_plaintext(self):
        first = hash_password("a long passphrase")
        second = hash_password("a long passphrase")
        self.assertNotEqual(first, second)
        self.assertNotIn("a long passphrase", first)
        self.assertTrue(verify_password("a long passphrase", first))
        self.assertFalse(verify_password("wrong passphrase", first))

    def test_signup_login_lockout_and_saved_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Database(local_demo=True, local_path=str(Path(temp) / "accounts.sqlite3"))
            accounts = Accounts(db)
            alice = accounts.register("Alice_1", "alice secure passphrase")
            bob = accounts.register("bob_1", "bob secure passphrase")
            self.assertNotEqual(alice, bob)
            self.assertEqual(accounts.login("ALICE_1", "alice secure passphrase"), alice)
            with self.assertRaises(UsernameTaken):
                accounts.register("alice_1", "another secure passphrase")
            db.save_preferences(alice, "", ["에너지"], [])
            self.assertEqual(db.preferences(bob)["include_terms"], [])

            for _ in range(4):
                self.assertIsNone(accounts.login("alice_1", "wrong passphrase"))
            with db.connection() as conn:
                attempts, locked_until = conn.execute(
                    "SELECT failed_attempts, locked_until FROM accounts WHERE id=?", (alice,)).fetchone()
            self.assertEqual(attempts, 4)
            self.assertIsNone(locked_until)
            self.assertIsNone(accounts.login("alice_1", "wrong passphrase"))
            with db.connection() as conn:
                attempts, locked_until = conn.execute(
                    "SELECT failed_attempts, locked_until FROM accounts WHERE id=?", (alice,)).fetchone()
            self.assertEqual(attempts, 0)
            remaining = datetime.fromisoformat(locked_until) - datetime.now(timezone.utc)
            self.assertGreater(remaining, timedelta(minutes=14, seconds=50))
            self.assertLessEqual(remaining, timedelta(minutes=15))
            self.assertIsNone(accounts.login("alice_1", "alice secure passphrase"))
            with db.connection() as conn:
                conn.execute("UPDATE accounts SET locked_until='2000-01-01T00:00:00+00:00' WHERE id=?", (alice,))
            self.assertEqual(accounts.login("alice_1", "alice secure passphrase"), alice)
            self.assertTrue(accounts.change_password(alice, "alice secure passphrase", "new secure passphrase"))
            self.assertIsNone(accounts.login("alice_1", "alice secure passphrase"))
            self.assertEqual(accounts.login("alice_1", "new secure passphrase"), alice)

    def test_invalid_registration_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            accounts = Accounts(Database(local_demo=True, local_path=str(Path(temp) / "accounts.sqlite3")))
            with self.assertRaises(ValueError):
                accounts.register("bad id", "a long enough passphrase")
            with self.assertRaises(ValueError):
                accounts.register("valid_name", "short")
            self.assertIsNone(accounts.login("missing", "a long enough passphrase"))


if __name__ == "__main__":
    unittest.main()

