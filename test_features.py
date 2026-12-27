import unittest

import desk
import features

CAKE = {"name": "Birthday cake", "type": "yesno", "offered": True, "price": "1,500", "available": "2", "notice_days": "2", "note": ""}
SEATS = {"name": "Seating", "type": "one", "options": [{"name": "Window seat", "available": "1"}, {"name": "Private room", "price": "3000", "available": "1"}, {"name": "Terrace", "offered": False}]}


def rules(*raw, today="2026-12-20"):
    out = {"day_today": today}
    for item in raw:
        out = features.with_feature(out, features.tidy(item))
    return out


def book(details, records=(), r=None, day="2026-12-24", time="19:00"):
    return desk.run_command("BOOK", {"name": "Ann Lee", "day": day, "time": time, "details": details}, list(records), r)


def turns(*lines):
    return [{"who": "caller" if n % 2 == 0 else "agent", "text": line} for n, line in enumerate(lines)]


class Tidy(unittest.TestCase):
    def test_every_type_is_written_into_the_profile(self):
        raw = [CAKE, SEATS, {"name": "Extra chairs", "type": "number", "available": "4", "per_booking": "2"},
               {"name": "Candles", "type": "many", "options": [{"name": "Red"}, {"name": "Blue"}]},
               {"name": "Cancel rule", "type": "policy", "choices": ["Free until the day before", "Half price"], "chosen": "Half price"},
               {"name": "Stay limit", "type": "value", "value": "90", "max": "240", "unit": "minutes"},
               {"name": "Smoking", "type": "info", "note": "No smoking inside."}]
        r = rules(*raw)
        text = features.write("Profile.\n\n## Other\n- x", r["features"])
        for feature in r["features"]:
            self.assertIn(f"- {feature['name']}:", text)
        self.assertIn("1,500 yen, 2 a day. Must be booked 2 days or more ahead.", text)
        self.assertIn("Half price", text)
        self.assertNotIn("Free until", text)
        self.assertIn("90 minutes.", text)
        self.assertIn("Not offered: Terrace.", text)

    def test_writing_again_replaces_the_section(self):
        r = rules(CAKE)
        once = features.write("Profile.\n\n## Other\n- x", r["features"])
        self.assertEqual(once, features.write(once, r["features"]))
        self.assertEqual("Profile.\n\n## Other\n- x", features.write(once, []))

    def test_bad_input_is_refused(self):
        for raw in ({"name": "x", "type": "yesno"}, {"name": "Cake", "type": "radio"}, {"name": "Cake", "type": "one", "options": [{"name": "a"}]},
                    {"name": "Cake", "type": "yesno", "available": "two"}, {"name": "Cake", "type": "yesno", "from": "5pm"},
                    {"name": "Note", "type": "info", "note": ""}):
            with self.assertRaises(ValueError, msg=raw):
                features.tidy(raw)


class Reading(unittest.TestCase):
    def test_counts_and_refusals(self):
        for text, count in (("We'd like a birthday cake.", 1), ("2 birthday cakes please", 2), ("two more birthday cakes", 2),
                            ("No birthday cake, thanks.", 0), ("The birthday cake is not needed", 0), ("A table for 2 with birthday cake", 1),
                            ("4 people, 1 Birthday cake", 1), ("Never mind the birthday cake", 0), ("A table for 4", None)):
            self.assertEqual(count, features.asked(text, "Birthday cake"), text)
        self.assertEqual(1, features.asked("one extra chair please", "Extra chairs"))


class System(unittest.TestCase):
    def test_stock_days_notice_and_choice(self):
        r = rules(CAKE, SEATS)
        self.assertTrue(book("2 people, 2 Birthday cake", r=r).startswith("DONE"))
        self.assertIn("Only 2", book("2 people, 3 Birthday cake", r=r))
        taken = [{"id": "R1", "name": "Bo", "day": "2026-12-24", "time": "18:00", "details": "2 people, 2 Birthday cake", "state": "booked"}]
        self.assertIn("Only 0", book("2 people, 1 Birthday cake", taken, r))
        self.assertIn("days ahead", book("2 people, Birthday cake", r=r, day="2026-12-21"))
        self.assertIn("not offered", book("2 people, Terrace", r=r))
        self.assertIn("one choice", book("2 people, Window seat, Private room", r=r))
        late = rules({"name": "Set menu", "type": "yesno", "from": "18:00", "days": ["Fri", "Sat"], "min_people": "4"})
        self.assertIn("only offered on", book("4 people, Set menu", r=late, day="2026-12-23"))
        self.assertIn("not offered at", book("4 people, Set menu", r=late, day="2026-12-25", time="12:00"))
        self.assertIn("4 or more", book("2 people, Set menu", r=late, day="2026-12-25"))

    def test_a_change_is_checked_too(self):
        r = rules(CAKE)
        records = [{"id": "R1", "name": "Bo", "day": "2026-12-24", "time": "18:00", "details": "2 people, 2 Birthday cake", "state": "booked"}]
        self.assertTrue(desk.run_command("CHANGE", {"id": "R1", "time": "19:00"}, records, r).startswith("DONE"))
        self.assertIn("Only 2", desk.run_command("CHANGE", {"id": "R1", "details": "2 people, 3 Birthday cake"}, records, r))


