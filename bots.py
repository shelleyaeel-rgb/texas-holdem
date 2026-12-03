"""Named tournament opponents. Decisions only receive the acting player's view."""

from itertools import product

from engine import evaluate


BOT_NAMES = (
    "林川", "周扬", "许棠", "陈墨", "宋知远", "沈宁", "夏禾", "顾言",
    "姚青", "唐悦", "韩松", "方澄", "秦朗", "苏晴", "安然", "温衡",
    "梁溪", "陆遥", "胡嘉", "江帆", "向晚", "钟意", "程野", "罗青",
    "蒋宁", "白露", "楚航", "何安", "鲁源", "徐策", "傅晓", "叶临",
    "赵衡", "杜若", "于菲", "黎明", "郑越", "邵平", "季舟",
)
STYLE = ("looseness", "aggression", "bluffing", "sizing")
SKILL = ("judgment", "odds", "observation", "management")
RANKS = "23456789TJQKA"
DECK = tuple(rank + suit for rank in RANKS for suit in "shdc")


def opponent_names(hero_name, count):
    if not 0 <= count <= len(BOT_NAMES):
        raise ValueError("对手人数超出范围")
    return tuple(name for name in (*BOT_NAMES, "孟如") if name != hero_name)[:count]


def generate_profiles(names, rng):
    """Eight ratings per entrant, regenerated independently for each new match."""
    # Every pair of distinct grid points differs by at least 20 on one axis.
    # Jitter of two points each way preserves at least a 16-point difference.
    centers = (10, 30, 50, 70, 90)
    candidates = list(product(centers, repeat=4))
    # Central values are more common; draw without replacement for variety.
    weights = {10: 1, 30: 3, 50: 4, 70: 3, 90: 1}
    tickets = []
    for candidate in candidates:
        weight = 1
        for value in candidate:
            weight *= weights[value]
        tickets.append(rng.random() ** (1 / weight))
    candidates = [candidate for _, candidate in sorted(zip(tickets, candidates), reverse=True)]
    profiles = {}
    for name, candidate in zip(names, candidates):
        ratings = {key: value + rng.randint(-2, 2) for key, value in zip(STYLE, candidate)}
        ratings.update({key: round(rng.triangular(12, 88, 50)) for key in SKILL})
        strength, weakness = rng.sample(SKILL, 2)
        ratings[strength] = rng.randint(65, 97)
        ratings[weakness] = rng.randint(5, 42)
        profiles[name] = ratings
    return profiles


def _preflop_equity(hole, opponents):
    high, low = sorted((RANKS.index(card[0]) + 2 for card in hole), reverse=True)
    if high == low:
        heads_up = 0.50 + 0.029 * (high - 2)
    else:
        heads_up = 0.17 + 0.022 * high + 0.012 * low
        heads_up += 0.035 * (hole[0][1] == hole[1][1])
        heads_up += 0.017 * (high - low <= 2)
    return heads_up ** (1 + 0.52 * (opponents - 1))


def _postflop_equity(hole, board, opponents, judgment, rng):
    """Sample unknown runouts and opponent holdings without using the actual deck."""
    known = set(hole) | set(board)
    unseen = [card for card in DECK if card not in known]
    needed = 5 - len(board)
    trials = 8 + round(12 * judgment)
    win_share = 1 / (opponents + 1)
    for _ in range(trials):
        sample = rng.sample(unseen, needed + 2 * opponents)
        runout = list(board) + sample[:needed]
        hero_rank = evaluate(runout + list(hole))
        tied = 1
        for index in range(needed, len(sample), 2):
            other_rank = evaluate(runout + sample[index:index + 2])
            if other_rank > hero_rank:
                break
            tied += other_rank == hero_rank
        else:
            win_share += 1 / tied
    return win_share / (trials + 1)


def _opponent_tendencies(view, opponents, observations):
    """Smoothed estimates from previously witnessed public decisions."""
    fold_rates = []
    raise_rates = []
    for seat in opponents:
        entry = observations.get(view["names"][seat], {})
        fold_rates.append((entry.get("folds_to_bet", 0) + 2) / (entry.get("faced_bets", 0) + 5))
        raise_rates.append((entry.get("raises", 0) + 1) / (entry.get("decisions", 0) + 5))
    return sum(fold_rates) / len(fold_rates), sum(raise_rates) / len(raise_rates)


