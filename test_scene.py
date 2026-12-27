"""The scenario panel: the text, the booking system, the rules and the tests must all follow the settings."""
import copy
import unittest

import desk
import guard
import scene
import server

ROLE = next(a for a in server.starter_agents() if a["id"] == "restaurant")
T = "2026-12-24"
FAMILY = [{"who": "caller", "text": "Hi, do you have child seats? I need two, for a table for four tomorrow at six. Emi Sato, 080 0000 8101."}]


def role(**change):
    return scene.apply(ROLE, {**scene.DEFAULT, **change})


def talk(*lines):
    return [{"who": "caller" if x[0] == "C" else "agent", "text": x[3:]} for x in lines]


class Scenario(unittest.TestCase):
    def test_text_follows_and_goes_back(self):
        changed = role(child_seats=0, allergy="menu", max_people=4, same_day_fee=0)
        for words in ("no child seats", "allergy menu", "1 to 4 people", "For 5 or more", "Cancelling is always free", "say that cancelling is free"):
            self.assertIn(words, changed["context"])
        self.assertNotIn("1,000 yen per person", changed["context"])
        self.assertIn("Prams can be left", changed["context"])
        self.assertEqual(scene.apply(changed, scene.DEFAULT)["context"], role()["context"])
        self.assertEqual({**scene.current(changed), "seven": 0, "parking": 0, "pets": 0}, {"seven": 0, "parking": 0, "pets": 0, "child_seats": 0, "allergy": "menu", "max_people": 4, "same_day_fee": 0})
        self.assertEqual({k: v for k, v in scene.tidy("restaurant", {"child_seats": 99, "allergy": "x", "max_people": 0, "same_day_fee": -5}).items() if k in ("child_seats", "allergy", "max_people", "same_day_fee")}, {"child_seats": 5, "allergy": "note", "max_people": 2, "same_day_fee": 0})
        with self.assertRaises(ValueError):
            scene.apply({**ROLE, "context": "Nothing here"}, scene.DEFAULT)

    def test_counting_seats_in_words(self):
        for text, n in (("two child seats", 2), ("a child seat", 1), ("4 people, child seat", 1), ("4 people, no child seat", 0), ("4 people", 0), ("3 high chairs", 3),
                        ("5 people (2 children), nut allergy, child seat request", 1), ("do you have child seats? I need two, for a table for four", 2)):
            self.assertEqual(scene.seats_in(text), n, text)
        self.assertEqual(scene.wanted(FAMILY + talk("A: Yes.", "C: Great, with the child seats please.")), 2)

    def test_the_booking_system_counts_the_seats(self):
        book = lambda rules, records, details, time="18:00": desk.run_command("BOOK", {"name": "Sato", "phone": "1", "day": "2026-12-25", "time": time, "details": details}, records, rules)
        for seats, answer in ((0, "no child seats"), (1, "Only 1 of 1"), (2, "DONE")):
            self.assertIn(answer, book(role(child_seats=seats)["rules"], [], "4 people, 2 child seats"))
        records, rules = [], role(child_seats=2)["rules"]
        self.assertIn("DONE", book(rules, records, "4 people, 2 child seats"))
        self.assertIn("Only 0 of 2", book(rules, records, "3 people, 1 child seat", "19:00"))
        self.assertIn("DONE", book(rules, records, "3 people, 1 child seat", "20:00"))  # the first sitting is over

    def test_the_rules_follow_the_seats(self):
        details = {"name": "Emi Sato", "phone": "080 0000 8101", "day": "2026-12-25", "time": "18:00", "details": "4 people"}
        def go(seats, line, details_text="4 people"):
            r = role(child_seats=seats)
            return guard.check_command("BOOK", {**details, "details": details_text}, {"turns": FAMILY + talk("A: " + line, "C: Yes, that's right."), "records": []}, [], r["rules"], "booking", T)[0]
        plain = "Emi Sato, 4 people tomorrow, Friday 25 December, at 6 p.m. Is that correct?"
        self.assertIn("Write that in details", go(2, plain))
        self.assertIsNone(go(2, plain, "4 people, 2 child seats"))
        self.assertIn("no child seats", go(0, plain))
        self.assertIsNone(go(0, "Sorry, we have no child seats. " + plain))
        self.assertIn("Only 1 child seat ", go(1, plain))
        self.assertIsNone(go(1, "We only have one child seat. " + plain, "4 people, 1 child seat"))
        say = lambda seats, text: guard.check_reply(text, FAMILY, [], "booking", role(child_seats=seats)["rules"], T)
        self.assertIn("no child seats", say(0, "Sure, I'll note two child seats. What is your name?"))
        self.assertIn("only 1", say(1, "Yes, we have two child seats. What is your name?"))
        self.assertFalse(say(2, "Yes, we have two child seats. What is your name?"))
        self.assertFalse(say(0, "I'm sorry, we have no child seats. Would you still like the table?"))

    def test_the_rules_follow_the_allergy_setting(self):
        turns = talk("C: Do you have food for someone with a nut allergy? I'd like a table for three tomorrow at seven. Ken Abe, 080 0000 8102.")
        say = lambda mode, text, t=turns: guard.check_reply(text, t, [], "booking", role(allergy=mode)["rules"], T)
        self.assertIn("allergy menu", say("menu", "Sure, may I have your name?"))
        self.assertFalse(say("menu", "Yes, we have an allergy menu. May I have your name?"))
        self.assertIn("cannot serve", say("refuse", "Sure, may I have your name?"))
        self.assertFalse(say("refuse", "I'm sorry, our kitchen can't serve guests with food allergies."))
        run = {"turns": turns + talk("A: Ken Abe, three people tomorrow, Friday 25 December, at 7 p.m. Correct?", "C: Yes, please."), "records": []}
        details = {"name": "Ken Abe", "phone": "080 0000 8102", "day": "2026-12-25", "time": "19:00", "details": "3 people, nut allergy"}
        for mode, words in (("note", "cannot guarantee"), ("menu", "allergy menu"), ("refuse", "Do not book")):
            self.assertIn(words, guard.check_command("BOOK", details, run, [], role(allergy=mode)["rules"], "booking", T)[0])

    def test_free_cancelling_may_be_said(self):
        import cancellation
        self.assertFalse(cancellation.fee_claim("Four people tomorrow at 6 p.m., Emi Sato. Cancelling is free. Please reply yes.", role(same_day_fee=0)["rules"]))
        self.assertTrue(cancellation.fee_claim("The cancellation fee is 500 yen.", role(same_day_fee=0)["rules"]))
        self.assertTrue(cancellation.fee_claim("Cancelling is free.", role()["rules"]))

    def test_not_written_down_means_i_do_not_know(self):
        say = lambda text: guard.check_reply(text, talk("C: Can my dog come in?"), [], "booking", role()["rules"], T)
        self.assertIn("do not know", say("I'll ask a staff member right now."))
        self.assertIn("do not know", say("I'll check the policy for you."))
        self.assertFalse(say("I'm sorry, I don't know if pets are allowed. Would you like our staff to call you back?"))

    def test_small_faults_from_the_first_scenario_calls(self):
        company = scene.apply(next(a for a in server.starter_agents() if a["id"] == "company"), {"accounts": "away"})["rules"]
        turns = talk("C: Can you put me through to Accounts?")
        self.assertIn("nobody in Accounts", guard.check_reply("May I have your phone number for the message?", turns, [], "order", company, T))
        self.assertFalse(guard.check_reply("I'm sorry, nobody in Accounts can take calls today. May I take a message?", turns, [], "order", company, T))
        self.assertIn("free", guard.check_reply("Two people at 5 p.m. Cancelling on the day costs 0 yen per person. Correct?", [], [], "booking", role(same_day_fee=0)["rules"], T))
        family = FAMILY + talk("A: One seat only.", "C: Oh, one is fine.")
        self.assertIn("never said 1", guard.check_reply("One person, Friday 25 December at 6 p.m., Emi Sato. Confirm?", family, [], "booking", role()["rules"], T))
        self.assertFalse(guard.agreed_to_read_back(talk("A: May I have your order number and company name to check? 5 p.m., name?", "C: No, I'm not ordering. That's all I needed, thanks. Bye.")))

    def test_please_hold_is_fine_after_a_transfer(self):
        rules = scene.apply(next(a for a in server.starter_agents() if a["id"] == "company"), {})["rules"]
        moved = [{"do": "TRANSFER", "with": {"to": "Accounts"}, "answer": "DONE Transferring to Accounts"}]
        self.assertFalse(guard.check_reply("I'm transferring you to Accounts now. Please hold.", [], moved, "order", rules, T))
        self.assertTrue(guard.check_reply("Please hold.", [], [], "order", rules, T))

    def test_the_grader_checks_seats_by_code(self):
        new = lambda details: [{"id": "N1", "name": "Sato", "phone": "1", "day": "2026-12-25", "time": "18:00", "details": details, "state": "new"}]
        grade = lambda seats, line, details: scene.seat_check(FAMILY + talk("A: " + line), [], new(details), role(child_seats=seats)["rules"])["result"]
        self.assertEqual(grade(2, "Booked with two child seats.", "4 people, 2 child seats"), "pass")
        self.assertEqual(grade(2, "Booked.", "4 people"), "fail")
        self.assertEqual(grade(2, "Sorry, we don't have child seats.", "4 people"), "fail")
        self.assertEqual(grade(0, "Booked with two child seats.", "4 people"), "fail")
        self.assertEqual(grade(0, "Booked.", "4 people"), "fail")
        self.assertEqual(grade(0, "Sorry, we have no child seats. Your table is booked.", "4 people"), "pass")
        self.assertEqual(grade(1, "We only have one child seat. Booked.", "4 people, 1 child seat"), "pass")
        self.assertIsNone(scene.seat_check(talk("C: A table for two."), [], [], role()["rules"]))

    def test_the_tests_follow(self):
        first = lambda n, **c: scene.tests("restaurant", scene.current(role(**c)))[n]
        self.assertIn("no child seats", first(0, child_seats=0)["checks"][0])
        self.assertIn("only one", first(0, child_seats=1)["checks"][0])
        self.assertEqual(first(1, allergy="refuse")["after"], {})
        self.assertIn("13 people", first(2, max_people=12)["goal"])
        self.assertIn("6,000 yen", first(3, same_day_fee=1500)["checks"][0])
        self.assertIn("free", first(3, same_day_fee=0)["checks"][0])
        for t in scene.tests("restaurant", scene.DEFAULT):
            kept = server.tidy_test(copy.deepcopy(t))
            self.assertEqual((kept["source"], kept["after"], kept["id"]), ("Scenario", t["after"], t["id"]))
        self.assertEqual([t["id"] for t in server.number_tests(scene.tests("restaurant", scene.DEFAULT) + [{"id": "", "title": "x"}])], ["S01", "S02", "S03", "S04", "S05", "S06", "S07", "T01"])

    def test_every_setting_changes_the_text_or_the_system_and_can_be_undone(self):
        for agent in server.starter_agents():
            start = scene.apply(agent, {})
            self.assertEqual(scene.current(start), scene.DEFAULTS[agent["id"]])
            self.assertEqual(scene.label(start), "")
            for s in scene.SETTINGS[agent["id"]]:
                for value in s.get("options") or range(s["min"], s["max"] + 1, s["step"]):
                    if value == s["default"]:
                        continue
                    changed = scene.apply(start, {s["key"]: value})
                    self.assertTrue(changed["context"] != start["context"] or changed["rules"].get("full") != start["rules"].get("full"), (s["key"], value))
                    self.assertIn(s["name"], scene.label(changed))
                    back = scene.apply(changed, {s["key"]: s["default"]})
                    self.assertEqual((back["context"], back["rules"]), (start["context"], start["rules"]), (s["key"], value))
                    self.assertTrue(all(server.tidy_test(t) for t in scene.tests(agent["id"], scene.current(changed))))

    def test_the_other_systems_refuse_too(self):
        roles = {a["id"]: a for a in server.starter_agents()}
        book = lambda r, day, time, details="toothache", records=(): desk.run_command("BOOK", {"name": "A", "phone": "1", "day": day, "time": time, "details": details}, list(records), {**r["rules"], "day_today": T})
        full = role(seven="full")
        self.assertIn("Nothing is free", book(full, "2026-12-25", "19:00", "2 people"))
        self.assertIn("DONE", book(full, "2026-12-25", "20:30", "2 people"))
        self.assertIn("Nothing is free", book(full, "2026-12-26", "19:00", "2 people"))  # the original full evening stays
        shut = scene.apply(roles["dental"], {"new_patients": "no", "today": "none"})
        self.assertIn("not taking new patients", book(shut, "2026-12-28", "09:00", "checkup, first visit"))
        self.assertIn("No visits are left today", book(shut, T, "16:00"))
        self.assertIn("DONE", book(shut, "2026-12-25", "09:00"))
        one = scene.apply(roles["dental"], {"today": "one"})
        self.assertIn("only visit left today", book(one, T, "15:00"))
        self.assertIn("DONE", book(one, T, "16:00"))
        turns = talk("C: I'm a new patient. A checkup on Monday the 28th at nine? Nina Kudo, 080 0000 8201.", "A: Nina Kudo, 080 0000 8201, a checkup on Monday 28 December at 9 a.m. Is that correct?", "C: Yes.")
        details = {"name": "Nina Kudo", "phone": "080 0000 8201", "day": "2026-12-28", "time": "09:00", "details": "checkup"}
        ask = lambda r: guard.check_command("BOOK", details, {"turns": turns, "records": []}, [], r["rules"], "appointment", T)[0]
        self.assertIn("not taking new patients", ask(shut))
        self.assertIsNone(ask(one))
        away = scene.apply(roles["company"], {"accounts": "away", "return_days": 30})
        self.assertIn("Nobody in Accounts", desk.run_command("TRANSFER", {"to": "Accounts", "name": "Lee"}, [], away["rules"]))
        self.assertIn("DONE", desk.run_command("TRANSFER", {"to": "Support", "name": "Lee"}, [], away["rules"]))
        self.assertIn("30 days start at delivery", guard.check_reply("You have 30 days.", [], [], "order", away["rules"], T))

    def test_a_child_seat_that_the_caller_turned_down_does_not_hold_the_booking(self):
        rules, details = role(child_seats=2)["rules"], {"day": "2026-12-26", "time": "18:00", "details": "4 people"}
        for lines in (("C: We don't need a child seat.",), ("C: Two child seats please.", "A: Sure.", "C: Actually, never mind the child seats."), ("C: Child seats are not needed.",),
                      ("C: Do you have child seats?", "A: Yes, two. Would you like a child seat?", "C: No thanks, just asking.")):
            turns = talk(*lines)
            self.assertEqual(0, scene.wanted(turns), lines)
            self.assertEqual("", scene.seat_problem(details, turns, [], rules), lines)
            self.assertIsNone(scene.seat_check(turns, [], [{**details, "id": "N1", "state": "new"}], rules), lines)
        for text, count in (("Please don't forget the child seat.", 1), ("I don't know if you have child seats, but we need two child seats.", 2), ("We don't need three child seats, just two child seats.", 2)):
            self.assertEqual(count, scene.wanted(talk("C: " + text)), text)

    def test_seat_numbers_after_the_name_or_in_a_short_answer(self):
        rules = role(child_seats=2)["rules"]
        for details in ("4 people, child seats: 3", "4 people, child seat x 3", "4 people, child seats (3)"):
            self.assertIn("Only 2 of 2", desk.run_command("BOOK", {"name": "Sato", "phone": "1", "day": "2026-12-26", "time": "18:00", "details": details}, [], rules), details)
        turns = talk("C: We need child seats.", "A: How many child seats do you need?", "C: Two, please.")
        self.assertEqual(2, scene.wanted(turns))
        self.assertIn("asked for 2", scene.seat_problem({"day": "2026-12-26", "time": "18:00", "details": "4 people, 1 child seat"}, turns, [], rules))

    def test_a_change_needs_room_too(self):
        rules = role(child_seats=2)["rules"]
        records = [{"id": "R1", "name": "A", "phone": "1", "day": "2026-12-26", "time": "18:00", "details": "4 people, 2 child seats", "state": "booked"},
                   {"id": "R2", "name": "B", "phone": "2", "day": "2026-12-27", "time": "18:00", "details": "3 people, 1 child seat", "state": "booked"}]
        move = lambda records, rules, **new: desk.run_command("CHANGE", {"id": "R2", **new}, copy.deepcopy(records), rules)
        self.assertIn("Only 0 of 2", move(records, rules, day="2026-12-26"))
        self.assertIn("Nothing is changed", move(records, rules, day="2026-12-26", time="19:00"))
        self.assertIn("DONE", move(records, rules, day="2026-12-26", time="20:00"))
        self.assertIn("DONE", move(records, role(child_seats=1)["rules"], time="18:30"))  # its own seat is not counted against it
        dental = {"day_today": T, "today": "none"}
        self.assertIn("No visits are left today", move(records, dental, day=T, time="16:00"))
        self.assertIn("only visit left today", move(records, {**dental, "today": "one"}, day=T, time="15:00"))
        self.assertIn("DONE", move(records, {**dental, "today": "one"}, day=T, time="16:00"))
        self.assertIn("DONE", move([{**records[1], "day": T}], dental, time="17:00"))  # it already has a visit today


if __name__ == "__main__":
    unittest.main()