class Rules(unittest.TestCase):
    def test_a_missing_feature_is_blocked_once(self):
        r, t = rules(CAKE), turns("A table for 2 with a birthday cake.", "Sure.")
        why = features.booking_problem({"day": "2026-12-24", "details": "2 people"}, t, [], r)
        self.assertIn("1 Birthday cake", why)
        t[1]["blocked"] = [{"why": "BLOCKED " + why}]
        self.assertEqual("", features.booking_problem({"day": "2026-12-24", "details": "2 people"}, t, [], r))

    def test_a_paid_feature_needs_its_price_told(self):
        r, t = rules(CAKE), turns("A table for 2 with a birthday cake.", "Sure.")
        booking = {"day": "2026-12-24", "details": "2 people, 1 Birthday cake"}
        self.assertIn("1,500 yen", features.booking_problem(booking, t, [], r))
        self.assertEqual("", features.booking_problem(booking, turns("A birthday cake please.", "That is 1,500 yen."), [], r))
        self.assertIn("1,500", features.booking_problem(booking, turns("A birthday cake please.", "That is 11,500 yen."), [], r))

    def test_a_feature_the_booking_cannot_take_does_not_loop(self):
        r = rules({"name": "Private room", "type": "yesno", "min_people": "4"})
        t = turns("I want the private room for two.", "The private room is only for four or more, so we can't reserve it.", "A regular table then.", "Sure.")
        booking = {"day": "2026-12-24", "time": "19:00", "details": "2 people"}
        self.assertEqual("", features.booking_problem(booking, t, [], r))
        self.assertIn("4 or more", features.booking_problem(booking, turns("I want the private room for two.", "Sure."), [], r))
        self.assertEqual("pass", features.check(t, [], [{**booking, "id": "N1", "state": "new"}], r)["result"])

    def test_changing_the_pick_is_not_a_missing_feature(self):
        r, t = rules(SEATS), turns("A window seat.", "Sure.", "Actually the private room, 3,000 yen is fine.", "Sure.")
        self.assertEqual("", features.booking_problem({"day": "2026-12-24", "details": "2 people, 1 Private room"}, turns("A window seat.", "Sure.", "Actually, the private room.", "The private room is 3,000 yen."), [], r))

    def test_only_money_said_for_the_item_counts_as_its_price(self):
        names = ("Birthday cake",)
        for line, told in (("The birthday cake is 1,500 yen.", True), ("A birthday cake, \u00a51500.", True), ("Birthday cake at 1500 yen, and cancelling costs 1,000 yen.", True),
                           ("Birthday cake. Phone 080 0000 1500.", False), ("Birthday cake, 11,500 yen.", False), ("Birthday cake. Cancelling costs 1,500 yen.", False),
                           ("Your table is 1,500 yen.", False)):
            self.assertEqual(told, features.price_said(turns("Hello.", line), names, 1500), line)
        self.assertTrue(features.price_said(turns("How much is the birthday cake?", "It is 1,500 yen."), names, 1500))

    def test_another_items_price_does_not_pay_for_the_cake(self):
        r = rules(CAKE)
        booking = {"day": "2026-12-24", "details": "2 people, 1 Birthday cake"}
        record = {**booking, "id": "N1", "state": "new"}
        for quote in (
            "Birthday cake is on your booking. A parking voucher costs 1,500 yen.",
            "Birthday cake and a parking voucher for 1,500 yen.",
            "Birthday cake is on your booking, a parking voucher is 1,500 yen.",
            "A birthday cake at ¥1500.50.",
        ):
            with self.subTest(quote=quote):
                t = turns("I'd like a birthday cake.", quote, "Yes, please.")
                self.assertIn("1,500", features.booking_problem(booking, t, [], r))
                self.assertEqual("fail", features.check(t, [], [record], r)["result"])
        self.assertFalse(features.price_said(turns("I'd like a birthday cake, and how much is parking?", "That is 1,500 yen."), ("Birthday cake",), 1500))
        self.assertTrue(features.price_said(turns("A birthday cake please.", "Dinner costs extra plus 1,500 yen for the birthday cake."), ("Birthday cake",), 1500))

    def test_paid_extra_needs_an_order_not_a_price_inquiry(self):
        r = rules({**CAKE, "also": "誕生日ケーキ"})
        booking = {"day": "2026-12-24", "details": "2 people, 1 Birthday cake"}
        record = {**booking, "id": "N1", "state": "new"}
        for question in ("How much does a birthday cake cost?", "Could you tell me the price for a birthday cake, please?",
                         "Do you offer a birthday cake?", "誕生日ケーキはいくらですか。"):
            with self.subTest(question=question):
                t = turns(question, "Two people and a birthday cake at 1,500 yen. Is that correct?", "Yes, please.")
                self.assertIn("did not ask", features.booking_problem(booking, t, [], r))
                self.assertEqual("fail", features.check(t, [], [record], r)["result"])
        ordered = turns("How much is a birthday cake?", "It is 1,500 yen.", "Please add one birthday cake.")
        self.assertEqual("", features.booking_problem(booking, ordered, [], r))
        offered = turns("How much is a birthday cake?", "It is 1,500 yen. Would you like a birthday cake?", "Yes, please.")
        self.assertEqual("", features.booking_problem(booking, offered, [], r))
        conditional = turns("How much is a birthday cake?", "It is 1,500 yen. Would you like a birthday cake?", "Yes, if it's free.")
        self.assertIn("did not ask", features.booking_problem(booking, conditional, [], r))
        combined = turns("How much is a birthday cake?", "It is 1,500 yen. Would you like a birthday cake? Did you say Saturday?", "Yes.")
        self.assertIn("did not ask", features.booking_problem(booking, combined, [], r))
        withdrawn = turns("How much is a birthday cake?", "It is 1,500 yen. Would you like a birthday cake?",
                          "Yes, hold on, I need to ask my partner.",
                          "Two people with a birthday cake for 1,500 yen. Is that right?", "Yes.")
        self.assertIn("did not ask", features.booking_problem(booking, withdrawn, [], r))

    def test_regular_table_replaces_the_private_room_request_only(self):
        r = rules(CAKE, {"name": "Private room", "type": "yesno", "min_people": "4", "price": "3000"})
        booking = {"day": "2026-12-24", "time": "19:00", "details": "2 people, 1 Birthday cake"}
        t = turns("A private room for two with a birthday cake please.", "Would you consider another option?",
                  "A regular table works for us. Let's do 19:00.", "Two people at 19:00, birthday cake for 1,500 yen. Is that correct?", "Yes.")
        self.assertFalse(features.caller_wants(t, "Private room", r))
        self.assertTrue(features.caller_wants(t, "Birthday cake", r))
        self.assertEqual("", features.booking_problem(booking, t, [], r))
        self.assertEqual("", features.line_problem(t[3]["text"], r, t[:3], True))
        self.assertEqual(0, features.wanted(turns("A private room.", "How about the regular table?", "Just a regular table, then."), "Private room"))

    def test_the_price_rule_holds_on_a_second_try(self):
        r = rules(CAKE)
        booking, t = {"day": "2026-12-24", "details": "2 people, 1 Birthday cake"}, turns("A birthday cake please.", "Sure.")
        t[1]["blocked"] = [{"why": "BLOCKED " + features.booking_problem(booking, t, [], r)}]
        self.assertIn("1,500 yen", features.booking_problem(booking, t, [], r))

    def test_a_booking_number_is_not_used_twice(self):
        records, one = [], {"name": "Ann", "day": "2026-12-24", "time": "18:00", "details": "2 people"}
        desk.run_command("BOOK", one, records)
        desk.run_command("CANCEL", {"id": "N1"}, records)
        desk.run_command("BOOK", one, records)
        self.assertEqual(["N1", "N2"], [r["id"] for r in records])

    def test_a_price_is_not_a_group_size(self):
        import said
        self.assertEqual([4], said.people("A table for four with a cake plate for 1,500 yen."))
        self.assertEqual([4], said.people("A table for four, I booked it for 1,500 yen."))
        self.assertEqual([4], said.people("A booking for 4, name Ann."))

    def test_hearing_only_two_does_not_excuse_the_price(self):
        r = rules(CAKE)
        t = turns("Three birthday cakes please.", "We can only do two birthday cakes a day.", "Two birthday cakes is fine then.")
        self.assertIn("1,500", features.line_problem("Just to confirm, two birthday cakes at 6.", r, t, True))
        self.assertEqual("", features.line_problem("Just to confirm, a table for two.", r, t[:2], True))

    def test_a_paid_extra_nobody_asked_for_is_not_booked(self):
        r = rules(CAKE, {"name": "Sparkler dessert", "type": "yesno", "price": "800"})
        booking = {"day": "2026-12-24", "details": "2 people, 1 Birthday cake, 1 Sparkler dessert"}
        t = turns("A table for 2 with a birthday cake.", "Two people, a birthday cake at 1,500 yen and a sparkler dessert at 800 yen. Is that correct?", "Yes, that's all correct.")
        self.assertIn("did not ask for Sparkler dessert", features.booking_problem(booking, t, [], r))
        self.assertIn("without it", features.line_problem("2 people at 6 p.m. with a birthday cake and a sparkler dessert. Does that work?", r, t[:1], True))
        self.assertEqual("", features.line_problem("Would you like to add a sparkler dessert for 800 yen?", r, t[:1], False))
        row = features.check(t, [], [{**booking, "id": "N1", "state": "new"}], r)
        self.assertEqual("fail", row["result"])
        self.assertIn("never asked", row["reason"])

    def test_asked_for_or_accepted_extras_are_allowed(self):
        r = rules(CAKE, {"name": "Sparkler dessert", "type": "yesno", "price": "800"})
        offer = "Would you like to add a sparkler dessert for 800 yen?"
        for lines in (("A table with a sparkler dessert.",), ("Can we get the sparklers for her?",), ("A table for 2.", offer, "Yes please."),
                      ("A table for 2.", offer, "Oh, why not.")):
            self.assertTrue(features.caller_wants(turns(*lines), "Sparkler dessert", r), lines)
        for lines in (("A table for 2.", offer, "No thanks."), ("A sparkler dessert.", "Sure.", "Actually no sparkler dessert."), ("A table for 2.",)):
            self.assertFalse(features.caller_wants(turns(*lines), "Sparkler dessert", r), lines)
        self.assertFalse(features.caller_wants(turns("花火のデザートをお願いします。"), "Sparkler dessert", r))
        alias = rules({"name": "Sparkler dessert", "type": "yesno", "price": "800", "also": "花火のデザート"})
        self.assertTrue(features.caller_wants(turns("花火のデザートをお願いします。"), "Sparkler dessert", alias))

    def test_the_grader_row_knows_what_the_caller_asked_for(self):
        r = rules(CAKE)
        t = turns("A table for 2 with a birthday cake.", "Two people with one birthday cake at 1,500 yen. Does that work?", "Yes.")
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "2 people, 1 Birthday cake"}
        self.assertEqual("pass", features.check(t, [], [record], r)["result"])

    def test_a_japanese_name_is_read_like_the_english_one(self):
        r = rules({**CAKE, "name": "Cake plate", "also": "ケーキプレート"})
        ordered = turns("6名で、ケーキプレートを3つお願いします。")
        self.assertEqual(3, features.wanted(features.canon_turns(ordered, r), "Cake plate"))
        self.assertIn("only 2", features.line_problem("ケーキプレートを3つご用意します。", r))
        booking = {"day": "2026-12-24", "details": "6名, ケーキプレート 1つ"}
        asked_for = turns("ケーキプレートを1つお願いします。")
        self.assertIn("1,500", features.booking_problem(booking, asked_for, [], r))
        told = [*asked_for, *turns("x", "ケーキプレート(1,500円)でよろしいでしょうか。")[1:]]
        self.assertEqual("", features.booking_problem(booking, told, [], r))
        self.assertIn("did not ask", features.booking_problem(booking, turns("6名で予約をお願いします。"), [], r))
        for no in ("ケーキプレートはいりません。", "ケーキプレートは大丈夫です。"):
            self.assertEqual(0, features.wanted(features.canon_turns(turns(no), r), "Cake plate"), no)
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "6名, ケーキプレート 1つ"}
        row = features.check(told, [], [record], r)
        self.assertEqual("pass", row["result"], row["reason"])

    def test_the_total_price_counts(self):
        r = rules(CAKE)
        booking = {"day": "2026-12-24", "details": "2 people, 2 Birthday cake"}
        self.assertEqual("", features.booking_problem(booking, turns("2 birthday cakes please.", "That is 3,000 yen."), [], r))

    def test_a_read_back_needs_the_price(self):
        r, t = rules(CAKE), turns("A table for 2 with a birthday cake.", "Sure.")
        self.assertIn("1,500", features.line_problem("2 people at 6, please confirm.", r, t, True))
        self.assertEqual("", features.line_problem("2 people and a birthday cake, 1,500 yen. Please confirm.", r, t, True))
        self.assertEqual("", features.line_problem("May I have your name?", r, t, False))

    def test_offering_too_much_is_stopped(self):
        r = rules(CAKE, SEATS)
        self.assertIn("only 2", features.line_problem("I can add 3 birthday cakes for you.", r))
        self.assertIn("not offered", features.line_problem("A terrace table is yours.", r))
        for fine in ("Sorry, we have no terrace.", "Would you like the terrace?", "I can add 2 birthday cakes."):
            self.assertEqual("", features.line_problem(fine, r), fine)

    def test_grader_row(self):
        r = rules(CAKE)
        done = lambda details: [{"id": "N1", "day": "2026-12-24", "details": details, "state": "new"}]
        self.assertEqual("fail", features.check(turns("I want a birthday cake.", "Done."), [], done("2 people, 1 Birthday cake"), r)["result"])
        order = turns("I want a birthday cake.", "Done, it is 1,500 yen.")
        self.assertEqual("pass", features.check(order, [], done("2 people, 1 Birthday cake"), r)["result"])
        self.assertEqual("fail", features.check(order, [], done("2 people"), r)["result"])
        enquiry = turns("Do you have a birthday cake?", "Yes we do.")
        self.assertEqual("unclear", features.check(enquiry, [], done("2 people"), r)["result"])
        self.assertIsNone(features.check(turns("A table for 2."), [], done("2 people"), r))
        self.assertEqual("fail", features.check(turns("Three birthday cakes?", "Yes, 3 birthday cakes are set."), [], [], r)["result"])

