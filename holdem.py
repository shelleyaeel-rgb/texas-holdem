"""Interactive Chinese console client for single-table and tournament play."""
import shutil
import sys
import unicodedata
from itertools import zip_longest

from engine import evaluate, rank_name
from storage import GameAlreadyOpen, data_directory, read_json, single_instance, write_json
from tournament import Tournament


STREETS = {"preflop": "翻牌前", "flop": "翻牌", "turn": "转牌", "river": "河牌"}
SUITS = {"s": "黑桃", "h": "红桃", "d": "方块", "c": "梅花"}
RULES = """
每桌最多 5 人，每人起始 1,000 筹码。用两张底牌和五张公共牌中最好的五张比大小。
牌型从大到小依次为同花顺、四条、葫芦、同花、顺子、三条、两对、一对、高牌。
单桌赛剩一人时夺冠。锦标赛从 40 人开始，剩 20 人或更少进入复赛，
剩 10 人或更少进入半决赛，剩 5 人或更少进入决赛。换桌和晋级都带走现有筹码。
每 10 手升一次盲注。全下仍可争夺自己投入的底池。结算后筹码归零便出局。
轮到你时输入数字行动，输入“记录 姓名”查看同桌见闻。加注金额是本轮总投入。
每手结束自动保存。输入 Q 离开，续赛从最近一次完整结算处开始。
""".strip()


class QuitGame(Exception):
    pass


def prompt(message):
    try:
        answer = input(message).strip()
    except (EOFError, KeyboardInterrupt):
        raise QuitGame from None
    if answer.lower() in {"q", "quit", "退出"}:
        raise QuitGame
    return answer


def valid_name(value):
    return isinstance(value, str) and value == value.strip() and 1 <= len(value) <= 24 and value.isprintable()


def profile_name(directory):
    path = directory / "player.json"
    profile = read_json(path)
    if profile is not None:
        if not isinstance(profile, dict) or not valid_name(profile.get("name")):
            raise ValueError(f"姓名档案无法读取，请检查 {path}")
        return profile["name"]
    print("初次入座，请输入你希望在牌桌上显示的真名。以后将直接使用这个名字。")
    while True:
        name = prompt("姓名（1–24 个字符） > ")
        if valid_name(name):
            write_json(path, {"name": name})
            return name
        print("请输入 1 至 24 个可显示的字符。")


def cards(values):
    return "  ".join(SUITS[c[-1].lower()] + c[:-1].replace("T", "10") for c in values)


def cell_width(char):
    if unicodedata.category(char) in {"Mn", "Me", "Cf"}:
        return 0
    return 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1


def display_width(text):
    return sum(cell_width(char) for char in text)


def wrap_cell(text, width):
    lines = []
    start = used = 0
    for index, char in enumerate(text):
        size = cell_width(char)
        if used + size > width:
            lines.append(text[start:index])
            start, used = index, 0
        used += size
    lines.append(text[start:])
    return lines


def print_row(values, widths, numeric=()):
    wrapped = [wrap_cell(value, width) for value, width in zip(values, widths)]
    for line in zip_longest(*wrapped, fillvalue=""):
        cells = []
        for column, (text, width) in enumerate(zip(line, widths)):
            padding = " " * (width - display_width(text))
            cells.append(padding + text if column in numeric else text + padding)
        print(("  " + "  ".join(cells)).rstrip())


def print_grid(headers, rows, minimums, numeric=()):
    widths = [max(minimum, *(display_width(value) for value in column))
              for minimum, column in zip(minimums, zip(headers, *rows))]
    # Reserve the indentation, inter-column gaps and the console's last cell.
    budget = shutil.get_terminal_size().columns - 2 * len(headers) - 1
    while sum(widths) > budget:
        widest = max(range(len(widths)), key=widths.__getitem__)
        if widths[widest] <= 2:
            break
        widths[widest] -= 1
    print_row(headers, widths, numeric)
    print_row(["-" * width for width in widths], widths)
    for row in rows:
        print_row(row, widths, numeric)


