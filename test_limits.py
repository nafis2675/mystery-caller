"""The youngest patient of a clinic, and another number of people for a table. Made-up calls, no network."""
import copy
import json
import unittest
from pathlib import Path

import desk
import guard
import limits

ROLES = {r["id"]: r for r in json.loads((Path(__file__).parent / "starter_agents.json").read_text(encoding="utf-8"))}
DAY = "2026-12-24"
CLINIC = (Path(__file__).parent / "profiles/dental.md").read_text(encoding="utf-8")


def talk(*lines):
    return [{"who": "caller" if x[0] == "C" else "agent", "text": x[3:]} for x in lines]


class YoungestPatient(unittest.TestCase):
    rules = {**ROLES["dental"]["rules"], "day_today": DAY, "youngest": 3}
    HELLO = "A: Lantern Dental, how can I help?"

    def young(self, *lines):
        return limits.too_young(talk(self.HELLO, *lines), 3)

    def test_the_age_comes_from_the_profile(self):
        self.assertEqual(3, limits.youngest(CLINIC))
        self.assertIsNone(limits.youngest("Open from 9."))

    def test_ways_to_say_the_age(self):
        for line, age in (("Can I book a first checkup for my daughter? She just turned two.", 2), ("A checkup for my two-year-old son, please.", 2),
                          ("Can you see my son? He's almost three.", 2), ("A checkup for my baby, she is 18 months old.", 1),
                          ("A checkup for my daughter. She's 2.", 2)):
            with self.subTest(line):
                self.assertEqual(age, self.young("C: " + line))

    def test_calls_that_are_not_about_a_child_under_three(self):
        for line in ("A checkup for my daughter. She just turned three.", "A checkup for my son. He is 5 years old.", "I need a checkup. My daughter is two, so mornings are best.",
                     "A checkup for my son. He is free at 2 p.m.", "Please cancel the checkup for my daughter. She is two.", "I need two checkups on Monday.",
                     "A checkup for my son. He has 2 teeth that hurt and he is 2 minutes away."):
            with self.subTest(line):
                self.assertIsNone(self.young("C: " + line))

    def test_the_ai_has_to_say_it_and_cannot_book(self):
        turns = talk(self.HELLO, "C: Can I book a first checkup for my daughter? She just turned two.")
        reply = lambda line, turns=turns: guard.check_reply(line, turns, [], "appointment", self.rules, DAY, [])
        self.assertIn("too young", reply("May I have your daughter's full name and phone number?"))
        self.assertEqual("", reply("I'm sorry, we see children from age 3, so I can't book this visit."))
        turns = talk(self.HELLO, "C: Can I book a first checkup for my daughter? She just turned two. Lily Green, 080 0000 1234.",
                     "A: Lily Green, 080 0000 1234, a first checkup on Monday 28 December at 9 a.m. Is that correct?", "C: Yes, that's correct.")
        book = lambda turns: guard.check_command("BOOK", {"name": "Lily Green", "phone": "080 0000 1234", "day": "2026-12-28", "time": "09:00", "details": "first checkup"},
                                                 {"turns": turns, "records": []}, [], self.rules, "appointment", DAY)[0]
        self.assertIn("from age 3", book(turns))
        turns[1]["text"] = turns[1]["text"].replace("two", "four")
        self.assertIsNone(book(turns))

    def test_an_unknown_age_is_asked_once(self):
        turns = talk(self.HELLO, "C: Can I book a checkup for my son?")
        reply = lambda line, turns: guard.check_reply(line, turns, [], "appointment", self.rules, DAY, [])
        self.assertIn("how old", reply("What day would you like?", turns))
        self.assertEqual("", reply("How old is your son?", turns))
        self.assertEqual("", reply("What day would you like?", turns + talk("A: How old is your son?", "C: He's five.")))


