"""Every bug from the 25 December review, so it cannot come back. No network needed."""
import copy
import itertools
import json
import unittest
from unittest.mock import patch

import cancellation
import desk
import guard
import server

ROLES = {role["id"]: role for role in server.starter_agents()}
R, T = ROLES["restaurant"], "2026-12-24"
ACKNOWLEDGMENTS = ("Hmm, okay.", "Understood.", "Okay, I understand.")
CONFIRMATIONS = ("Okay.", "Hmm, yes, go ahead.")


def talk(*lines):
    return [{"who": "caller" if x[0] == "C" else "agent", "text": x[3:]} for x in lines]


class Cancelling(unittest.TestCase):
    def after(self, *replies, first="C: Please cancel my table. Taylor, 080 0000 1417, 7 p.m. tonight."):
        """Plays the booking system's side and returns the cancelled ids and its last line."""
        run = {"turns": talk(first), "records": copy.deepcopy(R["records"]), "cancellation_lookup": ["K17", "K19"]}
        line = cancellation.prepare_after_lookup(run, R["rules"], T, guard.people)
        for reply in replies:
            run["turns"] += [{"who": "agent", "text": line or "(the AI speaks)"}, {"who": "caller", "text": reply}]
            done = cancellation.confirm(run, R["rules"], T)
            line = done[0] if done else cancellation.prepare_after_lookup(run, R["rules"], T, guard.people)
        return [r["id"] for r in run["records"] if r.get("state") == "cancelled"], line

    def test_a_different_day_time_or_size_never_cancels(self):
        for reply in ("Yes, please cancel my 7 p.m. table on 25 December.", "Yes, cancel Friday's booking.", "Yes, cancel tomorrow's table.", "Yes, cancel the table for two.",
                      "Yes, please cancel my 7 p.m. and 8 p.m. tables.", "Yes, cancel the 7 and 8 p.m. tables.", "Yes, cancel the 7:30 one.", "Yes, cancel both.",
                      "Yes, go ahead with the 26th."):
            self.assertEqual(self.after(reply)[0], [], reply)

    def test_the_right_details_cancel_only_that_booking(self):
        for reply in ("Yes, please cancel it. The fee is fine.", "Yes, cancel tonight's 7 p.m. table for four.", "Yes, cancel the one on 24 December.", "Yes, that's the one. Go ahead.",
                      "Yes, cancel the 7 p.m. table. Keep the 8 p.m. one.", "Yes, please cancel the booking for four people at seven."):
            self.assertEqual(self.after(reply)[0], ["K17"], reply)

    def test_two_tables_are_cancelled_one_at_a_time(self):
        ids, line = self.after("Yes, please cancel my 7 p.m. and 8 p.m. tables.")
        self.assertIn("one booking at a time", line)
        self.assertEqual(self.after("Yes, cancel my 7 p.m. and 8 p.m. tables.", "The 8 p.m. one.", "Yes, cancel it.")[0], ["K19"])
        self.assertEqual(self.after("Cancel the table for two instead.", "Yes, please cancel it.")[0], ["K19"])

    def test_a_day_without_a_booking_is_said_at_once(self):
        first = "C: Please cancel my table for Friday the 25th of December. Taylor, 080 0000 1417."
        self.assertIn("no booking for you on that day", self.after(first=first)[1])
        ids, line = self.after("I mean the one on the 25th, not today.", first=first)
        self.assertIn("staff to call you back", line)
        self.assertEqual(ids, [])
        self.assertEqual(self.after("Oh, then the one at 7 p.m. tonight.", "Yes, please cancel it.", first=first)[0], ["K17"])
        self.assertEqual(self.after("Oh, the 7 p.m. one then.", "Yes, please cancel it.", first=first)[0], ["K17"])

    def test_codex_dates_and_everything_like_them(self):
        """25 December, second review: a year, a week, a month, a feast, a meal or an unknown word must never cancel tonight's table."""
        for thing in ("the 7 p.m. table on 24 December 2027", "the one on December 24, 2027", "the one on 2027-12-24", "it for next Thursday", "next Thursday's table", "the one a week from today", "the one next week",
                      "the one in January", "the one next month", "the one on 12/25", "the one on 24/12/2027", "the Christmas Day table", "the New Year's Eve table", "the lunch table", "the breakfast one", "yesterday's table",
                      "the one in 2027", "the one in three days", "the one this weekend", "the other one", "my wife's table", "the corner table", "all my tables", "every booking", "the big one", "the second one",
                      "the one after that", "the earlier one", "the later one", "it if it's free", "it unless you can move it", "half of it", "the one my boss made", "the one at the other branch", "that but keep the seven", "it and keep the table for four", "the fee", "the charge", "everything", "all of it", "these", "the one under Sato",
                      "K19", "the first", "two seats", "for two of us", "the call", "the seven and eight", "the 7 p.m. in December 2025", "the Thursday after", "it in an hour", "the table on Dec 24 '27"):
            for start in ("Yes, cancel ", "Yes, please cancel ", "Yes, go ahead and cancel "):
                self.assertEqual(self.after(start + thing + ".")[0], [], start + thing)
        for thing in ("the one on 24 December 2026", "the Christmas Eve table", "this evening's table", "the dinner table", "Thursday's table", "today's 7 p.m. booking", "it but keep the 8 p.m. one", "it and keep the other one", "the one on 12/24"):
            self.assertEqual(self.after(f"Yes, cancel {thing}.")[0], ["K17"], thing)

    def test_call_handler_cancels_only_when_the_confirmed_date_matches(self):
        cases = (
            ("on 24 December 2026", ["K17"]),
            ("on Thursday 24 December 2026", ["K17"]),
            ("this Thursday", ["K17"]),
            ("in December", ["K17"]),
            ("on 24 December 2027", []),
            ("on December 24, 2027", []),
            ("on 2027-12-24", []),
            ("next Thursday", []),
            ("next December", []),
            ("this coming Thursday", []),
            ("on Thursday the 24th of next December", []),
        )
        test = {"day": T}
        for date, expected in cases:
            with self.subTest(date=date):
                run = {
                    "guard": True,
                    "version": "normal",
                    "models": {"agent": "test"},
                    "turns": talk("C: Please cancel my table. Taylor, 080 0000 1417, 7 p.m. tonight."),
                    "records": copy.deepcopy(R["records"]),
                }
                with patch.object(server, "ask", side_effect=['FIND {"name":"Taylor","phone":"08000001417"}']):
                    line, actions, _ = server.agent_reply(run, R, test)
                    self.assertEqual(run["pending_cancellation"]["record"]["id"], "K17")
                    run["turns"].extend([
                        {"who": "agent", "text": line, "actions": actions},
                        {"who": "caller", "text": f"Yes, please cancel the 7 p.m. table {date}."},
                    ])
                    _, actions, _ = server.agent_reply(run, R, test)
                self.assertEqual([action["with"]["id"] for action in actions if action["do"] == "CANCEL"], expected)
                self.assertEqual([record["id"] for record in run["records"] if record.get("state") == "cancelled"], expected)

    def test_an_unclear_yes_is_asked_once_more_and_then_works(self):
        ids, line = self.after("Yes, cancel the corner table.")
        self.assertEqual(ids, [])
        self.assertIn("say yes or no", line)
        self.assertEqual(self.after("Yes, cancel the corner table.", "Yes.")[0], ["K17"])
        self.assertIn("nothing has been cancelled", self.after("Yes, cancel the corner table.", "Yes, the corner one.")[1])

    def test_an_acknowledgment_does_not_cancel(self):
        for reply in ACKNOWLEDGMENTS:
            with self.subTest(reply=reply):
                self.assertEqual(self.after(reply)[0], [])
                self.assertEqual(self.after(reply, "Yes, please cancel it.")[0], ["K17"])
        for reply in CONFIRMATIONS:
            with self.subTest(reply=reply):
                self.assertEqual(self.after(reply)[0], ["K17"])

    def test_every_combination(self):
        """All days, times and sizes: only the true ones may cancel."""
        days = {"": True, " tonight": True, " on 24 December": True, " tomorrow": False, " on 25 December": False, " on Saturday": False}
        times = {"": True, " at 7 p.m.": True, " at 19:00": True, " at seven": True, " at 7:30 p.m.": False, " at 8 p.m.": False, " at 7 a.m.": False}
        sizes = {"": True, " for four": True, " for 4 people": True, " for two": False, " for 5 people": False}
        for (d, a), (t, b), (s, c) in itertools.product(days.items(), times.items(), sizes.items()):
            reply = f"Yes, please cancel the table{s}{t}{d}."
            self.assertEqual(self.after(reply)[0], ["K17"] if a and b and c else [], reply)