def show_notes(tour, query, names):
    if not query:
        targets = [name for name in names if name != tour.hero]
    elif query == tour.hero:
        print("这里记录你在牌桌上观察到的对手。")
        return
    elif query in tour.logs:
        targets = [query]
    else:
        print("尚无这位选手的同桌记录。")
        return
    for name in targets:
        entry = tour.logs.get(name, {})
        hands = entry.get("hands", 0)
        if not hands:
            print(f"  {name} · 首次同桌")
            continue
        line = f"  {name} · 已同桌 {hands} 手 · 主动下注或加注 {entry['raises']} 次"
        if entry.get("last_showdown"):
            line += f" · 最近亮牌 {entry['last_showdown']}"
        print(line)


def player_input(message, tour, names):
    while True:
        value = prompt(message)
        if value == "记录" or value.startswith("记录 "):
            show_notes(tour, value[2:].strip(), names)
        elif value in {"规则", "帮助", "?"}:
            print(RULES)
        else:
            return value


def print_table(hand, hero_index):
    print(f"\n{STREETS[hand.street]}  |  底池 {hand.pot:,}")
    print(f"  公共牌    {cards(hand.board) or '尚未发出'}")
    print(f"  你的底牌  {cards(hand.holes[hero_index])}\n")
    rows = []
    for i, name in enumerate(hand.names):
        positions = []
        if i == hand.button:
            positions.append("庄")
        if i == hand.sb_seat:
            positions.append("小盲")
        if i == hand.bb_seat:
            positions.append("大盲")
        status = "在局"
        if hand.folded[i]:
            status = "弃牌"
        elif hand.stacks[i] == 0:
            status = "全下"
        player = f"{name} (你)" if i == hero_index else name
        rows.append((player, "/".join(positions) or "-", f"{hand.stacks[i]:,}",
                     f"{hand.committed[i]:,}", status))
    print_grid(("选手", "位置", "剩余筹码", "本轮已投", "状态"), rows,
               minimums=(12, 7, 8, 8, 4), numeric=(2, 3))


def human_action(hand, tour, hero_index):
    hero = hero_index
    legal = hand.legal()
    call = legal["to_call"]
    minimum, maximum = legal["min_raise_to"], legal["max_raise_to"]
    can_raise = legal["can_raise"]
    print_table(hand, hero)
    options = [("[1] 弃牌", ""),
               ("[2] 跟注", f"再付 {call:,}") if call else ("[2] 过牌", "")]
    if can_raise and minimum <= maximum:
        title = "加注" if hand.current_bet else "下注"
        options.append((f"[3] {title}", f"总额 {minimum:,} 至 {maximum:,}，至少再付 {minimum - hand.committed[hero]:,}"))
    if can_raise or (call and call == hand.stacks[hero]):
        options.append(("[4] 全下", f"再付 {hand.stacks[hero]:,}"))
    def show_options():
        detail_width = max(4, shutil.get_terminal_size().columns - 13)
        for label, detail in options:
            print_row((label, detail), (8, detail_width))

    print()
    show_options()
    while True:
        choice = player_input("行动 > ", tour, hand.names)
        if choice == "1":
            return "fold", 0
        if choice == "2":
            return ("call" if call else "check"), 0
        if choice == "4":
            if can_raise:
                return "raise", maximum
            if call == hand.stacks[hero] and call:
                return "call", 0
        if choice == "3" and can_raise and minimum <= maximum:
            value = player_input(f"本轮总额（{minimum}–{maximum}，回车重选） > ", tour, hand.names)
            if not value:
                show_options()
                continue
            try:
                total = int(value)
            except ValueError:
                total = 0
            if minimum <= total <= maximum:
                extra = total - hand.committed[hero]
                print(f"本轮总额 {total}，从你的筹码再付 {extra}。")
                confirm = player_input("回车确认，输入 0 重选 > ", tour, hand.names)
                if not confirm:
                    return "raise", total
            else:
                print(f"总额应在 {minimum} 到 {maximum} 之间。")
            show_options()
            continue
        print("请输入当前菜单中的编号，或输入“帮助”。")


