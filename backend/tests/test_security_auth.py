"""Unit tests for passwords, tokens and the login throttle in security.py (R12)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import security as sec  # noqa: E402

SECRET = "unit-test-secret-0123456789"


class PasswordTests(unittest.TestCase):
    def setUp(self):
        self._old = sec.ITERATIONS
        sec.ITERATIONS = 1000

    def tearDown(self):
        sec.ITERATIONS = self._old

    def test_round_trip(self):
        h, salt = sec.hash_password("correct horse")
        self.assertTrue(sec.verify_password("correct horse", h, salt))
        self.assertFalse(sec.verify_password("Correct horse", h, salt))

    def test_hash_is_not_the_password_and_has_format(self):
        h, salt = sec.hash_password("secret123")
        self.assertNotIn("secret123", h)
        self.assertTrue(h.startswith("pbkdf2_sha256$1000$"))
        self.assertEqual(len(salt), 32)

    def test_same_password_gets_different_salt_and_hash(self):
        a, sa = sec.hash_password("same-password")
        b, sb = sec.hash_password("same-password")
        self.assertNotEqual(sa, sb)
        self.assertNotEqual(a, b)

    def test_damaged_records_never_raise(self):
        h, salt = sec.hash_password("pw123456")
        for bad_hash, bad_salt in [("garbage", salt), (h, "zz"), (h, ""), (None, salt), ("a$b$c", salt),
                                   ("md5$1000$abc", salt)]:
            self.assertFalse(sec.verify_password("pw123456", bad_hash, bad_salt))

    def test_overlong_password_is_refused(self):
        h, salt = sec.hash_password("pw123456")
        self.assertFalse(sec.verify_password("x" * 500, h, salt))

    def test_default_work_factor_is_strong(self):
        self.assertGreaterEqual(self._old, 600_000)


class TokenTests(unittest.TestCase):
    def test_round_trip(self):
        t = sec.create_token("2023-59928", "student", None, SECRET, now=1000)
        p = sec.verify_token(t, SECRET, now=1001)
        self.assertEqual((p["sub"], p["role"], p["office"], p["exp"]), ("2023-59928", "student", None, 1000 + 1800))

    def test_token_has_no_password_field(self):
        p = sec.verify_token(sec.create_token("u", "staff", "LIBRARY", SECRET), SECRET)
        self.assertEqual(set(p), {"sub", "role", "office", "iat", "exp"})

    def test_expired(self):
        t = sec.create_token("u", "student", None, SECRET, ttl=10, now=1000)
        with self.assertRaises(sec.TokenError) as cm:
            sec.verify_token(t, SECRET, now=1010)
        self.assertEqual(cm.exception.code, "TOKEN_EXPIRED")
        sec.verify_token(t, SECRET, now=1009)

    def test_wrong_secret(self):
        t = sec.create_token("u", "student", None, SECRET)
        with self.assertRaises(sec.TokenError) as cm:
            sec.verify_token(t, "another-secret-0123456789")
        self.assertEqual(cm.exception.code, "BAD_TOKEN")

    def test_tampered_payload_or_signature(self):
        t = sec.create_token("u", "student", None, SECRET)
        body, sig = t.split(".")
        forged_body = sec._b64(b'{"sub":"u","role":"admin","office":null,"iat":0,"exp":99999999999}')
        for bad in (forged_body + "." + sig, body + "." + sig[:-2] + ("AA" if not sig.endswith("AA") else "BB"), body):
            with self.assertRaises(sec.TokenError) as cm:
                sec.verify_token(bad, SECRET)
            self.assertEqual(cm.exception.code, "BAD_TOKEN")

    def test_junk_tokens(self):
        for junk in ("", "abc", "a.b", "a.b.c", "....", None, 123, "é.é"):
            with self.assertRaises(sec.TokenError):
                sec.verify_token(junk, SECRET)

    def test_short_or_missing_secret_is_refused(self):
        with self.assertRaises(RuntimeError):
            sec.create_token("u", "student", None, "short")


class ThrottleTests(unittest.TestCase):
    def test_blocks_after_five_failures(self):
        t = sec.LoginThrottle(5, 600)
        for i in range(5):
            self.assertEqual(t.retry_after("bob", now=100 + i), 0)
            t.record_failure("bob", now=100 + i)
        self.assertGreater(t.retry_after("bob", now=110), 0)

    def test_window_expires(self):
        t = sec.LoginThrottle(5, 600)
        for i in range(5):
            t.record_failure("bob", now=100)
        self.assertGreater(t.retry_after("bob", now=200), 0)
        self.assertEqual(t.retry_after("bob", now=701), 0)

    def test_users_are_separate_and_case_insensitive(self):
        t = sec.LoginThrottle(2, 600)
        t.record_failure("Bob", now=1)
        t.record_failure("bob", now=2)
        self.assertGreater(t.retry_after("BOB", now=3), 0)
        self.assertEqual(t.retry_after("alice", now=3), 0)

    def test_reset(self):
        t = sec.LoginThrottle(1, 600)
        t.record_failure("bob", now=1)
        t.reset("bob")
        self.assertEqual(t.retry_after("bob", now=2), 0)


if __name__ == "__main__":
    unittest.main()