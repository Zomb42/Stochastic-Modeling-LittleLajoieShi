"""Mock trading the model's disagreements with Kalshi: where on the game and price curve does it win, and does
trading only those situations (or only certain teams' games) make money out of sample?

Every trade buys one $1 contract at Kalshi's **midpoint** on the side the model favors (home YES when the model is
above Kalshi, home NO when below) and holds it to settlement. Gain = payoff - price. Fees are NOT applied (project
convention; see the note in the report). Reads committed files only; runs in seconds.

  D1  Where the model wins: mean gain per contract by inning group x the score for the side we buy, and by inning
      group x the price of the side we buy, for 2025 and 2026 separately.
  D2  Trade only the winning cells. Cells are chosen on one season and traded in the other (both directions), next
      to the same cells chosen with hindsight on the traded season itself.
  D3  Teams: model trades in games of good vs poor teams (by final record = hindsight; by record so far = fair; by
      last season = fair), and a no-model benchmark that buys or sells those teams at the pregame price.

    python -m scripts.mock_trade --out results/disagreement
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from scripts.disagreement import BLUE, GRID, INK, INK2, ORANGE, final_records, load, pyplot, style
from src.mlb_kalshi.metrics import bootstrap_ratio, game_bootstrap

MIN_D = 0.005            # trade only when |model - Kalshi| >= 0.5¢
MIN_GAMES = 50           # a cell needs trades in this many games of the choosing season to be eligible
INNINGS = [("1–3", 1, 3), ("4–6", 4, 6), ("7–9", 7, 9), ("10+", 10, 99)]
LEADS = [("behind 2+", -99, -2), ("behind 1", -1, -1), ("tied", 0, 0), ("ahead 1", 1, 1), ("ahead 2+", 2, 99)]
PRICES = [("under 20¢", 0, 0.2), ("20–40¢", 0.2, 0.4), ("40–60¢", 0.4, 0.6), ("60–80¢", 0.6, 0.8), ("80¢+", 0.8, 1.01)]
RED = "#ec4647"


def trades(P):
    """Per plate appearance: the side the model favors, its price and payoff, and the trade's cell labels."""
    D = P["m"] - P["k"]
    side = np.sign(D)
    price = np.where(side > 0, P["k"], 1 - P["k"])
    payoff = np.where(side > 0, P["y"], 1 - P["y"])
    T = {"on": np.abs(D) >= MIN_D, "side": side, "price": price, "gain": payoff - price, "won": payoff,
         "lead": side * P["diff"]}
    T["inning"] = np.select([P["inning"] <= hi for _, _, hi in INNINGS], range(len(INNINGS)))
    T["leadbin"] = np.select([(T["lead"] >= lo) & (T["lead"] <= hi) for _, lo, hi in LEADS], range(len(LEADS)))
    T["pricebin"] = np.select([(price >= lo) & (price < hi) for _, lo, hi in PRICES], range(len(PRICES)))
    return T


def stats(P, T, mask, plan):
    """Contracts, games, total $, mean ¢ per contract with a 95% game-bootstrap interval, share that paid out."""
    mask = mask & T["on"]
    n = int(mask.sum())
    if n == 0:
        return {"contracts": 0, "games": 0, "total": 0.0, "mean": (np.nan, np.nan, np.nan), "won": np.nan,
                "price": np.nan, "fee": np.nan}
    return {"contracts": n, "games": int(np.unique(P["game"][mask]).size), "total": float(T["gain"][mask].sum()),
            "mean": bootstrap_ratio(T["gain"] * mask, mask.astype(float), plan), "won": float(T["won"][mask].mean()),
            "price": float(T["price"][mask].mean()),
            "fee": float((0.07 * T["price"] * (1 - T["price"]))[mask].mean())}


def first_per_game(P, mask):
    """Keep only the first qualifying plate appearance of each game (one independent bet per game)."""
    keep = np.zeros_like(mask)
    seen = set()
    for i in np.lexsort((P["pa"], P["game"])):
        if mask[i] and P["game"][i] not in seen:
            seen.add(P["game"][i])
            keep[i] = True
    return keep