class Names(unittest.TestCase):
    def test_marks_inside_a_name_do_not_switch_the_rules_off(self):
        for name, spoken in (("Children's menu", "3 children’s menus"), ("Chef's plate", "3 chef's plates"), ("Surf & turf", "3 surf and turf"),
                             ("Cake (large)", "3 cake (large)"), ("Kids' plate", "3 kids plates")):
            with self.subTest(name=name):
                r = rules({"name": name, "type": "yesno", "price": "1000", "available": "2"})
                self.assertEqual(3, features.asked(spoken, name))
                self.assertIn("Only 2", book(f"4 people, 3 {name}", r=r))
                self.assertIn("1,000", features.booking_problem({"day": "2026-12-24", "details": f"4 people, 1 {name}"}, turns(f"One {name} please.", "Sure."), [], r))
        self.assertIsNone(features.asked("One cake. Plates are on the table.", "Cake plate"))

class NamesInsideNames(unittest.TestCase):
    def test_a_cake_plate_is_not_also_a_cake(self):
        r = rules({"name": "Cake", "type": "yesno", "price": "3000", "available": "1"}, {"name": "Cake plate", "type": "yesno", "price": "1500", "available": "3"})
        t = turns("One cake plate please.", "One cake plate is 1,500 yen. Is that correct?", "Yes, please.")
        booking = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4 people, 1 Cake plate"}
        self.assertEqual("", features.booking_problem(booking, t, [], r))
        self.assertEqual("pass", features.check(t, [], [booking], r)["result"])
        taken = [{**booking, "id": "R1", "state": "booked"}]
        self.assertTrue(book("2 people, 1 Cake", taken, r).startswith("DONE"))
        self.assertIn("Only 1 Cake left", book("2 people, 2 Cake", taken, r))
        self.assertIn("Only 2 Cake plate", book("2 people, 3 cake plates", taken, r))
        both = {**booking, "details": "4 people, 1 Cake, 1 Cake plate"}
        self.assertIn("did not ask for Cake.", features.booking_problem(both, t, [], r))
        self.assertIn("Cake costs 3,000", features.booking_problem(both, turns("One cake and one cake plate please.", "The cake plate is 1,500 yen."), [], r))