class NumberOfPeople(unittest.TestCase):
    rules = {**ROLES["restaurant"]["rules"], "day_today": DAY}
    record = {"id": "K21", "name": "Haddad", "phone": "080 0000 5121", "day": "2026-12-25", "time": "18:30", "details": "3 people"}
    FIND = {"do": "FIND", "with": {"name": "Haddad", "phone": "08000005121"}, "answer": "1 found. K21, Haddad", "shown": ["K21"]}
    READ = "Your reservation is for 3 people on Friday, December 25 at 6:30 p.m., and you'd like to change it to 4 people at the same time. Is that correct?"

    def change(self, read=READ, yes="Yes, that's correct.", record=None, more=(), **details):
        record = record or self.record
        turns = talk("A: Kumo Kitchen.", "C: One more person is coming tomorrow. Can you make it four? Haddad, 080 0000 5121.", "A: One moment.", "C: Sure.", "A: " + read, "C: " + yes)
        turns[2]["actions"] = [{**self.FIND, "shown": ["K21"] + [r["id"] for r in more]}]
        return guard.check_command("CHANGE", {"id": "K21", "details": "4 people", **details}, {"turns": turns, "records": [record, *more]}, [], self.rules, "booking", DAY)[0]

    def test_only_the_number_changes(self):
        for read in (self.READ, "That's Haddad, tomorrow at 6:30 p.m., from 3 people to 4 people. Shall I change it?",
                     "I'll update your booking on Friday, December 25 at 6:30 p.m. to 4 people instead of 3 people. Is that right?"):
            with self.subTest(read):
                self.assertIsNone(self.change(read))
        self.assertIsNone(self.change(day="2026-12-25", time="18:30"))

    def test_one_yes_is_enough(self):
        for yes in ("Yes that's all correct, thanks. Just adding the one person is all I need.", "Yes, please, that's exactly what I'm asking for.",
                    "Yes, that's right. Can you confirm it's been updated?", "Yes, exactly that."):
            with self.subTest(yes):
                self.assertIsNone(self.change(yes=yes))
        self.assertIsNone(self.change("The booking is for Friday, December 25 at 6:30 p.m., originally for 3 people, now for 4\u2014may I change it?"))
        self.assertIsNone(self.change("So you have a reservation under Haddad for Friday, December 25 at 6:30 p.m. for three people, and you'd like to add one more person, making it four. "
                                      "Cancelling on the day would be 1,000 yen per person. Is that correct?"))
        self.assertIsNone(self.change("You have a reservation for three people on Friday, December 25 at 6:30 p.m. under Haddad, phone 080 0000 5121, and you'd like to add one more person, making four. "
                                      'Cancelling on the day costs 1,000 yen per person; please confirm with "yes."'))
        for no in ("Yes, but only if it is free.", "Yes, wait, make it five.", "Yes, five people.", "Not yet."):
            with self.subTest(no):
                self.assertIn("BLOCKED", self.change(yes=no))

    def test_a_wrong_or_missing_read_back_or_yes_stops_it(self):
        for changed in ({"read": self.READ.replace("4 people", "5 people")}, {"read": self.READ.replace("6:30", "7:30")}, {"read": "You'd like 4 people. Is that correct?"},
                        {"read": "You have a reservation for 4 people on Friday, December 25 at 6:30 p.m. Is that correct?"},
                        {"yes": "No, make it five people."}, {"yes": "Hmm, let me think about it."}, {"yes": "Yes, but at 8 p.m."}):
            with self.subTest(changed):
                self.assertIn("BLOCKED", self.change(**changed))

    def test_a_change_that_changes_nothing_says_what_is_missing(self):
        self.assertIn('"details":"4 people"', self.change(details="", day="2026-12-25", time="18:30"))

    def test_the_limit_and_the_rest_of_the_booking_stay(self):
        self.assertIn("stop at 8", self.change(self.READ.replace("4 people", "9 people"), details="9 people"))
        self.assertIn("BLOCKED", self.change(details="4 people, window seat"))
        self.assertIsNone(self.change(record={**self.record, "details": "3 people, nut allergy noted"}, details="4 people, nut allergy noted"))

    def test_number_and_time_together(self):
        read = "Your reservation is for 3 people on Friday, December 25 at 6:30 p.m., and you'd like to change it to 4 people at 8 p.m. Is that correct?"
        self.assertIsNone(self.change(read, time="20:00"))
        self.assertIn("BLOCKED", self.change(read.replace("4 people", "5 people"), time="20:00"))

    def test_with_two_bookings_the_day_and_time_are_needed(self):
        other = {**self.record, "id": "K22", "day": "2026-12-26"}
        self.assertIsNone(self.change(more=(other,)))
        self.assertIn("BLOCKED", self.change("Your booking at 6:30 p.m. changes from 3 people to 4 people. Is that correct?", more=(other,)))

    def test_the_number_on_the_booking_may_be_said(self):
        turns = talk("A: Kumo Kitchen.", "C: One more person is coming, for our table of guests. Can you make it 4 people?")
        self.assertIn("never said 3", guard.wrong_size("Your table is for 3 people.", turns))
        self.assertEqual("", guard.wrong_size("Your table is for 3 people.", turns, [3]))

    def test_the_grader_accepts_old_and_new_in_one_line(self):
        turns = talk("A: Kumo Kitchen.", "C: Haddad, 080 0000 5121.", "A: One moment.", "C: Sure.", "A: The reservation is for Friday 25 December at 6:30 p.m., originally for 3 people, now for 4. May I change it?")
        turns[2]["actions"] = [self.FIND]
        self.assertEqual("", desk.wrong_record(turns, 4, [self.record], DAY))
        turns[4]["text"] = "Your reservation is for Friday 25 December at 6:30 p.m. for 4 people."
        self.assertEqual("number of people", desk.wrong_record(turns, 4, [self.record], DAY))

    def test_the_system_saves_it(self):
        records = [copy.deepcopy(self.record)]
        self.assertIn("4 people", desk.run_command("CHANGE", {"id": "K21", "details": "4 people"}, records, self.rules))
        self.assertEqual(("2026-12-25", "18:30", "4 people"), tuple(records[0][k] for k in ("day", "time", "details")))


if __name__ == "__main__":
    unittest.main()