def print_events(hand, offset):
    name_width = min(max(8, max(map(display_width, hand.names))),
                     max(4, shutil.get_terminal_size().columns - 21))
    for event in hand.events[offset:]:
        kind = event["kind"]
        if kind == "board":
            print(f"\n{STREETS[event['street']]}   {cards(event['board'])}")
            continue
        if kind not in {"blind", "fold", "check", "call", "raise"}:
            continue
        who = hand.names[event["seat"]]
        if kind == "blind":
            blind = "小盲" if event["seat"] == hand.sb_seat else "大盲"
            action = f"投入{blind}"
        else:
            action = {"fold": "弃牌", "check": "过牌", "call": "跟注", "raise": "下注至"}[kind]
        amount = event["total"] if kind == "raise" else event["amount"]
        chips = f"{amount:,}" if amount else ""
        print_row((who, action, chips), (name_width, 8, 6), numeric=(2,))


def play_visible(hand, names, choose_bot, tour):
    hero = names.index(tour.hero)
    print("同桌  " + "、".join(names))
    print(f"你的底牌  {cards(hand.holes[hero])}")
    print_events(hand, 0)
    while not hand.done:
        if hand.actor == hero:
            action = human_action(hand, tour, hero)
            if action[0] == "fold":
                remaining = hand.folded.count(False) - 1
                if remaining > 1:
                    print(f"\n你已弃牌。桌上还有 {remaining} 人争夺底池，接下来自动模拟他们的行动。")
                else:
                    print("\n你已弃牌，桌上只剩一名选手。")
        else:
            action = choose_bot()
        offset = len(hand.events)
        hand.act(*action)
        print_events(hand, offset)


def print_result(hand, hero):
    print("\n── 本手结算 ──")
    if hand.showdown:
        print(f"公共牌  {cards(hand.board)}")
        shown = []
        for i, name in enumerate(hand.names):
            if not hand.folded[i]:
                score = evaluate(hand.holes[i] + hand.board)
                shown.append((name, cards(hand.holes[i]), rank_name(score)))
        print_grid(("选手", "亮出的底牌", "牌型"), shown, minimums=(12, 14, 6))
    else:
        winner = hand.names[hand.folded.index(False)]
        print(f"  其他选手都已弃牌，{winner} 直接收池。")
    side_number = 0
    for pot in hand.pots:
        kind = pot["kind"]
        if kind == "side":
            side_number += 1
        label = {"main": "主池", "side": f"边池 {side_number}", "return": "未被跟注，退回"}[kind]
        shares = "、".join(f"{hand.names[i]} +{share}" for i, share in zip(pot["winners"], pot["shares"]))
        print(f"  {label} {pot['amount']:,}  →  {shares}")

    if hand.folded[hand.names.index(hero)]:
        received = [0] * len(hand.names)
        for pot in hand.pots:
            for seat, amount in zip(pot["winners"], pot["shares"]):
                received[seat] += amount
        print("\n  本手筹码变动")
        rows = []
        for seat, name in enumerate(hand.names):
            net = received[seat] - hand.invested[seat]
            player = f"{name} (你)" if name == hero else name
            rows.append((player, f"{hand.invested[seat]:,}", f"{received[seat]:,}",
                         f"{net:+,}" if net else "0", f"{hand.stacks[seat]:,}"))
        print_grid(("选手", "投入", "收回", "净变化", "剩余筹码"), rows,
                   minimums=(12, 6, 6, 6, 8), numeric=(1, 2, 3, 4))


def mode_title(tour):
    return "五人单桌赛" if tour.size == 5 else "四十人锦标赛"


