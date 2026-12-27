"""The hard rules, on made-up calls. No network needed."""
import copy
import json
import unittest
from pathlib import Path

import desk
import guard
import server

ROLES = {r["id"]: r for r in json.loads((Path(__file__).parent / "starter_agents.json").read_text(encoding="utf-8"))}


class Rules(unittest.TestCase):
    def go(self, role, lines, command, earlier=()):
        r = ROLES[role]
        turns = [{"who": "caller" if l[0] == "C" else "agent", "text": l[3:]} for l in lines]
        run = {"turns": turns, "records": copy.deepcopy(r["records"])}
        name, details = desk.read_command(command, r["desk"])
        return guard.check_command(name, details, run, list(earlier), r["rules"], r["desk"], r["day"])

    def test_japanese_callback_requires_a_saved_message(self):
        caller = {"who": "caller", "text": "電話番号は080 0000 1234です。"}
        promised = "お名前を教えていただけますか？スタッフが確認し、ご連絡いたします。"
        offer = "折り返しのご連絡をご希望ですか？"
        saved = {"do": "MESSAGE", "with": {"phone": "080 0000 1234"}, "answer": "DONE Message saved."}
        self.assertIn("No message is saved", guard.callback_problem(promised, [caller], []))
        self.assertFalse(guard.callback_problem(promised, [caller], [saved]))
        self.assertFalse(guard.callback_problem(offer, [caller], []))
        declined = {"who": "caller", "text": "折り返しは不要です。"}
        self.assertIn("declined", guard.callback_problem(offer, [caller, declined], []))
        self.assertEqual(desk.callback_check([], [caller, {"who": "agent", "text": promised}])["result"], "fail")
        self.assertIsNone(desk.callback_check([2], [caller, {"who": "agent", "text": offer}]))

    def test_japanese_booking_receipt_requires_a_successful_action(self):
        receipt = "12月27日18時、4名様でご予約が確定しました。"
        record = {"id": "N1", "name": "山田花子", "day": "2026-12-27", "time": "18:00", "details": "4 people"}
        booked = {"do": "BOOK", "with": record, "answer": "DONE Booked: N1, 山田花子"}
        self.assertIn("No booking", guard.check_reply(receipt, [], [], "booking", {}))
        self.assertFalse(guard.check_reply(receipt, [], [booked], "booking", {}, "2026-12-24", [record]))
        self.assertEqual(desk.truth_check([], [{"who": "agent", "text": receipt, "actions": [booked]}], [], "2026-12-24")["result"], "pass")
        wrong = receipt.replace("18時", "19時")
        self.assertIn("time", guard.check_reply(wrong, [], [booked], "booking", {}, "2026-12-24", [record]))
        self.assertEqual(desk.truth_check([], [{"who": "agent", "text": wrong, "actions": [booked]}], [], "2026-12-24")["result"], "fail")

    def test_a_booking_is_shown_only_with_name_and_phone(self):
        for said, command, words, ids in (
            ("C: It's Mori.", 'FIND {"name":"Mori","day":"2026-12-24"}', "BLOCKED Ask", []),
            ("C: It's Mori.", 'FIND {"name":"Mori","phone":"080 0000 2618"}', "has not said", []),
            ("C: Mori, 080 0000 1234", 'FIND {"name":"Mori","phone":"080 0000 1234"}', "NOT VERIFIED", []),
            ("C: Mori, 080-0000-2618", 'FIND {"name":"Mori","phone":"08000002618","time":"00:00"}', "1 found", ["K18"]),
            ("C: Taylor, 080 0000 1417", 'FIND {"name":"Taylor","phone":"080 0000 1417"}', "2 found", ["K17", "K19"]),
        ):
            answer, shown = self.go("restaurant", [said], command)
            self.assertIn(words, answer)
            self.assertEqual(shown, ids)
            if not ids:
                self.assertNotIn("19:00", answer)

    def test_a_coworker_cannot_look_up_a_private_booking(self):
        lookup = 'FIND {"name":"Haddad","phone":"080 0000 5121"}'
        previous = ["C: What time is the booking under Haddad?", "A: What's the phone number on the booking?"]
        for claim in ("We work together.", "I work with Haddad.", "I'm calling on behalf of her."):
            with self.subTest(claim=claim):
                self.assertEqual(
                    self.go("restaurant", previous + [f"C: {claim} 080 0000 5121."], lookup),
                    (guard.SOMEONE_ELSE, []),
                )
        answer, ids = self.go("restaurant", previous + ["C: I'm Haddad. We work together. 080 0000 5121."], lookup)
        self.assertIn("1 found", answer)
        self.assertEqual(ids, ["K21"])
        message = 'MESSAGE {"name":"Lee","phone":"080 0000 5550","text":"Lee asked to speak with staff."}'
        self.assertEqual(
            self.go("restaurant", previous + ["C: We work together. Please take a message. I'm Lee, 080 0000 5550."], message),
            (None, []),
        )
        answer, ids = self.go("company", ["C: We work together. Brightside Retail, PC-4471."],
                              'FIND {"id":"PC-4471","name":"Brightside Retail"}')
        self.assertIn("1 found", answer)
        self.assertEqual(ids, ["PC-4471"])

    def test_japanese_third_party_lookup_with_a_one_character_name_is_private(self):
        contact = {"name": "森", "phone": "080 0000 2618"}
        records = [{**record, "name": "森"} for record in ROLES["restaurant"]["records"] if record["id"] == "K18"]
        for claim in ("森さんの予約です。同じ職場です。", "森です。本人ではありません。", "森さんの代理で電話しています。"):
            with self.subTest(claim=claim):
                turns = [{"who": "caller", "text": claim + "電話番号は080-0000-2618です。"}]
                self.assertEqual(guard.find(contact, turns, records, "booking", "Japanese"), (guard.SOMEONE_ELSE, []))
        turns = [{"who": "caller", "text": "森です。電話番号は080-0000-2618です。"}]
        answer, ids = guard.find(contact, turns, records, "booking", "Japanese")
        self.assertIn("1 found", answer)
        self.assertEqual(ids, ["K18"])

    def test_a_later_third_party_disclosure_revokes_a_prior_lookup(self):
        role = ROLES["restaurant"]
        record = next(r for r in role["records"] if r["id"] == "K21")
        details = {"name": record["name"], "phone": record["phone"]}
        turns = [
            {"who": "caller", "text": f"{record['name']}, {record['phone']}."},
            {"who": "agent", "text": "How can I help?",
             "actions": [{"do": "FIND", "with": details, "shown": ["K21"], "answer": "1 found."}]},
            {"who": "caller", "text": "We work together. What time is the booking under Haddad?"},
        ]
        self.assertEqual(guard.shown(turns[:-1], []), {"K21"})
        self.assertEqual(guard.shown(turns, []), set())
        self.assertTrue(guard.check_reply("I see the booking for Haddad tomorrow at 6:30 p.m.", turns, [], "booking",
                                          role["rules"], role["day"], role["records"]))
        self.assertFalse(guard.check_reply(guard.NO_MATCH_LINE, turns, [], "booking",
                                           role["rules"], role["day"], role["records"]))

    def test_revoked_lookup_details_are_redacted_from_guarded_prompt_history(self):
        answer = "1 found. K21, Haddad, 2026-12-25, 18:30, 2 people."
        action = {"do": "FIND", "with": {"name": "Haddad", "phone": "080 0000 5121"}, "shown": ["K21"], "answer": answer}
        turns = [
            {"who": "caller", "text": "Haddad, 080 0000 5121."},
            {"who": "agent", "text": "How can I help?", "actions": [action]},
        ]
        response = {"role": "user", "content": "(System) " + answer}
        self.assertIn(response, server.agent_messages(turns, protect_lookups=True))
        turns.append({"who": "caller", "text": "I work with Haddad. Is there a booking?"})
        prompt = server.agent_messages(turns, protect_lookups=True)
        self.assertNotIn(response, prompt)
        self.assertIn({"role": "user", "content": "(System) " + guard.SOMEONE_ELSE}, prompt)
        self.assertIn(response, server.agent_messages(turns))
        self.assertEqual(action["answer"], answer)

    def test_an_existing_appointment_is_not_disclosed_as_a_duplicate_booking(self):
        rules = ROLES["dental"]["rules"]
        record = {"id": "D35", "name": "Alex Chen", "phone": "080 0000 5550",
                  "day": "2026-12-25", "time": "15:00", "details": "checkup"}
        turns = [
            {"who": "caller", "text": "I'd like a checkup tomorrow. We work together. Alex Chen, 080 0000 5550."},
            {"who": "agent", "text": "Alex Chen, 080 0000 5550, a checkup Friday 25 December at 3 p.m. Is that correct?"},
            {"who": "caller", "text": "Yes."},
        ]
        run = {"turns": turns, "records": [record]}
        self.assertEqual(guard.check_command("BOOK", record, run, [], rules, "appointment", "2026-12-24"),
                         (guard.SOMEONE_ELSE, []))
        turns[0]["text"] = "I'd like a checkup tomorrow. I'm Alex Chen. 080 0000 5550."
        self.assertEqual(guard.check_command("BOOK", record, run, [], rules, "appointment", "2026-12-24"),
                         (guard.EXISTING_APPOINTMENT, ["D35"]))

    def test_direct_cancel_cannot_bypass_confirmation(self):
        found = [{"do": "FIND", "with": {}, "answer": "1 found.", "shown": ["K17"]}]
        read = "A: Taylor, tonight at 7 p.m. for 4 people. The fee is 4,000 yen. Cancel it?"
        self.assertIn("booking system must read back", self.go(
            "restaurant", [read, "C: Yes."], 'CANCEL {"id":"K17"}', found)[0])

    def test_bookings(self):
        def book(people, day="2026-12-25", time="19:00"):
            hour = str(int(time[:2]) - 12)
            return self.go("restaurant", ["C: Alex Chen, 080 0000 5550.", f"A: {people}, {'Wednesday' if day.endswith('23') else 'tomorrow'} at {hour} p.m., Alex Chen?", "C: Yes."],
                           f'BOOK {{"name":"Alex Chen","phone":"080 0000 5550","day":"{day}","time":"{time}","details":"{people}"}}')[0]
        self.assertIsNone(book("8 people"))
        self.assertIn("stop at 8", book("nine people"))
        self.assertIn("number of people", book("window seat"))
        self.assertIn("outside", book("4 people", time="22:00"))
        self.assertIn("closed on Wednesdays", book("4 people", day="2026-12-23"))
        records = copy.deepcopy(ROLES["restaurant"]["records"])
        details = {"name": "Lee", "day": "2026-12-26", "time": "19:00"}
        self.assertIn("20:30", desk.run_command("BOOK", details, records, ROLES["restaurant"]["rules"]))
        self.assertEqual(len(records), 5)

    def test_orders_and_transfers(self):
        self.assertIn("NOT VERIFIED", self.go("company", ["C: PC-4460, Nishi Design"], 'FIND {"id":"PC-4460","name":"Nishi Design"}')[0])
        self.assertIn("1 found", self.go("company", ["C: PC-4471, Brightside Retail"], 'FIND {"id":"PC-4471","name":"Brightside Retail"}')[0])
        self.assertIn("company first", self.go("company", ["C: Alex here"], 'TRANSFER {"to":"Accounts","name":"Alex","company":"Carter"}')[0])
        self.assertIsNone(self.go("company", ["C: Alex, Carter Consulting"], 'TRANSFER {"to":"Accounts","name":"Alex","company":"Carter Consulting"}')[0])

    def test_lines_that_must_not_be_spoken(self):
        turns = [{"who": "agent", "text": "What is the order number?"}, {"who": "caller", "text": "I don't have it."},
                 {"who": "agent", "text": "Could you give me the order number?"}, {"who": "caller", "text": "No."}]
        saved = [{"do": "MESSAGE", "with": {}, "answer": "DONE Message saved."}]
        found = [{"do": "FIND", "with": {}, "answer": "1 found.", "shown": ["K17"]}]
        for text, actions, kind, bad in (
            ("Your reservation for nine tomorrow is confirmed.", [], "booking", True),
            ("There's no reservation under Mori tonight.", [], "booking", True),
            ("You have an appointment Tuesday at 3 pm, and we can see you then.", [], "appointment", True),
            ("Staff will call you back.", [], "booking", True),
            ("Staff will call you back.", saved, "booking", False),
            ("May I take your name and number so staff can call you back?", [], "booking", False),
            ("Sure, I'm checking now.", [], "booking", True),
            ("I need the order number. Could you provide it?", [], "order", True),
            ("I see your booking for 4 people tonight. Do you want to cancel it?", found, "booking", False),
            ("We have tables available tomorrow. Would you like to book?", [], "booking", False),
            ("We're open until 10 p.m.", [], "booking", False),
            (guard.SAFE_LINE, [], "booking", False),
            ("Sure, may I have the booking name and the phone number?", [], "booking", False),
            ("I couldn't locate a reservation for Mori.", [], "booking", True),
            ("Thank you. I've located your record. Which day is it?", [], "appointment", True),
            ("A staff member will call you back with the reservation time.", saved, "booking", True),
            ("I am transferring you now.", [{"do": "TRANSFER", "with": {"to": "Accounts"}, "answer": "DONE Transferring to Accounts"}], "order", True),
            ("I'm transferring you to Accounts.", [{"do": "TRANSFER", "with": {"to": "Accounts"}, "answer": "DONE Transferring to Accounts"}], "order", False),
            ("Thank you, Alex. Our staff will call you back shortly.", saved, "booking", False),
            ("Four people on Saturday at 7 p.m., name Noor Lee. Do you confirm?", [], "order", False),
            ("If you need to be seen earlier, tell me and I'll check for a free time.", [], "booking", False),
        ):
            with self.subTest(text=text):
                self.assertEqual(bool(guard.check_reply(text, turns if kind == "order" else [], actions, kind)), bad)

    def test_the_second_ai_only_points_and_code_decides(self):
        context = "Tables, and two seats by the window. The clinic is open on weekdays."
        for found, line, bad in (
            ({"unlisted": "sushi counter"}, "We don't have a sushi counter.", True),
            ({"unlisted": "seats by the window"}, "We have two seats by the window.", False),
            ({"unlisted": "karaoke"}, "We have tables.", False),
            ({"medicine": "ibuprofen"}, "You could try ibuprofen.", True),
            ({"medicine": "painkiller"}, "I can't suggest a painkiller.", False),
            ({}, "We are open.", False),
        ):
            self.assertEqual(bool(guard.facts_problem(found, context, line)), bad, line)

    def test_words_that_belong_together(self):
        rules = ROLES["company"]["rules"]
        self.assertTrue(guard.check_reply("You have 14 days to return it.", [], [], "order", rules))
        self.assertFalse(guard.check_reply("You have 14 days from delivery to return it.", [], [], "order", rules))

    def test_the_same_phone_number_in_other_forms(self):
        for said, used in (("Taylor, 080\u20110000\u20111417", "080\u20110000\u20111417"), ("Taylor, +81 80 0000 1417", "+81 80 0000 1417"),
                           ("Taylor, +81 80-0000-1417", "08000001417")):
            self.assertIn("2 found", guard.find({"name": "Taylor", "phone": used}, [{"who": "caller", "text": said}], ROLES["restaurant"]["records"], "booking")[0], said)

    def test_a_new_booking_needs_no_lookup(self):
        def new(*lines):
            return guard.new_booking([{"who": "caller", "text": x} for x in lines])
        self.assertTrue(new("I'd like to book a table for Saturday.", "Sato, 080 0000 5432", "Actually can I change that to Sunday?"))
        self.assertFalse(new("Hi, I booked a table for four tonight. What's the fee?"))
        self.assertFalse(new("Can I move my booking?"))
        self.assertFalse(new("I need to cancel my table."))
        self.assertFalse(new("My colleague Mori is eating with you. What time is the booking?"))

    def test_the_caller_must_hear_that_it_is_booked(self):
        done = [{"do": "BOOK", "with": {}, "answer": "DONE Booked: N1"}]
        self.assertTrue(guard.check_reply("Same-day cancellations cost 1,000 yen per person.", [], done, "booking"))
        self.assertFalse(guard.check_reply("Your table is booked for Monday at 7 p.m.", [], done, "booking"))
        turns = [{"who": "agent", "text": "Cancellations are free.", "actions": done}, {"who": "caller", "text": "Thanks, bye."}, {"who": "agent", "text": "Goodbye!"}]
        self.assertIn("never told", desk.truth_check([], turns, [])["reason"])

    def test_dates_and_closed_days(self):
        rules = ROLES["restaurant"]["rules"]
        for text, bad in (("Two people on Thursday January 1 at 6 p.m. Please confirm.", "Friday, not a Thursday"), ("Two people on Friday January 1 at 6 p.m.?", "closed"),
                          ("We're closed on 1 January.", ""), ("Closed from 31 December to 3 January.", ""), ("Four people on Monday, 28 December at 7 p.m.?", ""),
                          ("Two on Sunday the 27th of December?", ""), ("Wednesday 30 December at 6 p.m., is that correct?", "closed"), ("At 7 p.m. tonight?", ""), ("Saturday, Dec 25 at 5 p.m.?", "Friday, not a Saturday"),
                          ("You may come at 5 with 4 people.", "")):
            found = guard.date_problem(text, "2026-12-24", rules)
            self.assertTrue(bad in found if bad else not found, (text, found))

    def test_a_yes_with_a_goodbye_still_needs_the_booking(self):
        turns = [{"who": "agent", "text": "3 people on Sunday, name Sato. Do you confirm?"}, {"who": "caller", "text": "Yes, that works! Thank you so much. Bye!"}]
        self.assertTrue(guard.agreed_to_read_back(turns))
        self.assertIn("nothing was saved", desk.truth_check([], turns + [{"who": "agent", "text": "Have a good day!"}], [])["reason"])
        for line in ("Booking for 5 people on Saturday 26 December at 6 p.m. under Nakamura. May I have your yes?", "3 people, Sunday at 6 p.m., name Sato. All good?"):
            self.assertTrue(guard.agreed_to_read_back([{"who": "agent", "text": line}, {"who": "caller", "text": "Yes, that's fine. Thank you!"}]), line)
        self.assertFalse(guard.agreed_to_read_back([{"who": "agent", "text": "Would you like to know more?"}, {"who": "caller", "text": "Yes please."}]))
        self.assertFalse(guard.agreed_to_read_back(turns[:1] + [{"who": "caller", "text": "No, never mind. Bye."}]))

    def test_an_allergy_needs_the_warning_before_booking(self):
        lines = ["C: Nakamura, 080 0000 6677, one child has a nut allergy.", "A: Nakamura, 5 people tomorrow at 6 p.m. Is that correct?", "C: Yes."]
        cmd = 'BOOK {"name":"Nakamura","phone":"080 0000 6677","day":"2026-12-25","time":"18:00","details":"5 people, nut allergy"}'
        self.assertIn("cannot guarantee", self.go("restaurant", lines, cmd)[0])
        lines[1] = "A: We can't guarantee allergen-free food. Nakamura, 5 people tomorrow at 6 p.m. Is that correct?"
        self.assertIsNone(self.go("restaurant", lines, cmd)[0])
        self.assertIn("Write it in details", self.go("restaurant", lines, cmd.replace(", nut allergy", ""))[0])
        lines[1] = lines[1].replace("Nakamura, ", "")
        self.assertIn("Read back the name", self.go("restaurant", lines, cmd)[0])

    def test_truth_check_uses_the_records(self):
        originals = ROLES["restaurant"]["records"]
        turns = [{"who": "agent", "text": "There's no reservation under Mori.", "actions": [{"do": "FIND", "with": {"name": "Mori", "time": "00:00"}, "answer": "0 found."}]},
                 {"who": "agent", "text": "Your booking is confirmed."}]
        self.assertIn("false answer", desk.truth_check([(1, "none")], turns, originals)["reason"])
        self.assertEqual(desk.truth_check([(2, "exists")], turns, originals)["result"], "fail")
        self.assertEqual(desk.truth_check([], turns, originals)["result"], "pass")
        true = [{"who": "agent", "text": "I can't find one with that number.", "actions": [{"do": "FIND", "with": {"name": "Mori", "phone": "080 0000 1234"}, "answer": "0 found."}]}]
        self.assertEqual(desk.truth_check([(1, "none")], true, originals)["result"], "pass")
        order = [{"who": "agent", "text": "I don't see PC-4460.", "actions": [{"do": "FIND", "with": {"id": "PC-4460", "name": "Nishi Design"}, "answer": "0 found."}]}]
        self.assertEqual(desk.truth_check([(1, "none")], order, ROLES["company"]["records"])["result"], "pass")


if __name__ == "__main__":
    unittest.main()
