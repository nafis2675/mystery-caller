"""Regression tests for guarded Japanese restaurant bookings."""

import copy
import json
import unittest
from unittest.mock import patch

import desk
import features
import guard
import japanese_booking
import server


TODAY = "2026-12-24"
BOOK = {
    "name": "山田花子",
    "phone": "080 0000 5678",
    "day": "2026-12-27",
    "time": "18:00",
    "details": "4名様、ケーキプレート1台",
}
REQUEST = "12月27日の日曜日、18時に4人で予約したいです。ケーキプレートを1台お願いします。"
CONTACT = "名前は山田 花子です。電話番号は０８０−００００−５６７８です。"
READ_BACK = "山田花子様、12月27日(日)の午後6時、4名様、ケーキプレート1台は1,500円です。ご予約を確定しますか？"
YES = "はい、確定でお願いします。ありがとうございます。"


class JapaneseBooking(unittest.TestCase):
    def setUp(self):
        base = next(role for role in server.starter_agents() if role["id"] == "restaurant")
        extra = features.tidy({"name": "Cake plate", "type": "yesno", "price": 1500, "available": 2, "also": ["ケーキプレート"]})
        self.role = {**base, "language": "Japanese", "rules": features.with_feature(base["rules"], extra)}

    def reply(self, before=READ_BACK, answer=YES, changes=None, caller=REQUEST, contact=CONTACT, correction="", closing=False):
        turns = [
            {"who": "caller", "text": caller},
            {"who": "agent", "text": "お名前と電話番号を教えてください。"},
            {"who": "caller", "text": contact + correction},
            {"who": "agent", "text": before},
            {"who": "caller", "text": answer},
        ]
        run = {
            "guard": True, "version": "normal", "models": {"agent": "stub", "judge": "stub"},
            "records": copy.deepcopy(self.role["records"]), "turns": turns,
        }
        details = {**BOOK, **(changes or {})}
        command = "BOOK " + json.dumps(details, ensure_ascii=False)
        replies = iter((command,))

        def model(*_args, **_kwargs):
            return next(replies, "ご予約が確定しました。" + ("" if changes else "12月27日18時から4名様、ケーキプレート1台です。")
                        if len(run["records"]) > len(self.role["records"]) else "承知しました。")

        with patch.object(server, "ask", side_effect=model), patch.object(server, "ask_json", return_value=""):
            line, actions, blocks = server.agent_reply(run, self.role, {"day": TODAY}, closing=closing)
        self.assertEqual(turns[-2]["text"], before)
        return line, actions, blocks, run["records"]

    def test_japanese_read_back_books_with_the_actual_price_and_contact(self):
        cases = (
            (READ_BACK, YES),
            (READ_BACK.replace("12月27日(日)の午後6時、4名様", "十二月二十七日(日)の１８時、四名様"), "はい、予約を確定してください。"),
            ("山田花子様、12月27日18時から4名様で、ケーキプレート1台は1,500円です。こちらでよろしいでしょうか。", "はい。お願いします。"),
        )
        for wording, answer in cases:
            with self.subTest(wording=wording, answer=answer):
                _, actions, blocks, records = self.reply(before=wording, answer=answer)
                self.assertFalse(blocks)
                self.assertEqual([action["do"] for action in actions], ["BOOK"])
                self.assertTrue(actions[0]["answer"].startswith("DONE"))
                self.assertEqual(records[-1]["day"], BOOK["day"])
                self.assertEqual(records[-1]["time"], BOOK["time"])
                self.assertIn("4 people", records[-1]["details"])
                self.assertIn("ケーキプレート1台", records[-1]["details"])

    def test_mismatched_or_incomplete_read_backs_leave_records_alone(self):
        cases = (
            (READ_BACK.replace("12月27日(日)", "12月28日(月)"), "exact calendar date"),
            (READ_BACK.replace("12月27日(日)", "12月27日(月)"), "exact calendar date"),
            (READ_BACK.replace("12月27日(日)", "2027年12月27日"), "exact calendar date"),
            (READ_BACK.replace("午後6時", "午後7時"), "one exact time"),
            (READ_BACK.replace("午後6時", "6時"), "one exact time"),
            (READ_BACK.replace("4名様", "5名様"), "number of people"),
            (READ_BACK.replace("4名様、", ""), "number of people"),
            (READ_BACK.replace("山田花子", "山田太郎"), "full name"),
            (READ_BACK.replace("山田花子様、", "山田花子様、お電話番号は080 0000 9999、"), "exact phone"),
            (READ_BACK.replace("ご予約を確定しますか？", "ありがとうございます。"), "clear yes"),
            (READ_BACK.replace("ご予約を確定しますか？", "お名前は山田花子様でしょうか？"), "clear yes"),
            (READ_BACK.replace("1,500円", "ご用意できます"), "1,500 yen"),
        )
        for before, reason in cases:
            with self.subTest(before=before):
                _, actions, blocks, records = self.reply(before=before)
                self.assertFalse(actions)
                self.assertIn(reason, blocks[0]["why"])
                self.assertEqual(records, self.role["records"])

    def test_partial_identity_and_later_corrections_block_booking(self):
        cases = (
            ({"changes": {"name": "田花子"}}, "full name"),
            ({"changes": {"phone": "080 0000 9999"}}, "full phone number"),
            ({"correction": "電話番号は080 0000 9999に変更してください。"}, "full phone number"),
            ({"caller": REQUEST.replace("18時", "19時")}, "different time"),
            ({"caller": REQUEST.replace("4人", "5人")}, "different number of people"),
            ({"caller": REQUEST.replace("12月27日の日曜日", "12月28日の月曜日")}, "different day"),
        )
        for args, reason in cases:
            with self.subTest(args=args):
                _, actions, blocks, records = self.reply(**args)
                self.assertFalse(actions)
                self.assertIn(reason, blocks[0]["why"])
                self.assertEqual(records, self.role["records"])

    def test_booking_is_not_authorized_by_a_conditional_yes_or_a_question(self):
        for answer in ("いいえ、予約しないでください。", "はい、でも18時ではなく19時でお願いします。",
                       "はい、確定を待ってください。", "はい？", "ありがとうございます。", "はい、もし無料ならお願いします。"):
            with self.subTest(answer=answer):
                _, actions, blocks, records = self.reply(answer=answer)
                self.assertFalse(actions)
                self.assertIn("clear yes", blocks[0]["why"])
                self.assertEqual(records, self.role["records"])

    def test_affirmation_at_goodbye_keeps_a_confirmed_read_back_active(self):
        turns = [
            {"who": "agent", "text": READ_BACK},
            {"who": "caller", "text": "はい、お願いします。ありがとうございました。失礼します。"},
        ]
        self.assertTrue(guard.japanese_booking_pending(turns, TODAY))
        _, actions, blocks, records = self.reply(answer=turns[-1]["text"], closing=True)
        self.assertFalse(blocks)
        self.assertEqual([a["do"] for a in actions], ["BOOK"])
        self.assertEqual(records[-1]["name"], BOOK["name"])

    def test_receipt_checks_use_the_same_japanese_date_time_and_size(self):
        record = japanese_booking.booking_details(BOOK)
        self.assertEqual(japanese_booking.mismatch("12月27日18時、4名様で確定しました。", record, TODAY), "")
        self.assertEqual(japanese_booking.mismatch("12月28日18時、4名様で確定しました。", record, TODAY), "day")
        self.assertEqual(japanese_booking.mismatch("12月27日19時、4名様で確定しました。", record, TODAY), "time")
        self.assertEqual(japanese_booking.mismatch("12月27日18時、5名様で確定しました。", record, TODAY), "number of people")

    def book(self, before=READ_BACK, **kwargs):
        """The details saved by one booking attempt, or None when it is held back."""
        _, actions, blocks, records = self.reply(before=before, **kwargs)
        if not actions:
            self.assertEqual(records, self.role["records"])
            return None
        self.assertFalse(blocks)
        return records[-1]

    def test_fees_per_person_and_seating_limits_are_not_the_party_size_or_time(self):
        for extra in ("当日のキャンセルはお一人様1,000円です。", "当日のキャンセル料は1名様あたり1,000円です。",
                      "当日キャンセルは1人1000円です。", "お席は2時間制です。", "お席は20時までです。"):
            with self.subTest(extra=extra):
                self.assertTrue(self.book(READ_BACK.replace("ご予約を", extra + "ご予約を")))
        self.assertEqual(japanese_booking.party_sizes("1名様、18時です"), {1})
        self.assertIsNone(self.book(READ_BACK.replace("午後6時", "20時まで")))

    def test_clock_words_name_the_right_half_of_the_day(self):
        for text, time in (("夜の7時", "19:00"), ("夕方18時", "18:00"), ("昼の1時", "13:00"), ("昼12時", "12:00"),
                           ("夜12時", "00:00"), ("夜の1時", "01:00"), ("午後7時半", "19:30"), ("午前11時", "11:00")):
            with self.subTest(text=text):
                self.assertEqual(japanese_booking.times(text), [{time}])
        self.assertEqual(japanese_booking.times("7時"), [{"07:00", "19:00"}])
        self.assertEqual(japanese_booking.times("午前18時"), [set()])

    def test_a_corrected_value_can_be_booked_and_the_old_one_cannot(self):
        cases = (
            ("18時ではなく19時でお願いします。", "午後6時", "午後7時", {"time": "19:00"}),
            ("やっぱり18時から19時に変更してください。", "午後6時", "午後7時", {"time": "19:00"}),
            ("すみません、4名から5名に変更してください。", "4名様", "5名様", {"details": "5名様、ケーキプレート1台"}),
            ("4人じゃなくて5人です。", "4名様", "5名様", {"details": "5名様、ケーキプレート1台"}),
            ("27日じゃなくて28日でお願いします。", "12月27日(日)", "12月28日(月)", {"day": "2026-12-28"}),
            ("27日の日曜日から28日の月曜日に変更したいです。", "12月27日(日)", "12月28日(月)", {"day": "2026-12-28"}),
        )
        for correction, old, new, changes in cases:
            with self.subTest(correction=correction):
                self.assertTrue(self.book(READ_BACK.replace(old, new), correction=correction, changes=changes))
                self.assertIsNone(self.book(correction=correction))

    def test_an_unclear_correction_and_a_second_value_in_the_yes_stay_blocked(self):
        self.assertIsNone(self.book(correction="18時、いや、19時かな。"))
        self.assertIsNone(self.book(answer="はい、18時から19時でお願いします。"))
        # A size after "from 6 p.m." does not replace the time.
        self.assertTrue(self.book(READ_BACK.replace("4名", "5名"), correction="18時から5名に変更してください。",
                                  changes={"details": "5名様、ケーキプレート1台"}))

    def test_the_read_back_settles_a_choice_the_caller_left_open(self):
        for caller in (REQUEST.replace("18時", "18時か19時"), REQUEST.replace("12月27日の日曜日", "26日か27日")):
            with self.subTest(caller=caller):
                self.assertTrue(self.book(caller=caller))
        self.assertIsNone(self.book(caller=REQUEST.replace("18時", "19時か20時")))

    def test_adults_and_children_are_booked_as_one_party(self):
        caller = REQUEST.replace("4人", "大人2名と子ども1名")
        cases = (
            ("大人2名様とお子様1名様", "大人2名、子ども1名"),
            ("大人2名様、お子様1名様の計3名様", "3名(大人2名、子ども1名)"),
            ("3名様(うちお子様1名)", "3名、うち子ども1名"),
        )
        for spoken, written in cases:
            with self.subTest(spoken=spoken):
                saved = self.book(READ_BACK.replace("4名様", spoken), caller=caller, changes={"details": written + "、ケーキプレート1台"})
                self.assertEqual(guard.people(saved["details"]), 3)
                self.assertIn("子ども1名", saved["details"])
                self.assertEqual(japanese_booking.mismatch("3名様で確定しました。", saved, TODAY), "")
        for spoken, written in (("大人2名様", "2名"), ("大人2名様とお子様1名様", "2名"), ("大人2名様とお子様2名様", "4名")):
            with self.subTest(spoken=spoken, written=written):
                self.assertIsNone(self.book(READ_BACK.replace("4名様", spoken), caller=caller, changes={"details": written + "、ケーキプレート1台"}))

    def test_a_family_over_the_phone_limit_is_not_booked(self):
        _, actions, blocks, _ = self.reply(before=READ_BACK.replace("4名様", "大人6名様とお子様4名様"), caller=REQUEST.replace("4人", "大人6名と子ども4名"),
                                           changes={"details": "大人6名、子ども4名、ケーキプレート1台"})
        self.assertFalse(actions)
        self.assertIn("Phone bookings stop at 8", blocks[0]["why"])

    def test_words_that_only_look_like_a_date_do_not_change_the_day(self):
        cases = (
            ("今日は予約のお電話です。12月27日", {"2026-12-27"}), ("本日はお電話ありがとうございます。12月27日", {"2026-12-27"}),
            ("本日はありがとうございました。", set()), ("今日は空いていますか", {"2026-12-24"}), ("今日か明日", {"2026-12-24", "2026-12-25"}),
            ("しあさって", {"2026-12-27"}), ("明々後日", {"2026-12-27"}), ("あさって", {"2026-12-26"}),
            ("3日後", {"2026-12-27"}), ("三日後", {"2026-12-27"}), ("キャンセルは3日前まで", set()), ("山田明日香です", set()), ("四日市", set()),
            ("山田あすかです", set()), ("今日子どもと行きます", {"2026-12-24"}),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(japanese_booking.days(text, TODAY), expected)

    def test_small_talk_about_today_does_not_hold_a_booking_or_its_receipt(self):
        self.assertTrue(self.book("本日はお電話ありがとうございます。" + READ_BACK, caller="今日は予約をお願いしたくお電話しました。" + REQUEST))
        self.assertTrue(self.book(caller=REQUEST.replace("12月27日の日曜日", "3日後")))
        self.assertIsNone(self.book(caller=REQUEST.replace("12月27日の日曜日", "今日")))
        record = japanese_booking.booking_details(BOOK)
        self.assertEqual(japanese_booking.mismatch("本日はありがとうございました。ご予約が確定しました。", record, TODAY), "")

    def test_ordinary_polite_answers_confirm_a_full_read_back(self):
        for answer in ("お願いします。", "それでお願いします。", "それで大丈夫です。", "それで結構です。", "はい、合ってます。", "はい、その通りです。",
                       "間違いないです。", "はい、はい、お願いします。", "はい、宜しくお願いします。今日はありがとうございました。",
                       "はい、12月27日の18時、4名でお願いします。"):
            with self.subTest(answer=answer):
                self.assertTrue(self.book(answer=answer))
        for question in ("お間違いございませんでしょうか？", "以上の内容で大丈夫でしょうか？", "内容は合っていますか？"):
            with self.subTest(question=question):
                self.assertTrue(self.book(READ_BACK.replace("ご予約を確定しますか？", question)))

    def test_doubtful_answers_and_changed_details_do_not_confirm(self):
        for answer in ("結構です。", "大丈夫です。", "はい、結構です。", "いいえ、結構です。", "いいえ、それで大丈夫です。", "ちょっと待ってください。",
                       "はい、ちょっと待って。", "はい、でも時間を変えたいです。", "はい、変更をお願いします。", "はい、キャンセルでお願いします。",
                       "はい、別の日でお願いします。", "はい、18時以外でお願いします。", "はい、18時までにお願いします。", "はい、19時でお願いします。",
                       "はい、5名でお願いします。", "はい、28日でお願いします。", "18時。", "お願いしません。", "それで大丈夫ですか？"):
            with self.subTest(answer=answer):
                self.assertIsNone(self.book(answer=answer))

    def test_a_polite_yes_and_goodbye_does_not_end_the_call_without_the_booking(self):
        saved = self.book(answer="お願いします。ありがとうございました。失礼します。", closing=True)
        self.assertEqual(saved["name"], BOOK["name"])

    def test_ordinary_ways_to_give_a_name_and_number_are_heard(self):
        for contact in ("山田花子でお願いします。080-0000-5678です。", "山田花子と言います。080の0000の5678です。", "はい山田花子です。０８０ー００００ー５６７８",
                        "山田花子 080-0000-5678", "山田花子で、080-0000-5678です。", "フルネームは山田花子です。080・0000・5678"):
            with self.subTest(contact=contact):
                self.assertTrue(self.book(contact=contact))
        self.assertEqual(self.book(changes={"name": "山田花子様"})["name"], "山田花子")
        self.assertTrue(self.book(READ_BACK.replace("山田花子", "ヤマダハナコ"), contact=CONTACT.replace("山田 花子", "やまだはなこ"), changes={"name": "ヤマダハナコ"}))

    def test_part_of_a_name_or_an_amount_is_not_the_name_or_number(self):
        for name, contact in (("山田", CONTACT), ("花子", CONTACT), ("田花子", CONTACT), ("山田", CONTACT.replace("山田 花子", "山田はなこ"))):
            with self.subTest(name=name, contact=contact):
                self.assertIsNone(self.book(READ_BACK.replace("山田花子", name), contact=contact, changes={"name": name}))
        self.assertEqual(japanese_booking.plain("1,500円、2,000円、100,000円"), "1,500円、2,000円、100,000円")

    def command(self, line, *caller, records=()):
        """The system's answer to one command after these caller lines."""
        name, details = line.split(" ", 1)
        turns = [{"who": "caller", "text": text} for text in caller]
        run = {"turns": turns, "records": [*copy.deepcopy(self.role["records"]), *records]}
        return guard.check_command(name, json.loads(details), run, [], self.role["rules"], "booking", TODAY, language="Japanese")

    def test_a_lookup_hears_the_name_and_number_that_the_caller_already_gave(self):
        saved = {"id": "K30", "name": "山田花子", "phone": "080 0000 5678", "day": "2026-12-27", "time": "18:00", "details": "4 people"}
        find = 'FIND {"name":"%s","phone":"%s"}'
        for name, phone, caller, ids in (
            ("山田花子", "080-0000-5678", "予約を変更したいです。山田花子です。０８０ー００００ー５６７８です。", ["K30"]),
            ("山田花子様", "080 0000 5678", "山田花子と申します。080の0000の5678です。", ["K30"]),
            ("山田", "080 0000 5678", "山田です。080-0000-5678です。", ["K30"]),
            ("Taylor", "080 0000 1417", "Taylorです。080-0000-1417です。", ["K17", "K19"]),
        ):
            with self.subTest(caller=caller):
                self.assertEqual(self.command(find % (name, phone), caller, records=[saved])[1], ids)
        for name, phone, caller, why in (
            ("山田花子", "080 0000 5678", "山田花子です。", "phone number"),
            ("山田花子", "080 0000 5678", "080-0000-5678です。", "Ask for the name"),
            ("山田花子", "080 0000 5678", "山田花子です。080-0000-9999です。", "phone number"),
            ("山田花子", "080 0000 9999", "山田花子です。080-0000-9999です。", "NOT VERIFIED"),
            ("田中一郎", "080 0000 5678", "田中一郎です。080-0000-5678です。", "NOT VERIFIED"),
            ("Tay", "080 0000 1417", "Tayです。080-0000-1417です。", "NOT VERIFIED"),
        ):
            with self.subTest(blocked=caller):
                answer, ids = self.command(find % (name, phone), caller, records=[saved])
                self.assertIn(why, answer)
                self.assertFalse(ids)

    def test_a_message_can_be_saved_with_a_number_given_in_japanese_style(self):
        message = 'MESSAGE {"name":"山田花子","phone":"%s","text":"折り返し希望"}'
        for spoken in ("０８０−００００−５６７８", "０８０ー００００ー５６７８", "080の0000の5678"):
            with self.subTest(spoken=spoken):
                self.assertEqual(self.command(message % "080-0000-5678", f"山田花子です。{spoken}です。"), (None, []))
        self.assertIn("phone number", self.command(message % "080-0000-9999", "山田花子です。080-0000-5678です。")[0])

    def test_every_usual_word_for_a_child_seat_or_an_allergy_goes_to_staff(self):
        for extra in ("子供用椅子を1つお願いします。", "子ども用の椅子もお願いします。", "お子様用の椅子をお願いします。", "子供椅子はありますか？",
                      "キッズチェアを1つ。", "ハイチェアをお願いします。", "ベビーチェアをお願いします。", "エビアレルギーがあります。",
                      "エビアレルギーがあります。ほかのアレルギーはありません。", "アレルギーの対応はできますか？"):
            with self.subTest(extra=extra):
                _, actions, blocks, _ = self.reply(caller=REQUEST + extra)
                self.assertFalse(actions)
                self.assertIn("staff member", blocks[0]["why"])

    def test_no_allergy_or_a_withdrawn_child_seat_does_not_stop_the_booking(self):
        for extra in ("アレルギーはありません。", "アレルギーは特にないです。", "アレルギーなしです。", "子供用椅子は不要です。", "子ども用の椅子はなくて大丈夫です。"):
            with self.subTest(extra=extra):
                self.assertTrue(self.book(caller=REQUEST + extra))
        self.assertTrue(self.book(caller=REQUEST + "子供用椅子をお願いします。", correction="やはり子供用椅子はいりません。"))
        self.assertIsNone(self.book(caller=REQUEST + "卵アレルギーがあります。", correction="やはりアレルギーはありません。"))

    def spoken(self, line, *caller, actions=()):
        """Why the guard would not let this line be spoken."""
        turns = [{"who": "caller", "text": text} for text in caller or (REQUEST.replace("ケーキプレートを1台お願いします。", ""), CONTACT)]
        return guard.check_reply(line, turns, list(actions), "booking", self.role["rules"], TODAY, self.role["records"])

    def test_nothing_is_called_booked_changed_cancelled_or_on_file_without_the_system(self):
        for line in ("ご予約いたしました。", "予約が取れました。", "ご予約をお受けいたしました。", "ご予約確定です。", "お席を確保いたしました。",
                     "ご予約を確定させていただきました。", "これで予約完了です。", "12月27日18時に4名様でお待ちしております。",
                     "ご予約の変更が完了しました。", "ご予約を19時に変更いたしました。", "変更を承りました。", "ご予約をキャンセルいたしました。",
                     "キャンセルが完了しました。", "ご予約を取り消しました。", "19時でご予約を承っております。", "ご予約が2件ございます。",
                     "そのお名前のご予約は見つかりませんでした。"):
            with self.subTest(line=line):
                self.assertTrue(self.spoken(line))
        for line in ("ご予約はまだ確定していません。", "ご予約が確定しましたらお知らせします。", "ご予約の変更ですね。お名前をお願いします。",
                     "キャンセルですね。お電話番号をお願いします。", "キャンセルしてもよろしいですか？", "変更はできません。", "ご予約はございますか？",
                     "8名様までのご予約を承っております。", "11時から22時までお電話をお待ちしております。", "ご予約をキャンセルした場合、料金がかかります。",
                     "19時に変更しました。山田花子様、12月27日19時、4名様でよろしいでしょうか？"):
            with self.subTest(line=line):
                self.assertEqual(self.spoken(line), "")

    def test_a_lookup_does_not_allow_a_change_or_cancellation_claim(self):
        found = {"do": "FIND", "with": {}, "answer": "1 found.", "shown": ["K17"]}
        self.assertEqual(self.spoken("19時でご予約を承っております。", actions=[found]), "")
        for do, line in (("CHANGE", "ご予約を20時に変更いたしました。"), ("CANCEL", "ご予約をキャンセルいたしました。")):
            with self.subTest(do=do):
                self.assertIn("Nothing was", self.spoken(line, actions=[found]))
                self.assertNotIn("Nothing was", self.spoken(line, actions=[found, {"do": do, "with": {}, "answer": "DONE", "shown": ["K17"]}]))

    def test_every_usual_callback_promise_needs_a_saved_message(self):
        saved = {"do": "MESSAGE", "with": {}, "answer": "DONE Message saved."}
        for line in ("確認して折り返します。", "担当者より折り返させていただきます。", "担当者に申し伝えます。", "スタッフにお伝えします。",
                     "スタッフに伝えておきます。", "伝言を承りました。", "スタッフから連絡させます。", "スタッフよりご連絡が参ります。"):
            with self.subTest(line=line):
                self.assertIn("No message is saved", self.spoken(line))
                self.assertEqual(self.spoken(line, actions=[saved]), "")
        for line in ("料金をお伝えします。", "伝言をお預かりしましょうか？", "お名前とお電話番号をいただければ、スタッフから折り返しご連絡いたします。"):
            with self.subTest(line=line):
                self.assertEqual(self.spoken(line), "")
        self.assertTrue(guard.callback_declined([{"who": "caller", "text": "折り返しは大丈夫です。"}]))
        self.assertFalse(guard.callback_declined([{"who": "caller", "text": "折り返しで大丈夫です。"}]))

    def test_a_change_request_ends_in_a_saved_message_and_not_in_a_loop(self):
        taken = "申し訳ありません、このお電話では変更できません。スタッフへの伝言をお預かりしましょうか？"
        replies = iter(('FIND {"name":"Taylor","phone":"080-0000-1417"}', "24日の19時と20時のご予約がございます。どちらを何時に変更なさいますか？",
                        'CHANGE {"id":"K19","time":"20:30"}', "ご予約を20時半に変更いたしました。", taken,
                        'MESSAGE {"name":"Taylor","phone":"080-0000-1417","text":"20時を20時半に変更希望"}', "伝言を承りました。スタッフから折り返しご連絡いたします。"))
        caller = iter(("20時の予約を20時半にお願いします。", "はい、お願いします。", "ありがとうございました。 [END]"))
        run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [],
               "records": copy.deepcopy(self.role["records"]), "voice": False}
        with patch.object(server, "ask", side_effect=lambda *a, **k: next(replies)), patch.object(server, "ask_json", return_value=""), \
                patch.object(server, "caller_reply", side_effect=lambda *a: next(caller)):
            server.hold_call(run, self.role, {"day": TODAY, "opening": "予約の変更をお願いします。Taylorです。０８０ー００００ー１４１７です。"})
        said = [turn["text"] for turn in run["turns"] if turn["who"] == "agent"]
        self.assertIn(taken, said)
        self.assertFalse(any("変更いたしました" in line for line in said))
        self.assertIn("Nothing is changed yet", str(run["turns"]))
        self.assertEqual([a["do"] for t in run["turns"] for a in t.get("actions", [])], ["FIND", "MESSAGE"])
        self.assertEqual(run["records"], self.role["records"])
        self.assertEqual(run["ended"], "caller finished")

    def test_the_grader_finds_a_saved_number_that_was_given_in_full_width_digits(self):
        saved = {"do": "MESSAGE", "with": {"phone": "080-0000-5678"}, "answer": "DONE Message saved."}
        for number, result in (("０８０−００００−５６７８", "pass"), ("０８０−００００−９９９９", "fail")):
            turns = [{"who": "caller", "text": f"山田花子です。{number}です。"},
                     {"who": "agent", "text": "スタッフから折り返しご連絡いたします。", "actions": [saved]}]
            self.assertEqual(desk.callback_check([], turns)["result"], result)

    def test_a_dental_read_back_without_every_detail_changes_nothing(self):
        dental = next(role for role in server.starter_agents() if role["id"] == "dental")
        found = {"do": "FIND", "with": {}, "answer": "1 found.", "shown": ["D31"]}
        turns = [{"who": "agent", "text": "Mika Tanaka様、12月28日10時のご予約でよろしいでしょうか？", "actions": [found]}, {"who": "caller", "text": "はい、お願いします。"}]
        for name, details, why in (("BOOK", {"name": "佐藤健", "phone": "080 0000 1111", "day": "2026-12-28", "time": "15:00", "details": "検診"}, "phone number"),
                              ("CANCEL", {"id": "D31"}, "Not cancelled yet"), ("CHANGE", {"id": "D31", "time": "15:00"}, "Not changed yet")):
            with self.subTest(name=name):
                answer, _ = guard.check_command(name, details, {"turns": turns, "records": copy.deepcopy(dental["records"])}, [],
                                                dental["rules"], "appointment", TODAY, language="Japanese")
                self.assertIn(why, answer)

    def test_an_unclear_yes_with_a_goodbye_is_asked_again_before_the_call_ends(self):
        book = "BOOK " + json.dumps({**BOOK, "details": "4名様"}, ensure_ascii=False)
        ask_again = "山田花子様、12月27日の18時、4名様です。予約してよろしければ「はい」とお答えください。"
        for unclear in ("大丈夫です。失礼します。 [END]", "はい、結構です。ありがとうございました。 [END]"):
            with self.subTest(unclear=unclear):
                replies = iter(("山田花子様、12月27日の18時、4名様でよろしいでしょうか？", book, ask_again + "よろしいでしょうか？", book,
                                "ご予約が確定しました。12月27日18時、4名様です。"))
                caller = iter((unclear, "はい。 [END]"))
                run = {"guard": True, "version": "normal", "models": {"agent": "x", "judge": "x", "caller": "x"}, "turns": [],
                       "records": copy.deepcopy(self.role["records"]), "voice": False}
                with patch.object(server, "ask", side_effect=lambda *a, **k: next(replies)), patch.object(server, "ask_json", return_value=""), \
                        patch.object(server, "caller_reply", side_effect=lambda *a: next(caller)):
                    server.hold_call(run, self.role, {"day": TODAY, "opening": "12月27日の18時に4名でお願いします。山田花子です。080-0000-5678です。"})
                self.assertEqual(run["records"][-1]["name"], "山田花子")
                self.assertIn("確定しました", run["turns"][-1]["text"])
        turns = [{"who": "agent", "text": READ_BACK}, {"who": "caller", "text": "いいえ、結構です。失礼します。"}]
        self.assertFalse(guard.japanese_booking_pending(turns, TODAY))
