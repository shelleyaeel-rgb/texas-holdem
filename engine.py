"""Rules for a single no-limit Texas Hold'em hand. Seats run clockwise."""

from collections import Counter

RANKS = "23456789TJQKA"
SUITS = "cdhs"
RANK_VALUE = {rank: i for i, rank in enumerate(RANKS, 2)}
DECK = tuple(rank + suit for suit in SUITS for rank in RANKS)
HAND_NAMES = ("高牌", "一对", "两对", "三条", "顺子", "同花", "葫芦", "四条", "同花顺")


def _straight_high(ranks):
    values = set(ranks)
    if 14 in values:
        values.add(1)
    for high in range(14, 4, -1):
        if all(rank in values for rank in range(high - 4, high + 1)):
            return high
    return 0


def evaluate(cards):
    """Comparable best-five score for five, six or seven cards (e.g. 'As')."""
    if not 5 <= len(cards) <= 7 or len(set(cards)) != len(cards):
        raise ValueError("需要 5 至 7 张不同的牌")
    values = [RANK_VALUE[card[0]] for card in cards]
    counts = Counter(values)
    suits = Counter(card[1] for card in cards)
    flush_suit, suit_count = suits.most_common(1)[0]
    flush = []
    if suit_count >= 5:
        flush = sorted((v for v, c in zip(values, cards) if c[1] == flush_suit), reverse=True)
        straight_flush = _straight_high(flush)
        if straight_flush:
            return (8, straight_flush)
    ranks = sorted(counts, reverse=True)
    quads = [v for v in ranks if counts[v] == 4]
    if quads:
        return (7, quads[0], next(v for v in ranks if v != quads[0]))
    trips = [v for v in ranks if counts[v] == 3]
    pairs = [v for v in ranks if counts[v] >= 2]
    if trips:
        other_pairs = [v for v in pairs if v != trips[0]]
        if other_pairs:
            return (6, trips[0], other_pairs[0])
    if flush:
        return (5, *flush[:5])
    straight = _straight_high(values)
    if straight:
        return (4, straight)
    if trips:
        return (3, trips[0], *[v for v in ranks if v != trips[0]][:2])
    if len(pairs) >= 2:
        return (2, *pairs[:2], next(v for v in ranks if v not in pairs[:2]))
    if pairs:
        return (1, pairs[0], *[v for v in ranks if v != pairs[0]][:3])
    return (0, *ranks[:5])


def rank_name(score):
    return "皇家同花顺" if score == (8, 14) else HAND_NAMES[score[0]]


