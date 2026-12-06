"""Privacy: what the redactor must remove, and what it must leave alone."""
import unittest

from ai_disclose.adapters.secrets import MARK, redact_text

# Built from pieces so this file never contains a string a scanner would flag.
SECRETS = {
    "anthropic": "sk-ant-api03-" + "a1B2c3D4-_" * 8,
    "openai legacy": "sk-" + "a1B2c3D4" * 5,
    "openai project": "sk-proj-" + "a1B2c3D4" * 8 + "T3BlbkFJ" + "a1B2c3D4" * 5,
    "aws": "AKIA" + "IOSFODNN7EXAMPLE",
    "github": "ghp_" + "a1B2c3D4e5F6" * 3,
    "slack": "xoxb-" + "1234567890-abcdefghij",
    "bearer": "Bearer " + "abcdefghijklmnopqrstuvwxyz0123456789ABCD",
    "url password": "https://user:" + "pa55w0rdpa55" + "@example.org/data",
    "quoted assignment": "password = '" + "hunter2hunter2hunter2" + "'",
    "unquoted assignment": "API_KEY=" + "abcdef1234567890abcd",
    "r setenv": 'Sys.setenv(OPENAI_API_KEY = "' + "abcdef1234567890abcdXYZ" + '")',
}
# The part that must not survive, per sample.
CORE = {"anthropic": "a1B2c3D4-_a1B2", "openai legacy": "a1B2c3D4a1B2", "openai project": "T3BlbkFJ",
        "aws": "IOSFODNN7EXAMPLE", "github": "a1B2c3D4e5F6", "slack": "1234567890",
        "bearer": "abcdefghijklmnopqrstuvwxyz", "url password": "pa55w0rdpa55",
        "quoted assignment": "hunter2hunter2", "unquoted assignment": "abcdef1234567890",
        "r setenv": "abcdef1234567890abcdXYZ"}

BENIGN = [
    "df %>% summarise(m = mean(x))",
    "https://dplyr.tidyverse.org/reference/summarise.html",
    "see commit 287e5b2f0e5a1d9c4b7f8a6d3c2b1e0f9a8b7c6d for the fix",
    "library(ggplot2); ggplot(mtcars, aes(wt, mpg)) + geom_point()",
    "My email is me@school.edu and my file is /Users/me/classes/stat101/hw1.R",
    "Explain the difference between a password hash and an encryption key.",
    "",
]


class Redact(unittest.TestCase):
    def test_every_known_secret_shape_is_removed(self):
        for name, secret in SECRETS.items():
            out, n = redact_text(f"here you go: {secret} thanks")
            self.assertNotIn(CORE[name], out, name)
            self.assertIn(MARK, out, name)
            self.assertGreaterEqual(n, 1, name)
            self.assertTrue(out.startswith("here you go:") and out.endswith("thanks"), name)

    def test_ordinary_chat_and_code_are_left_alone(self):
        for text in BENIGN:
            self.assertEqual(redact_text(text), (text, 0), text)

    def test_a_pem_key_is_removed_whole_not_just_its_header(self):
        pem = ("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo\n"
               "4lgOEePzNm0tRgeLezV6ffAt\n-----END RSA PRIVATE KEY-----")
        out, n = redact_text(f"before\n{pem}\nafter")
        self.assertEqual(out, f"before\n{MARK}\nafter")
        self.assertEqual(n, 1)

    def test_several_secrets_and_repeats_are_all_counted_and_removed(self):
        a, b = SECRETS["github"], SECRETS["aws"]
        out, n = redact_text(f"{a}\n{b}\n{a}")
        self.assertEqual(out, f"{MARK}\n{MARK}\n{MARK}")
        self.assertEqual(n, 3)

    def test_redacting_twice_changes_nothing_more(self):
        once, _ = redact_text("\n".join(SECRETS.values()))
        self.assertEqual(redact_text(once), (once, 0))

    def test_awkward_input_does_not_crash(self):
        for text in ("\x00", "a\x00b " + SECRETS["github"], "x" * 200_000, "\n" * 1000, "ünïcödé " + SECRETS["aws"]):
            out, _ = redact_text(text)
            self.assertIsInstance(out, str)


if __name__ == "__main__":
    unittest.main()
