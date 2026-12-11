# PROJECT_STATUS

Last updated: 2026-12-11 (11:45, New York). Read this first when continuing in a new session.

## Headline

**No edge found yet.** On 2010-2019 S&P 500 minute data (free proxies scaled to SPY dollars),
none of the seven strategy families makes money after realistic costs. Walk-forward selection
chose "no trade" in every family and every year. Nothing has been frozen; the 2020-2026
holdout is untouched. A live PAPER engine runs all families in shadow mode on real SPY bars.

## Data (no Databento account; free sources, see docs/DATA_DECISION.md, revision 3)

| Role | Source | Span | Status |
|---|---|---|---|
| In-sample | Oanda SPX500_USD 1-min (public GitHub mirror) | 2010-01..2019-12 | loaded, quality report in study output |
| Replication | HistData SPXUSD 1-min | 2010-11..2018-12 | loaded, reports/data_quality_histdata.md |
| Holdout | HistData SPXUSD 1-min (histdata.com) | 2020-01..2026-11-13 | downloaded, NOT looked at |
| Second holdout | Dukascopy USA500.IDX | 2020+ | downloading, throttled (429) |
| Real SPY | Yahoo 1-min (last ~30 days), daily since 1993 | | loaded |

Proxy check (reports/proxy_vs_spy.md): 1-minute return correlation with real SPY 0.988, same
15-minute range-break direction on 22 of 22 days.

## In-sample results (reports/research/)

- 7 families plus 2 limit-entry variants, 132 parameter combinations, each under three cost scenarios (trial_log.jsonl).
- Before costs a few combinations are slightly positive (gap fill about +$8 a trade on both
  vendors, VWAP reversion, liquidity sweep); after normal costs (~$20-25 a trade at 1x leverage) every one loses.
- ORB loses even before costs (-$6k to -$19k over the decade on $100k).
- Time of day (time_of_day.md): 5-minute returns are positively autocorrelated only in
  9:30-9:45 (+0.084), slightly mean-reverting after; 10:45-11:00 drifts -0.85 bp a day
  (t -3.2). Both are below SPY's round-trip cost. The open-drive family built on the first
  finding was declared before testing and also failed walk-forward.
- Cheaper execution (limit entries at the signal close, filled only on a one-tick trade-through,
  no spread or slippage) for gap fill and VWAP reversion: gap fill gets worse (adverse
  selection: the limits fill when price runs against the fade), VWAP reversion improves only
  from -$5.2k to -$4.5k. Both still no trade in walk-forward. (oanda_gap_fill_limit-vwap_reversion_limit_summary.md)

- Published / famous-trader rules (adapted to 9:30-11:00): Zarattini-Aziz first-candle ORB,
  Zarattini-Aziz-Barbon noise-area momentum, Crabel NR4/NR7 ORB, Williams volatility breakout
  and Oops, Raschke Turtle Soup, calendar effects (turn of month, pre-holiday, Monday, Friday),
  gap-and-go, VIX-regime and daily-trend filters, a walk-forward ML direction model
  (logit / LightGBM on 20 features), and the pre-FOMC drift (Lucca-Moench; dates from
  federalreserve.gov). None passes walk-forward; best in-sample Sharpe about 0.36 (gap-and-go,
  gaps >= 0.5%). The ML model's out-of-sample predictions win 44-48%.
- Pre-cost edges of the best grid points are 1.5-5.2 cents a share per trade (t 1.4-2.1, before
  any multiple-testing correction) against a modelled 3.7c round trip; a 1c round trip (spread
  only, $0 commission) would leave a few marginally positive but statistically weak.
- Informational only (outside the window, reports/research/fullday_informational.json): holding
  to the close does not rescue them on 2010-2019 data (noise momentum Sharpe -0.43..+0.15).
- About 30 families and 215 parameter sets have been tested in total (trial_log.jsonl).
- Mass rule search, 2026-12-03 (scripts/mass_search_spy.py, reports/research/mass_search_spy*.json):
  every 1-3 feature quantile box over 42-56 causal features x long/short x 6-9 exits, 2.5 bp
  round trip, scored with prefix sums. Discovery 2010-2015, validation 2016-2017 (one trade a
  day, t >= 2.5, profitable both years), holdout 2018-2019 (Holm, cumulative across rounds).
  Round 1: 763 million rules -> 4,800 kept -> 1 passed validation -> lost on the holdout.
  Round 2 (15 decision times, 9 exits, 14 more features): 2.89 billion rules -> 7,200 kept ->
  0 passed validation. 2020+ untouched. No simple rule on these features has an edge after costs.

