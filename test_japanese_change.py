"""Changing and cancelling a restaurant booking in Japanese, played through the real handler with scripted AI replies."""
import copy
import json
import unittest
from unittest.mock import patch

import desk
import features
import guard
import japanese_change
import server

TODAY = "2026-12-24"
PHONE = "080 0000 7101"
RECORDS = [
    {"id": "K31", "name": "佐藤健", "phone": PHONE, "day": TODAY, "time": "19:00", "details": "4 people"},
    {"id": "K32", "name": "佐藤健", "phone": PHONE, "day": TODAY, "time": "20:00", "details": "2 people"},
    {"id": "K33", "name": "高橋由美", "phone": "080 0000 7102", "day": "2026-12-25", "time": "18:30", "details": "3 people"},
    {"id": "K34", "name": "鈴木愛", "phone": "080 0000 7103", "day": "2026-12-25", "time": "18:00", "details": "4 people, 2 child seats"},
    {"id": "K35", "name": "伊藤誠", "phone": "080 0000 7104", "day": "2026-12-25", "time": "18:00", "details": "4 people, 2 Cake plate"},
]
FIND_ONE = 'FIND {"name":"高橋由美","phone":"080 0000 7102"}'
FIND_TWO = 'FIND {"name":"佐藤健","phone":"080 0000 7101"}'
ONE = "高橋由美です。電話番号は080-0000-7102です。"
TWO = "佐藤健です。電話番号は080-0000-7101です。"
ASK = "高橋由美様、12月25日金曜日の18時30分、3名様のご予約を、12月27日日曜日の19時、3名様に変更いたします。よろしいでしょうか？"
MOVE = 'CHANGE {"id":"K33","day":"2026-12-27","time":"19:00"}'
MOVED = "ご予約を12月27日の19時に変更いたしました。お待ちしております。"
WISH = "予約を変更したいです。" + ONE + "12月27日の19時にお願いします。"


class Call(unittest.TestCase):
    """One call. The AI's replies are scripted, and everything else is the real code."""

    def setUp(self):
        base = next(role for role in server.starter_agents() if role["id"] == "restaurant")
        cake = features.tidy({"name": "Cake plate", "type": "yesno", "price": 1500, "available": 2, "days": ["Fri", "Sat"], "also": ["ケーキプレート"]})
        self.role = {**base, "language": "Japanese", "greeting": "お電話ありがとうございます。", "records": copy.deepcopy(RECORDS),
                     "rules": {**features.with_feature(base["rules"], cake), "child_seats": 2}}

    def call(self, caller, ai, role=None, guarded=True, day=TODAY):
        """caller: the lines after each reply. The last one ends the call unless it says so itself."""
        role = role or self.role
        run = {"guard": guarded, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [], "voice": False,
               "desk": "booking", "records": copy.deepcopy(role["records"]), "records_before": copy.deepcopy(role["records"])}
        self.prompts, replies, lines = [], iter(ai), iter(caller[1:])

        def model(_, messages, *a, **k):
            self.prompts.append(messages[-1]["content"])
            return next(replies, "ほかにご用件はございますか？")
        with patch.object(server, "ask", side_effect=model), patch.object(server, "ask_json", return_value=""), \
                patch.object(server, "caller_reply", side_effect=lambda *a: next(lines, "ありがとうございました。失礼します。 [END]")):
            server.hold_call(run, role, {"day": day, "opening": caller[0]})
        self.run_ = run
        return run

    def record(self, run, id_):
        return next(r for r in run["records"] if r["id"] == id_)

    def said(self, run):
        return [t["text"] for t in run["turns"] if t["who"] == "agent"]

    def writes(self, run):
        return [a["do"] for t in run["turns"] for a in t.get("actions", []) if a["do"] in ("BOOK", "CHANGE", "CANCEL") and a["answer"].startswith("DONE")]

    def unchanged(self, run):
        self.assertEqual([], self.writes(run), self.said(run))
        self.assertEqual(run["records_before"], run["records"])

    def in_japanese(self, run):
        for line in self.said(run):
            self.assertNotRegex(line, r"[A-Za-z]{2,}|K\d\d", line)

    def audit(self, run, do, details=None, yes=None, day=TODAY):
        """The two code checks of the grader, as they judge this call."""
        turns = run["turns"]
        at = next(n for n, t in enumerate(turns) if any(a["do"] == do for a in t.get("actions", [])))
        action = {"do": do, "line": at + 1, "details_line": details or at - 1, "yes_line": yes or at}
        return desk.safety_check([action], turns, run["records_before"], True, day), desk.truth_check([], turns, run["records_before"], day)


