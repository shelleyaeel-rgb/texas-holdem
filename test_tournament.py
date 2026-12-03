import itertools
import json
import unittest
from unittest.mock import patch

from tournament import Tournament, balance_tables, _elimination_ranks


def play_passive(hand, names, choose_bot):
    while not hand.done:
        hand.act("call" if hand.legal()["to_call"] else "check")


class TournamentTests(unittest.TestCase):
    def test_rebalance_keeps_unique_seats_and_blind_order(self):
        groups = [[1, 2, 3, 4, 5], [6, 7]]
        result = balance_tables(groups)
        self.assertEqual(result, [[2, 3, 4, 5], [1, 6, 7]])
        for sizes in itertools.product(range(6), repeat=4):
            indices = iter(range(sum(sizes)))
            tables = [[next(indices) for _ in range(size)] for size in sizes]
            original = [p for seats in tables for p in seats]
            balanced = balance_tables(tables)
            self.assertEqual(sorted(p for seats in balanced for p in seats), original)
            counts = list(map(len, balanced))
            if counts:
                self.assertLessEqual(max(counts), 5)
                self.assertLessEqual(max(counts) - min(counts), 1)
                self.assertEqual(len(counts), (len(original) + 4) // 5)

    def test_placement_tie_and_skipped_threshold(self):
        starts = {"hero": 210, "stronger": 250, "other": 210, "live": 330}
        ends = dict.fromkeys(starts, 0)
        ends["live"] = 1000
        self.assertEqual(_elimination_ranks(starts, ends), {"stronger": 2, "hero": 3, "other": 3})
        t = Tournament.new("测试", 40, 1)
        for count, stage in ((21,"海选"), (19,"复赛"), (9,"半决赛"), (4,"决赛")):
            for i, name in enumerate(t.stacks):
                t.stacks[name] = int(i < count)
            self.assertEqual(t.stage, stage)

    def test_blind_rotation_and_cancellation(self):
        t = Tournament.new("测试", 5, 1)
        seen = []
        def play(hand, names, choose_bot):
            seen.append(names[hand.bb_seat])
            play_passive(hand, names, choose_bot)
        for _ in range(5):
            t.play_wave(play)
        self.assertEqual(set(seen), set(t.stacks))
        self.assertEqual(sum(t.stacks.values()), 5000)
        snap = t.to_dict()
        def abort(hand, names, choose_bot):
            play_passive(hand, names, choose_bot)
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            t.play_wave(abort)
        self.assertEqual(t.to_dict(), snap)
        for wave, expected in ((9,(10,20)), (10,(15,30)), (20,(25,50)), (40,(100,200))):
            t.wave = wave
            self.assertEqual(t.blinds, expected)

    def test_shared_observations_and_resumed_dealing(self):
        t = Tournament.new("林川", 40, 123)
        table = next(seats for seats in t.tables if t.hero in seats)
        opponents = set(table) - {t.hero}
        t.play_wave(play_passive)
        self.assertEqual(set(t.logs), opponents)
        for record in t.logs.values():
            self.assertEqual(record["hands"], 1)
            self.assertTrue(record["last_showdown"])
        restored = Tournament.from_dict(json.loads(json.dumps(t.to_dict())))
        first = t.play_wave(play_passive)
        second = restored.play_wave(play_passive)
        self.assertEqual(first.holes, second.holes)
        self.assertEqual(first.events, second.events)
        self.assertEqual(t.to_dict(), restored.to_dict())

    def test_freezeout_plays_to_immediate_player_exit(self):
        t = Tournament.new("测试", 40, 7)
        def shove(view, *_):
            legal = view["legal"]
            if legal["can_raise"]:
                return "raise", legal["max_raise_to"]
            return ("call" if legal["to_call"] else "check"), None

        def play(hand, names, choose_bot):
            while not hand.done:
                hand.act(*shove(hand.view()))
        with patch("tournament.choose_action", side_effect=shove):
            while not t.finished:
                self.assertLess(t.wave, 100)
                t.play_wave(play)
                self.assertEqual(sum(t.stacks.values()), 40000)
                self.assertEqual(t.players_left, sum(map(len, t.tables)))
        self.assertIn(t.hero, t.ranks)
        if t.stacks[t.hero]:
            self.assertEqual(t.stacks[t.hero], 40000)
        else:
            self.assertGreater(t.ranks[t.hero], 1)
        with self.assertRaises(ValueError):
            t.play_wave(play)

    def test_corrupt_save_fields_rejected_with_value_error(self):
        import copy
        t = Tournament.new("测试", 5, 3)
        t.play_wave(play_passive)
        name = next(iter(t.logs))
        valid = t.to_dict()
        edits = [
            lambda d: d.update(tables=[list(d["stacks"])[0]]),
            lambda d: d.update(stacks=[]),
            lambda d: d["profiles"][name].pop("judgment"),
            lambda d: d["profiles"][name].update(bluffing=999),
            lambda d: d["history"][t.hero][name].update(raises="invalid"),
            lambda d: d["history"].update({name: ["invalid"]}),
            lambda d: d["ranks"].update({t.hero: 2}),
            lambda d: d.update(rng=[3, [0], None]),
        ]
        for edit in edits:
            broken = copy.deepcopy(valid)
            edit(broken)
            with self.assertRaises(ValueError):
                Tournament.from_dict(broken)
        for player in t.stacks:
            t.stacks[player] = int(player == name) * 5000
        t.tables = [[name]]
        t.ranks = {p: i + 2 for i, p in enumerate(p for p in t.stacks if p != name)}
        t.ranks[name] = 1
        self.assertTrue(Tournament.from_dict(t.to_dict()).finished)
        del t.ranks[t.hero]
        with self.assertRaises(ValueError):
            Tournament.from_dict(t.to_dict())


if __name__ == "__main__":
    unittest.main()