def choose_action(view, profile, rng, observations=None):
    """Choose a legal (action, raise_to) using public information and own cards."""
    actor = view["actor"]
    legal = view["legal"]
    cost = legal["to_call"]
    opponents = [i for i, folded in enumerate(view["folded"]) if i != actor and not folded]
    loose, aggressive, bluff, sizing = (profile[key] / 100 for key in STYLE)
    judgment, pot_skill, observation, management = (profile[key] / 100 for key in SKILL)
    blind = view["big_blind"]
    stack = view["stacks"][actor]
    pot = view["pot"]
    preflop = view["street"] == "preflop"
    if preflop:
        equity = _preflop_equity(view["hole"], len(opponents))
    else:
        equity = _postflop_equity(view["hole"], view["board"], len(opponents), judgment, rng)
    # Less experienced players misread equivalent hands more often.
    equity += rng.uniform(-1, 1) * (0.02 + 0.17 * (1 - judgment))
    seats = len(view["names"])
    to_button = (view["button"] - actor) % seats
    late = to_button <= 1
    equity += (0.035 if late else -0.015) * (stack > 2 * blind)
    fold_rate, raise_rate = _opponent_tendencies(view, opponents, observations or {})
    if cost:
        equity += observation * (raise_rate - 0.20) * 0.16

    price = cost / max(1, pot + cost)
    # Poor odds readers lean on the face value of the bet, even in a huge pot.
    perceived_price = pot_skill * price + (1 - pot_skill) * min(0.64, cost / (cost + 3 * blind))
    pressure = perceived_price + 0.10 - 0.16 * loose
    if preflop:
        # Opening ranges widen with position, fewer opponents and a looser style.
        entry = (0.49 - 0.19 * loose) ** (1 + 0.34 * (len(opponents) - 1))
        pressure = max(pressure, entry + (0.075 if view["current_bet"] > blind else 0))
    shallow = stack / blind < 9
    if shallow:
        pressure += management * (0.055 if cost >= 0.5 * stack else -0.04)

    events = [e for e in view["events"] if e["street"] == view["street"] and e["kind"] == "raise"]
    own_raises = sum(e["seat"] == actor for e in events)
    all_in_opponent = any(view["stacks"][i] == 0 for i in opponents)
    bluff_chance = (0.015 + 0.25 * bluff ** 2) * (0.5 + aggressive)
    bluff_chance *= (1 + observation * (fold_rate - 0.40) * 2) / len(opponents)
    bluff_chance /= 1 + 2 * len(events)
    bluff_chance *= 0.22 if cost > pot / 2 else 1
    bluff_chance *= 0.35 if not late else 1
    bluff_chance *= max(0.05, 1 - 0.85 * management) if cost >= stack / 2 else 1
    bluffing = legal["can_raise"] and not all_in_opponent and rng.random() < bluff_chance

    if cost and equity < pressure and not bluffing:
        return "fold", None

    value_threshold = (0.70 - 0.15 * aggressive) ** (1 + 0.38 * (len(opponents) - 1))
    value_threshold += min(0.21, len(events) * 0.055 + own_raises * 0.035)
    value_threshold += 0.10 * perceived_price
    if shallow and preflop and cost < stack:
        value_threshold -= 0.08 * management
    value_raise = equity > value_threshold and rng.random() < 0.33 + 0.64 * aggressive
    if legal["can_raise"] and (value_raise or bluffing):
        fraction = (0.28 + 0.80 * sizing) * rng.uniform(0.85, 1.15)
        increment = fraction * (pot + cost)
        unit = max(1, blind // 4)
        target = round((view["current_bet"] + increment) / unit) * unit
        target = max(target, legal["min_raise_to"])
        if shallow and preflop and rng.random() < management:
            target = legal["max_raise_to"]
        return "raise", min(legal["max_raise_to"], target)
    return ("call" if cost else "check"), None
