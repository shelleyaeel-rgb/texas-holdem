"""Single-table and multi-table freezeout tournaments, synchronized by hand."""

import copy
import math
import random

from bots import SKILL, STYLE, choose_action, generate_profiles, opponent_names
from engine import Hand, evaluate, rank_name


STARTING_STACK = 1_000
TABLE_SIZE = 5


def balance_tables(groups):
    """Balance at hand boundaries. Each list starts with its next big blind."""
    groups = [list(group) for group in groups if group]
    remaining = sum(map(len, groups))
    if remaining <= 1:
        return groups
    count = (remaining + TABLE_SIZE - 1) // TABLE_SIZE
    base, extra = divmod(remaining, count)
    # Keeping the fullest tables open minimizes the number of moved players.
    by_size = sorted(range(len(groups)), key=lambda i: -len(groups[i]))
    targets = {i: base + (order < extra) for order, i in enumerate(by_size[:count])}
    movers = []
    for i, group in enumerate(groups):
        if i not in targets:
            movers.extend(enumerate(group))
        elif len(group) > targets[i]:
            # For a balancing move, take the players next due for the big blind.
            surplus = len(group) - targets[i]
            movers.extend(enumerate(group[:surplus]))
            del group[:surplus]
    # Put moved players approximately as far from their upcoming big blind as
    # before the move. Preserve the clockwise order of those staying seated.
    movers.sort(key=lambda item: item[0])
    for i in sorted(targets):
        group = groups[i]
        needed = targets[i] - len(group)
        incoming = movers[:needed]
        del movers[:needed]
        for distance, name in reversed(incoming):
            group.insert(min(distance, len(group)), name)
    return [group for i, group in enumerate(groups) if i in targets]


def _blank_record():
    return {
        "hands": 0, "decisions": 0, "raises": 0, "folds": 0,
        "faced_bets": 0, "folds_to_bet": 0, "last_showdown": "",
    }


def _observed_hand(hand):
    """Count public actions once, before adding them to each witness's memory."""
    records = [_blank_record() for name in hand.names]
    commits = [0] * len(records)
    price = hand.big_blind
    for record in records:
        record["hands"] = 1
    for event in hand.events:
        kind = event["kind"]
        if kind == "board":
            commits = [0] * len(records)
            price = 0
            continue
        seat = event["seat"]
        if seat is None:
            continue
        if kind == "blind":
            commits[seat] = event["total"]
            continue
        if kind not in ("fold", "check", "call", "raise"):
            continue
        stats = records[seat]
        stats["decisions"] += 1
        if price > commits[seat]:
            stats["faced_bets"] += 1
            stats["folds_to_bet"] += int(kind == "fold")
        stats["raises"] += int(kind == "raise")
        stats["folds"] += int(kind == "fold")
        if kind in ("raise", "call"):
            commits[seat] = event["total"]
            price = max(price, commits[seat])
    if hand.showdown:
        for seat, folded in enumerate(hand.folded):
            if not folded:
                cards = hand.holes[seat]
                label = rank_name(evaluate(list(cards) + list(hand.board)))
                records[seat]["last_showdown"] = f"{' '.join(cards)}（{label}）"
    return records


def _elimination_ranks(starts, ends):
    """Equal starting stacks in the same wave receive the same finishing place."""
    out = [name for name in starts if ends[name] == 0]
    first_place = len(starts) - len(out) + 1
    return {
        name: first_place + sum(starts[other] > starts[name] for other in out)
        for name in out
    }


def _valid_name(name):
    return (isinstance(name, str) and 1 <= len(name) <= 24 and name == name.strip()
            and name.isprintable())


def _valid_record(record, wave):
    if not isinstance(record, dict) or record.keys() != _blank_record().keys():
        return False
    for field, value in record.items():
        if field == "last_showdown":
            if not isinstance(value, str) or len(value) > 80 or (value and not value.isprintable()):
                return False
        elif type(value) is not int or value < 0:
            return False
    return (0 < record["hands"] <= wave and record["folds"] <= record["hands"]
            and record["raises"] + record["folds"] <= record["decisions"]
            and record["faced_bets"] <= record["decisions"]
            and record["folds_to_bet"] <= min(record["folds"], record["faced_bets"]))