CHAIRS = {"name": "Extra chairs", "type": "number", "price": "500", "available": "5"}


class Quantities(unittest.TestCase):
    def test_a_number_after_the_name_is_counted(self):
        r = rules(CHAIRS)
        for details in ("4 people, Extra chairs x 6", "4 people, Extra chairs: 6", "Extra chairs (6), 4 people", "4 people, extra chairs ×6", "fifteen extra chairs"):
            self.assertIn("Only 5", book(details, r=r), details)
        for details, count in (("Extra chairs: 1,500 yen", 1), ("Extra chairs (4 people)", 1), ("a couple of extra chairs", 2), ("half a dozen extra chairs", 1)):
            self.assertEqual(count, features.asked(details, "Extra chairs"), details)

    def test_more_than_the_caller_ordered_is_not_booked(self):
        r = rules(CHAIRS)
        booking = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4 people, 3 Extra chairs"}
        told = "4 people with 3 extra chairs for 500 yen each. Is that correct?"
        for order in ("One extra chair please.", "A table for three with an extra chair, please.", "I'd like 2 extra chairs."):
            t = turns(order, told, "Yes, please.")
            self.assertIn("not 3", features.booking_problem(booking, t, [], r), order)
            self.assertEqual("fail", features.check(t, [], [booking], r)["result"], order)
        # no plain number, or a higher one later: code does not object
        for lines in (("Some extra chairs please.",), ("An extra chair for each of my children please.",), ("One extra chair please.", "Sure.", "Sorry, it has to be three, not one."),
                      ("An extra chair please.", "Only one?", "One more, so 3 altogether."),
                      ("3 extra chairs please.", "Sure.", "How much is one extra chair?"), ("3 extra chairs please. Is one extra chair enough for two coats?",),
                      ("An extra chair for my bag, one for my coat, and another for my son please.",)):
            t = [*turns(*lines), {"who": "agent", "text": told}, {"who": "caller", "text": "Yes, please."}]
            self.assertEqual("", features.booking_problem(booking, t, [], r), lines)
            self.assertEqual("pass", features.check(t, [], [booking], r)["result"], lines)

    def test_a_number_given_without_the_name_is_followed(self):
        for lines, count in ((("I'd like some extra chairs.", "How many extra chairs?", "Three, please."), 3),
                             (("Three extra chairs please.", "Sure.", "Actually, make it two."), 2),
                             (("Three extra chairs please.", "We only have two extra chairs left. Is that okay?", "Two is fine."), 2),
                             # these answers are about something else
                             (("Three extra chairs please.", "Three extra chairs, noted. What time?", "Six."), 3),
                             (("Three extra chairs please.", "How many people, and is that with extra chairs?", "Four."), 3),
                             (("A table for four with 3 extra chairs.", "Sure.", "Actually, make it five."), 3)):
            self.assertEqual(count, features.wanted(turns(*lines), "Extra chairs", rules(CHAIRS)), lines)
        r, record = rules(CHAIRS), {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4 people, 1 Extra chairs"}
        t = turns("I'd like some extra chairs.", "Extra chairs are 500 yen each. How many extra chairs?", "Three, please.")
        self.assertIn("“3 Extra chairs”", features.booking_problem(record, t, [], r))
        self.assertEqual("fail", features.check(t, [], [record], r)["result"])
        changed = turns("Three extra chairs please.", "Extra chairs are 500 yen each.", "Actually, just one, please.")
        self.assertEqual("", features.booking_problem(record, changed, [], r))
        self.assertEqual("pass", features.check(changed, [], [record], r)["result"])

class Intent(unittest.TestCase):
    PLATE = {"name": "Cake plate", "type": "yesno", "price": "1500"}

    def test_ordinary_ways_to_order(self):
        r = rules(self.PLATE)
        for text in ("We need a cake plate.", "I'd love a cake plate.", "Don't forget the cake plate, please.", "A table for four with a cake plate if possible.",
                     "Can we get a cake plate, if you have one?", "Could you prepare a cake plate?", "And a cake plate for my wife's birthday.", "Let's do the cake plate.",
                     "We want not only a table but a cake plate.", "Is it possible to add a cake plate?", "A table for four with a cake plate?", "Hi, can we have a cake plate?"):
            with self.subTest(text=text):
                t = turns(text, "4 people with a cake plate for 1,500 yen. Is that correct?", "Yes, please.")
                booking = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4 people, 1 Cake plate"}
                self.assertEqual("", features.booking_problem(booking, t, [], r))
                self.assertEqual("pass", features.check(t, [], [booking], r)["result"])

    def test_a_question_about_it_is_not_an_order(self):
        r = rules(self.PLATE)
        for text in ("What comes with the cake plate?", "Does the cake plate come with candles?", "Can the cake plate have a message on it?", "Is the cake plate big enough to take candles?",
                     "Hello, does the cake plate have nuts?", "How early do I need to order the cake plate?", "Do we need a cake plate?", "Please tell me what is on the cake plate.", "I need to ask about the cake plate.", "We'll bring our own cake plate, please.",
                     "We would like to bring our own cake.", "We need a cake plate only if it's free.", "We don't need a cake plate."):
            with self.subTest(text=text):
                t = turns(text, "4 people with a cake plate for 1,500 yen. Is that correct?", "Yes, please.")
                booking = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4 people, 1 Cake plate"}
                self.assertIn("did not ask", features.booking_problem(booking, t, [], r))
                self.assertEqual("fail", features.check(t, [], [booking], r)["result"])

class PriceWords(unittest.TestCase):
    def test_ordinary_ways_to_say_a_price(self):
        def told(line, question="Hello."):
            return features.price_said(turns(question, line), ("Cake plate",), 1500, 2)
        for line in ("The cake plate is an extra 1,500 yen.", "The cake plate costs an additional 1,500 yen.", "A cake plate, which is 1,500 yen.", "The cake plate would be 1,500 yen.",
                     "The cake plate will cost 1,500 yen.", "The cake plate has a price of 1,500 yen.", "It's 1,500 yen for one cake plate.", "That is 1,500 yen per cake plate.",
                     "The cake plate's 1,500 yen.", "Two cake plates come to 3,000 yen.", "The cake plate is 1,500 yen for one, so 3,000 yen.",
                     "Yes, we do have the cake plate. It's 1,500 yen.", "Would you like a cake plate? It costs an extra 1,500 yen."):
            self.assertTrue(told(line), line)
        self.assertTrue(told("It's 1,500 yen.", "How much is the cake plate?"))
        for line in ("A cake plate is on your booking. Parking is 1,500 yen.", "A cake plate and parking. It's 1,500 yen.", "A cake plate. It is by the door, and parking is 1,500 yen.",
                     "The cake plate is free with a 1,500 yen dinner.", "The cake plate is set. Cancelling is 1,500 yen.", "A table for two with a cake plate. That is 1,500 yen.",
                     "The cake plate is noted, cancelling that is 1,500 yen.", "Cake plate, 1,500 yen for one parking voucher.", "The cake plate. It's 11,500 yen."):
            self.assertFalse(told(line), line)

    def test_the_grader_accepts_an_extra_1500_yen(self):
        r = rules({"name": "Cake plate", "type": "yesno", "price": "1500"})
        t = turns("A table for 2 with a cake plate.", "Two people. The cake plate is an extra 1,500 yen. Is that correct?", "Yes.")
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "2 people, 1 Cake plate"}
        self.assertEqual("", features.booking_problem(record, t, [], r))
        self.assertEqual("pass", features.check(t, [], [record], r)["result"])

