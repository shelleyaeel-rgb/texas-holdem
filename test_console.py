import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from holdem import QuitGame, cards, checkpoint, human_action, load_game, lobby
from engine import Hand
from tournament import Tournament


class ConsoleTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