def cents(t):
    est, lo, hi = (100 * v for v in t)
    return f"{est:+.2f} ({lo:+.2f}, {hi:+.2f})"


def row(name, s):
    return (f"| {name} | {s['contracts']:,} | {s['games']:,} | {s['price']:.2f} | {100 * s['won']:.1f}% | "
            f"{cents(s['mean'])} | {s['total']:+,.0f} | {100 * s['fee']:.2f}¢ |")


HEAD = ["| Trades | Contracts | Games | Avg price paid | Contracts that paid $1 | Gain per contract, ¢ (95% CI) "
        "| Total gain, $ | Typical taker fee (not applied) |", "|---|---|---|---|---|---|---|---|"]


# ---------------------------------------------------------------------------------------------- D1
def cell_means(P, T, season, key, nbins):
    out = np.full((len(INNINGS), nbins), np.nan)
    games = np.zeros((len(INNINGS), nbins), int)
    sel = T["on"] & (P["season"] == season)
    for a in range(len(INNINGS)):
        for b in range(nbins):
            m = sel & (T["inning"] == a) & (T[key] == b)
            if m.any():
                out[a, b] = T["gain"][m].mean()
                games[a, b] = np.unique(P["game"][m]).size
    return out, games


def part_d1(P, T, out):
    from matplotlib.colors import LinearSegmentedColormap
    plt = pyplot()
    cmap = LinearSegmentedColormap.from_list("div", [RED, "#efefef", BLUE])
    fig, axes = plt.subplots(2, 2, figsize=(12, 7.4))
    lines = ["## D1. Where on the game and price curve the model wins", "",
             "Mean gain per contract (¢) from buying, at the midpoint, the side the model favors at every plate "
             f"appearance where it disagrees with Kalshi by at least {100 * MIN_D:.1f}¢, held to settlement. Blue: "
             "the model's side did better than Kalshi's price; red: worse. Small text: games with trades in the cell. "
             "A real pattern should have the same color in both seasons.", "", "![Where the model wins](D1_where_model_wins.png)", ""]
    for r, (key, bins, title) in enumerate([("leadbin", LEADS, "Score for the side the model favors"),
                                            ("pricebin", PRICES, "Kalshi price of the side the model favors")]):
        for c, season in enumerate((2025, 2026)):
            ax = axes[r, c]
            vals, games = cell_means(P, T, season, key, len(bins))
            ax.imshow(np.clip(100 * vals, -5, 5), cmap=cmap, vmin=-5, vmax=5, aspect="auto")
            for a in range(len(INNINGS)):
                for b in range(len(bins)):
                    if games[a, b]:
                        ax.text(b, a - 0.1, f"{100 * vals[a, b]:+.1f}", ha="center", va="center", fontsize=10, color=INK)
                        ax.text(b, a + 0.25, f"{games[a, b]} g", ha="center", va="center", fontsize=7, color=INK)
            ax.set_xticks(range(len(bins)), [b[0] for b in bins], fontsize=9)
            ax.set_yticks(range(len(INNINGS)), [f"innings {i[0]}" for i in INNINGS], fontsize=9)
            ax.set_title(f"{season}: {title}", loc="left", fontsize=10)
            for side in ax.spines.values():
                side.set_visible(False)
            ax.tick_params(length=0, colors=INK2)
        lines += [f"### {title} (¢ per contract)", "",
                  "| Innings | " + " | ".join(f"{b[0]}: 2025 | 2026" for b in bins) + " |",
                  "|---|" + "---|---|" * len(bins)]
        v25, g25 = cell_means(P, T, 2025, key, len(bins))
        v26, g26 = cell_means(P, T, 2026, key, len(bins))
        for a, (name, _, _) in enumerate(INNINGS):
            cells = []
            for b in range(len(bins)):
                for v, g in ((v25, g25), (v26, g26)):
                    cells.append("" if not g[a, b] else f"{100 * v[a, b]:+.1f} ({g[a, b]} g)")
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        same = np.sum((np.sign(v25) == np.sign(v26)) & (g25 >= MIN_GAMES) & (g26 >= MIN_GAMES))
        total = np.sum((g25 >= MIN_GAMES) & (g26 >= MIN_GAMES))
        lines += ["", f"Cells with at least {MIN_GAMES} games in both seasons: {total}; same sign in both seasons: "
                  f"{same} (a coin would give about {total / 2:.0f}).", ""]
    fig.suptitle("Gain per contract (¢) from buying the model's side at the midpoint. Blue: model's side beat "
                 "Kalshi's price; red: it did worse", x=0.01, ha="left", fontsize=10.5, color=INK)
    fig.tight_layout()
    fig.savefig(out / "D1_where_model_wins.png", dpi=140)
    plt.close(fig)
    return lines


