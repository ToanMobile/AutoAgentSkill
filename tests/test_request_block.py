"""S1 (round 8): what the REQUEST block holds, so an approval or a resume after review never breaks the re-check."""
import sys

sys.dont_write_bytecode = True

import unittest  # noqa: E402

import support  # noqa: E402,F401  (puts the scripts on sys.path)

import build_prompt as bp  # noqa: E402

JOURNAL = """\
2026-12-04T09:00Z request: parse_amount must reject negative values
2026-12-04T09:05Z unblocked: N1 — only amounts in VND
2026-12-04T09:10Z steer: keep the old error message
2026-12-04T09:20Z call: review grok run=r1
2026-12-04T10:00Z unblocked: N2 — approved by Toan
2026-12-04T10:05Z unblocked: quota — resumed by claude
2026-12-04T10:06Z steer: land=merge
"""


class RequestBlock(unittest.TestCase):
    def test_answers_and_steers_are_request(self):
        self.assertEqual(
            bp.request_block(JOURNAL),
            "parse_amount must reject negative values\nN1 — only amounts in VND\nkeep the old error message")

    def test_approvals_resumes_and_land_are_not_request_changes(self):
        for line in ("unblocked: N2 — approved by Toan", "unblocked: quota — resumed by claude",
                     "unblocked: run code of PR #12 by someone — approved by Toan", "steer: land=merge"):
            self.assertFalse(bp.request_changing(line), line)

    def test_answers_and_steers_change_the_request(self):
        for line in ("unblocked: N1 — only amounts in VND", "steer: keep the old error message",
                     "unblocked: N2 — approved by Toan but also add USD", "request: something else"):
            self.assertTrue(bp.request_changing(line), line)

    def test_block_after_review_equals_block_at_call(self):
        lines = JOURNAL.splitlines()
        call = next(i for i, line in enumerate(lines) if " call: " in line)
        self.assertEqual(bp.request_block(JOURNAL, until=call), bp.request_block(JOURNAL))

    def test_no_request_line_is_an_error(self):
        with self.assertRaises(ValueError):
            bp.request_block("2026-12-04T09:00Z steer: x\n")


if __name__ == "__main__":
    unittest.main()
