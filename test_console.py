import io
import json
import os
import random
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from holdem import QuitGame, cards, checkpoint, human_action, load_game, lobby, play, print_table
from engine import Hand, evaluate
from tournament import Tournament


class ConsoleTests(unittest.TestCase):
    @staticmethod
    def visual_columns(text):
        # The fixtures use only ASCII, Chinese characters and a combining acute accent.
        return sum(0 if char == "\u0301" else 1 if char.isascii() else 2 for char in text)

    def render_table(self, hand, columns):
        out = io.StringIO()
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((columns, 24))):
            with redirect_stdout(out):
                print_table(hand, 0)
        return out.getvalue().splitlines()

    def test_seat_columns_line_up_by_visible_width(self):
        names = ["林Alex", "E\u0301va", "吴", "Sam王", "小田"]
        hand = Hand(names, [1001100, 208, 20, 44, 1002], 0, 10, 20, random.Random(7))
        hand.act("fold")
        hand.act("call")
        hand.act("raise", 1000)
        lines = self.render_table(hand, 100)
        header = next(line for line in lines if "剩余筹码" in line)
        pattern = re.compile(r"(庄|小盲|大盲|-)\s+([\d,]+)\s+([\d,]+)\s+(在局|弃牌|全下)$")
        expected = [
            ("庄", "1,000,100", "1,000", "在局"),
            ("小盲", "198", "10", "在局"),
            ("大盲", "0", "20", "全下"),
            ("-", "44", "0", "弃牌"),
            ("-", "982", "20", "在局"),
        ]
        for name, values in zip(names, expected):
            with self.subTest(name=name):
                row = next(line for line in lines if name in line)
                match = pattern.search(row)
                self.assertIsNotNone(match)
                self.assertEqual(match.groups(), values)
                for label, index in [("位置", 1), ("状态", 4)]:
                    self.assertEqual(self.visual_columns(row[:match.start(index)]),
                                     self.visual_columns(header[:header.index(label)]))
                for label, index in [("剩余筹码", 2), ("本轮已投", 3)]:
                    self.assertEqual(self.visual_columns(row[:match.end(index)]),
                                     self.visual_columns(header[:header.index(label) + len(label)]))

    def test_narrow_table_wraps_the_complete_name(self):
        name = "秋水长天百川归海星河入梦清风明月映山红"
        hand = Hand([name, "安安", "Jim"], [12000, 1000, 4000], 0, 10, 20, random.Random(9))
        lines = self.render_table(hand, 48)
        header_index = next(i for i, line in enumerate(lines) if "状态" in line)
        table = lines[header_index:]
        self.assertTrue(all(self.visual_columns(line) <= 48 for line in table))
        next_player = next(i for i, line in enumerate(table) if line.lstrip().startswith("安安"))
        hero_lines = table[2:next_player]
        self.assertGreater(len(hero_lines), 1)
        name_fragments = [line.strip().split("  ", 1)[0] for line in hero_lines]
        self.assertEqual("".join(name_fragments).replace(" ", ""), name + "(你)")

    def test_action_menu_displays_one_choice_per_line(self):
        game = Tournament.new("周海", 5, seed=2)
        hand = Hand(list(game.stacks), [1000] * 5, 2, 10, 20, game.rng)
        out = io.StringIO()
        with patch("builtins.input", return_value="2"), redirect_stdout(out):
            self.assertEqual(human_action(hand, game, 0), ("call", 0))
        lines = [line.strip() for line in out.getvalue().splitlines() if re.search(r"\[[1-4]\]", line)]
        labels = ["[1] 弃牌", "[2] 跟注", "[3] 加注", "[4] 全下"]
        self.assertEqual(len(lines), len(labels))
        for line, label in zip(lines, labels):
            self.assertTrue(line.startswith(label), line)
            self.assertEqual(len(re.findall(r"\[[1-4]\]", line)), 1)

    def test_custom_raise_quoted_and_confirmed_before_commit(self):
        game = Tournament.new("周海", 5, seed=2)
        names = list(game.stacks)
        hand = Hand(names, [1_000] * 5, 2, 10, 20, game.rng)
        self.assertEqual(hand.actor, 0)
        before = hand.stacks.copy()
        inputs = ["3", "39", "3", "70", "0", "3", "55", ""]
        out = io.StringIO()
        with patch("builtins.input", side_effect=inputs), redirect_stdout(out):
            self.assertEqual(human_action(hand, game, 0), ("raise", 55))
        self.assertIn("再付 55", out.getvalue())
        self.assertEqual(hand.stacks, before)

    def test_lobby_registers_once_and_resumes_an_unfinished_hand(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            out = io.StringIO()
            rng_new = Tournament.new
            with patch("tournament.Tournament.new", side_effect=lambda name, size: rng_new(name, size, seed=42)):
                with patch("builtins.input", side_effect=["林川", "2", "q"]), redirect_stdout(out):
                    with self.assertRaises(QuitGame):
                        lobby(directory)
            self.assertEqual(json.loads((directory / "player.json").read_text(encoding="utf-8")), {"name": "林川"})
            saved = load_game(directory / "match.json", "林川")
            self.assertEqual(saved.size, 40)
            self.assertEqual(len(saved.profiles), 39)
            self.assertNotIn("林川", saved.profiles)
            out = io.StringIO()
            with patch("builtins.input", side_effect=["3", "记录", "q"]), redirect_stdout(out):
                with self.assertRaises(QuitGame):
                    lobby(directory)
            self.assertNotIn("初次入座", out.getvalue())
            self.assertIn("首次同桌", out.getvalue())
            self.assertEqual(saved.to_dict(), load_game(directory / "match.json", "林川").to_dict())

    def test_readable_card_labels(self):
        self.assertEqual(cards(["Ts", "Ah", "2d", "Qc"]), "黑桃10  红桃A  方块2  梅花Q")

    def fold_then_start_next_hand(self, game, bot, next_hand_inputs):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "match.json"
            with (patch("tournament.choose_action", side_effect=bot),
                  patch("builtins.input", side_effect=["1", *next_hand_inputs, "q"]),
                  redirect_stdout(out), self.assertRaises(QuitGame)):
                play(game, path)
            saved = load_game(path, game.hero)
        first, second = out.getvalue().split("第 2 手", 1)
        self.assertIn("你的底牌", second)
        self.assertEqual(saved.wave, 1)
        self.assertFalse(saved.finished)
        self.assertEqual(saved.stacks, game.stacks)
        self.assertEqual(sum(saved.stacks.values()), 5_000)
        return first, saved

    def assert_ledger_row(self, ledger, name, invested, returned, ending):
        line = next(line for line in ledger.splitlines() if line.strip().startswith(name))
        net = returned - invested
        self.assertEqual(line.replace("(你)", "").split(), [
            name, f"{invested:,}", f"{returned:,}", f"{net:+,}" if net else "0", f"{ending:,}",
        ])

    def test_fold_with_chips_watches_other_players_through_showdown(self):
        game = Tournament.new("周海", 5, seed=17)
        bots = list(game.profiles)
        game.tables = [bots + [game.hero]]  # Hero is the small blind.
        observed = []

        def choose(view, *_):
            if game.wave == 0:
                observed.append(view)
            if view["street"] == "flop" and view["actor"] == 0 and view["current_bet"] == 0:
                return "raise", 40
            return ("call" if view["legal"]["to_call"] else "check"), 0

        text, saved = self.fold_then_start_next_hand(game, choose, [""])
        after_fold = text.split("你已弃牌", 1)[1]
        self.assertIn("4 人", after_fold)
        for street, label, count in [("flop", "翻牌", 3), ("turn", "转牌", 4), ("river", "河牌", 5)]:
            views = [view for view in observed if view["street"] == street]
            self.assertCountEqual([view["names"][view["actor"]] for view in views], bots)
            board = views[0]["board"]
            self.assertEqual(len(board), count)
            self.assertRegex(after_fold, rf"(?m)^{label}\s+{re.escape(cards(board))}$")

        river = [view for view in observed if view["street"] == "river"]
        ranks = {view["names"][view["actor"]]: evaluate(view["hole"] + view["board"]) for view in river}
        winners = [name for name in bots if ranks[name] == max(ranks.values())]
        self.assertEqual(len(winners), 1)
        winner = winners[0]
        self.assertRegex(after_fold, rf"主池 250\s+→\s+{winner} \+250")
        ledger = after_fold.split("筹码变动", 1)[1]
        self.assert_ledger_row(ledger, game.hero, 10, 0, 990)
        self.assertEqual(saved.stacks[game.hero], 990)
        for name in bots:
            returned = 250 if name == winner else 0
            self.assert_ledger_row(ledger, name, 60, returned, 940 + returned)
            self.assertEqual(saved.stacks[name], 940 + returned)

    def test_heads_up_fold_awards_pot_without_dealing_more_cards(self):
        game = Tournament.new("周海", 5, seed=3)
        opponent, *eliminated = game.profiles
        game.tables = [[opponent, game.hero]]
        game.stacks[opponent] = 4000
        for rank, name in enumerate(eliminated, 3):
            game.stacks[name] = 0
            game.ranks[name] = rank

        def choose(view, *_):
            self.assertGreater(game.wave, 0, "The sole opponent should collect without acting.")
            return ("call" if view["legal"]["to_call"] else "check"), 0

        text, saved = self.fold_then_start_next_hand(game, choose, ["9", "1"])
        after_fold = text.split("你已弃牌", 1)[1]
        self.assertIn("按回车或输入 1 继续比赛", after_fold)
        self.assertIn(f"{opponent} 直接收池", after_fold)
        self.assertNotRegex(after_fold, r"(?m)^(翻牌|转牌|河牌|公共牌)\s")
        self.assertNotIn("亮出的底牌", after_fold)
        self.assertEqual(saved.stacks[game.hero], 990)
        self.assertEqual(saved.stacks[opponent], 4010)
        ledger = after_fold.split("筹码变动", 1)[1]
        self.assert_ledger_row(ledger, game.hero, 10, 0, 990)
        self.assert_ledger_row(ledger, opponent, 20, 30, 4010)


if __name__ == "__main__":
    unittest.main()