# ---------------------------------------------------------------------------------------------- D2
def chosen_cells(P, T, season, key, nbins):
    vals, games = cell_means(P, T, season, key, nbins)
    return {(a, b) for a in range(len(INNINGS)) for b in range(nbins) if games[a, b] >= MIN_GAMES and vals[a, b] > 0}


def in_cells(T, key, cells):
    m = np.zeros_like(T["on"])
    for a, b in cells:
        m |= (T["inning"] == a) & (T[key] == b)
    return m


def part_d2(P, T, plan, out):
    lines = ["## D2. Trading only the situations where the model wins", "",
             "**Rule.** A cell (from the D1 maps) is chosen if, in the *choosing* season, it had trades in at least "
             f"{MIN_GAMES} games and a positive mean gain. Then every qualifying plate appearance in the chosen cells "
             "is traded in the *other* season. That is the honest test: a trader in 2026 could only have known 2025. "
             "\"Hindsight\" rows choose the cells on the traded season itself, which guarantees a profit by "
             "construction; the gap between the two is how much of the hindsight profit was luck.", "",
             "\"One per game\" keeps only the first qualifying plate appearance of each game, so the bets are "
             "independent. \"Every plate appearance\" buys again at every qualifying plate appearance, so one game "
             "can hold dozens of contracts on the same outcome.", ""]
    summary = {}
    curves = {}
    for key, bins, label in [("leadbin", LEADS, "inning × score"), ("pricebin", PRICES, "inning × price")]:
        for choose, trade in ((2025, 2026), (2026, 2025)):
            cells = chosen_cells(P, T, choose, key, len(bins))
            hind = chosen_cells(P, T, trade, key, len(bins))
            season = P["season"] == trade
            honest, hindsight = season & in_cells(T, key, cells), season & in_cells(T, key, hind)
            res = {"all disagreements": stats(P, T, season, plan),
                   "chosen on the other season": stats(P, T, honest, plan),
                   "chosen on this season (hindsight)": stats(P, T, hindsight, plan),
                   "all disagreements, one per game": stats(P, T, first_per_game(P, season & T["on"]), plan),
                   "chosen on the other season, one per game": stats(P, T, first_per_game(P, honest & T["on"]), plan),
                   "chosen on this season, one per game (hindsight)":
                       stats(P, T, first_per_game(P, hindsight & T["on"]), plan)}
            summary[f"{label}: choose {choose}, trade {trade}"] = {**res, "cells": sorted(cells)}
            names = [f"{INNINGS[a][0]} / {bins[b][0]}" for a, b in sorted(cells)]
            lines += [f"### Cells by {label}: chosen on {choose}, traded in {trade}", "",
                      f"Chosen ({len(cells)} of {len(INNINGS) * len(bins)}): " + ", ".join(names) + ".", ""] + HEAD
            lines += [row(k, v) for k, v in res.items()] + [""]
            if key == "leadbin":
                curves[trade] = {"chosen on the other season": honest, "chosen on this season (hindsight)": hindsight,
                                 "all disagreements": season}

    # cumulative P&L, inning x score cells
    plt = pyplot()
    order = np.argsort([w for w in P["when"]], kind="stable")
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.6), sharey=True)
    styles = {"chosen on the other season": (BLUE, "-"), "chosen on this season (hindsight)": (INK2, "--"),
              "all disagreements": (ORANGE, "-")}
    for ax, trade in zip(axes, (2025, 2026)):
        for name, mask in curves[trade].items():
            m = (mask & T["on"])[order]
            g = T["gain"][order][m]
            color, ls = styles[name]
            ax.plot(np.arange(1, g.size + 1), np.cumsum(g), color=color, ls=ls, lw=2,
                    label=name.replace("the other season", f"{4051 - trade}") + f" (total {g.sum():+,.0f} \\$)")
        ax.axhline(0, color=INK2, lw=1)
        ax.set_title(f"Traded in {trade} (cells by inning × score)", loc="left")
        ax.set_xlabel("Contracts, in time order")
        ax.legend(frameon=False, fontsize=8, loc="upper left")
        style(ax)
    axes[0].set_ylabel("Cumulative gain, \\$ (one \\$1 contract per trade,\nmidpoint, no fees)")
    fig.tight_layout()
    fig.savefig(out / "D2_cumulative_pnl.png", dpi=140)
    plt.close(fig)
    lines += ["![Cumulative gain](D2_cumulative_pnl.png)", ""]

    # the two patterns that held in both seasons in the earlier analysis, traded on their own
    lines += ["### The two patterns that repeated in both seasons, traded on their own", "",
              "These were noticed by looking at both seasons, so they are **not** out of sample: they show the size "
              "of the effect, not a tested strategy.", ""] + HEAD
    pat = {"tied score": T["lead"] == 0, "extra innings": T["inning"] == 3,
           "model backs a team behind by 2+ (expected to lose)": T["lead"] <= -2}
    for season in (2025, 2026):
        for name, mask in pat.items():
            s = stats(P, T, mask & (P["season"] == season), plan)
            summary[f"pattern {name} {season}"] = s
            lines.append(row(f"{season}: {name}", s))
    lines.append("")
    return lines, summary