class Hand:
    def __init__(self, names, stacks, button, small_blind, big_blind, rng):
        self.names = list(names)
        self.stacks = list(stacks)
        n = len(names)
        if n != len(stacks) or not 2 <= n <= 10 or not 0 <= button < n:
            raise ValueError("无效的座位或庄位")
        if any(type(s) is not int or s <= 0 for s in stacks) or not 0 < small_blind <= big_blind:
            raise ValueError("筹码及盲注必须为正数")
        self.button = button
        self.small_blind = small_blind
        self.big_blind = big_blind
        self.sb_seat = button if n == 2 else (button + 1) % n
        self.bb_seat = (self.sb_seat + 1) % n
        self.street = "preflop"
        self.board = []
        self._deck = list(DECK)
        rng.shuffle(self._deck)
        self.holes = [[] for _ in names]
        for _ in range(2):
            for seat in self._after(button):
                self.holes[seat].append(self._deck.pop())

        self.committed = [0] * n
        self.invested = [0] * n
        self.folded = [False] * n
        self.events = []
        self.pots = []
        self.actor = None
        self.done = False
        self.showdown = False
        self.current_bet = big_blind
        self._raise_size = big_blind
        # Each seat remembers the bet it last acted on and how much the bet
        # must rise before that seat may reraise. Blinds are forced, not acts.
        self._reopen_at = [0] * n
        for seat, blind in ((self.sb_seat, small_blind), (self.bb_seat, big_blind)):
            self._pay(seat, min(blind, self.stacks[seat]), "blind")
        self._pending = set(range(n))
        self._advance(self.bb_seat)

    def _after(self, seat):
        n = len(self.stacks)
        return ((seat + step) % n for step in range(1, n + 1))

    @property
    def pot(self):
        return sum(self.invested)

    def _pay(self, seat, amount, kind):
        self.stacks[seat] -= amount
        self.committed[seat] += amount
        self.invested[seat] += amount
        self.events.append(dict(kind=kind, seat=seat, amount=amount,
                                total=self.committed[seat], street=self.street))

    def legal(self):
        if self.done:
            raise ValueError("本手已结算")
        seat = self.actor
        maximum = self.stacks[seat] + self.committed[seat]
        can_contest = any(i != seat and not self.folded[i] and stack > 0
                          for i, stack in enumerate(self.stacks))
        return {
            "to_call": min(self.stacks[seat], max(0, self.current_bet - self.committed[seat])),
            "min_raise_to": self.current_bet + self._raise_size,
            "max_raise_to": maximum,
            "can_raise": (can_contest and maximum > self.current_bet
                          and self.current_bet >= self._reopen_at[seat]),
        }

    def view(self):
        """Own hole cards and the public information available to the actor."""
        if self.done:
            raise ValueError("本手已结算")
        return {
            "actor": self.actor, "names": self.names.copy(), "stacks": self.stacks.copy(),
            "street": self.street, "board": self.board.copy(), "hole": self.holes[self.actor].copy(),
            "button": self.button, "sb_seat": self.sb_seat, "bb_seat": self.bb_seat,
            "small_blind": self.small_blind, "big_blind": self.big_blind,
            "current_bet": self.current_bet, "committed": self.committed.copy(),
            "invested": self.invested.copy(), "folded": self.folded.copy(), "pot": self.pot,
            "events": [event.copy() for event in self.events], "legal": self.legal(),
        }

    def act(self, kind, amount=0):
        """Take one legal action, then automatically deal and settle as needed."""
        options = self.legal()
        seat = self.actor
        if kind == "fold":
            self.folded[seat] = True
            self._pay(seat, 0, kind)
        elif kind == "check" and options["to_call"] == 0:
            self._pay(seat, 0, kind)
        elif kind == "call" and options["to_call"] > 0:
            self._pay(seat, options["to_call"], kind)
        elif kind == "raise":
            if (not options["can_raise"] or type(amount) is not int
                    or not self.current_bet < amount <= options["max_raise_to"]
                    or amount < options["min_raise_to"] and amount != options["max_raise_to"]):
                raise ValueError("加注金额无效，或下注尚未重新开放")
            increase = amount - self.current_bet
            if increase >= self._raise_size:
                self._raise_size = increase
            self.current_bet = amount
            self._pay(seat, amount - self.committed[seat], kind)
            self._pending.update(i for i, bet in enumerate(self.committed) if bet < amount)
        else:
            raise ValueError("当前不能执行该动作")
        self._pending.discard(seat)
        self._reopen_at[seat] = self.current_bet + self._raise_size
        self._advance(seat)

    def _next_street(self):
        self._deck.pop()  # Burn one before each community-card street.
        if self.street == "preflop":
            self.street = "flop"
            self.board.extend(self._deck.pop() for _ in range(3))
        else:
            self.street = "turn" if self.street == "flop" else "river"
            self.board.append(self._deck.pop())
        self.events.append(dict(kind="board", seat=None, amount=0, total=0,
                                street=self.street, cards=self.board.copy(), board=self.board.copy()))
        self.current_bet = 0
        self._raise_size = self.big_blind
        self.committed = [0] * len(self.names)
        self._reopen_at = [0] * len(self.names)
        self._pending = set(range(len(self.names)))

    def _advance(self, last):
        live = [i for i, folded in enumerate(self.folded) if not folded]
        solvent = [i for i in live if self.stacks[i] > 0]
        while len(live) > 1:
            self._pending.intersection_update(solvent)
            if len(solvent) == 1:
                # A short blind can make the nominal big blind uncallable.
                # No one can bet into an empty side pot.
                only = solvent[0]
                self.current_bet = max(self.committed[i] for i in live)
                if self.committed[only] >= self.current_bet:
                    self._pending.clear()
            if self._pending:
                self.actor = next(i for i in self._after(last) if i in self._pending)
                return
            if self.street == "river":
                break
            self._next_street()
            last = self.button
        self._settle(live)

    def _settle(self, live):
        self.showdown = len(live) > 1
        scores = {i: evaluate(self.holes[i] + self.board) for i in live} if self.showdown else {}
        # Folded contributions are dead money. Only a change in eligibility
        # creates a distinct pot; an uncalled top bet returns to its owner.
        pots = []
        previous = 0
        for level in sorted(set(self.invested) - {0}):
            contributors = [i for i, total in enumerate(self.invested) if total >= level]
            amount = (level - previous) * len(contributors)
            previous = level
            uncalled = len(contributors) == 1
            eligible = contributors if uncalled else [i for i in contributors if not self.folded[i]]
            if pots and not uncalled and eligible == pots[-1][0]:
                pots[-1][1] += amount
            else:
                pots.append([eligible, amount, uncalled])

        order = list(self._after(self.button))
        for eligible, amount, uncalled in pots:
            best = max((scores[i] for i in eligible), default=None) if self.showdown else None
            winners = [i for i in order if i in eligible and
                       (uncalled or not self.showdown or scores[i] == best)]
            share, odd = divmod(amount, len(winners))
            shares = [share + (index < odd) for index in range(len(winners))]
            for i, award in zip(winners, shares):
                self.stacks[i] += award
            kind = "return" if uncalled else "side" if self.pots else "main"
            self.pots.append(dict(kind=kind, amount=amount, winners=winners, shares=shares))
        self.done = True
        self.actor = None
