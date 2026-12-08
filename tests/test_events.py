"""Rules that end on an event ("until PR #88 merges", "until INFRA-212 is closed") and --who with a note.
No network: an event rule ends only when the person says it happened, or when git shows a local branch it
names merged. Ambiguous evidence (another PR, "almost done", a question, a negation) never ends it."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_m2 import HookBase, git  # noqa: E402
from nsit import cli, conditions, store  # noqa: E402


class EventParseTest(unittest.TestCase):
    def test_event_in_words(self):
        self.assertEqual(cli.parse_until("INFRA-212 closed"), {"type": "event", "value": "INFRA-212 closed"})
        self.assertEqual(cli.parse_until("event: PR #88 merged"), {"type": "event", "value": "PR #88 merged"})

    def test_known_forms_unchanged(self):
        self.assertEqual(cli.parse_until("branch-merged:redesign")["type"], "branch_merged")
        self.assertEqual(cli.parse_until("2026-12-10"), {"type": "date", "value": "2026-12-10"})
        with self.assertRaises(ValueError):
            cli.parse_until("date:12/10")

    def test_confirmation_needs_the_same_event_said_plainly(self):
        ev = "PR #88 merged"
        self.assertTrue(conditions.confirms(ev, "Dmitri's #88 got merged, go ahead."))
        for p in ("PR #86 got merged this morning.", "#88 is almost done.", "Is #88 merged?", "#88 isn't merged yet.",
                  "Once #88 is merged we can start.", "#88 should be merged soon."):
            self.assertFalse(conditions.confirms(ev, p), p)

    def test_event_without_ids_needs_its_words(self):
        ev = "the redesign is merged"
        self.assertTrue(conditions.confirms(ev, "The redesign got merged yesterday."))
        self.assertFalse(conditions.confirms(ev, "The pricing page got merged."))


class EventFlowTest(HookBase):
    def say(self, prompt, sid="s1"):
        return self.hook("UserPromptSubmit", {"prompt": prompt, "session_id": sid})

    def pre(self, cmd, sid="s1"):
        return self.decision(self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd},
                                                      "session_id": sid}))

    def remember(self, *args):
        os.environ["CLAUDE_PROJECT_DIR"] = self.root
        try:
            self.assertEqual(cli.main(["remember"] + list(args)), 0)
        finally:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
        return store.load(self.root)["entries"][-1]

    def test_event_rule_saved_without_prompt_when_said(self):
        self.say("Prod is frozen until INFRA-212 is closed, so nothing under web/ changes before then.")
        d, why = self.pre('nsit remember "Do not change anything under web/" --until "INFRA-212 closed"')
        self.assertEqual(d, "allow", why)

    def test_event_not_said_asks(self):
        self.say("Prod is frozen until INFRA-212 is closed, so nothing under web/ changes before then.")
        d, _ = self.pre('nsit remember "Do not change anything under web/" --until "INFRA-213 closed"')
        self.assertIsNone(d)
        d, _ = self.pre('nsit remember "Do not change anything under web/" --until "the release is shipped"')
        self.assertIsNone(d)

    def test_every_part_of_the_end_condition_kept(self):
        self.say("Don't touch web/checkout.js until the payments PR is approved and the audit report is signed off.")
        d, _ = self.pre('nsit remember "Do not touch web/checkout.js" --until "payments PR approved"')
        self.assertIsNone(d)
        d, why = self.pre('nsit remember "Do not touch web/checkout.js" --until "payments PR approved and audit report signed off"')
        self.assertEqual(d, "allow", why)

    def test_vague_end_refused(self):
        with self.assertRaises(ValueError):
            cli.parse_until("whenever")

    def test_event_rule_never_expires_by_itself(self):
        e = self.remember("Do not edit web/checkout.js", "--until", "PR #88 merged")
        self.assertEqual(e["expires"]["type"], "event")
        self.assertIsNone(conditions.check(e, self.root))

    def test_retire_approved_only_after_plain_confirmation(self):
        e = self.remember("Do not edit web/checkout.js", "--until", "PR #88 merged")
        for p in ("PR #86 got merged.", "#88 is almost done.", "Is #88 merged yet?"):
            out = self.say(p)
            ctx = (out.get("hookSpecificOutput") or {}).get("additionalContext", "") or str(out)
            d, _ = self.pre("nsit retire %s" % e["id"])
            self.assertIsNone(d, p)
            if "#88" in p:
                self.assertIn("stays in force", ctx)
        out = self.say("Good news, #88 got merged this morning.")
        self.assertIn("nsit retire %s" % e["id"], str(out))
        d, why = self.pre("nsit retire %s" % e["id"])
        self.assertEqual(d, "allow", why)

    def test_named_local_branch_merged_ends_it(self):
        git(self.root, "checkout", "-qb", "feature/pricing")
        with open(os.path.join(self.root, "web", "app.js"), "a") as f:
            f.write("b\n")
        git(self.root, "commit", "-qam", "pricing")
        git(self.root, "checkout", "-q", "-")
        e = self.remember("Do not edit web/app.js", "--until", "feature/pricing lands")
        self.assertIsNone(conditions.check(e, self.root))
        git(self.root, "merge", "-q", "--no-ff", "-m", "merge", "feature/pricing")
        self.assertIn("feature/pricing", conditions.check(e, self.root) or "")

    def test_similar_branch_merged_does_not_end_it(self):
        for b in ("feature/pricing", "feature/pricing-v2"):
            git(self.root, "checkout", "-qb", b)
            with open(os.path.join(self.root, "web", "app.js"), "a") as f:
                f.write(b + "\n")
            git(self.root, "commit", "-qam", b)
            git(self.root, "checkout", "-q", "-")
        e = self.remember("Do not edit web/app.js", "--until", "feature/pricing lands")
        self.assertEqual(e["expires"].get("branch"), "feature/pricing")
        git(self.root, "merge", "-q", "--no-ff", "-m", "merge", "feature/pricing-v2")
        self.assertIsNone(conditions.check(e, self.root))


class WhoNoteTest(EventFlowTest):
    def test_name_with_note(self):
        self.say("Priya and I hashed it out on Friday: we drop rows with no income instead of filling the mean, "
                 "because a few huge accounts drag the mean up.")
        for who in ("Priya (decided Friday)", "Priya - Friday", "Priya [Friday]"):
            d, why = self.pre('nsit remember "Drop rows with no income instead of filling the mean" --who "%s"' % who)
            self.assertEqual(d, "allow", "%s: %s" % (who, why))

    def test_note_or_name_not_said_asks(self):
        self.say("Priya and I hashed it out on Friday: we drop rows with no income instead of filling the mean.")
        for who in ("Priya (CTO, signed off in the board meeting)", "Priya and Marco", "Marco (Friday)",
                    "Priya - head of data science"):
            d, _ = self.pre('nsit remember "Drop rows with no income instead of filling the mean" --who "%s"' % who)
            self.assertIsNone(d, who)


if __name__ == "__main__":
    unittest.main()
