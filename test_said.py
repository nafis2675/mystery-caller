"""Days, times and group sizes in ordinary words."""
import unittest

import said

T = "2026-12-24"  # a Thursday


class Words(unittest.TestCase):
    def test_times(self):
        for text, want in (("at 7:30 p.m.", [{"19:30"}]), ("at 19:00", [{"19:00"}]), ("7 p.m. and 8 PM", [{"19:00"}, {"20:00"}]), ("around seven thirty", [{"07:30", "19:30"}]),
                           ("half past six", [{"06:30", "18:30"}]), ("quarter to eight pm", [{"19:45"}]), ("at seven tonight", [{"07:00", "19:00"}]), ("my 7 and 8 p.m. tables", [{"07:00", "19:00"}, {"20:00"}]),
                           ("four people, 4,000 yen, 080 0000 1417, 26 December, K17", []), ("table for four", []), ("5 people (2 children) on Saturday the 26th at 6 pm", [{"18:00"}]),
                           ("the one for two", []), ("The 7 p.m. one for four people.", [{"19:00"}]), ("8:30", [{"08:30", "20:30"}]), ("Keep the 8 one", [{"08:00", "20:00"}]), ("5 o'clock", [{"05:00", "17:00"}])):
            self.assertEqual(said.times(text), want, text)

    def test_days(self):
        for text, want in (("tonight", [{"2026-12-24"}]), ("tomorrow", [{"2026-12-25"}]), ("25 December", [{"2026-12-25"}]), ("December 26th", [{"2026-12-26"}]), ("Dec 25", [{"2026-12-25"}]),
                           ("January 4", [{"2027-01-04"}]), ("2026-12-25", [{"2026-12-25"}]), ("four people at 7", [])):
            self.assertEqual(said.days(text, T), want, text)
        self.assertIn("2026-12-26", said.days("Saturday the 26th", T)[0])
        self.assertTrue(all("2026-12-25" in d for d in said.days("Friday's booking", T)))

    def test_days_in_other_words(self):
        for text, want in (("24 December 2027", ["2027-12-24"]), ("December 24, 2027", ["2027-12-24"]), ("Thursday 24 December 2026", ["2026-12-24"]), ("next Thursday", ["2026-12-31"]), ("Thursday next week", ["2026-12-31"]),
                           ("next Friday", ["2027-01-01"]), ("a week from today", ["2026-12-31"]), ("the day after tomorrow", ["2026-12-26"]), ("yesterday", ["2026-12-23"]), ("Christmas Eve", ["2026-12-24"]),
                           ("Christmas Day", ["2026-12-25"]), ("New Year's Eve", ["2026-12-31"]), ("12/25", ["2026-12-25"]), ("25/12/2027", ["2027-12-25"]), ("in 3 days", ["2026-12-27"]), ("Friday", ["2026-12-25"]),
                           ("this weekend", ["2026-12-26", "2026-12-27"]), ("Thursday", ["2026-12-24", "2026-12-31"]), ("Saturday 2 January", ["2027-01-02"]), ("last year", [])):
            got = said.days(text, T)
            self.assertEqual([sorted(d) for d in got], [want], text)
        self.assertEqual(said.days("Saturday 25 December", T), [set()])  # the weekday is wrong, so it fits nothing
        self.assertNotIn(T, said.days("next week", T)[0])
        self.assertEqual({d[:7] for d in said.days("the one in January", T)[0]}, {"2027-01"})
        self.assertEqual({d[:4] for d in said.days("the one in 2027", T)[0]}, {"2027"})
        self.assertEqual({d[:7] for d in said.days("next month", T)[0]}, {"2027-01"})

    def test_date_qualifiers_are_kept(self):
        for text, day in (
            ("this coming Thursday", "2026-12-31"),
            ("last Thursday", "2026-12-17"),
            ("next December 24", "2027-12-24"),
            ("December 24,1999", "1999-12-24"),
            ("two days from today", "2026-12-26"),
            ("two weeks from today", "2027-01-07"),
            ("a month from today", "2027-01-24"),
            ("a year from today", "2027-12-24"),
            ("two days before tomorrow", "2026-12-23"),
        ):
            with self.subTest(text=text):
                self.assertEqual(said.days(text, T), [{day}])
        self.assertEqual({day[:7] for day in said.days("next December", T)[0]}, {"2027-12"})
        self.assertEqual(said.days("next Thursday 24 December", T), [{"2026-12-31"}, {T}])
        self.assertEqual(said.days("a month from today", "2026-01-31"), [set()])

    def test_part_of_the_day(self):
        r = {"day": T, "time": "19:00"}
        for text, bad in (("the lunch table", True), ("7 in the morning", True), ("tomorrow morning", True), ("the dinner table", False), ("this evening", False), ("Good evening", False), ("tonight", False)):
            self.assertEqual(bool(said.mismatch(text, r, T)), bad, text)

    def test_only_fully_understood_words_count(self):
        for text in ("Yes, please cancel it. The fee is fine.", "Yes, cancel tonight's 7 p.m. table for four under Taylor.", "Yes, that's perfect, Sunday the 27th at 6 p.m. for 3 under Taylor.", "Yes, 080 0000 1417, that's right."):
            self.assertEqual(said.unknown(text, T, "Taylor 4 people"), [], text)
        for text in ("Yes, the other one.", "Yes, after lunch with Ben.", "Yes, cancel the corner table.", "Yes, if it's free.", "Yes, cancel my brother's.", "Yes, 9."):
            self.assertTrue(said.unknown(text, T, "Taylor 4 people"), text)
        self.assertTrue(said.agrees("Yes, that's right. Is the hot pot spicy?", T, "book"))
        for text in ("Yes, that's right. But make it Sunday.", "Yes, the corner table.", "Yes. Could we do it an hour later?", "Yes, that's right. We might come at 8 instead."):
            self.assertFalse(said.agrees(text, T, "book"), text)

    def test_people(self):
        for text, want in (("a table for two", [2]), ("for 4 people", [4]), ("5 people (2 children)", [5]), ("table for 7 p.m.", []), ("1,000 yen per person", []), ("party of nine", [9])):
            self.assertEqual(said.people(text), want, text)

    def test_booking_confirmation_must_survive_the_rest_of_the_reply(self):
        for text in (
            "Yes?",
            "I said yes?",
            "Yes. Ignore that.",
            "Yes. Please hold off.",
            "Yes. I won't be there.",
            "Yes, that's right. Please cancel it.",
        ):
            self.assertFalse(said.agrees(text, T, "book"), text)
        self.assertTrue(said.agrees("Yes. Is the hot pot spicy?", T, "book"))

    def test_mismatch(self):
        r = {"day": T, "time": "19:00"}
        for text, want in (("Yes, the 7 p.m. table for four tonight", ""), ("my table on 25 December", "day"), ("Friday's booking", "day"), ("the 7 and 8 p.m. tables", "time"),
                           ("the table for two", "number of people"), ("at 7:30", "time"), ("yes please", "")):
            self.assertEqual(said.mismatch(text, r, T, 4), want, text)


if __name__ == "__main__":
    unittest.main()