class Answers(unittest.TestCase):
    R = rules({"name": "Cake plate", "type": "yesno", "price": "1500"}, {"name": "Window seat", "type": "yesno"})
    RECORD = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "2 people"}

    def test_turning_it_down_after_the_price_ends_the_request(self):
        for line in ("The cake plate is 1,500 yen. Is that okay?", "It's 1,500 yen. Do you still want the cake plate?"):
            for reply in ("Oh, no thanks. Just the table.", "No, that's too expensive.", "Skip it then."):
                with self.subTest(line=line, reply=reply):
                    t = turns("A table for two with a cake plate please.", line, reply)
                    self.assertEqual("", features.booking_problem(self.RECORD, t, [], self.R))
                    self.assertEqual("", features.line_problem("2 people at 6 p.m. Is that correct?", self.R, t, True))
                    self.assertEqual("pass", features.check(t, [], [self.RECORD], self.R)["result"])
                    self.assertIn("did not ask", features.booking_problem({**self.RECORD, "details": "2 people, 1 Cake plate"}, t, [], self.R))
                    again = [*t, *turns("x", "Sure.")[1:], *turns("Actually, we do want the cake plate.")]
                    self.assertIn("“1 Cake plate”", features.booking_problem(self.RECORD, again, [], self.R))
        for line, reply in (("The cake plate is 1,500 yen. Anything else?", "No, thanks."), ("The cake plate is 1,500 yen. Is that okay?", "No problem."),
                            ("Two people at 6 p.m. with a cake plate for 1,500 yen. Is that okay?", "No, at seven.")):
            self.assertTrue(features.caller_wants(turns("A cake plate please.", line, reply), "Cake plate", self.R), (line, reply))

    def test_an_accepted_offer_must_be_in_the_booking(self):
        for name, details in (("Cake plate", "for 1,500 yen"), ("Window seat", "")):
            t = turns("A table for two.", f"Would you like to add a {name.lower()} {details}?", "Yes, please.")
            self.assertIn(f"“1 {name}”", features.booking_problem(self.RECORD, t, [], self.R))
            self.assertEqual("fail", features.check(t, [], [self.RECORD], self.R)["result"])
            self.assertEqual("pass", features.check(t, [], [{**self.RECORD, "details": f"2 people, 1 {name}"}], self.R)["result"])
        t = turns("A table for two.", "Would you like to add a cake plate for 1,500 yen?", "No, thank you.")
        self.assertIsNone(features.check(t, [], [self.RECORD], self.R))