## Options (user direction 2026-11-25: trade SPY options in 9:30-11:00)

- No free historical SPY option quotes exist here (no Databento account; Cboe's delayed chain
  refuses automated access; Yahoo's chain needs a login cookie). The options engine is therefore
  MODELED: Black-Scholes in trading-variance time, VIX x 1.15 with skew (0DTE ATM straddle at
  9:35 ~0.73% of spot, near market levels), the historical expiry calendar (daily 0DTE only from
  Nov 2022), spreads scaled to premium, $0.69 a contract a side, premium stops/targets.
- Long calls/puts on the ten best underlying signals, 8 contract settings each, three cost
  scenarios (reports/research/options_summary.md): every family loses; walk-forward picks no
  trade; best is gap-and-go (gaps >= 0.5%) with 1-DTE ATM options, +$454 over 10 years.
- Why: from 9:35 to 10:55 SPY moved on average 72% of what the option model implies (83% at
  VIX x 1.0). Option buyers overpay for movement (the volatility risk premium), so buying
  options makes weak directional signals worse.
- The structurally positive side is selling premium with defined risk (credit spreads / iron
  condors), but a modeled test of that would only echo the assumed implied volatility: it needs
  real option quotes (paid history, or recording real chains going forward).
- The live paper engine records each shadow trade as a modeled ATM option with a 50% premium
  stop (one contract at SPY ~$720 risks more than the $250 budget at full premium).

### Real option quotes (from 2026-11-25; user approved fc.yahoo.com)

- Yahoo's SPY chain works (anonymous cookie + crumb): real bid/ask for every listed strike and
  expiry, about **15 minutes delayed** (put-call parity of the mids matched SPY 15 minutes
  earlier; the latest near-the-money trade is consistently ~903 s old). The underlying quote is
  real time. `src/tradesys/data_ingestion/yahoo_options.py`.
- `scripts/record_options.py` records the nearest expiry, the next, and the first >= 7 days out
  (strikes within 5% of spot) every minute 9:40-11:20 New York (quotes stamped ~9:25-11:05),
  to data/recorded/ (gitignored), then at 11:20 scores the day once.
- Scoring (`src/tradesys/options/real_quotes.py`), rules declared 2026-11-25 before any
  window quotes existed: each shadow share trade as a long ATM 0DTE / 1DTE call or put (50%
  premium stop) and as a $2 credit spread in the signal's direction; plus four 0DTE iron
  condors with no signal (9:45 / 10:00 entry, short strikes 0.3% / 0.6% out, $3 wings, exit
  10:55, stop at 2x credit). Every leg crosses the real spread on the first quote stamped at or
  after the decision; $0.69 a contract a leg a side; max loss per trade within $250.
  Results: reports/paper/options_real.jsonl; calibration (real vs modeled 0DTE straddle at
  9:35, real spread, delay): reports/paper/options_calibration.jsonl.
- First real data point (noon 2026-11-25, outside the window, VIX 26.4): the real 0DTE ATM
  straddle was 0.75% of spot, 0.73x the model's price (VIX x 1.15); ATM half spread ~0.4% of
  the premium. Through the afternoon (11:52-13:32 quotes, every 10 minutes) real/model ran
  0.72-0.94, mostly 0.82-0.89: real 0DTE IV 22-28% in the model's variance-time units against
  the model's 30.3%, on a day SPY recovered 2% from its low. If the model overprices 0DTE options at 9:35 too, the modeled finding that
  buyers overpay (realized 72% of implied) is partly an artifact of the model. Not concluded:
  one snapshot; the recorded 9:30-11:00 sessions will settle it.
- 2026-11-25 was not watched live (a worker restart stopped every bot before 9:30).
- **First recorded session, Fri 2026-11-27** (half day; 96 snapshots, median delay 902 s; VIX
  prior close 26.8). SPY opened ~723, fell to ~720 by 10:00, rallied to ~726 by 10:45.
  - Calibration at 9:35: real 0DTE ATM straddle (723) mid $5.49 = 0.76% of spot; the model
    (VIX x 1.15) said $6.89, so real/model 0.80 (0.72-0.94 on Wednesday afternoon). ATM half
    spread ~0.18% of premium (1 cent). The straddle mid fell to $3.42 by 10:55.
  - Shadow share trades (5 strategies, 6 trades; first_candle and filtered took the same trade):
    -$633 total at 1x leverage. Modeled ATM 0DTE options on them: -$493.
  - Pre-declared rules on real quotes, crossing every spread, $0.69 a contract a leg a side
    (mid-fill P&L in brackets): long_0dte 6 trades -$368 (-$354); long_1dte 0 trades (one
    contract risks $262-293 at the 50% stop, over the $250 cap); credit_2w 6 trades -$270
    (-$231); condors 9:45/0.3% +$19, 9:45/0.6% +$29, 10:00/0.3% -$53, 10:00/0.6% -$16
    (all four -$19 net, -$1 at mid).
  - One day decides nothing. It does say the model overprices 0DTE options by ~20-25% at the
    open, so the modeled finding that option buyers overpay is partly a model artifact; the
    real-quote record, not the model, is what counts from here.
- **Second recorded session, Mon 2026-11-30** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 23.8). SPY opened ~733, slid to 729.2 by 10:34, back to ~732 by 10:55: a 0.5%
  range that ended near where it started.
  - Calibration at 9:35: real 0DTE ATM straddle (732) mid $5.50 = 0.75% of spot; the model said
    $8.49, real/model 0.65 (Friday 0.80). ATM half spread 0.18% (call) / 0.38% (put) of premium.
    Straddle mid fell to $3.56 by 10:55.
  - Shadow share trades (8 strategies, 9 trades; gap_go, filtered and first_candle took the same
    trade): -$532 at 1x leverage. Modeled ATM 0DTE options on them: -$317.
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 9 trades -$363 (-$347);
    long_1dte 8 trades -$198 (-$182); credit_2w 6 trades +$10 (+$31); condors 9:45/0.3% +$41,
    9:45/0.6% +$31, 10:00/0.3% +$15, 10:00/0.6% +$21 (all four +$110, +$126 at mid).