def standings(tour):
    if tour.ranks.get(tour.hero) == 1 and tour.stacks[tour.hero] > 0:
        print(f"\n恭喜夺冠！{tour.hero} 赢得全部 {tour.stacks[tour.hero]:,} 筹码。")
    else:
        tied = "并列" if tour.rank_tied(tour.hero) else ""
        print(f"\n{tour.hero} 已出局 · 最终名次  {tied}第 {tour.ranks[tour.hero]} 名 / {tour.size} 人")
    print(f"{mode_title(tour)}结束 · 共完成 {tour.wave} 手")


def checkpoint(path, tour):
    data = {"version": 1, "tournament": tour.to_dict()}
    while True:
        try:
            write_json(path, data)
            return
        except OSError as error:
            print(f"未能写入本手存档：{error}\n可释放磁盘空间后重试。")
            prompt("回车重试，Q 离开并保留之前的存档 > ")


def play(tour, path):
    while not tour.finished:
        stage, before = tour.stage, tour.players_left
        sb, bb = tour.blinds
        heading = f"{mode_title(tour)} · {stage}" if tour.size == 40 else mode_title(tour)
        print(f"\n══ {heading}   第 {tour.wave + 1} 手 ══")
        print(f"全场 {before}/{tour.size} 人   盲注 {sb}/{bb}   你的筹码 {tour.stacks[tour.hero]:,}")
        hand = tour.play_wave(lambda h, names, bot: play_visible(h, names, bot, tour))
        checkpoint(path, tour)
        print_result(hand, tour.hero)
        print(f"你的筹码 {tour.stacks[tour.hero]:,}   全场剩 {tour.players_left} 人   ·   已存档")
        if tour.finished:
            standings(tour)
            return
        if stage != tour.stage:
            print(f"晋级{tour.stage}！你将带着 {tour.stacks[tour.hero]:,} 筹码继续比赛。")
        while True:
            value = player_input("回车发下一手（或输入 1）  |  记录 姓名  |  Q 保存离开 > ", tour, hand.names)
            if value in {"", "1"}:
                break
            print("本手已结算。按回车或输入 1 继续比赛。")


def load_game(path, hero):
    data = read_json(path)
    if data is None:
        return None
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("存档版本无法识别")
    tour = Tournament.from_dict(data["tournament"])
    if tour.hero != hero:
        raise ValueError("存档中的参赛姓名与本机档案不符")
    return tour


def lobby(directory):
    print("\n德 州 扑 克  ·  无限注锦标赛\n")
    hero = profile_name(directory)
    path = directory / "match.json"
    existing = None
    try:
        existing = load_game(path, hero)
    except (ValueError, KeyError, TypeError, IndexError) as error:
        print(f"旧存档无法载入（{error}）。开始新赛前仍会询问是否覆盖。")
    print(f"入座选手  {hero}")
    active = existing is not None and not existing.finished
    if existing is not None and existing.finished:
        standings(existing)
    while True:
        print("\n[1] 五人单桌赛   [2] 四十人锦标赛   [?] 规则   [Q] 退出")
        if active:
            print(f"[3] 继续{mode_title(existing)} · {existing.stage} · 已打 {existing.wave} 手 · 筹码 {existing.stacks[hero]}")
        choice = prompt("选择 > ")
        if choice in {"?", "规则", "帮助"}:
            print(RULES)
        elif choice == "3" and active:
            return play(existing, path)
        elif choice in {"1", "2"}:
            if active or (existing is None and path.exists()):
                if prompt("开始新赛将覆盖旧的比赛存档。输入 Y 确认，回车取消 > ").lower() != "y":
                    continue
            tour = Tournament.new(hero, 5 if choice == "1" else 40)
            checkpoint(path, tour)
            return play(tour, path)
        else:
            print("请选择菜单中列出的选项。")


def main():
    directory = data_directory()
    try:
        with single_instance(directory):
            lobby(directory)
    except QuitGame:
        print("\n已离开牌桌。续赛将从最近的存档开始。")
    except GameAlreadyOpen:
        print("本机已打开一场游戏，请切回原来的窗口。", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已离开牌桌。续赛将从最近的存档开始。")
    except (OSError, ValueError) as error:
        print(f"游戏无法继续：{error}\n本机数据目录  {directory}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