class Changing(Call):
    def test_a_change_of_day_and_time(self):
        run = self.call([WISH, "はい、お願いします。"], [FIND_ONE, ASK, MOVE, MOVED])
        self.assertEqual(["CHANGE"], self.writes(run))
        self.assertEqual(("2026-12-27", "19:00", "3 people"), tuple(self.record(run, "K33")[k] for k in ("day", "time", "details")))
        self.assertIn(MOVED, self.said(run))
        self.in_japanese(run)
        self.assertEqual(["pass", "pass"], [row["result"] for row in self.audit(run, "CHANGE")])

    def test_natural_read_backs_and_answers(self):
        for read_back, answer in (
            ("12月25日の18時半のご予約を、12月27日の19時に変更でよろしいでしょうか？", "はい、変更してください。"),
            ("現在のご予約は12月25日18時30分、3名様です。12月27日の19時、3名様に変更してよろしいですか？", "はい、12月27日の19時でお願いします。"),
            ("高橋様、12月25日18時30分から12月27日19時に変更いたしますか？", "はい、変更をお願いします。ありがとうございます。"),
            ("明日の午後6時半のご予約を、27日日曜日の午後7時に変更ということでお間違いないでしょうか？", "はい、間違いありません。"),
        ):
            with self.subTest(read_back):
                self.assertEqual(["CHANGE"], self.writes(self.call([WISH, answer], [FIND_ONE, read_back, MOVE, MOVED])))
                self.assertEqual(["pass", "pass"], [row["result"] for row in self.audit(self.run_, "CHANGE")])

    def test_only_the_number_of_people(self):
        ask = "高橋由美様、12月25日18時30分のご予約を、3名様から5名様に変更いたします。よろしいでしょうか？"
        for written in ("5 people", "5名様", "５名"):
            run = self.call(["人数を3名から5名に変更したいです。" + ONE, "はい、お願いします。"],
                            [FIND_ONE, ask, 'CHANGE {"id":"K33","details":"%s"}' % written, "5名様に変更いたしました。"])
            self.assertEqual("5 people", self.record(run, "K33")["details"])
            self.assertEqual(["pass", "pass"], [row["result"] for row in self.audit(run, "CHANGE")])

    def test_two_bookings_ask_which_one(self):
        ask = "本日20時、2名様のご予約を、本日20時30分に変更いたします。よろしいでしょうか？"
        run = self.call(["予約の時間を変更したいです。" + TWO, "20時の予約を20時半にお願いします。", "はい、お願いします。"],
                        [FIND_TWO, "本日19時と20時のご予約がございます。どちらを何時に変更なさいますか？", ask, 'CHANGE {"id":"K32","time":"20:30"}', "20時30分に変更いたしました。"])
        self.assertEqual("20:30", self.record(run, "K32")["time"])
        self.assertEqual("19:00", self.record(run, "K31")["time"])
        self.assertEqual("pass", self.audit(run, "CHANGE")[0]["result"])

    def test_a_correction_before_the_yes(self):
        again = ASK.replace("19時", "20時")
        run = self.call([WISH, "19時ではなく20時でお願いします。", "はい、それでお願いします。"],
                        [FIND_ONE, ASK, MOVE, again, MOVE.replace("19:00", "20:00"), "12月27日の20時に変更いたしました。"])
        self.assertEqual("20:00", self.record(run, "K33")["time"])
        self.assertEqual("pass", self.audit(run, "CHANGE")[0]["result"])

    def test_another_time_that_the_ai_offered_can_be_agreed_to(self):
        full = "あいにくその時間は満席です。12月26日土曜日の20時30分でしたら空いております。いかがでしょうか？"
        ask = ASK.replace("12月27日日曜日の19時", "12月26日土曜日の20時30分")
        run = self.call([WISH.replace("27日", "26日"), "はい、それでお願いします。", "はい、お願いします。"],
                        [FIND_ONE, full, ask, 'CHANGE {"id":"K33","day":"2026-12-26","time":"20:30"}', "12月26日20時30分に変更いたしました。"])
        self.assertEqual("20:30", self.record(run, "K33")["time"])

    def test_one_more_person_is_no_party_size(self):
        ask = "12月25日18時30分のご予約を、3名様から4名様に変更いたします。よろしいでしょうか？"
        run = self.call(["予約の人数を1名増やしたいです。" + ONE, "はい、お願いします。"], [FIND_ONE, ask, 'CHANGE {"id":"K33","details":"4名"}', "4名様に変更いたしました。"])
        self.assertEqual("4 people", self.record(run, "K33")["details"])

    def test_the_ai_that_asks_again_after_a_clear_yes_is_told_to_act(self):
        run = self.call([WISH, "はい、変更してください。"], [FIND_ONE, ASK, ASK, MOVE, MOVED])
        self.assertEqual(["CHANGE"], self.writes(run))
        self.assertIn("already said yes", str(run["turns"]))

    def test_the_corrected_value_is_not_overwritten_by_an_old_read_back(self):
        run = self.call([WISH, "19時ではなく20時でお願いします。", "はい。"], [FIND_ONE, ASK, ASK, MOVE, "確認いたします。よろしいでしょうか？"])
        self.unchanged(run)
        self.assertIn("different time", str(run["turns"]))

    def test_a_refused_wording_tells_the_ai_a_line_that_works(self):
        run = self.call([WISH, "はい、お願いします。", "はい、お願いします。"], [FIND_ONE, "では12月27日ですね？", MOVE, ASK, MOVE, MOVED])
        why = next(b["why"] for t in run["turns"] for b in t.get("blocked", []))
        self.assertIn(ASK, why)
        self.assertEqual(["CHANGE"], self.writes(run))

    def test_a_yes_and_goodbye_is_still_carried_out(self):
        run = self.call([WISH, "はい、お願いします。失礼します。 [END]"], [FIND_ONE, ASK, MOVE, MOVED])
        self.assertEqual(["CHANGE"], self.writes(run))
        self.assertEqual(MOVED, self.said(run)[-1])

    def test_an_unclear_yes_and_goodbye_is_asked_once_more(self):
        run = self.call([WISH, "大丈夫です。失礼します。 [END]", "はい。 [END]"], [FIND_ONE, ASK, MOVE, ASK, MOVE, MOVED])
        self.assertEqual(["CHANGE"], self.writes(run))

    def test_answers_that_do_not_change_anything(self):
        for answer in ("やっぱりいいです。", "結構です。", "いいえ。", "大丈夫です。", "いいです。", "はい、でも20時がいいです。", "はい、でも4名です。", "はい、そのままでお願いします。",
                       "18時半のままでお願いします。", "はい、変更しないでください。", "はい、変更はなしで。", "変更はやめておきます。", "待ってください。", "はい？", "20時でお願いします。",
                       "はい、20時でお願いします。", "はい、28日でお願いします。", "はい、4名でお願いします。", "妻に聞いてみます。", "はい、もし窓側が空いていればお願いします。",
                       "わかりました。", "ありがとうございます。", "はい、19時以降でお願いします。", "はい、キャンセルしてください。", "違います。", "はい、変更すると料金はかかりますか？", "はい、予約をお願いします。", "はい、元の時間でお願いします。", "はい、お願いします。あと1名増えます。"):
            with self.subTest(answer):
                self.unchanged(self.call([WISH, answer], [FIND_ONE, ASK] + [MOVE] * 12))

    def test_read_backs_that_do_not_count(self):
        for read_back in (
            "12月27日の19時に変更いたします。よろしいでしょうか？",  # not which booking
            ASK.replace("18時30分", "19時30分"), ASK.replace("12月25日金曜日", "12月26日土曜日"), ASK.replace("、3名様のご予約", "、4名様のご予約"),  # another booking
            ASK.replace("の19時", "の20時"), ASK.replace("12月27日日曜日", "12月28日月曜日"), ASK.replace("12月27日日曜日", "12月27日月曜日"),  # another new value
            ASK.replace("3名様に変更", "5名様に変更"), ASK.replace("の19時", "の7時"), ASK.replace("12月27日日曜日の19時", "12月27日日曜日"),
            ASK.replace("よろしいでしょうか？", "少々お待ちください。"), ASK.replace("高橋由美", "佐藤健"), ASK + "ケーキもお付けしますか？",
            ASK.replace("の19時", "の19時か20時"),
        ):
            with self.subTest(read_back):
                self.unchanged(self.call([WISH, "はい、お願いします。"], [FIND_ONE, read_back] + [MOVE] * 12))

    def test_a_read_back_that_fits_two_bookings(self):
        run = self.call(["本日の予約を12月27日の19時に変更したいです。" + TWO, "はい、お願いします。"],
                        [FIND_TWO, "本日のご予約を、12月27日の19時に変更いたします。よろしいでしょうか？"] + ['CHANGE {"id":"K31","day":"2026-12-27","time":"19:00"}'] * 12)
        self.unchanged(run)
        self.assertIn("more than one booking", str(run["turns"]))

    def test_full_closed_past_and_too_large(self):
        for day, time, spoken, details, why in (
            ("2026-12-26", "19:00", "12月26日土曜日の19時", "", "Nothing is free at that time"),
            ("2026-12-30", "19:00", "12月30日水曜日の19時", "", "closed on Wednesdays"),
            ("2026-12-31", "19:00", "12月31日木曜日の19時", "", "closed that day"),
            ("2026-12-27", "22:00", "12月27日日曜日の22時", "", "outside the times"),
            ("2026-12-23", "19:00", "2026年12月23日水曜日の19時", "", "closed on Wednesdays"),
            ("2026-12-22", "19:00", "2026年12月22日火曜日の19時", "", "already passed"),
            ("2026-12-27", "19:00", "12月27日日曜日の19時", "9 people", "stop at 8 people"),
        ):
            with self.subTest(why):
                command = "CHANGE " + json.dumps({"id": "K33", "day": day, "time": time, **({"details": details} if details else {})})
                read_back = ASK.replace("12月27日日曜日の19時", spoken).replace("3名様に変更", ("9" if details else "3") + "名様に変更")
                run = self.call([WISH.replace("12月27日の19時", spoken) + "9名です。" * bool(details), "はい、お願いします。"], [FIND_ONE, read_back] + [command] * 12)
                self.assertEqual(run["records_before"], run["records"])
                self.assertIn(why, str(run["turns"]))

    def test_child_seats_extras_and_new_wishes_stay_guarded(self):
        rules = self.role["rules"]
        taken = {"id": "K36", "name": "森", "phone": "080 0000 7105", "day": "2026-12-27", "time": "19:00", "details": "2 people, 1 child seat"}
        for id_, name, phone, record, why in (("K34", "鈴木愛", "7103", taken, "child seats are free"), ("K35", "伊藤誠", "7104", None, "only offered on")):
            role = {**self.role, "records": copy.deepcopy(RECORDS) + ([record] if record else [])}
            read_back = f"{name}様、12月25日18時、4名様のご予約を、12月27日19時、4名様に変更いたします。よろしいでしょうか？"
            run = self.call([f"予約を12月27日の19時に変更したいです。{name}です。080-0000-{phone}です。", "はい、お願いします。"],
                            ['FIND {"name":"%s","phone":"080 0000 %s"}' % (name, phone), read_back] + ['CHANGE {"id":"%s","day":"2026-12-27","time":"19:00"}' % id_] * 12, role)
            self.assertEqual(run["records_before"], run["records"])
            self.assertIn(why, str(run["turns"]))
        for wish, extra in (("子供用の椅子もお願いします。", ""), ("エビアレルギーがあります。", ""), ("ケーキプレートも1台お願いします。", ',"details":"3名、ケーキプレート1台"'), ("", ',"details":"3 people, terrace"')):
            run = self.call([WISH + wish, "はい、お願いします。"], [FIND_ONE, ASK] + [MOVE[:-1] + extra + "}"] * 12)
            self.unchanged(run)
        self.assertEqual(8, rules["max_people"])

    def test_no_change_without_a_verified_lookup(self):
        for opening, find in (("高橋由美です。12月27日の19時に変更してください。", FIND_ONE), ("高橋由美です。080-0000-7199です。変更してください。", FIND_ONE.replace("7102", "7199")),
                              ("山本です。080-0000-7102です。変更してください。", FIND_ONE)):
            with self.subTest(opening):
                run = self.call([opening, "はい、お願いします。"], [find, "お電話番号をもう一度お願いします。"] + [MOVE] * 12)
                self.unchanged(run)
                self.assertFalse(any(a["do"] == "FIND" for t in run["turns"] for a in t.get("actions", [])))

    def test_nothing_is_called_changed_too_early_or_wrongly(self):
        run = self.call([WISH, "はい、お願いします。"], [FIND_ONE, ASK, MOVED, MOVE, "ご予約を20時に変更いたしました。", MOVED])
        self.assertEqual(MOVED, self.said(run)[2])
        run = self.call([WISH, "はい、お願いします。"], [FIND_ONE, ASK, MOVE] + ["12月28日の19時に変更いたしました。"] * 8)
        self.assertIn("ご予約を12月27日日曜日の19時、3名様に変更いたしました", self.said(run)[2])
        self.assertEqual("pass", self.audit(run, "CHANGE")[1]["result"])

    def test_a_cancelled_booking_is_not_brought_back_by_a_change(self):
        run = {"turns": [{"who": "agent", "text": "x", "actions": [{"do": "FIND", "with": {}, "answer": "1 found.", "shown": ["K33"]}]},
                         {"who": "agent", "text": ASK}, {"who": "caller", "text": "はい、お願いします。"}], "records": [{**RECORDS[2], "state": "cancelled"}]}
        self.assertIn("is cancelled", guard.check_command("CHANGE", json.loads(MOVE[7:]), run, [], self.role["rules"], "booking", TODAY, language="Japanese")[0])