- **Third recorded session, Tue 2026-12-01** (full day; 96 snapshots, median delay 902 s; VIX
  prior close 22.0). SPY gapped up 0.47% to ~735.2, rose to ~738.4 by 9:56, fell to ~733.8 by
  10:15 and recovered to ~738 by 10:55: a whipsaw with a 0.6% range in both directions.
  - Calibration at 9:35: real 0DTE ATM straddle (735) mid $4.41 = 0.60% of spot; the model said
    $7.87, real/model 0.56 (Mon 0.65, Fri 0.80). ATM half spread 0.21% (call) / 0.25% (put) of
    premium. Straddle mid only fell to $4.02 by 10:55 (SPY finished 3 points from the strike).
  - Shadow share trades (11 strategies, 12 trades; orb and nr_orb took the same trade, as did
    first_candle and filtered): -$1,689 at 1x leverage. Only calendar_long (+$34) and the first
    vwap_trend trade (+$289) made money; breakouts failed both ways. Modeled ATM 0DTE options on
    them: -$788.
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 12 trades -$1,482
    (-$1,453); long_1dte 12 trades -$709 (-$684); credit_2w 12 trades -$517 (-$474); condors
    9:45/0.3% -$3 (+$1), 9:45/0.6% +$2 (+$7), 10:00/0.3% +$6 (+$10), 10:00/0.6% skipped (one
    unit risked $257, over the $250 cap); three condors +$6 (+$18 at mid).
  - The signal-following rules count duplicated signals twice (orb = nr_orb, first_candle =
    filtered), as on earlier days; the totals below keep the rules exactly as declared.
- **Fourth recorded session, Wed 2026-12-02** (full day; 96 snapshots, median delay 902 s; VIX
  prior close 19.3). SPY opened ~738.2 (a -0.16% gap), rose to ~740.5 by 9:52, fell to ~737.2
  by 10:30 and finished ~738.0 at 10:55: a 0.45% range that ended where it started.
  - Calibration at 9:35: real 0DTE ATM straddle (738) mid $4.12 = 0.56% of spot; the model said
    $6.93, real/model 0.59 (Tue 0.56, Mon 0.65, Fri 0.80). ATM half spread 0.79% (call) / 0.90%
    (put) of premium, about four times the earlier days. The straddle mid fell to $2.59 by 10:55,
    so a short straddle at mid made +$152 (not a declared rule; undefined risk).
  - Shadow share trades (10 strategies, 10 trades; orb = nr_orb and first_candle = filtered again
    took the same trades): -$648 at 1x leverage. vwap_trend made +$202 on two shorts; every
    breakout stopped out. Modeled ATM 0DTE options on them: -$388.
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 10 trades -$819 (-$786);
    long_1dte 10 trades -$395 (-$379); credit_2w 10 trades -$130 (-$88); condors 9:45/0.3% +$35
    (+$39), 10:00/0.3% +$9 (+$13); both 0.6% condors skipped (one unit risked $252 and $263, over
    the $250 cap); two condors +$45 (+$53 at mid).
