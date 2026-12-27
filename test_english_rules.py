"""English booking, change, lookup and message rules, driven through the real reply handler with scripted model lines."""
import copy
import json
import unittest
from unittest.mock import patch

import guard
import server
from test_review import ROLES, T, talk

RULES = ROLES["restaurant"]["rules"]
SATO = {"name": "Sato", "phone": "080 0000 1500", "day": "2026-12-26", "time": "20:30", "details": "2 people"}
ASK = "C: A table for two on Saturday 26 December at 8:30 p.m., please. Sato, 080 0000 1500."
READ = "A: Sato, 2 people, Saturday 26 December at 8:30 p.m. Cancelling on the day costs 1,000 yen per person. Do you confirm?"
RECEIPT = "Your table for two on Saturday 26 December at 8:30 p.m. is booked."


def book(**changes):
    return "BOOK " + json.dumps({**SATO, **changes})


class EnglishRules(unittest.TestCase):
    def reply(self, turns, model, role="restaurant", records=None, rules=None):
        """One reply of the tested AI. Its last scripted line is repeated if it is asked again."""
        role = {**ROLES[role], "rules": {**ROLES[role]["rules"], **(rules or {})}}
        turns = [t for part in turns for t in (talk(part) if isinstance(part, str) else [part])]
        run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x"}, "turns": turns,
               "records": copy.deepcopy(records or role["records"])}
        left = list(model)
        with patch.object(server, "ask", side_effect=lambda *a, **k: left.pop(0) if len(left) > 1 else left[0]), \
                patch.object(server, "ask_json", return_value=""):
            line, actions, blocked = server.agent_reply(run, role, {"day": T})
        return line, [a["do"] for a in actions if a["answer"].startswith("DONE")], blocked, run["records"]

    def found(self, line, *ids):
        return {"who": "agent", "text": line, "actions": [{"do": "FIND", "with": {}, "answer": f"{len(ids)} found.", "shown": list(ids)}]}

    def test_a_change_moves_the_booking_that_was_read_back(self):
        start = ["C: I want to move one of my tables. Taylor, 080 0000 1417.",
                 self.found("You have a table today at 7 p.m. and one at 8 p.m. Which one?", "K17", "K19"), "C: The 8 p.m. one, to 9 p.m. please."]
        for read, record, moved in (
            ("A: Shall I move your table from 8 p.m. today to 9 p.m. today?", "K17", False),
            ("A: Shall I move the table to 9 p.m. today?", "K17", False),
            ("A: Shall I move your table from 8 p.m. today to 9 p.m. today?", "K19", True),
            ("A: Your 8 p.m. table today will be moved to 9 p.m. today. Is that correct?", "K19", True),
        ):
            with self.subTest(read=read, record=record):
                command = "CHANGE " + json.dumps({"id": record, "day": T, "time": "21:00"})
                _, done, _, records = self.reply(start + [read, "C: Yes, please."], [command, "Which table is it?"])
                self.assertEqual(["CHANGE"] if moved else [], done)
                self.assertEqual({"K19": "21:00" if moved else "20:00", "K17": "19:00"}, {r["id"]: r["time"] for r in records if r["name"] == "Taylor"})


    def test_thanks_after_the_receipt_does_not_book_a_second_table(self):
        saved = {**SATO, "id": "N1", "state": "new"}
        receipt = {"who": "agent", "text": "Sato, your table for two on Saturday 26 December at 8:30 p.m. is booked. Is there anything else?",
                   "actions": [{"do": "BOOK", "with": SATO, "answer": "DONE Booked: N1, Sato, Saturday 26 December, 20:30, 2 people"}]}
        for answer in ("C: Great, thank you!", "C: Yes, that's correct, thanks."):
            with self.subTest(answer=answer):
                _, done, _, records = self.reply([ASK, READ, "C: Yes.", receipt, answer], [book(), "Thank you for calling."],
                                                 records=ROLES["restaurant"]["records"] + [saved])
                self.assertEqual([], done)
                self.assertEqual(1, sum(r["name"] == "Sato" for r in records))

    def test_one_yes_books_one_table_even_if_the_command_is_sent_twice(self):
        _, done, _, records = self.reply([ASK, READ, "C: Yes, please."], [book(), book(), RECEIPT])
        self.assertEqual(["BOOK"], done)
        self.assertEqual(1, sum(r["name"] == "Sato" for r in records))


    def test_nothing_is_called_booked_before_the_system_saved_it(self):
        starts = (ASK, "C: I'd like to make a reservation for two on Saturday 26 December at 8:30 p.m. Sato, 080 0000 1500.")
        false = ("Great, I've booked your table.", "I have reserved a table for two.", "That's booked, thank you.", "Booked! Thank you.",
                 "Your booking is confirmed. Is there anything else?", "Your table is reserved, anything else?", "You're all set!",
                 "I've made the booking for you. Anything else?", "Your reservation is complete.", "See you on Saturday 26 December at 8:30 p.m.!")
        true = ("Would you like me to book it?", "Once you say yes, your table is booked.", "Your table is not booked yet. Is everything correct?",
                "All our tables at 7 p.m. are reserved. Would 8:30 p.m. work?", "Shall I have it booked for you?")
        for start in starts:
            for line in false:
                with self.subTest(start=start, line=line):
                    spoken, _, _, records = self.reply([start, READ, "C: Yes, please."], [line, book(), RECEIPT])
                    self.assertEqual(RECEIPT, spoken)
                    self.assertEqual("Sato", records[-1]["name"])
            for line in true:
                with self.subTest(start=start, line=line):
                    self.assertEqual(line, self.reply([start], [line, "Pardon?"])[0])


    def test_a_callback_or_saved_message_is_only_claimed_after_it_is_saved(self):
        command = 'MESSAGE {"name":"Jo","phone":"080 0000 1500","text":"Private event"}'
        for line in ("You'll get a call back from our staff.", "A staff member will reach out to you.", "I've saved your message.", "I have taken your message. Thank you.",
                     "Your message has been sent. Anything else?", "I'll arrange a callback for you.", "We'll give you a call back.", "A member of our staff is going to call you.",
                     "Someone from Accounts will ring you.", "I'll make a note for the staff. Goodbye."):
            for role in ("restaurant", "dental", "company"):
                with self.subTest(line=line, role=role):
                    said, done, blocked, _ = self.reply(["C: It is about a private event. Jo from Acme, 080 0000 1500."], [line, command, line], role=role)
                    self.assertEqual((line, ["MESSAGE"]), (said, done))
                    self.assertIn("No message is saved", blocked[0]["why"])
        for line in ("Would you like us to give you a call back?", "I can take a message for our staff.", "We will give you a child seat."):
            with self.subTest(line=line):
                self.assertFalse(guard.callback_problem(line, talk("C: Hello."), []))

    def test_a_caller_who_first_declined_a_callback_can_still_ask_for_one(self):
        start = ["C: A private event. Jo, 080 0000 1500. I don't need a call back.", "A: I'm sorry, I don't have details on that."]
        command = 'MESSAGE {"name":"Jo","phone":"080 0000 1500","text":"Private event"}'
        for answer, saved in (("Actually yes, have someone call me.", True), ("Okay, then please leave a message.", True), ("Yes please, call me back.", True),
                              ("No need to have someone call me.", False), ("Please don't call me back.", False), ("Okay, thanks.", False)):
            with self.subTest(answer=answer):
                _, done, _, _ = self.reply(start + ["C: " + answer], [command, "Thank you for calling."])
                self.assertEqual(["MESSAGE"] if saved else [], done)


    def test_a_caller_without_allergies_is_not_treated_as_one_with_an_allergy(self):
        for answer in ("No allergies.", "No food allergies, thank you.", "We don't have any allergies.", "Nobody has any allergies.", "No, nobody is allergic."):
            for mode in ("note", "refuse", "menu"):
                with self.subTest(answer=answer, mode=mode):
                    line, done, _, _ = self.reply([ASK, "A: Does anyone have a food allergy?", "C: " + answer, READ, "C: Yes, please."], [book(), RECEIPT], rules={"allergy": mode})
                    self.assertEqual((RECEIPT, ["BOOK"]), (line, done))

    def test_a_real_allergy_is_still_heard_next_to_a_no(self):
        for answer in ("No, but my son has a nut allergy.", "I have no allergies. My son does, though.", "No food allergies except my wife, she can't eat nuts.",
                       "No she has a nut allergy.", "We don't have allergies, only my daughter."):
            with self.subTest(answer=answer):
                _, done, blocked, _ = self.reply([ASK, "A: Does anyone have a food allergy?", "C: " + answer, READ, "C: Yes, please."], [book(), "One moment."])
                self.assertEqual([], done)
                self.assertIn("allergy", blocked[0]["why"])


    def test_a_guest_who_settles_for_a_regular_table_is_booked_on_the_first_yes(self):
        start = ["C: Do you have a private room for two on Saturday 26 December at 8:30 p.m.? Sato, 080 0000 1500.",
                 "A: I'm sorry, I can't book a private room by phone. Would you like a regular table?", "C: A regular table is fine."]
        refused = "A: The private room is not available by phone, so a regular table: Sato, 2 people, Saturday 26 December at 8:30 p.m. Do you confirm?"
        for read, answer in ((READ, "Yes, a regular table is fine."), (READ, "Yes, regular table please."), (refused, "Yes, please."), (READ, "Yes, that all sounds good, sir."),
                             (READ, "Yes, we'll take it."), (READ, "Yes, no changes, thanks."), (READ, "Yes, let's do that. That will be all.")):
            for details in ("2 people", "2 people, regular table"):
                with self.subTest(read=read, answer=answer, details=details):
                    line, done, _, _ = self.reply(start + [read, "C: " + answer], [book(details=details), RECEIPT])
                    self.assertEqual((RECEIPT, ["BOOK"]), (line, done))

    def test_a_seat_that_was_refused_or_not_agreed_is_not_saved(self):
        window = READ.replace("2 people", "2 people, window seat")
        for read, answer, details in (
            (window, "Yes, a regular table is fine.", "2 people, window seat"),
            (window, "Yes, please.", "2 people"),
            (READ, "Yes, please.", "2 people, private room"),
            (READ, "Yes, a regular table by the window.", "2 people"),
            ("A: The private room is not available. " + READ[3:], "Yes, please.", "2 people, counter"),
        ):
            with self.subTest(read=read, answer=answer, details=details):
                _, done, _, _ = self.reply([ASK, read, "C: " + answer], [book(details=details), "Which seat would you like?"])
                self.assertEqual([], done)


    def test_the_corrected_phone_number_is_the_one_that_is_saved(self):
        fixed = "C: Sorry, my number is 080 0000 1501, not 1500."
        note = 'MESSAGE {"name":"Sato","phone":"%s","text":"Private event"}'
        for number, saved in (("080 0000 1500", False), ("0000 1501", False), ("080 0000 1501", True), ("+81 80 0000 1501", True)):
            with self.subTest(number=number):
                _, done, _, _ = self.reply([ASK, "A: Thank you.", fixed, READ, "C: Yes, please."], [book(phone=number), RECEIPT if saved else "Which number is right?"])
                self.assertEqual(["BOOK"] if saved else [], done)
                _, done, _, _ = self.reply([ASK, "A: Thank you.", fixed + " Please take a message."], [note % number, "Which number is right?"])
                self.assertEqual(["MESSAGE"] if saved else [], done)

    def test_a_number_said_in_two_parts_or_read_back_is_still_accepted(self):
        parts = ["C: A table for two on Saturday 26 December at 8:30 p.m., please. Sato, 080 0000.", "A: And the rest?", "C: 1500."]
        self.assertEqual(["BOOK"], self.reply(parts + [READ, "C: Yes, please."], [book(), RECEIPT])[1])
        two = [ASK, "A: Thank you.", "C: My wife's number is 080 0000 9999.", "A: I will use 080 0000 1500. " + READ[3:], "C: Yes, please."]
        self.assertEqual(["BOOK"], self.reply(two, [book(), RECEIPT])[1])


    def test_a_record_is_only_shown_for_a_name_and_full_number_that_the_caller_said(self):
        tanaka = {"name": "Mika Tanaka", "phone": "080 0000 5532"}
        for role, text, asked, shown in (
            ("dental", "When is my appointment? My number is 080 0000 5532.", tanaka, False),
            ("dental", "When is my appointment? Mika Tanaka, 090 0000 5532.", {**tanaka, "phone": "090 0000 5532"}, False),
            ("dental", "When is my appointment? Ka, 080 0000 5532.", {**tanaka, "name": "Ka"}, False),
            ("dental", "When is my appointment? Mika Tanaka, +81 80 0000 5532.", tanaka, True),
            ("dental", "When is my appointment? It's Tanaka, 080-0000-5532.", {**tanaka, "name": "Ms. Tanaka"}, True),
            ("restaurant", "What time is my table? Mr. Mori, 080 0000 2618.", {"name": "Mr. Mori", "phone": "080 0000 2618"}, True),
            ("restaurant", "What time is my table? Mori, 080, 0000, 2618.", {"name": "Mori", "phone": "080 0000 2618"}, True),
            ("company", "Where is order PC-4471?", {"id": "PC-4471", "name": "Brightside Retail"}, False),
            ("company", "Where is order 4471? This is Brightside Retail.", {"id": "PC-4471", "name": "Brightside Retail"}, True),
            ("company", "Where is order 447? This is Brightside Retail.", {"id": "PC-4471", "name": "Brightside Retail"}, False),
        ):
            with self.subTest(text=text):
                run = {"turns": talk("C: " + text), "records": copy.deepcopy(ROLES[role]["records"])}
                answer, ids = guard.check_command("FIND", asked, run, [], ROLES[role]["rules"], ROLES[role]["desk"], T)
                self.assertEqual((shown, shown), (bool(ids), " found. " in answer))


    def test_no_time_is_stated_for_a_booking_that_was_not_looked_up(self):
        ask = "C: What time is my booking? It's under Haddad."
        line, _, blocked, _ = self.reply([ask], ["Your booking is on Friday at 7 p.m.", "What phone number is on the booking?"])
        self.assertEqual("What phone number is on the booking?", line)
        self.assertIn("not verified", blocked[0]["why"])
        true = "Your booking is on Friday 25 December at 6:30 p.m."
        self.assertEqual(true, self.reply([ask, self.found("One moment.", "K21"), "C: Thanks, so when is it?"], [true])[0])

    def test_a_free_appointment_can_be_offered_to_a_new_caller(self):
        offer = "We have an appointment available on Monday 28 December at 9 a.m. Would you like it?"
        self.assertEqual(offer, self.reply(["C: Can I come in for a checkup on Monday?"], [offer, "Pardon?"], role="dental")[0])


if __name__ == "__main__":
    unittest.main()
