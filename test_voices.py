"""How numbers, times and dates are read aloud."""
import unittest

import voices


class Words(unittest.TestCase):
    def test_natural(self):
        for text, said in (("It's 080 0000 1417.", "It's oh eight oh, oh oh oh oh, one four one seven."),
                           ("080\u20110000\u20111417", "oh eight oh, oh oh oh oh, one four one seven"),
                           ("+81 80 0000 1417", "oh eight oh, oh oh oh oh, one four one seven"),
                           ("At 19:00, or 8:30 p.m. tomorrow", "At 7 PM, or 8 30 PM tomorrow"), ("See you at 7 p.m. Bye.", "See you at 7 PM. Bye."),
                           ("On 2026-12-25", "On 25 December"), ("Order PC-4471", "Order P C four four seven one"),
                           ("The fee is 4,000 yen for 4 people.", "The fee is four thousand yen for 4 people."),
                           ("1,500 yen each, 4500 yen total", "one thousand five hundred yen each, four thousand five hundred yen total"), ("ケーキは1,500円です", "ケーキは1,500円です"), ("Yes \u2014 please", "Yes, please")):
            self.assertEqual(voices.natural(text), said)


if __name__ == "__main__":
    unittest.main()