- **Fifth recorded session, Thu 2026-12-03** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 18.4). SPY gapped down 0.78% (prior close 738.86, open ~733.1), held ~733.5-734.4
  to 9:45, then climbed back toward the prior close: ~735.7 at 10:00, ~736.3 at 10:30, ~736.6
  at 10:55 (window low ~733.5, high ~737.6). A one-way 0.6% recovery, the first trend day since
  11-27 and the first going the way the signals went.
  - Calibration at 9:35: real 0DTE ATM straddle (734) mid $4.74 = 0.65% of spot; the model said
    $6.57, real/model 0.72 (Wed 0.59, Tue 0.56, Mon 0.65, Fri 0.80). ATM half spread 0.23%
    (call) / 0.20% (put) of premium, back to the pre-Wednesday level. Straddle mid fell to $3.96
    by 10:55 (a short straddle at mid would have made +$79; not a declared rule, undefined risk).
  - Shadow share trades (9 strategies, 9 trades; orb = nr_orb and first_candle = filtered took
    the same trades again): +$1,570 at 1x leverage, 7 of 9 winners. gap_fill +$422,
    first_candle/filtered +$397 each, vol_breakout +$228, orb/nr_orb +$114 each,
    calendar_long +$48; sweep -$130 and oops -$20 (both entered at 10:32). Modeled ATM 0DTE
    options on them: +$523.
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 9 trades +$566 (+$588);
    long_1dte 9 trades +$364 (+$378); credit_2w 9 trades +$184 (+$203); condors 9:45/0.3% -$2
    (+$2), 9:45/0.6% +$11 (+$15), 10:00/0.3% +$12 (+$18), 10:00/0.6% skipped (one unit risked
    $256, over the $250 cap); three condors +$22 (+$36 at mid). The three signal rules made
    +$1,114 on 27 trades (19 winners); without the duplicated signals (nr_orb, filtered) it is
    +$749 on 21 trades.
- **Sixth recorded session, Fri 2026-12-04** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 18.5). SPY opened ~734.9, peaked ~735.8 at 9:35, fell to ~729.0 by 10:09, ~730.1
  at 10:30, ~731.1 at 10:55: a 0.9% drop in the first 40 minutes, then a flat drift.
  - Recording gap, recovered: the engine was started with --minutes 117 at 9:04:50 and stopped
    at 11:01:50, before its 11:02:05 final step, which writes the day's trades. The final step
    was re-run at 11:36 as of 11:02:05 on the same day's bars (into a scratch folder first) and
    checked against the live 11:01:05 records. 11 trades match the live record's entry and
    exit times (P&L within cents: Yahoo revised a few bars); one extra vwap_trend trade
    (10:18-10:25, +$309) that the live engine never took came only from the revised bars and was
    dropped, here and in state/signals.db. The recovered rows carry a "recovered" note. Fix:
    start the engine with enough minutes to pass 11:02:05 (119 when started at 9:04).
  - Calibration at 9:35: real 0DTE ATM straddle (736) mid $4.41 = 0.60% of spot; the model said
    $6.62, real/model 0.67 (Thu 0.72, Wed 0.59, Tue 0.56, Mon 0.65, Fri 0.80). ATM half spread
    0.25% (call) / 0.42% (put) of premium. The straddle mid rose to $5.61 by 10:55 as SPY fell
    away from the strike (a short straddle at mid would have lost -$120; not a rule).
  - Shadow share trades (10 strategies, 11 trades; first_candle and filtered took the same
    trade): -$91 at 1x leverage. The shorts and the mean-reversion longs won (vwap_trend +$455,
    vwap_reversion +$635 on two, orb +$135); the 9:35 opening longs (gap_fill, open_drive,
    first_candle/filtered) and vol_breakout lost -$226 to -$250 each. Modeled ATM 0DTE options on
    them: -$226.
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 11 trades -$402 (-$376);
    long_1dte 11 trades -$182 (-$152); credit_2w 11 trades -$130 (-$96); condors 9:45/0.3% +$7
    (+$12), 9:45/0.6% +$8 (+$12), 10:00/0.3% +$13 (+$18), 10:00/0.6% +$15 (+$22); all four won,
    +$45 (+$64 at mid), even with the 0.9% drop, which came before the condors opened. The three
    signal rules lost -$713 on 33 trades (12 winners); without the duplicated signal (filtered)
    -$380 on 30.
