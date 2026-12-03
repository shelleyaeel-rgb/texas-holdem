import random
import unittest
from itertools import combinations

from bots import BOT_NAMES, SKILL, STYLE, choose_action, generate_profiles, opponent_names


class BotTests(unittest.TestCase):
    def setUp(self):
        self.profile = dict.fromkeys((*STYLE, *SKILL), 50)
        self.view = {
            "actor": 0, "names": ["甲", "乙", "丙"], "stacks": [990, 980, 980],
            "street": "preflop", "hole": ["As", "Ah"], "board": [],
            "folded": [False] * 3, "button": 0, "big_blind": 20,
            "current_bet": 20, "pot": 50, "events": [],
            "legal": {"can_raise": True, "min_raise_to": 40, "max_raise_to": 1000, "to_call": 10},
        }

    def test_profiles_are_distinct_and_repeatable(self):
        names = opponent_names("林川", 39)
        self.assertEqual(len(set(names)), 39)
        self.assertNotIn("林川", names)
        self.assertEqual(opponent_names("玩家", 4), BOT_NAMES[:4])
        draw = lambda seed: generate_profiles(names, random.Random(seed))
        first = draw(10)
        self.assertEqual(first, draw(10))
        self.assertNotEqual(first, draw(11))
        for ratings in first.values():
            self.assertEqual(set(ratings), set(STYLE + SKILL))
            self.assertTrue(all(0 <= value <= 100 for value in ratings.values()))
        for a, b in combinations(first.values(), 2):
            self.assertGreaterEqual(max(abs(a[k] - b[k]) for k in STYLE), 15)

    def test_short_all_in_is_only_raise_available(self):
        self.view["legal"].update(max_raise_to=32)
        self.view["stacks"][0] = 22
        actions = [choose_action(self.view, self.profile, random.Random(i)) for i in range(100)]
        self.assertIn(("raise", 32), actions)
        self.assertTrue(all(amount == 32 for action, amount in actions if action == "raise"))

    def test_raise_not_reopened_and_check_is_free(self):
        self.view["legal"].update(can_raise=False, to_call=0)
        self.view["hole"] = ["7s", "2d"]
        for i in range(100):
            self.assertEqual(choose_action(self.view, self.profile, random.Random(i)), ("check", None))

    def test_raising_reflects_temperament(self):
        def raises(aggression):
            profile = dict(self.profile, aggression=aggression)
            return sum(choose_action(self.view, profile, random.Random(seed))[0] == "raise"
                       for seed in range(150))
        self.assertGreater(raises(95) - raises(5), 45)

    def test_river_nuts_does_not_fold_to_shove(self):
        self.view.update(street="river", board=["Qs", "Js", "Ts", "4h", "2c"],
                         hole=["As", "Ks"], stacks=[990, 0, 0], pot=2000)
        self.view["legal"].update(can_raise=False, to_call=990)
        for i in range(12):
            self.assertEqual(choose_action(self.view, self.profile, random.Random(i)), ("call", None))


if __name__ == "__main__":
    unittest.main()