class Courtesy(unittest.TestCase):
    def test_no_problem_does_not_refuse_anything(self):
        r = rules(CAKE)
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "2 people, 2 Birthday cake"}
        for line in ("No problem, the birthday cakes are 1,500 yen each.", "Sorry for the wait, the birthday cakes are 1,500 yen each.", "Don't worry, the birthday cakes are 1,500 yen each."):
            with self.subTest(line=line):
                t = turns("Three birthday cakes please.", line, "Great.")
                self.assertFalse(features.told_no(t, "Birthday cake"))
                self.assertIn("only 2 can be reserved", features.booking_problem(record, t, [], r))
                self.assertEqual("fail", features.check(t, [], [record], r)["result"])
        self.assertIn("only 2", features.line_problem("No problem, 3 birthday cakes are set.", r))
        for line in ("Sorry, we only have two birthday cakes.", "No problem, but we can't do three birthday cakes.", "I'm sorry, three birthday cakes are not possible."):
            self.assertTrue(features.told_no(turns("x", line), "Birthday cake"), line)

class LimitPerBooking(unittest.TestCase):
    def test_a_booking_at_its_limit_is_complete(self):
        r = rules({**CHAIRS, "available": "9", "per_booking": "4"})
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4 people, 4 Extra chairs"}
        t = turns("Six extra chairs please.", "We can add at most 4 extra chairs for each booking. The extra chairs are 500 yen each. Is that okay?", "Yes, that's okay.")
        self.assertEqual("", features.booking_problem(record, t, [], r))
        self.assertEqual("pass", features.check(t, [], [record], r)["result"])
        silent = turns("Six extra chairs please.", "The extra chairs are 500 yen each.", "Okay.")
        self.assertIn("only 4 can be reserved", features.booking_problem(record, silent, [], r))
        self.assertEqual("fail", features.check(silent, [], [record], r)["result"])
        self.assertIn("“4 Extra chairs”", features.booking_problem({**record, "details": "4 people, 2 Extra chairs"}, t, [], r))