- **Seventh recorded session, Mon 2026-12-07** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 21.7). SPY gapped down about 0.7% (~722.3 at 9:32), rose to ~724.8 by 9:36,
  chopped between ~723 and ~724.4 until 10:12, then slid to the low, ~721.4, at 10:51 and ended
  ~722.8 at 10:57: a ~0.5% range with no trend.
  - The engine ran 119 minutes from 9:05:05. Its final step ran at 11:02:05 and wrote the day's
    trades; the tool's 2-hour background limit then stopped the idle process at 11:05. Nothing
    was lost. Keep N at or below 119 and start at or after 9:04.
  - Calibration at 9:35: real 0DTE ATM straddle (724) mid $5.28 = 0.73% of spot; the model said
    $7.66, real/model 0.69 (Fri 0.67, Thu 0.72, Wed 0.59, Tue 0.56, Mon 0.65, Fri 11-27 0.80).
    ATM half spread 0.49% (call) / 0.68% (put) of premium. The straddle mid fell to $3.57 by the
    end (a short straddle at mid would have made +$171; not a rule).
  - Shadow share trades (6 strategies, 7 trades; first_candle and filtered took the same trade):
    -$1,115 at 1x leverage, all seven losers (-$867 without the duplicate). The 9:35 opening longs
    (first_candle/filtered -$248 each, gap_fill -$84, sweep -$126) and both vwap_trend shorts
    (-$185, -$144, stopped as SPY bounced) lost; orb's 10:48 short lost -$80 at the 10:55 flatten.
    Modeled ATM 0DTE options on them: -$590 (-$438 without the duplicate).
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 7 trades -$739 (-$722);
    long_1dte 7 trades -$435 (-$419); credit_2w 7 trades -$210 (-$179), one winner; condors
    9:45/0.3% +$27 (+$31), 9:45/0.6% +$29 (+$34), 10:00/0.3% +$17 (+$22), 10:00/0.6% +$11 (+$15);
    all four won, +$86 (+$103 at mid). SPY's 10:51 low (~721.4) came within 0.1% of the two 0.3%
    condors' short put (721) but never crossed it. The three signal rules lost
    -$1,383 on 21 trades (1 winner); without the duplicated signal (filtered) -$1,049 on 18.
- **Eighth recorded session, Tue 2026-12-08** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 23.3). SPY opened ~722.2 at 9:31, rallied to the session high, ~725.6, at 9:54,
  fell back to ~722.9 by 10:00, drifted to ~722.4 at 10:30, then slid to ~720.0 at 10:43 and
  ended ~720.8 at 10:51 and 719.8 at 11:02: a ~0.8% range, down from the 9:54 high.
  - The engine ran from about 9:06 (N = 116). Its final step ran at 11:02:05 and wrote the
    day's trades; the 2-hour background limit then stopped the idle process. Nothing was lost.
    The recorder ran to its limit at 11:00 and was restarted for 60 minutes; it scored the day
    at 11:20.
  - Calibration at 9:35: real 0DTE ATM straddle (723) mid $4.23 = 0.58% of spot; the model said
    $8.21, real/model 0.52 (lowest so far; Mon 0.69, Fri 0.67, Thu 0.72, Wed 0.59, Tue 0.56,
    Mon 0.65, Fri 11-27 0.80). ATM half spread 0.22% (call) / 0.25% (put) of premium. The
    straddle mid fell to $3.55 by the end (a short straddle at mid would have made +$68; not a
    rule).
  - Shadow share trades (8 strategies, 10 trades; first_candle and filtered took the same
    trade): -$254 at 1x leverage, 4 winners (-$67 without the duplicate). sweep's 9:32 long
    (+$239, target at 9:45), vwap_reversion's 9:50 short (+$225, target) and 10:42 long (+$71,
    flatten) and vwap_trend's 10:01 short (+$296, target at 10:41) won; orb's 9:46 long (-$188),
    vwap_trend's 9:58 long (-$139), vol_breakout's 9:51 long (-$246), gap_fill's 9:35 short
    (-$137) and the 9:35 first_candle/filtered long (-$187 each) were stopped. Modeled ATM 0DTE
    options on them: -$198 (-$115 without the duplicate).
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 10 trades +$52 (+$82),
    4 winners; long_1dte 10 trades -$31 (-$15); credit_2w 10 trades -$64 (-$35); condors
    9:45/0.3% -$26 (-$21), 9:45/0.6% -$26 (-$22), 10:00/0.3% +$10 (+$14), 10:00/0.6% +$6 (+$10);
    -$34 combined (-$18 at mid). Both 9:45 condors were opened at 724.4, near the high; the
    slide to ~720 in the last 15 minutes put SPY near their short puts (722 and 720) at the
    10:55 exit. The 10:00 condors (opened at 722.9, short puts 720 and 718) held. The three
    signal rules lost -$42 on 30 trades (12 winners), their best day after 12-03.
