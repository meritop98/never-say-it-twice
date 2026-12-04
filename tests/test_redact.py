"""Tests for the secret filter. Secret-shaped test values are built at run time so this file never trips ./check."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "solution"))
from nsit import redact  # noqa: E402

X = "x"  # glue, so no literal secret-shaped string sits in this file


def tok(prefix, n, alphabet="aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0"):
    return prefix + (alphabet * 10)[:n]


POSITIVE = {
    "anthropic key": "use " + tok("sk-" + "ant-", 40) + " for the bot",
    "openai key": "key " + tok("sk-", 30),
    "github token": "token " + tok("gh" + "p_", 36),
    "github fine-grained": tok("github_" + "pat_", 40),
    "npm token": tok("np" + "m_", 36),
    "aws access key": "AKIA" + "IOSFODNN7EXAMPLE",
    "slack token": tok("xo" + "xb-", 24),
    "private key": "-----BEGIN RSA PRIVATE" + " KEY-----\nMIIEow" + "IBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
    "url credentials": "postgres://admin:" + "hunter2pass" + "@db.internal:5432/app",
    "bearer": "Authorization: Bearer " + tok("", 32),
    "jwt": "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0" + ".SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
    "stripe": tok("rk_" + "live_", 30),
    "google api key": "AI" + "za" + tok("", 35),
    "assignment": "API_KEY=" + "q8Zr2LmP0wXv7Tn4",
    "yaml password": "password: " + "S3cure!Passw0rd",
    "keyword near entropy": "the deploy token is " + "Zx81Kq0LmW2pR7vT9sYb",
    "long mixed blob": "here: " + "aK3mZ9qW2xR7tY5uP0oL8iJ6hG4fD1sA",
}

NEGATIVE = {
    "commit sha": "roll back to 3f786850e387550fdab836ed7e6dc881de23001b please",
    "short sha": "fixed in a1b2c3d",
    "uuid": "user 123e4567-e89b-12d3-a456-426614174000 is inactive",
    "env var name": "staging auth reads the STAGING_TOKEN environment variable",
    "password feature": "the password reset flow sends an email",
    "url no creds": "see https://example.com/docs/api?page=2",
    "bearer word": "auth uses Bearer tokens from the STAGING_TOKEN variable",
    "placeholder": "API_KEY=${API_KEY} and TOKEN=<your-token> and SECRET=changeme",
    "env reference": "token = os.environ['STAGING_TOKEN']",
    "plain prose": "Use httpx instead of requests because requests has no async support (Priya, Monday).",
    "command": "run APP_ENV=test python3 -m unittest discover -s tests",
    "short sk word": "the sk-test fixture",
    "path": "edit api/core/audit_log.py and web/checkout.js",
}


class RedactTest(unittest.TestCase):
    def setUp(self):
        self.proj = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.proj)

    def test_positive_corpus_is_redacted(self):
        for name, text in POSITIVE.items():
            with self.subTest(name):
                clean, found = redact.redact(text, self.proj)
                self.assertTrue(found, "nothing found in: " + name)
                self.assertEqual(redact.scan(clean, self.proj), [], "residue after redaction: " + clean)

    def test_secret_value_never_survives(self):
        for name, text in POSITIVE.items():
            with self.subTest(name):
                clean, _ = redact.redact(text, self.proj)
                # the longest secret-looking word in the input must be gone
                longest = max(text.replace("\n", " ").split(" "), key=len)
                self.assertNotIn(longest, clean)

    def test_negative_corpus_is_untouched(self):
        for name, text in NEGATIVE.items():
            with self.subTest(name):
                clean, found = redact.redact(text, self.proj)
                self.assertEqual(found, [], name + " wrongly flagged")
                self.assertEqual(clean, text)

    def test_assignment_keeps_the_name(self):
        clean, _ = redact.redact("STAGING_TOKEN=" + "q8Zr2LmP0wXv7Tn4", self.proj)
        self.assertIn("STAGING_TOKEN", clean)
        self.assertNotIn("q8Zr2LmP0wXv7Tn4", clean)

    def test_env_file_values_are_redacted(self):
        weird = "pw-" + "nsit" + X + "canary-0a1b2c"
        with open(os.path.join(self.proj, ".env"), "w") as f:
            f.write("DB_PASSWORD=%s\nAPP_NAME=shop\nPORT=3000\n# comment\nexport REGION='eu-west-1b7'\n" % weird)
        clean, found = redact.redact("the db password is " + weird + " ok", self.proj)
        self.assertNotIn(weird, clean)
        self.assertTrue(found)
        # harmless short or plain values are not treated as secrets
        clean, found = redact.redact("the app is called shop and listens on 3000", self.proj)
        self.assertEqual(found, [])

    def test_env_values_in_subfolder_and_variants(self):
        os.makedirs(os.path.join(self.proj, "backend"))
        v1, v2 = "Zz9" + "localonly77Q", "Yy8" + "prodvalue66R"
        with open(os.path.join(self.proj, ".env.local"), "w") as f:
            f.write("SOME_SETTING=%s\n" % v1)
        with open(os.path.join(self.proj, "backend", ".env.production"), "w") as f:
            f.write("OTHER=%s\n" % v2)
        clean, _ = redact.redact("a %s b %s" % (v1, v2), self.proj)
        self.assertNotIn(v1, clean)
        self.assertNotIn(v2, clean)

    def test_idempotent(self):
        for text in POSITIVE.values():
            once, _ = redact.redact(text, self.proj)
            twice, found = redact.redact(once, self.proj)
            self.assertEqual(once, twice)
            self.assertEqual(found, [])

    def test_ensure_clean_raises_on_secret(self):
        with self.assertRaises(redact.SecretError):
            redact.ensure_clean(POSITIVE["github token"], self.proj)
        redact.ensure_clean(NEGATIVE["commit sha"], self.proj)

    def test_unreadable_env_file_fails_closed(self):
        os.makedirs(os.path.join(self.proj, ".env"))  # a directory where a file is expected
        # must not crash, and must still catch pattern secrets
        clean, found = redact.redact(POSITIVE["openai key"], self.proj)
        self.assertTrue(found)


if __name__ == "__main__":
    unittest.main()