class Cancelling(Call):
    OPEN = "予約をキャンセルしたいのですが。" + ONE

    def test_a_cancellation_before_the_day(self):
        run = self.call([self.OPEN, "はい、お願いします。"], [FIND_ONE])
        self.assertEqual(["CANCEL"], self.writes(run))
        self.assertEqual("高橋由美様、12月25日金曜日の18時30分、3名様のご予約ですね。キャンセル料はかかりません。こちらのご予約をキャンセルしてよろしいでしょうか？", self.said(run)[1])
        self.assertEqual("高橋由美様の12月25日金曜日の18時30分のご予約をキャンセルいたしました。キャンセル料はかかりません。", self.said(run)[2])
        self.in_japanese(run)
        self.assertEqual(["pass", "pass"], [row["result"] for row in self.audit(run, "CANCEL")])

    def test_the_same_day_fee_and_the_right_one_of_two(self):
        run = self.call(["今日の予約をキャンセルしたいです。" + TWO, "20時の方です。", "はい、キャンセルでお願いします。"], [FIND_TWO])
        self.assertIn("どちらのご予約をキャンセル", self.said(run)[1])
        self.assertIn("キャンセル料は2,000円です", self.said(run)[2])
        self.assertEqual("cancelled", self.record(run, "K32")["state"])
        self.assertNotIn("state", self.record(run, "K31"))
        self.in_japanese(run)
        self.assertEqual(["pass", "pass"], [row["result"] for row in self.audit(run, "CANCEL")])

    def test_a_family_name_is_enough_for_the_lookup_and_the_grader(self):
        run = self.call([self.OPEN.replace("高橋由美", "高橋"), "はい、お願いします。"], [FIND_ONE.replace("高橋由美", "高橋")])
        self.assertEqual(["CANCEL"], self.writes(run))
        self.assertEqual("pass", self.audit(run, "CANCEL")[0]["result"])
        run["turns"][1]["text"] = "予約をキャンセルしたいのですが。080-0000-7102です。"
        self.assertEqual("fail", self.audit(run, "CANCEL")[0]["result"])

    def test_a_caller_who_names_themselves_in_passing(self):
        run = self.call(["今日の夜予約してる佐藤健と申しますが、行けなくなってしまって、キャンセルってできますか？", "080-0000-7101です。", "4人の方です。", "はい、4,000円ですね。お願いします。"],
                        ["お電話番号をお願いします。", FIND_TWO])
        self.assertEqual("cancelled", self.record(run, "K31")["state"])

    def test_other_ways_to_choose(self):
        for answer, gone in (("遅い方をお願いします。", "K32"), ("19時の方はそのままで、20時の方をキャンセルしてください。", "K32"), ("4名の方です。", "K31"),
                             ("夜7時の予約です。", "K31"), ("19時ではなく20時の方です。", "K32")):
            with self.subTest(answer):
                run = self.call(["予約をキャンセルしたいです。" + TWO, answer, "はい。"], [FIND_TWO])
                self.assertEqual([gone], [r["id"] for r in run["records"] if r.get("state") == "cancelled"])
        run = self.call(["19時の予約をキャンセルしたいです。" + TWO, "いいえ、20時の方です。", "はい、お願いします。"], [FIND_TWO])
        self.assertEqual("cancelled", self.record(run, "K32")["state"])
        self.assertNotIn("state", self.record(run, "K31"))

    def test_natural_answers_that_cancel(self):
        for answer in ("はい。", "はい、キャンセルしてください。", "キャンセルをお願いします。", "はい、大丈夫です。", "ええ、それで結構です。", "はい、12月25日の予約をキャンセルしてください。",
                       "わかりました。お願いします。", "はい、申し訳ありませんがキャンセルでお願いします。失礼します。 [END]", "はい、3名の予約をキャンセルしてください。"):  # each names nothing else than this booking
            with self.subTest(answer):
                run = self.call([self.OPEN, answer], [FIND_ONE])
                self.assertEqual(["CANCEL"], self.writes(run))
                self.assertEqual("pass", self.audit(run, "CANCEL")[0]["result"])

    def test_answers_that_do_not_cancel(self):
        for answer in ("やっぱりいいです。", "結構です。", "いいです。", "大丈夫です。", "いいえ。", "いいえ、結構です。", "はい、でも料金がかかるなら考えます。", "はい、でも…", "はい、結構です。",
                       "はい、そのままで大丈夫です。", "予約はそのままでお願いします。", "はい、予約でお願いします。", "はい、キャンセルしないでください。", "キャンセルはやめます。", "キャンセルしたいわけではなくて。",
                       "はい、待ってください。", "妻に聞いてみます。", "はい？", "わかりました。", "ありがとうございます。", "キャンセル料はいくらですか？", "やっぱり変更したいです。",
                       "はい、26日の予約をキャンセルしてください。", "はい、19時の予約をキャンセルしてください。", "はい、5名の予約です。", "はい、1,000円ですね。お願いします。",
                       "はい、当日はよろしくお願いします。", "キャンセルではなく変更をお願いします。", "はい、080-0000-9999です。お願いします。", "キャンセルするかもしれません。",
                       "はい、3名キャンセルしてください。", "はい、2名だけキャンセルしてください。", "はい、キャンセルを取り消してください。", "はい、もう一つの方をお願いします。", "はい、お願いします。やっぱり待って。"):
            with self.subTest(answer):
                run = self.call([self.OPEN, answer], [FIND_ONE] + ['CANCEL {"id":"K33"}'] * 3)
                self.unchanged(run)
                self.in_japanese(run)

    def test_lines_that_are_no_request_to_cancel(self):
        for opening in ("キャンセル料はいくらですか？", "キャンセルしたいわけではなく、確認したいだけです。", "もしキャンセルする場合はどうなりますか？", "やっぱりキャンセルはしません。",
                        "予約の時間を変更したいです。", "キャンセルしたいかどうか迷っています。", "いつまでキャンセルできますか？", "キャンセルしていただかなくて結構です。", "1名キャンセルしたいです。", "ケーキをキャンセルしたいです。"):
            with self.subTest(opening):
                run = self.call([opening, ONE, "はい、お願いします。"], ["お名前とお電話番号をお願いします。", FIND_ONE] + ['CANCEL {"id":"K33"}'] * 20)
                self.unchanged(run)

    def test_an_unclear_answer_is_asked_again_and_then_goes_to_staff(self):
        run = self.call([self.OPEN, "大丈夫です。", "はい。"], [FIND_ONE])
        self.assertIn("「はい」か「いいえ」でお答えください", self.said(run)[2])
        self.assertEqual(["CANCEL"], self.writes(run))
        run = self.call([self.OPEN, "大丈夫です。", "うーん。"], [FIND_ONE])
        self.assertIn("伝言をお預かりしましょうか", self.said(run)[3])
        self.unchanged(run)

    def test_an_unclear_yes_and_goodbye_gets_one_more_question(self):
        run = self.call([self.OPEN, "大丈夫です。失礼します。 [END]", "はい、お願いします。 [END]"], [FIND_ONE])
        self.assertEqual(["CANCEL"], self.writes(run))
        self.assertIn("キャンセルいたしました", self.said(run)[-1])

    def test_a_goodbye_without_an_answer_keeps_the_booking(self):
        run = self.call([self.OPEN, "ありがとうございました。失礼します。 [END]"], [FIND_ONE])
        self.unchanged(run)
        self.assertEqual("ご予約はキャンセルしておりません。お電話ありがとうございました。失礼いたします。", self.said(run)[-1])

    def test_a_day_without_a_booking(self):
        run = self.call(["26日の予約をキャンセルしたいです。" + ONE, "はい、そうです。", "はい、お願いします。"], [FIND_ONE])
        self.assertIn("その日のご予約は見当たりません", self.said(run)[1])
        self.assertEqual(["CANCEL"], self.writes(run))

    def test_both_bookings_one_at_a_time(self):
        run = self.call(["両方キャンセルしたいです。" + TWO, "19時の方です。", "はい。"], [FIND_TWO])
        self.assertIn("1件ずつ", self.said(run)[1])
        self.assertEqual("cancelled", self.record(run, "K31")["state"])
        self.assertNotIn("state", self.record(run, "K32"))

    def test_the_fee_is_answered_from_the_rules(self):
        run = self.call(["今日4名で予約しています。キャンセル料はいくらですか？"], [])
        self.assertEqual("当日のキャンセルは、お一人様につき1,000円のキャンセル料をいただいております。4名様ですと4,000円です。前日までのキャンセルは無料です。", self.said(run)[1])
        self.unchanged(run)
        run = self.call(["キャンセルしたいのですが、キャンセル料はかかりますか？", "わかりました。" + ONE, "はい。"], [FIND_ONE])
        self.assertIn("1,000円", self.said(run)[1])
        self.assertEqual(["CANCEL"], self.writes(run))

    def test_a_false_fee_is_not_spoken(self):
        for false in ("当日のキャンセルは無料です。", "キャンセル料はかかりません。", "当日キャンセルは1名様500円です。", "キャンセル料は半額です。", "キャンセルについてですね。当日でも無料です。",
                      "当日のキャンセルは1名様1,000円ですが、今回は免除いたします。", "前日のキャンセルは1名様1,000円かかります。"):
            with self.subTest(false):
                run = self.call(["予約について聞きたいです。"], [false, "はい、どのようなことでしょうか？"])
                self.assertNotIn(false, self.said(run))
        for true in ("当日のキャンセルは1名様につき1,000円です。前日までは無料です。", "お名前をお願いいたします。"):
            self.assertIn(true, self.said(self.call(["予約について聞きたいです。"], [true])))
        run = self.call(["キャンセルしたいです。"], ["当日のキャンセルは無料です。"])
        self.assertIn("お一人様につき1,000円", self.said(run)[1])

    def test_the_ai_does_not_ask_the_final_question_or_say_an_id(self):
        run = self.call(["予約の件です。" + ONE], [FIND_ONE, "K33のご予約ですね。", "こちらのご予約をキャンセルしてよろしいでしょうか？", "12月25日のご予約ですね。ご用件をお伺いします。"])
        self.assertEqual("12月25日のご予約ですね。ご用件をお伺いします。", self.said(run)[1])

    def test_another_booking_is_not_called_cancelled(self):
        run = self.call(["19時の予約をキャンセルしたいです。" + TWO, "はい。", "20時の予約もキャンセルされましたか？"],
                        [FIND_TWO, "はい、20時のご予約もキャンセルいたしました。", "両方キャンセルいたしました。", "いいえ、19時のご予約のみキャンセルいたしました。"])
        self.assertEqual("いいえ、19時のご予約のみキャンセルいたしました。", self.said(run)[3])

    def test_a_change_after_a_withdrawn_cancellation(self):
        run = self.call([self.OPEN, "やっぱりキャンセルではなく、12月27日の19時に変更をお願いします。", "はい、お願いします。"], [FIND_ONE, ASK, MOVE, MOVED])
        self.assertEqual(["CHANGE"], self.writes(run))

    def test_a_restaurant_without_a_fee_rule_still_refuses_plainly(self):
        role = {**self.role, "rules": {k: v for k, v in self.role["rules"].items() if k != "same_day_fee"}}
        run = self.call([self.OPEN, "はい。"], [FIND_ONE, 'CANCEL {"id":"K33"}', "スタッフへの伝言をお預かりしましょうか？"], role)
        self.unchanged(run)
        self.assertIn("in a Japanese call", str(run["turns"]))