- **Ninth recorded session, Wed 2026-12-09** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 21.8). SPY opened ~723.3 at 9:31 (the window low), rose to ~727.0 by 10:00 and
  the window high, ~727.4, at 10:10, dropped to ~723.8 around 10:33, then recovered to ~725.7
  at 10:55 and 725.4 at 11:02: a ~0.6% range.
  - The engine ran from 9:04 (N = 119). Its final step ran at 11:02:05; the 2-hour background
    limit then stopped the idle process at ~11:03. The recorder ran to its limit at ~10:59 and
    was restarted for 60 minutes; it scored the day at 11:20 (2 rows skipped: orb's and
    vol_breakout's long_1dte).
  - Calibration at 9:35: real 0DTE ATM straddle (724) mid $6.15 = 0.85% of spot; the model said
    $7.71, real/model 0.80 (ties 11-27 as the highest; Tue 0.52, Mon 0.69, Fri 0.67, Thu 0.72,
    Wed 0.59, Tue 0.56, Mon 0.65). ATM half spread 0.32% (call) / 0.16% (put) of premium. The
    straddle mid fell to $5.54 by the end (a short straddle at mid would have made +$61; not a
    rule).
  - Shadow share trades (8 strategies, 9 trades; first_candle and filtered took the same 9:35
    long): -$69 at 1x leverage, 3 winners (-$199 without the duplicate). vwap_reversion's 10:33
    long (+$209, target at 10:40) and the 9:35 first_candle/filtered long (+$131 each, flattened
    at 10:55) won; orb's 9:50 long (-$222, stopped 10:30), vwap_trend's 10:26 short (-$116,
    stopped), noise_momentum's 10:00 long (-$98, strategy exit 10:30), sweep's 9:33 short (-$65,
    stopped 9:34) and vol_breakout's 9:43 long (-$38, flattened) lost; gap_fill's 9:35 long hit
    its target at 9:36 but costs left it at -$0.27. Modeled ATM 0DTE options on them: -$264
    (-$290 without the duplicate).
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 9 trades -$245 (-$233),
    4 winners; long_1dte 7 trades -$1 (+$12), 4 winners; credit_2w 9 trades -$11 (+$20), 4
    winners; condors 9:45/0.3% +$19 (+$24), 9:45/0.6% +$16 (+$20), 10:00/0.3% -$3 (+$2),
    10:00/0.6% +$4 (+$8); +$38 combined (+$55 at mid), 3 of 4 winners. The 10:00 condors opened
    at 727.0, near the high; the drop to ~723.8 took SPY just under the 0.3% condor's short put
    (724) before it recovered to ~725.7 at the 10:55 exit. The three signal rules lost -$257 on
    25 trades (12 winners).
- **Tenth recorded session, Thu 2026-12-10** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 20.7). SPY opened ~720.0 at 9:31, rose to the window high, ~724.9, at 9:43, was
  ~722.0 at 10:00, then slid without a bounce: ~718.9 at 10:10, ~716.1 at 10:20, ~714.6 at
  10:30, ~714.0 at 10:40, ~714.5 at 10:55 and the window low, ~711.7, at 11:00. That is a ~1.9%
  range, more than twice the widest of the nine earlier recorded sessions (0.9% on 12-04).
  - The engine ran from 9:04 (N = 119). Its final step ran at 11:02:05; the 2-hour background
    limit then stopped the idle process at ~11:04. The recorder ran to its limit at ~11:00 and
    was restarted for 60 minutes; it scored the day at 11:20 (2 rows skipped: momentum's and
    noise_momentum's long_1dte, each over the $250 risk budget).
  - Calibration at 9:35: real 0DTE ATM straddle (721) mid $5.76 = 0.80% of spot; the model said
    $7.29, real/model 0.79 (Wed 0.80, Tue 0.52, Mon 0.69, Fri 0.67, Thu 0.72, Wed 0.59, Tue
    0.56, Mon 0.65, Fri 11-27 0.80). ATM half spread 0.18% (call) / 0.33% (put) of premium. The
    straddle mid rose to $7.06 by the end (a short straddle at mid would have lost -$130; not a
    rule).
  - Shadow share trades (10 strategies, 10 trades; first_candle and filtered took the same 9:35
    long): +$533 at 1x leverage, 5 winners (+$783 without the duplicate). vwap_trend's 10:02
    short (+$385, target at 10:24), sweep's 9:42 short (+$332, target at 9:47), open_drive's 9:35
    long (+$320, time stop at 9:45), gap_fill's 9:35 long (+$225, target at 9:40) and orb's 10:09
    short (+$139, flattened at 10:55) won; the 9:35 first_candle/filtered long (-$250 each,
    stopped 10:07), vol_breakout's 9:41 long (-$251, stopped 10:01), momentum's 10:11 short
    (-$115, stopped 10:12) and noise_momentum's 10:30 short (-$2, flattened) lost. Modeled ATM
    0DTE options on them: +$187 (+$348 without the duplicate).
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 10 trades +$558 (+$574),
    5 winners; long_1dte 8 trades +$470 (+$488), 5 winners; credit_2w 10 trades +$110 (+$158), 6
    winners; condors 9:45/0.3% -$45 (-$38), 9:45/0.6% -$134 (-$128), 10:00/0.3% -$40 (-$35),
    10:00/0.6% -$114 (-$108); -$331 combined (-$309 at mid), 0 of 4 winners. The 9:45 condors
    opened at 723.5 (short puts 721 and 719) and the 10:00 condors at 722.0 (short puts 719 and
    717); the slide went through every short put. Both 0.6% condors hit their stops (10:33 and
    10:31). The 0.3% condors were held to the 10:55 exit with SPY below both of their put
    strikes. They lost only $40-45 because their put spreads still held time value five hours
    before expiry. The three signal rules made +$1,138 on 28 trades (16 winners), their best day
    so far. It was a one-way trend day, the kind that favors long options and hurts condors.
- **Eleventh recorded session, Fri 2026-12-11** (full day; 96 snapshots, median delay 903 s; VIX
  prior close 26.2, up from 20.7). SPY opened ~704.2 at 9:31 and was ~704.9 at 9:35, then fell to
  the window low, ~702.3, at 9:47 and was ~702.4 at 10:00. It moved between ~703 and ~704 until
  ~10:20, then rallied without a pullback: ~705.4 at 10:25, ~706.5 at 10:40, ~707.8 at 10:55 and
  the window high, ~708.3, at 10:56. It was ~708.0 at 11:00. The range was ~0.85%, and the
  10:20-10:56 rally (~0.7%) fell inside the condor window.
  - The engine ran from 9:04 (N = 119). Its final step ran at 11:02:05; the 2-hour background
    limit then stopped the idle process at ~11:04. The recorder ran to its limit at ~11:00 and
    was restarted for 60 minutes; it scored the day at 11:20. It skipped 7 rows, every long_1dte
    row: with VIX at 26, one 1DTE ATM contract risked $268-292, over the $250 budget.
  - Calibration at 9:35: real 0DTE ATM straddle (705) mid $6.59 = 0.93% of spot; the model said
    $9.01, real/model 0.73 (Thu 0.79, Wed 0.80, Tue 0.52, Mon 0.69, Fri 0.67, Thu 0.72, Wed 0.59,
    Tue 0.56, Mon 0.65, Fri 11-27 0.80). ATM half spread 0.15% (call) / 0.15% (put) of premium.
    The straddle mid fell to $5.54 by the end (a short straddle at mid would have made +$105; not
    a rule).
  - Shadow share trades (6 strategies, 7 trades; first_candle and filtered took the same 9:35
    long): -$1,114 at 1x leverage, 1 winner (-$867 without the duplicate). Only vwap_trend's
    10:17 long won (+$246, target at 10:23). The 9:35 longs from open_drive (-$246) and
    first_candle/filtered (-$247 each) were stopped at 9:41, sweep's 9:42 long (-$204) at 9:46,
    orb's 9:47 short (-$249) at 9:52 and vwap_trend's 9:51 short (-$168) at 10:13. Each of the
    six signals before 10:00 was stopped within 23 minutes as SPY reversed. Modeled ATM 0DTE
    options on them: -$468 (-$366 without the duplicate).
  - Pre-declared rules on real quotes (mid-fill in brackets): long_0dte 7 trades -$337 (-$329),
    1 winner; long_1dte none (all 7 skipped); credit_2w 7 trades -$43 (-$19), 2 winners; condors
    9:45/0.3% -$49 (-$39), 9:45/0.6% -$23 (-$19), 10:00/0.3% -$52 (-$48), 10:00/0.6% -$41 (-$37);
    -$164 combined (-$142 at mid), 0 of 4 winners. The 9:45 condors opened at 703.3 (short calls
    706 and 708) and the 10:00 condors at 702.4 (short calls 705 and 707). The late rally put SPY
    at ~707.8 at the 10:55 exit, above three of the four short calls; the fourth (708) was just
    out of the money and its condor still lost $23. None of the four hit its stop. The three
    signal rules lost -$380 on 14 trades (3 winners).
- **Running totals, 11 sessions (11-27, 11-30, 12-01, 12-02, 12-03, 12-04, 12-07, 12-08, 12-09,
  12-10, 12-11), real quotes, spreads crossed** (recomputed from reports/paper/options_real.jsonl):

  | Rule | Trades | Winners | Net | Mid-fill net |
  |---|---|---|---|---|
  | long_0dte | 100 | 29 | -$3,579 | -$3,355 |
  | long_1dte | 82 | 29 | -$1,116 | -$952 |
  | credit_2w | 97 | 36 | -$1,068 | -$709 |
  | 4 condors combined | 40 | 25 | -$195 | -$10 |

  The signal rules have lost on 9 of 11 days: 279 trades, 94 winners, -$5,763 (-$4,184 without
  the duplicated filtered signal). Their two winning days (12-03, 12-10) were strong trend days;
  today's reversal stopped every signal taken before 10:00. The no-signal condors are positive
  on 7 of 11 days but have now lost two days running (-$331, then -$164). They stand at -$195 on
  40 trades (25 winners, about -$5 a trade; -$10 at mid). All four losing days (11-27, 12-08,
  12-10, 12-11) had a sustained move inside the condor window. Each condor risks $140-250 to make
  $5-40, so one such move can erase weeks of wins. Real 0DTE options have cost 52-80% of the
  model price on every day, so modeled results overstate both what option sellers collect and
  what buyers pay. Today's higher VIX (26.2) also pushed every 1DTE trade over the $250 risk
  budget. The rules stay frozen as declared; nothing here is yet a profitable, consistent
  strategy.
- Next session: Mon 2026-12-14.

## Running (restart at each 2-hour limit)

- SPY live paper engine: `python scripts/paper_live.py --minutes 119` (from 9:04-9:05; it must run past the 11:02:05 final step, which writes the day's trades, and N must stay at or below 119: the tool stops background jobs after 2 hours) (sleeps outside 9:30-11:00;
  records only sessions it watched live; reports/paper/, state/signals.db).
- Real option-chain recorder and scorer: `python scripts/record_options.py --minutes 115`
  (records 9:40-11:20 New York on sessions, scores the day after 11:20; `--evaluate DAY` rescores).
- Dukascopy holdout download: `python scripts/fetch_dukascopy.py 2020-01-01 2026-10-25` (resumable, done).
- The Kalshi bots (separate project in the repo root).

## Built (src/tradesys/)

Calendar and 9:30-11:00 window; Databento client with two-key spend guard (unused: no account);
free sources (Oanda, HistData, Dukascopy, Yahoo) and SPY-dollar proxy scaling; validation and
data-quality reports; causal leak-tested features; 7 strategy families; event-driven backtester
(next-open fills, gap stops, stop-first, trade-through limits, volume cap, three cost
scenarios, session cache); risk manager and persistent kill switch; metrics with block
bootstrap; research runner (in-sample guard, trial log, walk-forward, Holm); freeze and
holdout guard; signal store; live paper engine; limit-order entries; modeled options engine;
real option-chain recorder and real-quote scorer. 36 tests pass.

## Not built yet

Historical options backtests on real quotes (no free history; real quotes are recorded from
2026-11-25 forward), regime classifier, dashboard, broker paper integration, Monte Carlo report. These wait for either a validated
strategy or the data they need.

## Next steps

1. Keep collecting forward paper sessions on real SPY (shadow; tells whether live matches backtest).
2. Research ideas not yet tested, each pre-declared in `research.GRIDS` before running:
   longer holds (to 11:00) with wider stops, filters by VIX / gap size / day of week,
   cost-reducing execution (limit entries).
3. If a family ever passes in-sample (walk-forward positive under unfavorable costs, Holm p < 0.05),
   freeze it (`main.py freeze`) and run the HistData holdout once.
4. Options research needs data with real quotes (OPRA via a paid vendor): ask the user before any cost.