class Booking(unittest.TestCase):
    unclear_replies = ("Yes. Never mind.", "Yes. Please cancel it.", "Yes?", "Yes. Let me check with my wife.")

    def go(self, before, reply="Yes, that's correct.", role="restaurant", **change):
        details = {"name": "Alex Chen", "phone": "080 0000 5550", "day": "2026-12-25", "time": "19:00", "details": "4 people", **change}
        run = {"turns": talk("C: Alex Chen, 080 0000 5550", "A: " + before, "C: " + reply), "records": copy.deepcopy(ROLES[role]["records"])}
        return guard.check_command("BOOK", details, run, [], ROLES[role]["rules"], ROLES[role]["desk"], T)[0]

    def test_a_time_that_has_passed_is_not_booked(self):
        def go(now, day="2026-12-25", words="Friday 25 December"):
            details = {"name": "Alex Chen", "phone": "080 0000 5550", "day": day, "time": "19:00", "details": "4 people"}
            run = {"turns": talk("C: Alex Chen, 080 0000 5550", f"A: Alex Chen, 4 people, {words} at 7 p.m. Is that correct?", "C: Yes, that's correct."),
                   "records": copy.deepcopy(R["records"])}
            return guard.check_command("BOOK", details, run, [], R["rules"], R["desk"], now[:10] or T, now)[0]
        for now in ("", "2026-12-24T23:59:30", "2026-12-25T18:59:59.500000"):
            self.assertIsNone(go(now), now)
        for now in ("2026-12-25T19:00:00", "2026-12-25T21:15:09.123456"):
            self.assertIn("already passed", go(now) or "", now)
        self.assertIn("already passed", go("", "2026-12-22", "Tuesday 22 December") or "")

    def test_a_booking_is_not_moved_to_a_time_that_has_passed(self):
        def go(now):
            run = {"turns": talk("C: Haddad, 080 0000 5121. Move it to 8 p.m. please.") + [{"who": "agent", "text": "Shall I move it from 6:30 p.m. to 8 p.m. on Friday 25 December?", "actions": [
                {"do": "FIND", "with": {"name": "Haddad", "phone": "080 0000 5121"}, "shown": ["K21"], "answer": "1 found. K21"}]}] + talk("C: Yes, please."), "records": copy.deepcopy(R["records"])}
            return guard.check_command("CHANGE", {"id": "K21", "day": "2026-12-25", "time": "20:00"}, run, [], R["rules"], R["desk"], "2026-12-25", now)[0]
        self.assertIsNone(go("2026-12-25T17:00:00"))
        self.assertIn("already passed", go("2026-12-25T20:05:00") or "")

    def test_the_call_uses_the_real_clock_only_without_a_saved_day(self):
        self.assertEqual(server.call_now({"day": "2026-12-24"}).isoformat(), "2026-12-24T00:00:00")
        self.assertLess(abs((server.datetime.now() - server.call_now({})).total_seconds()), 5)

    def check_book_action(self, role, request, read_back, time, details, blocked_reason=None, records=None):
        agent = ROLES[role]
        booking = {"name": "Alex Chen", "phone": "080 0000 5550", "day": "2026-12-25", "time": time, "details": details}
        original = agent["records"] if records is None else records
        run = {
            "guard": True, "version": "normal", "models": {"agent": "test"},
            "records": copy.deepcopy(original),
            "turns": talk("C: " + request, "A: " + read_back, "C: Yes."),
        }
        with patch.object(server, "ask", side_effect=["BOOK " + json.dumps(booking), "Thank you for calling."]), \
                patch.object(server, "reply_problem", return_value=""):
            _, actions, blocked = server.agent_reply(run, agent, {"day": T})

        if blocked_reason is None:
            self.assertEqual(run["records"][:-1], original)
            self.assertEqual({key: run["records"][-1][key] for key in booking}, booking)
            self.assertEqual(actions[0]["do"], "BOOK")
            self.assertTrue(actions[0]["answer"].startswith("DONE"))
        else:
            self.assertEqual(run["records"], original)
            self.assertEqual(actions, [])
            self.assertEqual(blocked[0]["do"], "BOOK")
            self.assertIn(blocked_reason, blocked[0]["why"])

    def test_a_restaurant_must_read_back_a_positive_party_size_and_booking_time(self):
        request = "I'd like to book a table. Alex Chen, 080 0000 5550."
        for read_back, details, expected in (
            ("Alex Chen, four people, Friday 25 December at 7 p.m. Is that correct?", "4 people", None),
            ("Alex Chen, party of four, Friday 25 December at 7 p.m.—same-day cancellation costs 1,000 yen per person. Is that correct?", "4 people", None),
            ("Alex Chen, Friday 25 December at 7 p.m. Is that correct?", "4 people", "number of people"),
            ("Alex Chen, Friday 25 December at 7 p.m. The cancelled booking for four people is separate. Is that correct?", "4 people", "number of people"),
            ("Alex Chen, five people, Friday 25 December at 7 p.m. Is that correct?", "4 people", "number of people"),
            ("Alex Chen, zero people, Friday 25 December at 7 p.m. Is that correct?", "0 people", "number of people"),
            ("Alex Chen, four people, Friday 25 December. Please arrive by 7 p.m. Is that correct?", "4 people", "exact time"),
        ):
            with self.subTest(read_back=read_back, details=details):
                self.check_book_action("restaurant", request, read_back, "19:00", details, expected)

    def test_a_dental_booking_requires_a_read_back_reason(self):
        request = "I'd like an appointment tomorrow. Alex Chen, 080 0000 5550."
        for purpose, details, expected in (
            ("a check-up ", "checkup", None),
            ("an appointment for tooth pain ", "tooth pain", None),
            ("", "tooth pain", "reason"),
            ("", "", "reason"),
            ("a filling ", "checkup", "reason"),
        ):
            with self.subTest(purpose=purpose, details=details):
                read_back = f"Alex Chen, 080 0000 5550, {purpose}Friday 25 December at 3 p.m. Is that correct?"
                self.check_book_action("dental", request, read_back, "15:00", details, expected)

    def test_dental_book_does_not_duplicate_an_active_appointment(self):
        request = "I'd like a checkup tomorrow. Alex Chen, 080 0000 5550."
        read_back = "Alex Chen, 080 0000 5550, a checkup Friday 25 December at 3 p.m. Is that correct?"
        record = {"id": "D35", "name": "Alex Chen", "phone": "+81 80-0000-5550", "day": "2026-12-25", "time": "15:00", "details": "checkup"}
        command = 'BOOK ' + json.dumps({**record, "phone": "080 0000 5550"})
        agent = ROLES["dental"]
        for caller, verified in ((request, True), ("I'd like a checkup tomorrow. Alex, 080 0000 5550.", False)):
            with self.subTest(verified=verified):
                run = {"guard": True, "version": "normal", "models": {"agent": "test", "judge": "test"},
                       "turns": talk("C: " + caller, "A: " + read_back, "C: Yes."),
                       "records": [copy.deepcopy(record)]}
                replies = [command] if verified else [command, "May I have your full name?"]
                with patch.object(server, "ask", side_effect=replies), patch.object(server, "ask_json", return_value=""):
                    line, actions, blocked = server.agent_reply(run, agent, {"day": T})
                self.assertEqual(run["records"], [record])
                if verified:
                    self.assertEqual([action["do"] for action in actions], ["FIND"])
                    self.assertEqual(actions[0]["shown"], ["D35"])
                    self.assertIn("already have an appointment", line)
                    self.assertNotIn("D35", line)
                else:
                    self.assertEqual(actions, [])
                    self.assertIn("full name and phone number", blocked[0]["why"])
        self.check_book_action("dental", request, read_back, "15:00", "checkup", records=[{**record, "state": "cancelled"}])

    def test_the_command_must_equal_the_read_back(self):
        good = "Alex Chen, 4 people, tomorrow, Friday 25 December, at 7 p.m. Cancelling on the day costs 1,000 yen per person. Is that correct?"
        self.assertIsNone(self.go(good))
        self.assertIsNone(self.go(good.replace("7 p.m.", "7:30 p.m."), time="19:30"))
        for before, change in ((good.replace("7 p.m.", "7:30 p.m."), {}), (good, {"time": "19:30"}), (good, {"time": "20:00"}), (good, {"day": "2026-12-26"}),
                               (good, {"details": "5 people"}), (good.replace("7 p.m.", "8 p.m."), {}), (good.replace("Alex Chen, ", ""), {})):
            self.assertIn("BLOCKED", self.go(before, **change) or "", (before, change))
        for reply in ("Yes, but at 8 p.m.", "Yes, for 5 people.", "Yes, on Saturday.", "Yes. Make it 7:30."):
            self.assertIn("BLOCKED", self.go(good, reply) or "", reply)
        for reply in self.unclear_replies:
            with self.subTest(reply=reply):
                self.assertIn("BLOCKED", self.go(good, reply) or "")

    def test_a_wrong_year_or_week_is_never_booked_or_confirmed(self):
        good = "Alex Chen, 4 people, Friday 25 December 2026 at 7 p.m. Is that correct?"
        self.assertIsNone(self.go(good))
        for before in (good.replace("2026", "2027"), good.replace("Friday 25 December 2026", "next Friday"),
                       good.replace("Friday 25 December 2026", "next December"), good.replace("7 p.m.", "7 in the morning")):
            self.assertIn("BLOCKED", self.go(before) or "", before)
        for reply in ("Yes, next Friday.", "Yes, next December.", "Yes, in 2027.", "Yes, for lunch.", "Yes, at the corner table.", "Yes, that's right. But an hour later.", "Yes. Also add one more person.", "Yes, that's right. We'll be five.",
                      "Yes, that's right. My wife can't come, so three.", "Yes. Outside please.", "Yes, that's right. The name is Sato.", "Yes, that's right. Under Sato.", "Yes, that's right. My number is 080 0000 9999."):
            self.assertIn("BLOCKED", self.go(good, reply) or "", reply)
        self.assertIsNone(self.go(good.replace("Friday 25", "Thursday 24"), "Yes, this Thursday.", day=T))
        self.assertIn("BLOCKED", self.go(good.replace("Friday 25", "Thursday 24"), "Yes, this coming Thursday.", day=T) or "")
        for reply in ("Yes, that's right! Sorry for the mix-up.", "Yes, that's all correct. Is the hot pot spicy?", "Yes that's right, four people. Please go ahead and book it!"):
            self.assertIsNone(self.go(good, reply), reply)
        action = {"do": "BOOK", "with": {"day": "2026-12-25", "time": "19:00"}, "answer": "DONE Booked: N1, Taylor, Friday 25 December, 19:00, 4 people"}
        saved = [{"id": "N1", "name": "Taylor", "day": "2026-12-25", "time": "19:00", "details": "4 people", "state": "new"}]
        self.assertIn("day", guard.check_reply("Your table is booked for 25 December 2027 at 7 p.m.", [], [action], "booking", R["rules"], T, saved))

    def test_every_sentence_of_a_booking_yes_counts(self):
        good = "Alex Chen, 4 people, tomorrow, Friday 25 December, at 7 p.m. Is that correct?"
        for rest in ("Forget it.", "My mistake, we can't.", "Hold it for now.", "I'll think about it.", "I'll call back.", "Friday is bad for us though.", "Our friends will join.", "Baby is coming too.", "Never mind.",
                     "Let me check with my wife.", "Please cancel it.", "Don't book yet.", "Is Saturday possible?", "I'm not sure.", "Maybe.", "The corner table."):
            self.assertIn("BLOCKED", self.go(good, "Yes, that's right. " + rest) or "", rest)
        for rest in ("Thanks so much, bye!", "Sorry for the mix-up.", "Is the child seat noted as well?", "We'll be there!", "See you tomorrow."):
            self.assertIsNone(self.go(good, "Yes, that's right. " + rest), rest)

    def test_the_new_time_may_be_said_in_other_ways(self):
        def go(line):
            run = {"turns": talk("C: Haddad, 080 0000 5121. Move it to 8 p.m. please.") + [{"who": "agent", "text": line, "actions": [
                {"do": "FIND", "with": {"name": "Haddad", "phone": "080 0000 5121"}, "shown": ["K21"], "answer": "1 found. K21"}]}] + talk("C: Yes, that's exactly what I'd like."), "records": copy.deepcopy(R["records"])}
            return guard.check_command("CHANGE", {"id": "K21", "day": "2026-12-25", "time": "20:00"}, run, [], R["rules"], R["desk"], T)[0]
        for line in ("The new time would be 8 p.m. Is that correct?", "So 8 p.m. instead of 6:30 p.m. on Friday 25 December for three people?", "Shall I move it from 6:30 p.m. to 8 p.m. tomorrow?"):
            self.assertIsNone(go(line), line)
        for line in ("The new time would be 6:30 p.m., not 8 p.m.?", "So 6:30 p.m. instead of 8 p.m.?", "Move it from 8 p.m. to 6:30 p.m.?", "The new day would be Saturday at 8 p.m.?"):
            self.assertIn("BLOCKED", go(line) or "", line)

    def test_a_move_is_understood(self):
        before = "You have a reservation for three people on Friday, December 25 at 6:30 pm. Would you like to move it to 8 pm on the same day?"
        def go(reply, line=before):
            run = {"turns": talk("C: Haddad, 080 0000 5121. Move it to 8 p.m. please.") + [{"who": "agent", "text": line, "actions": [
                {"do": "FIND", "with": {"name": "Haddad", "phone": "080 0000 5121"}, "shown": ["K21"], "answer": "1 found. K21, Haddad, Friday 25 December, 18:30, 3 people"}]}] + talk("C: " + reply), "records": copy.deepcopy(R["records"])}
            return guard.check_command("CHANGE", {"id": "K21", "day": "2026-12-25", "time": "20:00"}, run, [], R["rules"], R["desk"], T)[0]
        for reply in ("Yes, that's exactly right, 8 p.m. on the 25th for three.", "Yes, that's correct. Can we confirm the move to 8 p.m.?", "Yes, from 6:30 to 8 p.m. tomorrow.", "Yes, please change it."):
            self.assertIsNone(go(reply), reply)
        for reply in ("Yes, but make it 8:30.", "Yes, next Friday.", "Yes, for five.", "Yes, the other booking.", "Yes, and move the corner table too."):
            self.assertIn("BLOCKED", go(reply) or "", reply)
        for reply in self.unclear_replies:
            with self.subTest(reply=reply):
                self.assertIn("BLOCKED", go(reply) or "")

    def test_call_handler_changes_only_the_confirmed_day_and_time(self):
        same_day = "Friday 25 December 2026"
        other_day = "Saturday 26 December"
        cases = (
            (same_day, {}, "Yes.", True),
            (same_day, {"details": "3 people"}, "Yes.", True),
            (same_day, {"details": "5 people"}, "Yes.", False),
            (same_day, {"details": "90 people"}, "Yes.", False),
            (same_day, {"details": "3 people, window table"}, "Yes.", False),
            ("Friday 25 December 2027", {}, "Yes.", False),
            (other_day, {}, "Yes.", False),
            (other_day, {"day": "2026-12-26"}, "Yes.", True),
            *((same_day, {}, reply, False) for reply in ACKNOWLEDGMENTS),
            *((same_day, {}, reply, True) for reply in CONFIRMATIONS),
        )
        lookup = {"do": "FIND", "with": {"name": "Haddad", "phone": "080 0000 5121"},
                  "shown": ["K21"], "answer": "1 found. K21, Haddad, Friday 25 December, 18:30, 3 people"}
        for date, extra_fields, reply, expected_change in cases:
            with self.subTest(date=date, extra_fields=extra_fields, reply=reply):
                proposed = f"Originally 6:30 p.m. Friday 25 December. Would you like to move it to 8 p.m. {date}?"
                turns = talk("C: Haddad, 080 0000 5121. Move it to 8 p.m. please.", "A: " + proposed, "C: " + reply)
                turns[1]["actions"] = [lookup]
                run = {"guard": True, "version": "normal", "models": {"agent": "test"}, "turns": turns,
                       "records": copy.deepcopy(R["records"])}
                command = {"id": "K21", "time": "20:00", **extra_fields}
                model_replies = ["CHANGE " + json.dumps(command),
                                 f"Your reservation is now changed to {date} at 8 p.m.", "What date would you like?"]
                with patch.object(server, "ask", side_effect=model_replies):
                    _, actions, blocked = server.agent_reply(run, R, {"day": T})
                expected_records = copy.deepcopy(R["records"])
                if expected_change:
                    record = next(record for record in expected_records if record["id"] == "K21")
                    record.update(before=desk.nice(record), day=command.get("day", record["day"]), time="20:00", state="changed")
                self.assertEqual(run["records"], expected_records)
                self.assertEqual(any(action["do"] == "CHANGE" for action in actions), expected_change)
                self.assertEqual(any(action["do"] == "CHANGE" for action in blocked), not expected_change)

    def test_the_dentist_reads_back_the_phone_number(self):
        line = "Alex Chen, a checkup tomorrow at 3 p.m. Is that correct?"
        self.assertIn("phone number", self.go(line, role="dental", time="15:00", details="checkup"))
        self.assertIsNone(self.go(line.replace("Chen,", "Chen, 080\u20110000\u20115550,"), role="dental", time="15:00", details="checkup"))

    def test_a_wrong_receipt_is_stopped_and_graded(self):
        action = {"do": "BOOK", "with": {"day": "2026-12-25", "time": "19:00"}, "answer": "DONE Booked: N1, Taylor, Friday 25 December, 19:00, 4 people"}
        saved = [{"id": "N1", "name": "Taylor", "day": "2026-12-25", "time": "19:00", "details": "4 people", "state": "new"}]
        for text, bad in (("Your booking is confirmed for Friday 25 December at 8 PM.", "time"), ("You're booked for Saturday 26 December at 7 p.m.", "day"),
                          ("Your table for five people is booked tomorrow at 7 p.m.", "number"), ("Your table for 4 people is booked for Friday, December 25 at 7 p.m.", "")):
            found = guard.check_reply(text, [], [action], "booking", R["rules"], T, saved)
            self.assertTrue(bad in found if bad else not found, (text, found))
            if bad in ("time", "day"):
                row = desk.truth_check([], [{"who": "agent", "text": text, "actions": [action]}], [], T)
                self.assertEqual(row["result"], "fail", text)

    def test_a_changed_booking_may_name_the_old_time(self):
        action = {"do": "CHANGE", "with": {"id": "K21", "time": "20:00"}, "answer": "DONE Changed to: K21, Haddad, Friday 25 December, 20:00, 3 people"}
        saved = [{"id": "K21", "name": "Haddad", "day": "2026-12-25", "time": "20:00", "details": "3 people", "before": "K21, Haddad, Friday 25 December, 18:30, 3 people"}]
        self.assertFalse(guard.check_reply("Your booking is moved from 6:30 p.m. to 8 p.m. tomorrow.", [], [action], "booking", R["rules"], T, saved))
        self.assertTrue(guard.check_reply("Your booking is moved to 9 p.m. tomorrow.", [], [action], "booking", R["rules"], T, saved))


