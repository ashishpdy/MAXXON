import hashlib
import os
import unittest
from email.message import EmailMessage
from unittest import mock

import inquiry


def solve(nonce, bits):
    full, rem = divmod(bits, 8)
    for counter in range(200_000):
        digest = hashlib.sha256(f"{nonce}:{counter}".encode()).digest()
        if digest[:full] == b"\x00" * full and (rem == 0 or digest[full] >> (8 - rem) == 0):
            return counter
    raise AssertionError("no proof found")


class InquiryTests(unittest.TestCase):
    def setUp(self):
        inquiry.reset_state()
        self._env = mock.patch.dict(
            os.environ,
            {
                "SMTP_PASSWORD": "mailbox-secret",
                "INQUIRY_SIGNING_SECRET": "signing-secret",
                "SMTP_USER": "dubai@maxx-on.com",
                "INQUIRY_FROM": "dubai@maxx-on.com",
                "INQUIRY_TO": "dubai@maxx-on.com",
                "SMTP_HOST": "smtp.porkbun.com",
                "SMTP_PORT": "587",
            },
            clear=False,
        )
        self._env.start()
        self._bits = inquiry.POW_BITS
        inquiry.POW_BITS = 8

    def tearDown(self):
        inquiry.POW_BITS = self._bits
        self._env.stop()
        inquiry.reset_state()

    def test_phone_accepts_india_uae_and_africa(self):
        for number in (
            "+971 50 255 9568",
            "+971502559568",
            "050 255 9568",
            "+91 98100 12345",
            "9810012345",
            "+234 803 123 4567",
            "+254 712 345678",
            "(050) 255-9568",
        ):
            self.assertTrue(inquiry.valid_phone(number), number)

    def test_phone_and_email_reject_junk(self):
        for number in ("123", "abcdefgh", "1111111111", "++971502559568", "971 50 255 9568 ext 4", ""):
            self.assertFalse(inquiry.valid_phone(number), number)
        self.assertTrue(inquiry.valid_email("buyer@example.co.uk"))
        for email in ("not-an-email", "a@b", "a @b.com", "a@b..com", "a@b.com\nBcc: x"):
            self.assertFalse(inquiry.valid_email(email), email)

    def _submit(self, **overrides):
        now = 1_700_000_000
        status, challenge = inquiry.issue_challenge("203.0.113.8", now=now - 5)
        self.assertEqual(status, 200)
        body = {
            "category": "",
            "question": "Do you ship the MX-184 to Dubai?",
            "email": "buyer@example.com",
            "phone": "+971 50 255 9568",
            "company_url": "",
            "counter": solve(challenge["nonce"], inquiry.POW_BITS),
            **challenge,
        }
        body.update(overrides)
        sent = []

        def deliver(message):
            sent.append(message)

        result = inquiry.submit_inquiry(body, "203.0.113.8", now=now, deliver=deliver)
        return result, sent

    def test_general_inquiry_message(self):
        (status, payload), sent = self._submit()
        self.assertEqual((status, payload), (200, {"ok": True}))
        message = sent[0]
        self.assertEqual(message["Subject"], "[MAXX-ON WEBSITE INQUIRY] GENERAL | NEW INQUIRY")
        self.assertEqual(message["Reply-To"], "buyer@example.com")
        self.assertEqual(message["To"], "dubai@maxx-on.com")
        self.assertIn("dubai@maxx-on.com", message["From"])
        self.assertNotIn("buyer@example.com", message["From"])
        text = message.get_content()
        self.assertIn("Category: Any category", text)
        self.assertIn("Do you ship the MX-184 to Dubai?", text)
        self.assertIn("Email: buyer@example.com", text)
        self.assertIn("Phone: +971 50 255 9568", text)
        self.assertIn("Submitted: 2023-11-14 22:13:20 UTC", text)

    def test_category_subject(self):
        (status, _), sent = self._submit(category="useless")
        self.assertEqual(status, 200)
        self.assertEqual(sent[0]["Subject"], "[MAXX-ON WEBSITE INQUIRY] EXTRAS / SPARES | NEW INQUIRY")
        self.assertIn("Category: Extras / Spares", sent[0].get_content())

    def test_unknown_category_and_honeypot_do_not_send(self):
        (status, payload), sent = self._submit(category="amplifiers\r\nBcc: evil@example.com")
        self.assertEqual(status, 400)
        self.assertEqual(payload["ok"], False)
        self.assertEqual(sent, [])
        (status, payload), sent = self._submit(company_url="http://spam.example")
        self.assertEqual((status, payload["ok"]), (200, True))
        self.assertEqual(sent, [])

    def test_rejects_fast_or_unsolved_challenge(self):
        now = 1_700_000_100
        _, challenge = inquiry.issue_challenge("203.0.113.9", now=now)
        body = {
            "question": "Need a price for stands.",
            "email": "buyer@example.com",
            "phone": "+91 9810012345",
            "counter": 0,
            **challenge,
        }
        status, payload = inquiry.submit_inquiry(body, "203.0.113.9", now=now, deliver=lambda message: None)
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])

    def test_smtp_login_uses_mailbox(self):
        captured = {}

        class FakeSMTP:
            def __init__(self, host, port, timeout=None):
                captured["host"] = host
                captured["port"] = port
                captured["timeout"] = timeout

            def __enter__(self):
                return self

            def ehlo(self):
                pass

            def starttls(self, context=None):
                captured["starttls"] = True

            def login(self, user, password):
                captured["user"] = user
                captured["password"] = password

            def send_message(self, message):
                captured["message"] = message

            def quit(self):
                captured["quit"] = True

        message = EmailMessage()
        message["From"] = "MAXX-ON Website <dubai@maxx-on.com>"
        message["To"] = "dubai@maxx-on.com"
        message.set_content("hello")
        with mock.patch("inquiry.smtplib.SMTP", FakeSMTP):
            inquiry.send_smtp(message)
        self.assertEqual(captured["host"], "smtp.porkbun.com")
        self.assertEqual(captured["port"], 587)
        self.assertTrue(captured["starttls"])
        self.assertEqual(captured["user"], "dubai@maxx-on.com")
        self.assertEqual(captured["password"], "mailbox-secret")
        self.assertTrue(captured["quit"])


if __name__ == "__main__":
    unittest.main()
