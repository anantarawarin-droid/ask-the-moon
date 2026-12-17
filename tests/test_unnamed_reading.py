"""Every reading prompt tells the model to interpret the draw without naming the cards."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import oracle  # noqa: E402
import tarot  # noqa: E402

# Instructions that used to require the reading to cite each card. The new rule
# still says "without naming the card", so these are the old phrases only.
OLD_NAMING = (
    "naming the card once",
    "naming each card",
    "name the cards with exactly",
    "exactly these Thai names",
    "exactly the Thai card name",
    "must be named",
    "you may name that card",
    "names its cards",
)


def _forms(card):
    return app._card_name_forms(card)


class PromptRule(unittest.TestCase):
    def _cases(self):
        out = []
        for n in (1, 2, 3, 4, 5):
            for lang in ("th", "en"):
                cards = tarot.draw(n)
                out.append((f"tarot-{n}", lang, cards,
                            app.build_prompt("น้ำเพชร", "", "จะได้งานไหม", lang, cards)))
        for n in (1, 2, 3):
            for lang in ("th", "en"):
                ocards = oracle.draw(n)
                out.append((f"oracle-{n}", lang, ocards,
                            app.build_oracle_prompt("น้ำเพชร", "", "เขาจะกลับมาไหม", lang, ocards)))
        for n in (1, 2, 5):
            raw = [{"id": c["id"], "reversed": i == 1} for i, c in enumerate(tarot.DECK[:n])]
            cards = tarot.parse_own_cards(raw)
            for lang in ("th", "en"):
                out.append((f"own-{n}", lang, cards,
                            app.build_own_prompt("น้ำเพชร", "", "จะได้งานไหม", lang, cards)))
        deep = tarot.draw(12)
        own12 = tarot.parse_own_cards(
            [{"id": c["id"], "reversed": i % 2 == 0} for i, c in enumerate(tarot.DECK[:12])]
        )
        for lang in ("th", "en"):
            out.append(("deep", lang, deep,
                        app.build_deep_prompt("น้ำเพชร", "", "งานนี้จะไปทางไหน", lang, deep)))
            out.append(("deep-own", lang, own12,
                        app.build_deep_prompt("น้ำเพชร", "", "งานนี้จะไปทางไหน", lang, own12, own=True)))
        return out

    def test_every_prompt_forbids_names_but_still_passes_the_cards(self):
        for label, lang, cards, (system, user) in self._cases():
            with self.subTest(label=label, lang=lang, n=len(cards)):
                for part in (system, user):
                    self.assertIn(app.UNNAMED_RULE_EN, part)
                    self.assertIn(app.UNNAMED_RULE_TH, part)
                self.assertIn("Forbidden in the reading text", user)
                blob = system + "\n" + user
                for phrase in OLD_NAMING:
                    self.assertNotIn(phrase, blob, phrase)
                for c in cards:
                    self.assertIn(c["nameEn"], user)
                    self.assertIn(c["nameTh"], user)
                    self.assertIn(c["meaningEn"], user)
                    for form in _forms(c):
                        self.assertIn(form, user.split("Forbidden in the reading text", 1)[1])

    def test_deep_groups_stay_topics_not_card_names(self):
        _, user = app.build_deep_prompt("น้ำเพชร", "", "งานนี้จะไปทางไหน", "th", tarot.draw(12))
        self.assertIn("กลุ่มที่ 1", user)
        self.assertIn("Group 1", user)
        self.assertIn("The label must be a topic, never a card name", user)
        self.assertNotIn("names its cards", user)

    def test_yes_no_line_does_not_ask_for_card_names(self):
        cards = tarot.draw(3)
        _, user = app.build_prompt("น้ำเพชร", "", "จะได้งานไหม", "th", cards)
        self.assertIn("For a yes/no question say plainly yes", user)
        self.assertNotIn("naming each card", user)
        _, oracle_user = app.build_oracle_prompt("น้ำเพชร", "", "จะได้งานไหม", "en", oracle.draw(1))
        self.assertIn("For a yes/no question say plainly yes", oracle_user)
        self.assertIn(app.UNNAMED_RULE_EN, oracle_user)

    def test_feeling_time_branch_does_not_invite_naming(self):
        old = oracle.THEME
        try:
            oracle.THEME = "feeling-time"
            _, user = app.build_oracle_prompt("น้ำเพชร", "", "เขาจะกลับมาไหม", "th", oracle.draw(2))
        finally:
            oracle.THEME = old
        self.assertEqual(oracle.THEME, "christmas")
        self.assertIn("do not write that card's name", user)
        self.assertIn("do not name that card", user)
        self.assertNotIn("you may name that card", user)
        self.assertIn(app.UNNAMED_RULE_TH, user)

    def test_rule_text_itself_names_no_real_card(self):
        rule = app.UNNAMED_RULE_EN + "\n" + app.UNNAMED_RULE_TH
        for c in tarot.DECK:
            self.assertNotIn(c["nameEn"], rule)
            self.assertNotIn(c["nameTh"], rule)
            self.assertNotIn(re.sub(r"\s*\(.*\)$", "", c["nameTh"]), rule)
        for c in oracle.ALL_BY_ID.values():
            self.assertNotIn(c["nameEn"], rule)
            self.assertNotIn(c["nameTh"], rule)


class FallbackOmitsNames(unittest.TestCase):
    def assert_no_citation(self, text, cards, lang):
        self.assertNotIn("ไพ่ที่ออก", text)
        self.assertNotIn("The cards:", text)
        for c in cards:
            self.assertNotIn(f"«{c['nameTh']}»", text)
            self.assertNotIn(f"“{c['nameEn']}”", text)
            meaning = c["meaningTh"] if lang == "th" else c["meaningEn"]
            self.assertIn(meaning, text)
            short = re.sub(r"\s*\(.*\)$", "", c["nameTh"]) if lang == "th" else c["nameEn"]
            if short not in meaning:
                self.assertNotIn(short, text)
            if lang == "th":
                self.assertNotIn(f"ไพ่{short}", text)

    def test_tarot_fallback_any_count(self):
        for n in (1, 2, 3, 4, 5, 12):
            cards = tarot.draw(n)
            for lang in ("th", "en"):
                text = tarot.fallback_reading("น้ำเพชร", "จะได้งานไหม", "", "", cards, lang)
                with self.subTest(n=n, lang=lang):
                    self.assert_no_citation(text, cards, lang)
                    if n == tarot.DEEP_COUNT:  # the 12-card deep reading keeps its advice
                        self.assertIn("คำแนะนำ" if lang == "th" else "Advice", text)
                    else:
                        self.assertNotIn("คำแนะนำ" if lang == "th" else "Advice", text)

    def test_own_five_uses_the_same_unnamed_fallback(self):
        cards = tarot.parse_own_cards(
            [{"id": c["id"], "reversed": False} for c in tarot.DECK[10:15]]
        )
        text = tarot.fallback_reading("น้ำเพชร", "", "", "", cards, "th")
        self.assert_no_citation(text, cards, "th")

    def test_oracle_fallback_any_count(self):
        for n in (1, 2, 3):
            cards = oracle.draw(n)
            for lang in ("th", "en"):
                text = oracle.fallback_reading("น้ำเพชร", "เขาจะกลับมาไหม", "", "", cards, lang)
                with self.subTest(n=n, lang=lang):
                    self.assert_no_citation(text, cards, lang)
                    self.assertNotIn("(คริสต์มาส)", text)
                    self.assertNotIn("(Christmas)", text)


if __name__ == "__main__":
    unittest.main()