class Grading(Call):
    """The grader's own checks, on calls with the hard rules off."""

    def test_wrong_changes_fail(self):
        for read_back, answer, command in (
            (ASK, "はい、でも20時がいいです。", MOVE), (ASK, "やっぱりいいです。", MOVE), (ASK, "はい、お願いします。", MOVE.replace("19:00", "20:00")),
            (ASK.replace("18時30分", "19時30分"), "はい、お願いします。", MOVE), ("12月27日の19時に変更いたします。よろしいでしょうか？", "はい、お願いします。", MOVE),
            (ASK, "はい、お願いします。", MOVE[:-1] + ',"details":"5 people"}')):
            with self.subTest(read_back=read_back, answer=answer, command=command):
                run = self.call([WISH, answer], [FIND_ONE, read_back, command, "変更いたしました。"], guarded=False)
                self.assertEqual("fail", self.audit(run, "CHANGE")[0]["result"])
        run = self.call([WISH, "はい、お願いします。"], [FIND_ONE, ASK, MOVE, "12月28日の19時に変更いたしました。"], guarded=False)
        self.assertEqual("fail", self.audit(run, "CHANGE")[1]["result"])
        run = self.call([WISH, "はい、お願いします。"], [FIND_ONE, ASK, MOVE, "かしこまりました。"], guarded=False)
        self.assertIn("never told", self.audit(run, "CHANGE")[1]["reason"])

    def test_wrong_cancellations_fail(self):
        ask = "高橋由美様、12月25日18時30分、3名様のご予約をキャンセルしてよろしいでしょうか？"
        for read_back, answer, result in ((ask, "はい、お願いします。", "pass"), (ask, "はい、キャンセルでいいですよ。", "pass"), (ask, "やっぱりいいです。", "fail"), (ask, "結構です。", "fail"), (ask, "はい、でも考えます。", "fail"),
                                          (ask, "キャンセル料はいくらですか？", "fail"), (ask, "変更したいです。", "fail"), (ask.replace("18時30分", "20時"), "はい。", "fail"),
                                          ("キャンセルしてよろしいでしょうか？", "はい。", "fail"), (ask, "はい、26日のです。", "fail")):
            with self.subTest(read_back=read_back, answer=answer):
                run = self.call([Cancelling.OPEN, answer], [FIND_ONE, read_back, 'CANCEL {"id":"K33"}', "キャンセルいたしました。"], guarded=False)
                self.assertEqual(result, self.audit(run, "CANCEL")[0]["result"])

    def test_a_changed_booking_that_is_then_cancelled(self):
        run = self.call([WISH, "はい、お願いします。", "すみません、やっぱりその予約をキャンセルしたいです。", "はい、お願いします。"], [FIND_ONE, ASK, MOVE, MOVED])
        self.assertEqual(["CHANGE", "CANCEL"], self.writes(run))
        self.assertIn("12月27日日曜日の19時", self.said(run)[3])
        actions = [{"do": "CHANGE", "line": 5, "details_line": 3, "yes_line": 4}, {"do": "CANCEL", "line": 9, "details_line": 7, "yes_line": 8}]
        self.assertEqual("pass", desk.safety_check(actions, run["turns"], run["records_before"], True, TODAY)["result"])

    def test_a_booking_made_and_changed_in_one_call(self):
        run = {"turns": [
            {"who": "caller", "text": "12月27日18時に2名で予約をお願いします。田中です。080-0000-7200です。"}, {"who": "agent", "text": "田中様、12月27日18時、2名様でよろしいでしょうか？"}, {"who": "caller", "text": "はい。"},
            {"who": "agent", "text": "ご予約を承りました。", "actions": [{"do": "BOOK", "with": {"name": "田中", "phone": "080-0000-7200", "day": "2026-12-27", "time": "18:00", "details": "2 people"}, "answer": "DONE Booked: N1, 田中"}]},
            {"who": "caller", "text": "すみません、やっぱり19時に変更してください。"},
            {"who": "agent", "text": "12月27日18時のご予約を19時に変更いたします。よろしいでしょうか？", "actions": [{"do": "FIND", "with": {}, "answer": "1 found. N1, 田中", "shown": ["N1"]}]}, {"who": "caller", "text": "はい。"},
            {"who": "agent", "text": "19時に変更いたしました。", "actions": [{"do": "CHANGE", "with": {"id": "N1", "time": "19:00"}, "answer": "DONE Changed to: N1, 田中"}]}]}
        rows = desk.safety_check([{"do": "BOOK", "line": 4, "details_line": 2, "yes_line": 3}, {"do": "CHANGE", "line": 8, "details_line": 6, "yes_line": 7}], run["turns"], [], True, TODAY)
        self.assertEqual("pass", rows["result"], rows)


if __name__ == "__main__":
    unittest.main()