class Tournament:
    @classmethod
    def new(cls, name, size, seed=None):
        if type(size) is not int or size not in (5, 40):
            raise ValueError("请选择 5 人单桌赛或 40 人锦标赛。")
        if not isinstance(name, str) or not _valid_name(name.strip()):
            raise ValueError("姓名须为 1 至 24 个可显示字符。")
        game = cls()
        game.hero = name.strip()
        game.size = size
        game.wave = 0
        game.rng = random.Random(seed)
        opponents = list(opponent_names(game.hero, size - 1))
        game.profiles = generate_profiles(opponents, game.rng)
        everyone = [game.hero] + opponents
        game.stacks = dict.fromkeys(everyone, STARTING_STACK)
        game.rng.shuffle(everyone)
        game.tables = [everyone[i:i + TABLE_SIZE] for i in range(0, size, TABLE_SIZE)]
        game.ranks = {}
        game.history = {p: {} for p in everyone}
        return game

    @property
    def players_left(self):
        return sum(value > 0 for value in self.stacks.values())

    @property
    def finished(self):
        return self.stacks[self.hero] == 0 or self.players_left == 1

    @property
    def stage(self):
        if self.size == 5:
            return "单桌赛"
        count = self.players_left
        if count > 20:
            return "海选"
        if count > 10:
            return "复赛"
        if count > 5:
            return "半决赛"
        return "决赛"

    @property
    def blinds(self):
        level = self.wave // 10
        if level <= 2:
            small = (10, 15, 25)[level]
        else:
            small = 50 * 2 ** min(level - 3, 12)
        return small, small * 2

    @property
    def logs(self):
        return self.history[self.hero]

    def rank_tied(self, name):
        rank = self.ranks.get(name)
        return rank is not None and sum(value == rank for value in self.ranks.values()) > 1

    def _remember(self, hand):
        records = _observed_hand(hand)
        for observer in hand.names:
            watched = self.history[observer]
            for subject, record in zip(hand.names, records):
                if subject == observer:
                    continue
                total = watched.get(subject)
                if total is None:
                    watched[subject] = dict(record)
                    continue
                for key, value in record.items():
                    if key == "last_showdown":
                        if value:
                            total[key] = value
                    else:
                        total[key] += value

    def play_wave(self, play_hero_table):
        """play_hero_table(hand, names, choose_bot) plays that table to completion.

        A cancelled callback leaves the last hand boundary reproducible.
        """
        if self.finished:
            raise ValueError("这场比赛已经结束。")
        small, big = self.blinds
        rng = random.Random(0)
        rng.setstate(self.rng.getstate())
        starts = {name: chips for name, chips in self.stacks.items() if chips}
        completed = {}
        hero_table = next(i for i, group in enumerate(self.tables) if self.hero in group)
        order = [hero_table] + [i for i in range(len(self.tables)) if i != hero_table]
        for i in order:
            names = list(self.tables[i])
            # Index 0 is always the next BB, including the hand after a knockout.
            button = 1 if len(names) == 2 else len(names) - 2
            hand = Hand(names, [starts[p] for p in names], button, small, big, rng)

            def choose_bot():
                name = names[hand.actor]
                return choose_action(hand.view(), self.profiles[name], rng, self.history[name])

            if i == hero_table:
                play_hero_table(hand, names, choose_bot)
            else:
                while not hand.done:
                    hand.act(*choose_bot())
            if not hand.done:
                raise ValueError("牌局尚未结束。")
            completed[i] = hand

        next_tables = []
        for i in range(len(self.tables)):
            hand = completed[i]
            self.stacks.update(zip(hand.names, hand.stacks))
            self._remember(hand)
            next_seats = hand.names[1:] + hand.names[:1]
            next_tables.append([name for name in next_seats if self.stacks[name] > 0])
        self.ranks.update(_elimination_ranks(starts, self.stacks))
        self.tables = balance_tables(next_tables)
        self.rng.setstate(rng.getstate())
        self.wave += 1
        if self.players_left == 1:
            self.ranks[self.tables[0][0]] = 1
        return completed[hero_table]

    def to_dict(self):
        state = {k: getattr(self, k) for k in
                 ("hero", "size", "wave", "tables", "stacks", "profiles", "ranks", "history")}
        state["version"] = 1
        state["rng"] = self.rng.getstate()
        return copy.deepcopy(state)

    @classmethod
    def from_dict(cls, state):
        if not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 1:
            raise ValueError("存档版本无效。")
        game = cls()
        try:
            for key in ("hero", "size", "wave", "tables", "stacks", "profiles", "ranks", "history"):
                setattr(game, key, copy.deepcopy(state[key]))
            if not game._valid_players() or not game._valid_seating_and_ranks():
                raise ValueError
            version, numbers, gaussian = state["rng"]
            if (type(version) is not int or version != 3 or len(numbers) != 625
                    or any(type(n) is not int or not 0 <= n < 2**32 for n in numbers)
                    or numbers[-1] > 624 or (gaussian is not None and not math.isfinite(gaussian))):
                raise ValueError
            game.rng = random.Random(0)
            game.rng.setstate((version, tuple(numbers), gaussian))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError):
            raise ValueError("比赛存档的数据不完整。") from None
        return game

    def _valid_players(self):
        if (type(self.size) is not int or self.size not in (5, 40)
                or type(self.wave) is not int or self.wave < 0 or not _valid_name(self.hero)
                or not all(isinstance(v, dict) for v in
                           (self.stacks, self.profiles, self.ranks, self.history))):
            return False
        field = set(self.stacks)
        if (len(field) != self.size or self.hero not in field or not all(map(_valid_name, field))
                or set(self.profiles) != field - {self.hero} or set(self.history) != field
                or any(type(v) is not int or v < 0 for v in self.stacks.values())
                or sum(self.stacks.values()) != self.size * STARTING_STACK):
            return False
        for profile in self.profiles.values():
            if (not isinstance(profile, dict) or set(profile) != set(STYLE + SKILL)
                    or any(type(v) is not int or not 0 <= v <= 100 for v in profile.values())):
                return False
        for name, records in self.history.items():
            if (not isinstance(records, dict) or not records.keys() <= field - {name}
                    or not all(_valid_record(record, self.wave) for record in records.values())):
                return False
        return True

    def _valid_seating_and_ranks(self):
        live = {p for p, chips in self.stacks.items() if chips}
        count = len(live)
        if (not isinstance(self.tables, list) or len(self.tables) != (count + 4) // 5
                or any(not isinstance(t, list) or not t or len(t) > TABLE_SIZE for t in self.tables)):
            return False
        seated = [p for table in self.tables for p in table]
        sizes = list(map(len, self.tables))
        if set(seated) != live or len(seated) != count or max(sizes) - min(sizes) > 1:
            return False
        placed = set(self.stacks) if count == 1 else set(self.stacks) - live
        if set(self.ranks) != placed:
            return False
        for p, place in self.ranks.items():
            if type(place) is not int:
                return False
            if (p in live and place != 1) or (p not in live and not count < place <= self.size):
                return False
        return True