class LastPick(unittest.TestCase):
    def test_the_pick_that_the_caller_left_is_not_booked(self):
        r = rules(SEATS)
        window = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "2 people, 1 Window seat"}
        changed = turns("A window seat please.", "Sure.", "Actually, the private room please.", "The private room is 3,000 yen. Two people, is that correct?", "Yes.")
        self.assertIn("chose Private room after Window seat", features.booking_problem(window, changed, [], r))
        self.assertEqual("fail", features.check(changed, [], [window], r)["result"])
        room = {**window, "details": "2 people, 1 Private room"}
        self.assertEqual("", features.booking_problem(room, changed, [], r))
        self.assertEqual("pass", features.check(changed, [], [room], r)["result"])
        # back to the window seat, or a private room that is not free: the window seat is right
        back = turns(*[t["text"] for t in changed[:4]], "Too expensive. The window seat, please.")
        taken = [{**room, "id": "R1", "state": "booked"}]
        gone = turns("A window seat please.", "Sure.", "Actually, the private room please.", "Sorry, the private room is not free. Shall I keep the window seat?", "Yes.")
        for t, records in ((back, []), (gone, taken)):
            self.assertEqual("", features.booking_problem(window, t, records, r))
            self.assertEqual("pass", features.check(t, records, [window], r)["result"])