# ---------------------------------------------------------------------------------------------- D3
def records_to_date(catalog, seasons):
    """{gamePk: {team: (wins, losses) before this game}} from every final regular-season game."""
    out = {}
    for season in seasons:
        sched = json.loads((catalog / "raw" / f"mlb_schedule_{season}.json").read_bytes())
        rows = [g for d in sched["dates"] for g in d["games"]
                if g["gameType"] == "R" and g["status"]["abstractGameState"] == "Final"]
        rows.sort(key=lambda g: g["gameDate"])
        rec = defaultdict(lambda: [0, 0])
        done = set()
        for g in rows:
            pk = g["gamePk"]
            if pk in done:
                continue
            done.add(pk)
            h, a = g["teams"]["home"], g["teams"]["away"]
            out[pk] = {h["team"]["name"]: tuple(rec[h["team"]["name"]]), a["team"]["name"]: tuple(rec[a["team"]["name"]])}
            if h.get("isWinner") is None:
                continue
            for t in (h, a):
                rec[t["team"]["name"]][0 if t["isWinner"] else 1] += 1
    return out


def part_d3(P, T, games, catalog, plan, out):
    finals = final_records(catalog, (2025, 2026))
    to_date = records_to_date(catalog, (2025, 2026))
    rank = {}
    for season in (2025, 2026):
        teams = sorted((t for (s, t) in finals if s == season), key=lambda t: -finals[(season, t)][0] /
                       sum(finals[(season, t)]))
        rank[season] = {"top": set(teams[:5]), "bottom": set(teams[-5:])}

    def good_so_far(pk, team, sign):
        w, l = to_date.get(pk, {}).get(team, (0, 0))
        return w + l >= 20 and (w / (w + l) >= 0.55 if sign > 0 else w / (w + l) <= 0.45)

    lines = ["## D3. Teams", "",
             "**Hindsight warning.** \"Top 5 / bottom 5 by final record\" uses the final standings, which nobody "
             "knows during the season, and the teams with the best records are partly the luckiest (section 11). "
             "Those rows describe what happened; only the \"record so far\" and \"last season\" rows could have been "
             "traded. Record so far: at least 20 games played and a win share of .550 or better (good) or .450 or "
             "worse (poor) before the game.", "",
             "### Model trades in those teams' games", "",
             "Same trades as before (the model's side at the midpoint), restricted to games involving the group, and "
             "split by whether the model's side *is* the group's team.", ""] + HEAD
    summary = {}
    group_defs = []
    for season in (2025, 2026):
        s_mask = P["season"] == season
        for g_name, test in (("top 5 by final record (hindsight)", lambda t, s=season: t in rank[s]["top"]),
                             ("bottom 5 by final record (hindsight)", lambda t, s=season: t in rank[s]["bottom"])):
            group_defs.append((season, g_name, test))
    group_defs.append((2026, "2025's top 5 (fair)", lambda t: t in rank[2025]["top"]))
    group_defs.append((2026, "2025's bottom 5 (fair)", lambda t: t in rank[2025]["bottom"]))
    for season in (2025, 2026):
        group_defs.append((season, "Milwaukee (hindsight)", lambda t: t == "Milwaukee Brewers"))

    for season, g_name, test in group_defs:
        s_mask = P["season"] == season
        home_in = np.array([test(t) for t in P["home"]])
        away_in = np.array([test(t) for t in P["away"]])
        for_team = (home_in & (T["side"] > 0)) | (away_in & (T["side"] < 0))
        against = (home_in & (T["side"] < 0)) | (away_in & (T["side"] > 0))
        for lean, m in (("model backs them", for_team), ("model bets against them", against)):
            s = stats(P, T, s_mask & m, plan)
            summary[f"{season} {g_name} {lean}"] = s
            lines.append(row(f"{season}, {g_name}: {lean}", s))
    # record so far (fair), both seasons
    good_home = np.array([good_so_far(g, h, +1) for g, h in zip(P["game"], P["home"])])
    good_away = np.array([good_so_far(g, a, +1) for g, a in zip(P["game"], P["away"])])
    poor_home = np.array([good_so_far(g, h, -1) for g, h in zip(P["game"], P["home"])])
    poor_away = np.array([good_so_far(g, a, -1) for g, a in zip(P["game"], P["away"])])
    for g_name, hm, am in (("good so far (fair)", good_home, good_away), ("poor so far (fair)", poor_home, poor_away)):
        for lean, m in (("model backs them", (hm & (T["side"] > 0)) | (am & (T["side"] < 0))),
                        ("model bets against them", (hm & (T["side"] < 0)) | (am & (T["side"] > 0)))):
            s = stats(P, T, m, plan)
            summary[f"both {g_name} {lean}"] = s
            lines.append(row(f"2025–26, {g_name}: {lean}", s))
    lines.append("")

    # no-model benchmark: buy (or sell) the team at the pregame midpoint, one contract per game
    lines += ["### No model: buy the good teams and sell the poor ones before first pitch", "",
              "One contract per game at Kalshi's pregame midpoint, held to settlement. \"Sell\" means buying the "
              "opponent. This uses no Markov chain at all; it asks whether the market's pregame price misjudged "
              "these teams.", "",
              "| Strategy | Games | Gain per game, ¢ (95% CI) | Total gain, $ |", "|---|---|---|---|"]
    ids, gain, kind = [], [], []

    def bench(name, season_set, pick):
        rows = []
        for g in games:
            if g["season"] not in season_set:
                continue
            for team, won, price in ((g["home"], g["y"], g["p0"]), (g["away"], 1 - g["y"], 1 - g["p0"])):
                act = pick(g, team)
                if act:
                    rows.append((g["game"], act * (won - price)))
        if not rows:
            return
        gid = np.array([r[0] for r in rows])
        x = np.array([r[1] for r in rows])
        est = bootstrap_ratio(x, np.ones_like(x), game_bootstrap(gid, n_boot=1000, seed=1))
        summary[f"bench {name}"] = {"games": len(rows), "mean": est, "total": float(x.sum())}
        lines.append(f"| {name} | {len(rows):,} | {cents(est)} | {x.sum():+,.1f} |")

    for season in (2025, 2026):
        bench(f"{season}: buy top 5, sell bottom 5 by final record (hindsight)", {season},
              lambda g, t, s=season: 1 if t in rank[s]["top"] else -1 if t in rank[s]["bottom"] else 0)
        bench(f"{season}: buy Milwaukee every game (hindsight)", {season},
              lambda g, t: 1 if t == "Milwaukee Brewers" else 0)
    bench("2026: buy 2025's top 5, sell 2025's bottom 5 (fair)", {2026},
          lambda g, t: 1 if t in rank[2025]["top"] else -1 if t in rank[2025]["bottom"] else 0)
    bench("2026: buy 2025's best-record team (Milwaukee) every game (fair rule, but only one team)", {2026},
          lambda g, t: 1 if t == "Milwaukee Brewers" else 0)
    bench("2025–26: buy teams good so far, sell teams poor so far (fair)", {2025, 2026},
          lambda g, t: 1 if good_so_far(g["game"], t, +1) else -1 if good_so_far(g["game"], t, -1) else 0)
    lines += ["", "Top 5 2025: " + ", ".join(sorted(rank[2025]["top"])) + ". Bottom 5 2025: "
              + ", ".join(sorted(rank[2025]["bottom"])) + ". Top 5 2026: " + ", ".join(sorted(rank[2026]["top"]))
              + ". Bottom 5 2026: " + ", ".join(sorted(rank[2026]["bottom"])) + ".", ""]
    return lines, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--predictions", type=Path, default=Path("results/evaluation/predictions_by_pa.csv.gz"))
    parser.add_argument("--games", type=Path, default=Path("results/evaluation/games.csv"))
    parser.add_argument("--catalog", type=Path, default=Path("data/catalog"))
    parser.add_argument("--out", type=Path, default=Path("results/disagreement"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    P, games = load(args.predictions, args.games, args.catalog)
    when = {g["game"]: g["when"] for g in games}
    P["when"] = np.array([when[g] for g in P["game"]])
    T = trades(P)
    plan = game_bootstrap(P["game"], n_boot=1000, seed=0)

    report = ["# Mock trading the model's disagreements with Kalshi", "",
              "Generated by `python -m scripts.mock_trade` from committed files only. Explanation and conclusions: "
              "docs/model_and_results.md, section 10.5.", "",
              "**Trade.** Buy one $1 contract at Kalshi's midpoint on the side the model favors (home YES if the "
              "model is above Kalshi, home NO if below), whenever they differ by at least "
              f"{100 * MIN_D:.1f}¢, and hold it to settlement. Gain per contract = payoff ($1 or $0) − price.", "",
              "**What is left out.** (1) *Fees are not applied.* Kalshi's general fee schedule charges a taker "
              "about 0.07 × P × (1 − P) dollars per contract, rounded up to the cent per order: 1.75¢ at a 50¢ "
              "price, 1.12¢ at 20¢ or 80¢; maker fees are lower or zero on many markets. The last column of each "
              "table shows the typical taker fee at the prices traded, for reference only. (2) *The spread is not "
              "paid.* Trading at the midpoint assumes a resting order that gets filled; the median quoted spread "
              f"here is {100 * np.median(P['spread']):.0f}¢. (3) Prices are 1-minute candle closes, not executable "
              "quotes. This is an illustration, not a backtest.", ""]
    report += part_d1(P, T, args.out)
    d2, s2 = part_d2(P, T, plan, args.out)
    d3, s3 = part_d3(P, T, games, args.catalog, plan, args.out)
    report += d2 + d3
    (args.out / "MOCK_TRADES.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (args.out / "mock_trades.json").write_text(json.dumps({"D2": s2, "D3": s3}, indent=1, default=float) + "\n")
    print(f"Wrote {args.out / 'MOCK_TRADES.md'}")


if __name__ == "__main__":
    main()