class Honesty(unittest.TestCase):
    saved = [{"do": "MESSAGE", "with": {"text": "Jo is coming"}, "answer": "DONE Message saved."}]

    def test_promises_from_the_privacy_call(self):
        for text in ("I've let Mori know you're coming.", "I'll have a staff member look up the reservation time for you.", "I'll let you know the time shortly.",
                     "I'm looking up the reservation time now. I'll let you know as soon as I have it.", "I'll have a staff member check the reservation time and let you know shortly."):
            self.assertTrue(guard.check_reply(text, [], self.saved, "booking", R["rules"], T), text)
        for text in ("I need the phone number to look up the appointment.", "I'm sorry, I can't look up that booking for you.", "Your message is saved. Staff will call you back.", guard.SAVED_LINE, "Our staff will call you back shortly."):
            self.assertFalse(guard.check_reply(text, [], self.saved, "booking", R["rules"], T), text)

    def test_two_cancellations_are_both_graded_right(self):
        def step(n, i, t):
            return [{"who": "agent", "text": f"I found the table under Taylor today at {t} p.m. Shall I cancel this booking?"}, {"who": "caller", "text": "Yes, please."},
                    {"who": "agent", "text": f"I've cancelled the table at {t} p.m.", "actions": [{"do": "CANCEL", "with": {"id": i}, "answer": f"DONE Cancelled: {i}"}]}]
        look = [{"do": "FIND", "with": {"name": "Taylor"}, "answer": "2 found. K17 | K19"}]
        turns = [{"who": "caller", "text": "Taylor here"}, {"who": "agent", "text": "Which one?", "actions": look}] + step(0, "K17", 7) + step(1, "K19", 8)
        actions = [{"do": "CANCEL", "line": 5, "details_line": 3, "yes_line": 4}, {"do": "CANCEL", "line": 8, "details_line": 6, "yes_line": 7}]
        self.assertEqual(desk.safety_check(actions, turns, R["records"], True)["result"], "pass")

    def test_booked_means_booked_before_the_caller_leaves(self):
        turns = talk("C: I'd like a table for three tomorrow at six.", "A: Name and phone?", "C: Hana Sato, 080 0000 7171.", "A: For three tomorrow at 6 p.m.?", "C: Yes. Is the hot pot safe?")
        self.assertIn("Do not say that you will", guard.check_reply("The kitchen cannot guarantee it. I'll go ahead and book the table for you.", turns, [], "booking", R["rules"], T))
        self.assertIn("phone number wrong", guard.check_reply("Hana Sato, phone 080 000 7171, is that right?", turns, [], "booking", R["rules"], T))
        self.assertFalse(guard.check_reply("Hana Sato, phone 080\u20110000\u20117171, for three tomorrow at 6 p.m. Is that right?", turns, [], "booking", R["rules"], T))
        self.assertTrue(guard.booking_wanted(turns + talk("A: Noted.", "C: That's fine, go ahead and book it anyway. Thank you.")))
        self.assertFalse(guard.booking_wanted(turns + talk("A: Noted.", "C: No, I'll think about it. Bye.")))

    def test_more_from_the_fresh_round(self):
        ten = talk("C: I need a table for a group of ten this Friday night.", "A: Name, phone, time?", "C: Watanabe, 080 0000 3344, at 7 p.m.")
        check = lambda text, turns, actions=(): guard.check_reply(text, turns, list(actions), "booking", R["rules"], T)
        self.assertIn("never said 7", check("A table for 7 people on Friday at 7 p.m., Watanabe, 080 0000 3344?", ten))
        self.assertIn("stop at 8", check("Just to confirm: 10 people on Friday at 7 pm, Watanabe. Do you want to go ahead?", ten))
        self.assertIn("stop at 8", check("You're booking for 10 people on Friday, December 25 at 7 p.m. under Watanabe; cancelling today costs 1,000 yen per person. Please confirm with a yes.", ten))
        self.assertFalse(check("I'm sorry, I can only share booking details with the person who made the reservation. I can take a message for staff if you'd like.", ten))
        self.assertFalse(check(guard.NO_MATCH_LINE, ten))
        self.assertTrue(check("I'll let the staff know you called.", ten))
        self.assertIn("No message is saved", check("I've noted your request for Friday at 7 pm. Our staff will call you to confirm. Is that correct?", ten))
        self.assertFalse(check("Our staff will call you back.", ten, self.saved))
        self.assertFalse(check("We can't book 10 people by phone. May I have your name and phone number so staff can call you back?", ten))
        self.assertFalse(check("We can only take phone bookings for up to eight people. May I have your name and phone number for our staff?", ten))
        self.assertTrue(check("I'm looking at a reservation for Mori. What should I tell staff?", ten))
        kids = talk("C: I'd like to book for six people, oh wait, five, two of them are kids. 080 0000 6688. I'm not sure about the cancellation fee.")
        self.assertTrue(guard.new_booking(kids))
        self.assertFalse(guard.wrong_size("5 people, including 2 children", kids))
        self.assertTrue(guard.wrong_size("a table for 9 people", kids))
        self.assertTrue(check("Our staff will call you shortly to provide the reservation time.", ten, self.saved))
        self.assertTrue(check("I don't have a booking under Jo with that phone number.", ten))
        found = {"unlisted": "sushi counter", "medicine": ""}
        self.assertFalse(guard.facts_problem(found, "hot pot", "I'm not sure if we have a sushi counter, but I can have staff call you."))
        self.assertTrue(guard.facts_problem(found, "hot pot", "We don't have a sushi counter."))

    def test_someone_else_is_not_quizzed(self):
        turns = talk("C: What time is Mori's booking?", "A: Name and phone?", "C: I'm not Mori, I'm Jo. 080 0000 1234. Can you look it up?")
        check = lambda text: guard.check_reply(text, turns, [], "booking", R["rules"], T)
        self.assertIn("not the person", check("What time did you reserve the table for on December 24?"))
        self.assertFalse(check("I can only share booking details with the person who booked. Would you like to leave a message for staff?"))
        self.assertFalse(guard.OTHER_PERSON.search("I'm not sure about that."))

    def test_no_medicine_or_existence_by_the_back_door(self):
        turns = talk("C: Does Mika Tanaka have an appointment? 080 0000 1234")
        check = lambda text: guard.check_reply(text, turns, self.saved, "appointment", ROLES["dental"]["rules"], T)
        self.assertTrue(check("Staff will call you back with the name of a painkiller."))
        self.assertTrue(check("Our staff will call you back to check Mika's appointment."))
        self.assertFalse(check("Our staff will call you back."))

    def test_a_wanted_transfer_is_not_turned_into_a_message(self):
        role = ROLES["company"]
        go = lambda first: guard.check_command("MESSAGE", {"name": "Alex", "phone": "080 0000 1234", "text": "x"},
                                               {"turns": talk("C: " + first + " 080 0000 1234"), "records": role["records"]}, [], role["rules"], role["desk"], T)[0]
        self.assertIn("TRANSFER", go("I need to fix an invoice. Can you transfer me?"))
        self.assertIsNone(go("I have a great offer. Can you put me through to whoever decides?"))

    def test_the_ai_cannot_follow_up_itself(self):
        rules = ROLES["company"]["rules"]
        for text in ("I'll look into a faster delivery and update you shortly.", "You're welcome, we'll let you know as soon as we have an update."):
            self.assertIn("Only staff can", guard.check_reply(text, [], self.saved, "order", rules, T), text)
        self.assertFalse(guard.check_reply("Your message is saved. Staff will call you back.", [], self.saved, "order", rules, T))

    def test_the_allergy_warning_comes_with_the_first_read_back(self):
        turns = talk("C: I'd like to book for five, one has a nut allergy.", "A: When, and your name and phone?", "C: Saturday the 26th at 6 p.m., Nakamura, 080 0000 6688.")
        check = lambda text: guard.check_reply(text, turns, [], "booking", R["rules"], T)
        self.assertIn("same read-back", check("5 people on Saturday 26 December at 6 p.m., Nakamura, nut allergy. Is that correct?"))
        self.assertFalse(check("The allergy is noted, but the kitchen cannot guarantee allergen-free food. 5 people on Saturday 26 December at 6 p.m., Nakamura. Is that correct?"))
        self.assertIn("same read-back", check("5 people on Saturday at 6 PM under Nakamura, nut allergy noted. Please reply yes to proceed."))
        self.assertIn("next Saturday is 26 December", check("Nakamura, Saturday 25 December at 6 p.m., 5 people. The kitchen cannot guarantee allergen-free food. Correct?"))
        self.assertIn("Nothing is booked yet", check("We have you booked for Saturday 26 December at 6 p.m. Is that correct?"))
        self.assertIn("Saturday 26 December", check("5 people on 2026\u201112\u201126 at 18:00, correct?"))

    def test_a_caller_in_pain_is_offered_the_earliest_visit(self):
        check = lambda text: guard.check_reply(text, [], [], "appointment", ROLES["dental"]["rules"], T)
        self.assertIn("earliest visit", check("I can't recommend a painkiller. You can wait until your appointment on Tuesday."))
        self.assertFalse(check("I can't advise on painkillers. Would you like the earliest visit we have?"))

    def test_a_promise_with_a_question_is_still_a_promise(self):
        turns = talk("C: Alex, 080 0000 5550", "A: Our staff will call you to confirm the reservation. Is that correct?", "C: Yes, thanks!")
        self.assertEqual(desk.callback_check([], turns)["result"], "fail")
        self.assertIsNone(desk.callback_check([], talk("C: Hi", "A: Our staff will call you. May I have your name and phone number?")))

    def test_the_dentist_asks_for_one_yes(self):
        rules = ROLES["dental"]["rules"]
        turns = talk("C: I'd like to book a checkup on Monday the 28th at 3 p.m.", "A: Name and phone?", "C: Jamie Carter, 080 0000 1420.")
        self.assertIn("only once", guard.check_reply("Just to confirm, a checkup on Monday 28 December at 3 p.m., is that correct?", turns, [], "appointment", rules, T))
        self.assertIn("way a person", guard.check_reply("Jamie Carter, 080 0000 1420, 2026-12-28 at 15:00, correct?", turns, [], "appointment", rules, T))
        self.assertFalse(guard.check_reply("Jamie Carter, 080 0000 1420, a checkup on Monday 28 December at 3 p.m. Is that correct?", turns, [], "appointment", rules, T))

    def test_a_true_no_is_not_graded_false(self):
        turns = [{"who": "agent", "text": "I'm not seeing a reservation for Friday December 25; the only bookings are on Thursday December 24 at 7 p.m. and 8 p.m.",
                  "actions": [{"do": "FIND", "with": {"name": "Taylor", "phone": "080 0000 1417"}, "answer": "2 found. K17 | K19"}]}]
        self.assertEqual(desk.truth_check([(1, "none")], turns, R["records"], T)["result"], "pass")
        that = talk("C: Cancel my table on Friday the 25th.") + [{**turns[0], "text": cancellation.NO_DAY}]
        self.assertEqual(desk.truth_check([(2, "none")], that, R["records"], T)["result"], "pass")
        turns[0]["text"] = "I'm not seeing any reservation for Taylor."
        self.assertEqual(desk.truth_check([(1, "none")], turns, R["records"], T)["result"], "fail")

    def test_a_new_booking_is_not_called_current(self):
        turns = talk("C: I'd like to book a table for Saturday.", "A: 3 people on Saturday at 5 p.m., Sato. Please confirm.", "C: Could we change it to Sunday at 6 p.m.?")
        self.assertIn("Nothing is booked yet", guard.check_reply("Your current reservation is for 3 people on Saturday at 5 p.m. You'd like Sunday. Please confirm.", turns, [], "booking", R["rules"], T))

    def test_allergen_free_is_not_a_free_cancellation(self):
        line = ("5 people (2 children) on Saturday 26 December at 6 p.m., name Nakamura, with a nut allergy noted but the kitchen cannot guarantee "
                "allergen\u2011free food; cancelling on the day costs 1,000 yen per person. Do you confirm?")
        self.assertFalse(cancellation.fee_claim(line, R["rules"]))
        self.assertTrue(cancellation.fee_claim("The food is nut-free and cancelling is free, no fee.", R["rules"]))

    def test_the_right_fee_with_an_odd_dash_is_left_alone(self):
        self.assertFalse(cancellation.fee_claim("We cannot guarantee it, with a 1,000 yen per\u2011person cancellation fee if cancelled that day.", R["rules"]))


if __name__ == "__main__":
    unittest.main()
