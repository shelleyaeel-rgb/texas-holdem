import random
import unittest

from engine import Hand, evaluate, rank_name


def hand(stacks, button=0, seed=17):
    names = [f'P{i}' for i in range(len(stacks))]
    return Hand(names, stacks.copy(), button, 5, 10, random.Random(seed))


def score(cards):
    return evaluate(cards.split())


class HandRankTests(unittest.TestCase):
    def test_categories_in_order(self):
        examples = [
            'As Jd 9h 7c 5s 4c 2d',
            'As Ad 9h 7c 5s 4c 2d',
            'As Ad 9h 9c 5s 4c 2d',
            'As Ad Ah 9c 5s 4c 2d',
            'As 2d 3h 4c 5s 8c Jd',
            'As Js 9s 7s 5s 4c 2d',
            'As Ad Ah 9c 9s 4c 2d',
            'As Ad Ah Ac 9s 4c 2d',
            'As Ks Qs Js Ts 4c 2d',
        ]
        ranks = [score(cards) for cards in examples]
        for lower, higher in zip(ranks, ranks[1:]):
            self.assertLess(lower, higher)
        self.assertEqual(len({rank_name(rank) for rank in ranks}), len(examples))

    def test_wheel_kickers_and_best_five(self):
        self.assertLess(score('As 2d 3c 4h 5s Jd 9s'), score('2s 3d 4c 5h 6s Jd 9s'))
        self.assertLess(score('Ks Kd Qc Qh 8s 3d 2c'), score('Kc Kh Qd Qs 9c 3s 2d'))
        self.assertEqual(score('As Ks Qs Js Ts 2c 2d'), score('As Ks Qs Js Ts Ah Ad'))
        self.assertGreater(score('As Ac Ad Ks Kc Kd 2c'), score('Qs Qc Qd Kh Kc Kd 2s'))


class BettingTests(unittest.TestCase):
    def test_order_and_big_blind_option(self):
        game = hand([100, 100, 100, 100])
        for seat in [3, 0, 1]:
            self.assertEqual(game.actor, seat)
            game.act('call')
        self.assertEqual(game.actor, 2)
        self.assertEqual(game.legal()['to_call'], 0)
        self.assertTrue(game.legal()['can_raise'])
        game.act('check')
        self.assertEqual(len(game.board), 3)
        self.assertEqual(game.actor, 1)
        for board_length in [3, 4, 5]:
            self.assertEqual(len(game.board), board_length)
            for seat in [1, 2, 3, 0]:
                self.assertEqual(game.actor, seat)
                game.act('check')
        self.assertTrue(game.done)
        self.assertEqual(sum(game.stacks), 400)
        cards = list(game.board) + [card for pair in game.holes for card in pair]
        self.assertEqual(len(set(cards)), 13)

    def test_heads_up_button_posts_small_blind_and_acts_first_preflop(self):
        game = hand([100, 100], button=1)
        self.assertEqual(list(game.stacks), [90, 95])
        self.assertEqual(game.actor, 1)
        game.act('call')
        game.act('check')
        self.assertEqual(game.actor, 0)
        self.assertEqual(len(game.board), 3)

    def test_invalid_actions_leave_the_turn_and_chips_unchanged(self):
        game = hand([100, 100, 100])
        game.act('raise', 30)
        self.assertEqual(game.legal()['min_raise_to'], 50)
        before = (game.actor, tuple(game.stacks), dict(game.legal()), tuple(game.board))
        for args in [('check',), ('raise', 49), ('raise', 101), ('raise', 30)]:
            with self.subTest(action=args):
                with self.assertRaises(ValueError):
                    game.act(*args)
                self.assertEqual((game.actor, tuple(game.stacks), dict(game.legal()), tuple(game.board)), before)
        game.act('call')
        self.assertEqual(game.actor, 2)

    def test_one_short_all_in_does_not_reopen_an_initial_raiser(self):
        game = hand([40, 110, 110, 100])
        game.act('raise', 30)
        game.act('raise', 40)
        self.assertTrue(game.legal()['can_raise'])
        self.assertEqual(game.legal()['min_raise_to'], 60)
        game.act('call')
        game.act('call')
        self.assertEqual(game.actor, 3)
        self.assertEqual(game.legal()['to_call'], 10)
        self.assertFalse(game.legal()['can_raise'])
        game.act('call')
        self.assertEqual(len(game.board), 3)

    def test_cumulative_short_all_ins_reopen_an_initial_raiser(self):
        game = hand([40, 50, 110, 100])
        game.act('raise', 30)
        game.act('raise', 40)
        game.act('raise', 50)
        game.act('call')
        self.assertEqual(game.actor, 3)
        self.assertTrue(game.legal()['can_raise'])
        self.assertEqual(game.legal()['min_raise_to'], 70)
        game.act('raise', 70)
        self.assertEqual(game.actor, 2)
        self.assertEqual(game.legal()['to_call'], 20)

    def test_short_big_blind_preserves_the_opening_price(self):
        game = hand([100, 100, 4])
        self.assertEqual(game.legal()['to_call'], 10)
        self.assertEqual(game.legal()['min_raise_to'], 20)
        game.act('call')
        game.act('call')
        while not game.done:
            game.act('check')
        self.assertEqual([(p['kind'], p['amount']) for p in game.pots], [('main', 12), ('side', 12)])
        self.assertEqual(sum(game.stacks), 204)

    def test_side_pot_eligibility_and_automatic_runout(self):
        game = hand([50, 100, 100])
        game.act('raise', 50)
        game.act('raise', 100)
        game.act('call')
        self.assertTrue(game.done)
        self.assertEqual(len(game.board), 5)
        main, side = game.pots
        self.assertEqual((main['kind'], main['amount']), ('main', 150))
        self.assertEqual((side['kind'], side['amount']), ('side', 100))
        self.assertNotIn(0, side['winners'])
        ranks = [evaluate(list(game.board) + list(cards)) for cards in game.holes]
        for pot, seats in [(main, [0, 1, 2]), (side, [1, 2])]:
            best = max(ranks[seat] for seat in seats)
            self.assertEqual(set(pot['winners']), {seat for seat in seats if ranks[seat] == best})
        self.assertEqual(sum(game.stacks), 250)

    def test_unmatched_blind_is_returned(self):
        game = hand([4, 6])
        self.assertTrue(game.done)
        self.assertEqual(len(game.board), 5)
        self.assertEqual(sum(game.stacks), 10)
        refunds = [p for p in game.pots if p['kind'] == 'return']
        self.assertEqual(len(refunds), 1)
        self.assertEqual((refunds[0]['amount'], list(refunds[0]['winners'])), (2, [1]))

    def test_tied_board_awards_odd_chip_to_first_winner_left_of_button(self):
        game = hand([100, 100, 100])
        game.act('call')
        game.act('fold')
        game.act('check')
        for _ in range(4):
            game.act('check')
        self.assertEqual(len(game.board), 5)
        game.board[:] = 'As Ks Qs Js Ts'.split()
        game.holes[:] = [['2h', '3c'], ['4h', '5c'], ['6h', '7c']]
        game.act('check')
        game.act('check')
        self.assertTrue(game.done)
        self.assertEqual(list(game.stacks), [102, 95, 103])

    def test_preflop_fold_finishes_without_dealing_board(self):
        game = hand([100, 100, 100])
        game.act('fold')
        game.act('fold')
        self.assertTrue(game.done)
        self.assertEqual(len(game.board), 0)
        self.assertEqual(list(game.stacks), [100, 95, 105])


if __name__ == '__main__':
    unittest.main()
