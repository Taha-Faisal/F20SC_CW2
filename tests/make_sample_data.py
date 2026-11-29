"""Generate a small lichess-style PGN file (optionally .zst) for testing.

Usage: python tests/make_sample_data.py OUT.pgn[.zst] [N_GAMES]
"""

import random
import sys
from datetime import datetime, timedelta

OPENINGS = [
    "Sicilian Defense: Najdorf Variation", "Sicilian Defense", "French Defense: Advance Variation",
    "Caro-Kann Defense: Hillbilly Attack", "Englund Gambit: Stockholm Variation",
    "Queen's Pawn Game", "Italian Game: Two Knights Defense", "Scandinavian Defense", "?",
]
TIME_CONTROLS = ["60+0", "120+1", "180+0", "300+3", "600+0", "900+10", "1800+0", "15+0", "-"]


def make_game(rng, players, ratings, when):
    white, black = rng.sample(players, 2)
    diff = rng.randint(-12, 12)
    lines = [
        '[Event "Rated Blitz game"]', '[Site "https://lichess.org/abcd"]',
        f'[White "{white}"]', f'[Black "{black}"]', '[Result "1-0"]',
        f'[UTCDate "{when:%Y.%m.%d}"]', f'[UTCTime "{when:%H:%M:%S}"]',
        f'[WhiteElo "{ratings[white]}"]', f'[BlackElo "{ratings[black]}"]',
        f'[WhiteRatingDiff "{diff:+d}"]', f'[BlackRatingDiff "{-diff:+d}"]',
        '[ECO "B20"]', f'[Opening "{rng.choice(OPENINGS)}"]',
        f'[TimeControl "{rng.choice(TIME_CONTROLS)}"]', '[Termination "Normal"]',
    ]
    ratings[white] += diff
    ratings[black] -= diff
    return "\n".join(lines) + "\n\n1. e4 c5 2. Nf3 { [%clk 0:01:00] } d6 1-0\n\n"


def main(out_path, n_games=2000, seed=1):
    rng = random.Random(seed)
    players = [f"player{i}" for i in range(60)] + ['Quote"Man', "NA"]
    ratings = {p: rng.randint(800, 2400) for p in players}
    start = datetime(2013, 1, 1)
    text = "".join(make_game(rng, players, ratings, start + timedelta(minutes=3 * i))
                   for i in range(n_games))
    text = text.replace('[White "Quote"Man"]', '[White "Quote\\"Man"]').replace(
        '[Black "Quote"Man"]', '[Black "Quote\\"Man"]')
    data = text.encode()
    if out_path.endswith(".zst"):
        import zstandard
        data = zstandard.ZstdCompressor().compress(data)
    with open(out_path, "wb") as handle:
        handle.write(data)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 2000)