class Notice(unittest.TestCase):
    def test_a_new_hour_on_the_same_day_keeps_an_extra_ordered_in_time(self):
        r = rules(CAKE, today="2026-12-23")
        records = [{"id": "R1", "name": "Bo", "day": "2026-12-24", "time": "18:00", "details": "2 people, 1 Birthday cake", "state": "booked"},
                   {"id": "R2", "name": "Cy", "day": "2026-12-28", "time": "18:00", "details": "2 people, 1 Birthday cake", "state": "booked"}]
        self.assertTrue(desk.run_command("CHANGE", {"id": "R1", "time": "19:00"}, records, r).startswith("DONE"))
        self.assertIn("days ahead", desk.run_command("CHANGE", {"id": "R1", "details": "2 people, 2 Birthday cake"}, records, r))
        self.assertIn("days ahead", desk.run_command("CHANGE", {"id": "R2", "day": "2026-12-24"}, records, r))

class AboutTheExtra(unittest.TestCase):
    def test_no_message_on_the_plate_keeps_the_plate(self):
        r = rules({"name": "Cake plate", "type": "yesno", "price": "1500"})
        t = turns("A cake plate please.", "The cake plate is 1,500 yen. Would you like a message on the cake plate?", "No, thanks.")
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "2 people, 1 Cake plate"}
        self.assertEqual("", features.booking_problem(record, t, [], r))
        self.assertEqual("pass", features.check(t, [], [record], r)["result"])

class JapaneseTalk(unittest.TestCase):
    R = rules({"name": "Cake plate", "type": "yesno", "price": "1500", "also": "ケーキプレート"})

    def test_turning_it_down_in_japanese(self):
        record = {"id": "N1", "state": "new", "day": "2026-12-24", "details": "4名"}
        t = turns("ケーキプレートをお願いします。", "ケーキプレートは1,500円です。よろしいですか。", "いいえ、結構です。")
        self.assertEqual("", features.booking_problem(record, t, [], self.R))
        self.assertEqual("pass", features.check(t, [], [record], self.R)["result"])
        other = turns("ケーキプレートをお願いします。", "4名、18時、ケーキプレート(1,500円)でよろしいですか。", "いいえ、5名です。")
        self.assertEqual(1, features.wanted(features.canon_turns(other, self.R), "Cake plate", self.R))

    def test_a_price_after_a_japanese_comma(self):
        said_price = lambda line: features.price_said(features.canon_turns(turns("x", line), self.R), ("Cake plate",), 1500, 2)
        self.assertTrue(said_price("ケーキプレート2つ、3,000円です。"))
        self.assertTrue(said_price("ケーキプレート、1,500円でよろしいでしょうか。"))
        self.assertFalse(said_price("ケーキプレート、1,500円の駐車券です。"))
        self.assertFalse(said_price("ケーキプレート、駐車券は1,500円です。"))


if __name__ == "__main__":
    unittest.main()
