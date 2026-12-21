---
name: test-idea
description: Test a trading idea on three years of history before anyone believes it. Turns the idea into a rule or filter, runs it through the history study and the strategy mutator, and reports train / check / sealed results in plain words. Use when the owner proposes a strategy, a filter, an indicator, a time-of-day rule, or asks "would X have worked".
---

Test this idea: $ARGUMENTS

The goal is an honest answer, not a confirmation. Most ideas fail; say so plainly when they do.

## 1. Pin the idea down

Write it as a rule a machine can check on 5-minute bars: when to enter, which direction, and what
would have to be true for it to be wrong. If it needs data the bars do not hold (news, spread,
order flow, options), say it cannot be tested this way and stop.

Decide which kind it is:

| Kind | Example | Where it goes |
|---|---|---|
| A filter on existing setups | "only trade with the trend", "skip Mondays" | a field on each signal in `core/history_study.py::study_symbol`, plus a dimension in `core/mutator.py` (see how `trend` was added: `TRENDS`, `build_candidates`, the filter line in `evaluate`, `live_survivor`) |
| A new entry pattern | "inside-bar breakout" | a `Strategy` in `PLAYBOOK` and a `_detect_*` function in `core/playbook.py`; it needs an `approved_setup` from `core/trade_journal.py::APPROVED_SETUPS` |
| A different exit | "trail the stop" | `_exit_grid` in `core/history_study.py` (`GRID_TARGETS`, `GRID_STOPS`) |

Rules for the code: use only information available at the signal bar (no look-ahead; prior days
only for anything daily), and sample new filter variations separately so existing candidate IDs
do not move (`build_candidates` already does this for trend).

## 2. Check it cheaply first

Has the existing data already answered it? Group the live results by any dimension:

```bash
python3 .claude/skills/test-idea/scripts/compare.py trend        # or direction, window, min_rvol, clean_only, target_r, stop_mult, strategy_id
```

## 3. Run it

```bash
.venv/bin/python scripts/history_study_local.py NVDA TSLA AMD AAPL PLTR SPY MSFT META QQQ AMZN COIN SMCI
```

That is 60 days of free data: enough to prove the code runs, far too little to judge the idea.
Add tests (see `tests/test_mutator.py`, `tests/test_quant.py`), then `/ship`. The live desk
re-runs the full three-year study in about 5 minutes; read it with `compare.py`.

## 4. Report

Give the owner a table of train / check / sealed expectancy (R per trade) and trade counts, with
and without the idea, and one sentence on what it means. Then the verdict, using these bars:

- **Supported**: positive in train AND check AND sealed, at least 60 sealed trades.
- **Unproven**: positive in train and check, negative or too thin in sealed. This is what luck looks like.
- **Rejected**: negative in train or check.

Always state: how many variations were tried (more tries means more false winners), that costs are
a flat 3 basis points, that the test covers 12 large stocks, and that past results do not
guarantee future ones. Never promote an idea to live trading yourself; survivors only place
paper orders, sized by Kelly from their sealed record.
