# kbot: Kalshi 15-minute crypto paper trader

A research bot for Kalshi's 15-minute crypto up/down markets (`KXBTC15M` and
the others). It reads live and historical data from
[maxycharts.com](https://maxycharts.com), estimates the probability that each
side wins, and on every tick outputs one of four states per direction:

| State | Meaning |
|---|---|
| `WAIT_FOR_BETTER_ENTRY` | No edge yet, or price is still moving against the side; reports the expected adverse move |
| `ENTER_NOW` | P(win) ≥ threshold (85% by default) **and** EV after fees ≥ +3.5% |
| `WAIT_FOR_BETTER_EXIT` | Holding; profit target not reached; reports the expected favorable move |
| `EXIT_NOW` | Profit target hit, market overpaying vs the model, thesis broken, or close is near |

**It never places real orders.** Live mode is paper trading only.

## Where things stand (Dec 7 2026)

Every test below was declared in a committed file before its data was
downloaded; the full rows are in the study tables further down. Paper only.

**Passed a declared historical test, now in forward paper tests:**

| Strategy | Historical result | Forward test (started) |
|---|---|---|
| NO on Kalshi "Before <date>" deadline markets, YES 5-40c (`kalshi_nothing`) | 1,198 trades / 710 events, +5.6c a contract, t 4.55, both halves positive; about 18% a year on capital, median hold 92 days. Not in that figure: Kalshi's help center (Dec 2026) lists 3.50% APY, variable, on cash and open positions for eligible US accounts averaging $250+. YES 2-5c tail: +1.1c, t 4.85. Other wordings out of sample: +7.3c, t 1.94 (just misses). | `deadline_paper` books A (5-40c), B (2-5c), C (40-60c), D (non-deadline 2-5c rule from `snap_mass`), Dec 5-6; 2,100+ positions (A: 1,168 costing $10,006, marked -$864 at the NO bid), 3 settled. Most deadlines fall in 2027, and early settlements are mostly losses (a market closes early only when YES happens), so the forward read will look worse than it is for months. Depth at the ask: median 5 contracts (A) and 107 (B), the deepest tenth 241-3,500+. |
| Liquidity rewards, 1c bids on both sides of YouTube-views markets (`lip_deep`) | Fills cost 9.7% of the $274,630 paid over 204 events; at half the reward, +$111k, t 16.6, both halves positive | `lip paper` variant B (top 20, Dec 5): all 20 markets settled Dec 8 15:00 UTC: $528 modeled reward in 77 h, fills in 12 markets settled -$165, net +$364. Fills cost 31% of the reward, against 9.7% in `lip_deep`; 10 of the 12 filled markets were brackets of one Taylor Swift video, so the risk was concentrated. Marked at the mid three hours before settlement it read +$765: mid marks overstate thin books. Rewards are modeled, not received. B re-picks from a new census at each restart. Variant F (top 100, Dec 6): 96 of its markets settled Dec 8 15:00 UTC: $2,228 modeled reward in 55 h (70% of the pools, against 62% in B), fills in 15 markets settled -$105, net +$2,123; one January market still holds $71 of inventory. B and F quote mostly the same markets, so they are alternatives, not additive. Together their fills cost 9.8% of the reward, as `lip_deep` found (9.7%). The reward share holds only where 1c is the Reference Price, as in these thin books; quoting at the touch is marginal here (t 1.92, `lip_series touch-yt`), and on Dec 7 most of the modeled reward came from markets quoted above 1c (B 89%, F 84%). **Update, Dec 9 07:30 UTC** (after the record-overwrite fix of 485192f, erased records rebuilt from the logs): F, YouTube only: $2,472 modeled reward, fills settled -$105, open inventory ($3,299) marked -$287, net +$2,080; its Dec 8 picks hold a 61% average share, against 74% for the Dec 6 picks. B: once its YouTube markets settled, its rule (best census reward per dollar, any series) moved it to Rotten Tomatoes, ActBlue, Suez-transit and similar markets quoted at the touch, the kind `lip_series touch` found losing; it has since bought, e.g., 2,000 YES of one ActBlue market at 66c then 27c. B now reads $976 of reward, -$165 settled, $5,055 of inventory marked -$1,042: net -$230. The YouTube 1c case is the one that holds. |
| Liquidity rewards in long-dated markets (`lip_markout`) | Rewards beat makers' 24 h markout, t 4.83; replication on Aug-Sep programs passes | Variant C (Dec 5): $530 modeled reward in 52 h; $8,308 of inventory marked -$403. Variant E (deadline markets, NO side only, Dec 6): $148 in 38 h, 10 fills, $3,827 of inventory marked -$12. Variant G (Grammys only, Dec 7, from `lip_series touch`): $56 in 8 h, no fills. **Update, Dec 9 07:30 UTC** (same fix): C $908 of reward, $13,508 of inventory marked -$645, net +$263; E $236, $7,304 marked +$52, net +$288; G $290 (its first 93 programs ended Dec 9 05:00 and new ones started on the same markets), $3,075 of NO bought at 51-92c marked -$30, net +$260. |
| Liquidity rewards on the cheap side only (variant H, declared 75d773d, no historical test) | None of its own: the reward bounds above, and `lip_hist` (makers buying under 20c gained). In the 17 censuses from Dec 5 to Dec 9 a new 1,000-lot on the 1-3c side of the 100 best markets would hold 90-100% of that side (mean share 0.90-1.00) worth $2,480-3,720 a day if nobody reacted, on about $1k of capital: nobody quotes those sides. Fills are long shots bought at 1-3c, at most 2,000 a side, so at most about $60 a side. | `lip paper --max-ref 0.03 --max-markets 100 --state state/lip_cheap` (Dec 9 10:23 UTC): $40 modeled reward in its first 25 minutes, no fills. Fixed the same day for every variant: Kalshi pays a snapshot only when BOTH sides reach the Target Size, and the paper test had checked only the sides it quotes; at the fix 1 of F's 100 markets and 1 of E's 20 failed it (about $5 of reward), none in B, C or G. |
| Weather tail-NO at 99c when the forecast agrees (`weather_xtest`) | Passes on 11 new cities, but only +0.11c in the truly out-of-sample months (about $0.20 a day) | `weather_paper` (Dec 4): 64 settled by Dec 8, 1 loss (Austin above 58F on Dec 7 came true; NO bought at 99c), net -$4.15, -0.65c a contract. One loss in 64 is consistent with a break-even loss rate near 0.9% (P 0.88). Too small to matter. |

**Passed, but this project cannot trade it:** quoting Kalshi combos (parlays). Over Nov 1 - Dec 5 2026, sellers of 52.9M settled combos kept 10.7% of the $4.19B buyers paid (by date t 4.55, 28 of 35 dates up), almost all of it in combos priced under 25c (`mve_study`). Combos are quoted by request through the API, which needs the account owner's API access and their decision; a new quoter would also have to beat the makers already there. A replay says a simple one would not (`mve_quote`): pricing 5,000 sampled combos as the product of their legs' prices plus a markup, and taking every fill it would have undercut, it loses at every markup (-51% of the premium at 25%, -7% to -49% at 10-100%), because it wins only the requests it underprices. Winning here needs a better pricer than the incumbents, not just API access. The one exception replicated: the same quoter on a fresh sample of combos priced 5c or less passes its declared test (`mve_cheap`: +$2,844 over 35 days, t 2.48, 2 hits against 6.5 expected, P 0.042), helped by Kalshi's 1c floor, but on thin evidence: 10 of 301 combos carry most of the profit. A forward paper test reprices sampled live combo trades from leg quotes read seconds later (`mve_live`, from Dec 8; verdict after 21 close dates).

**Failed** (no edge after costs): BTC 15-minute models and their mass search;
late favorites and long shots; daily index/FX/commodity tails; natural gas;
the all-category hourly rules out of sample; basket, ladder, date and
cross-venue arbitrage; game winners vs Polymarket; long-dated non-deadline
NO; economic-release favorites; Polymarket deadline and far-tail NO;
copying Polymarket's past winners; mention markets; Rotten Tomatoes score
drift; gas-price trends; quoting at the touch in 28 other high-reward
liquidity series (`lip_series touch`; Grammys alone passed, now variant G); S&P 500 brackets
priced from the index level and recent volatility (`spx_fair`); deadline NO restricted to
7-30 days before the deadline (`deadline_short`: Polymarket +1.5c, t 1.02). Crypto touch markets ("will BTC ever be above X by month end") priced from each coin's own path history (`crypto_touch`: +5.5c on 1,030 trades but t 1.05 over 31 period ends, mostly one coin, ZEC; Kalshi's prices are better calibrated on BTC, ETH, SOL and XRP). Fading sharp in-game moves in game-winner markets (`sports_fade`: a 10c one-minute move gives back 0.4c in 5 minutes; -5.8c a contract after costs, t -24.7 over 1,214 games). Daily rain markets ("will it rain in <city> today") priced from the NWS blend's precipitation probability (`rain_day`: +1.3c on 1,206 trades, t 1.02 over 138 days; +8-10c a contract in Jul-Aug when the series was new, -3.5 to -4.1c in Oct-Nov; Kalshi's mid is now better calibrated than the forecast model). Polymarket's daily-high temperature brackets in 13 US cities priced from the NWS blend's forecast and the station's own past errors (`poly_temp`: -1.0c on 7,085 trades, t -2.15 over 503 days; the +4 to +11c of 2025 was earned at prices that were not tradeable, since an event's bracket prices added up to 1.11-1.26 instead of about 1; once they added up, from 2026, the model loses). Polymarket's newer US lowest-temperature markets (`poly_low`: the apparent +15c in new cities comes from bracket prices adding up to about 3; in the two liquid cities, NYC and Miami, -2.2c and +0.7c). Polymarket's price history cannot test thin markets. Kalshi's newer temperature series, each in its first 90 days (`kalshi_newwx`: 28 series, 24 lowest-temperature cities launched Dec 2025 - Aug 2026 and 4 new highest-temperature cities; -5.9c a contract on 6,172 trades, t -10.5 over 261 days, at executable quotes; Kalshi's mid beats the forecast model even in the first 90 days, Brier 0.122 vs 0.132). The gas 95-99c favorite rule moved to other slow daily indexes (`slow_index`: diesel +0.9c on 181 trades, t 1.54, FAIL; SOFR +1.2c on 93 trades with no loss passes the declared t-test, but zero losses in 93 is what a break-even market would produce 34% of the time, so it is not evidence; both markets are a few dollars a day). Kalshi combo cells where BUYERS win (`mve_mass`: 52.9M combos, 14,862 cells by sport, kind, legs and price; 3 cells priced 75-100c passed a holdout, +2-3% at the last price, but the last price leans toward combos that won; at the prices actually paid (`mve_exact`) NCAAWB combos bought at 75-100c lost 5.7%, t -0.60, and NBA+NHL 3-leg lines made +15.1% on only 75 trades, t 1.94, FAIL). Polymarket's "Will X beat quarterly earnings?" markets (`poly_earn`: 1,576 markets, Oct 2025 - Dec 2026; the market already prices the beat bias, 71.2% against a 73.4% beat rate, so buying YES the day before makes +0.18c a contract after a 2c cost, t 0.18). Resting orders before game start in Kalshi's game-winner markets (`sports_maker`: 1,348 games in six leagues, Oct 6 - Dec 7 2026, 360M pre-game maker contracts; makers +4.6c a contract but t 1.24 over games: a few huge NFL and World Series games decide the total). Making markets before Kalshi games: makers earn nothing against the closing price and lose the maker fee (`sports_clv`). Not testable: trading economic releases the moment they print. Kalshi's CPI, payrolls, unemployment and jobless-claims markets close at 8:29 ET, a minute before the release, and Fed-decision markets at 1:55-1:59 pm.

Still open: whether the modeled reward share holds and what fills cost
forward (variants B, C, E, F); whether deadline NO keeps its edge as
positions settle (months); the real-money question is the user's to decide.
The forward tests that buy sides priced 95-99c (weather, gold/oil, all-category tail-NO, gas)
are judged by their loss count, not by t: at a break-even loss rate near 1%, telling a real
1c edge from none takes several hundred settled trades, so "no losses yet" means little
(`slow_index`; `python -m kbot.losscount` prints each test's count against break-even; `python -m kbot.board` prints every forward test on one screen).

## Install

```bash
pip install -r requirements.txt
```

## Use

```bash
python -m kbot backtest --days 14          # walk-forward backtest; learns as it goes
python -m kbot backtest --days 365         # full year (~35k windows, several hours to download once)
python -m kbot live                        # paper-trade the current market, JSON per tick
python -m kbot live --quiet-waits          # only print ENTER/EXIT and fills
python -m kbot --coin ETH backtest --days 7
```

Thresholds: `--min-p 0.85 --min-ev 0.035 --take-profit 0.04 --stop-p 0.60 --qty 10`.

Backtests write `reports/backtest-*.json` and `reports/trades-*.csv`. Learned
weights and memory go to `state/`, and live mode loads them from there.
Downloaded history is cached in `data/cache/` so each window downloads once.

## Day-trader scalp

```bash
# train the live model on everything cached (about 5 minutes)
python -m kbot.trader --days 365 --drop flow,calendar --lean-candles --real-fills --save-model state/trader-model.pkl --no-walk
# paper-trade live: once a minute, only contracts at or under 25c, 1c minimum predicted edge
python -m kbot paper --margin 0.01 --max-price 0.25
python -m kbot paper-report                 # results, by price / exit / setup / pattern
```

The model (`kbot/trader.py`) learns, for each side and six take-profit/stop-loss
pairs, the P&L of "buy at the ask, sell at the bid once +TP or -SL is reached,
else sell a minute before close". It combines probability vs price, volatility
for the hour, regime (trend/range/chop), price action (VWAP, session
high/low, swing support/resistance, round numbers) and 1m/5m/15m candles and
patterns. Order flow and the economic calendar are left out: removing them
improved out-of-sample results twice.

The paper trader (`kbot/paper.py`) runs that model on the live market. It
sells by watching the bid (no resting orders), logs what a 5-second-checked
exit and the depth at the best ask would have been, keeps open positions
across restarts, saves newly settled markets and retrains once a day.

### Current status: no edge found after costs

An earlier version of the backtest had look-ahead bias: it dropped every
minute where one side of the book was empty, including minutes after the
decision. A cheap contract that was dying goes one-sided, so its entry
minute looked like the last quote and was skipped, and losing trades
quietly vanished (cheap late moments in the table won 10.3%, the ones left
out 0.1%). Every profitable backtest reported before the fix (+$250 to
+$1,465) was inflated by this. Fixed in `trader.build` / `all_quotes`, with
a regression test.

With the fix, the 10-month walk-forward paper trade
(`python -m kbot.history_paper`, Feb-Nov 2026, model retrained monthly on
earlier data, fills checked against real trades, ask + 1c in, bid - 1c out,
fees both ways):

| Rules | Trades | P&L |
|---|---|---|
| <=25c, 1c edge | 16 | +$3.05 |
| <=25c, 2c edge | 5 | +$0.90 |
| any price, 1c edge | 62 | -$12.91 |
| any price, 2c edge | 18 | -$2.66 |

The model rarely predicts an edge bigger than the spread, slippage and
fees, and the few trades it takes break even. Cheap contracts in the last
minutes win at about their price (about 3.5% won at about 3.4c with 2
minutes left). Live paper trading agrees (30 trades, 3 wins, -$2.87). A second live paper
trader with no price cap (same model, 1c margin, `--max-price 1.0 --aux`)
has found no trade in 862 one-minute decisions (about 14 hours): its best
setup at any price predicted -1.1c a contract at most, -3.6c typically.
Removing the cap does not create an edge; fees plus spread (about 4-5c a
round trip at mid prices) are larger than what the model can predict.

Costs decide it (`python -m kbot.experiments --days 346 --only costs,maker`,
last ~5.5 months, walk-forward): filling exactly at the quote with fees gives
a thin +$192 (0.4c per contract, 16 of 25 weeks up); with no fees at all,
+$1,143. Resting maker orders (buy at our bid, take profit with a resting
sell, maker fee 1/4 of taker) show +$165 when a fill only needs a trade
below our price, but about $0 once the price must trade 1c through our
level - the profit depends on queue position this bot would not have.

Other coins (`python -m kbot.calibration --coins BTC,ETH,SOL,XRP --days 30`):
a model-free check of every minute's ask against how often that side won,
after ask + 1c and fees, finds no price / time-left bucket with an edge for
any of BTC, ETH, SOL or XRP (last 30 days, ~2,800 markets each, 1c median
spread). Buying and holding loses 0-7c per contract almost everywhere; the
few slightly positive buckets are within noise (|z| < 1).

What still holds: real trades at or better than the 1-minute quote happen
within 2 seconds (`python -m kbot.fill_check --any-side --window 2`; queries
over 30-60 s miss this because the trade API returns only the newest 1000
trades). Spot (Coinbase) leads the MaxyCharts index by about 30 s, but
Kalshi prices already reflect spot. Order flow and calendar inputs did not
help.

Patterns (`python -m kbot.pattern_study`): on the MaxyCharts index, 1-minute
patterns look predictive, but that index lags Coinbase spot by about 30 s, so
the "pattern" is the average catching up. On real Coinbase candles almost no
pattern predicts direction, and Kalshi prices don't lag spot. Breakouts do
predict bigger-than-normal moves (1.2-1.4x) on both. `kbot/pattern_memory.py`
keeps scoring every pattern live and warns when one stops working.

## What real traders do (Nov 2026 study)

To find what actually works in these markets, the bot studied real traders
on both venues that list the same 15-minute BTC windows:

| Study | Command | Finding |
|---|---|---|
| Kalshi tape, 150 markets, 639M contracts | `python -m kbot.tape_study` | Takers lose 0.12c/contract before fees, so makers keep ~0.1c. No group of takers (by size, price, time left) is significantly better or worse; trades of 1000+ contracts are not informed. The fee (up to 1.75c) is the taker's real loss. KXBTC15M's fee type is `quadratic` (no maker fee). |
| Spot latency, 150 markets | `python -m kbot.latency_study` | Kalshi YES moves in the same second as OKX spot (corr 0.48 at lag 0, 0.06 at +1 s). The latency-arbitrage window is under a second: only bots sitting next to the exchange can trade it. |
| Late favourites / long shots, 32k markets | `kbot/calibration.py --fine --slip 0 --qty 100` | Buying at the ask loses on both sides; long shots are the most overpriced (favourite-longshot bias, up to -6c), but that has shrunk a lot in recent months. |
| Live market making | `python -m kbot.maker_paper` | Resting bids at the back of the queue lost $41.60 over 3 markets even with no fee: we only get filled when the price runs through our quote. |
| Polymarket wallets, 14 days, 8,677 wallets, $41M | `python -m kbot.poly_study` | Taker wallets lost $74k in total. Pair buyers (both outcomes for < $1) make 2-3% gross, which Polymarket's ~2.5% fee cancels. |
| What winners do differently, 7 days | `python -m kbot.poly_deep` | Winners buy with the last 30 s of movement, and fair value moves their way afterwards (+0.9c at 120 s). Losers buy against it (-3.2c at 120 s) and lose 7.5c/share. A simple spot fair-value model is anti-predictive: the market knows more. |
| "Odds vs Kalshi price" dashboards (Dec 2026), BTC/ETH/SOL/XRP, 31 days each, 11,443 markets | `python -m kbot.fairvalue_study` | Fair P(up) from Coinbase spot, strike, time left and 60-minute volatility; buy the side priced 3-15c under it, then sell at +10c, sell at fair value, or hold. Rules were declared before the run. Kalshi's price predicts the result better than the model on every coin (Brier 0.178-0.180 vs 0.180-0.182). The gap carries a little information (slope 0.09-0.25), far less than the 4-6c round-trip cost. The +10c take-profit loses on all 16 coin/edge versions (-2 to -7.5c a contract, z down to -7.8). 62 of 64 versions lose; the 2 small winners (ETH, 15c edge) have z < 1. |
| **Mass rule search**, BTC 15m, Dec 2025-Nov 2026, 299k decision minutes (Dec 2026) | `python -m kbot.mass_search` | Every 1-3 feature quantile box over the 273 model features x 14 trades (up/down x hold or 6 take-profit/stop pairs, real costs): about 400 million rules in two rounds. Only ~1,000 boxes are even profitable on discovery (to Jun 2026); 3 + 5 passed validation (Jul-mid Sep: t >= 2.5, profitable in both halves); all 8 lost or broke even on the holdout (mid Sep-Nov), several after 84-97% validation win rates. Nothing survives. |
| Daily high temperature, 11 cities, Dec 2025-Dec 2026, 22,912 markets (hourly quotes) | `python -m kbot.weather_data`, `kbot.weather_wx`, `python -m kbot.weather_study` | NWS National Blend forecast (the run out at least 90 min earlier), bias and spread fitted per city on Dec-May, plus the day's highest reading so far; buy the side priced 3-15c under the model. Rules declared before the run. Kalshi's price is the better forecast in every period (Brier 0.072-0.083 vs the model's 0.123-0.126), and every edge size loses in every period: -4.6 to -5.1c a contract on Sep-Dec (z -7.7 to -9.6). |
| Locked outcomes, same markets | `python -m kbot.weather_lock` | Once the station's readings already decide a bracket, is the decided side still cheap? No: in ~67,000 locked hourly quotes the locked side was offered at 99c or less only 5 times. Buying any side at 99c when the market says 98.5c+ loses 0.08c a contract (97 losses in 9,889). |
| **Weather mass search**, same markets, 861k hourly quotes (Dec 2026) | `python -m kbot.mass_search --source weather` | Every 1-3 feature box over 30 features (quote, event, forecast, readings) x 6 trades: 122 million rules; discovery Dec-May, validation Jun-Aug, holdout Sep-Dec, t over event days. A first run was wrong: it "bought" at 99c when nobody offered below $1; fixed (no offer = no trade) and rerun with 36 holdout tests already spent. 14 of 20 finalists pass; all are one trade: **buy NO at 99c on a bracket whose YES bids 1-2c when the forecast also says it is near impossible**. The 14 together: 1,569 / 1,058 / 1,734 trades and 0 / 1 / 3 losses in the three periods, +0.90 / +0.81 / +0.73c a contract (break-even is about 1 loss in 110). Small: about $1.36 a day at 10 contracts; 1c YES bids showed 36-754 contracts of depth. Rules frozen in `kbot/weather_rules.json`; forward paper test `python -m kbot.weather_paper` since 2026-12-04. |
| **Weather rules on 11 new cities** (Dallas, Houston, Las Vegas, Minneapolis, New Orleans, Oklahoma City, Phoenix, San Antonio, Seattle; Newark and San Diego start in August, too late to calibrate) | `python -m kbot.weather_xtest run` | Declared and committed before the data was downloaded: the 14 frozen rules unchanged, one trade per market, NO at ask + 1c, held. **Passes as declared**: 4,841 trades, 29 losses (0.6%), +0.31c a contract, t 2.68 over 323 days (p 0.004); all 9 cities positive. But most of it is Dec-May (+0.73c, 3 losses), when each city's forecast bias was fitted on those same days. In the truly out-of-sample months the edge is near zero: Jun-Aug +0.11c (12 losses in 1,507), Sep-Dec +0.11c (14 in 1,764), neither significant, about $0.20 a day at 10 contracts across all 9 cities. The tail-NO effect carries over, but much weaker than the original 11 cities suggested. |
| **Tail-NO cross-test**, Kalshi daily S&P 500, Nasdaq-100, EUR/USD, USD/JPY brackets (Dec 2025 - Dec 2026) | `python -m kbot.daily_mass --crosstest` | Declared before the data was seen: the one weather rule that uses market features only (YES mid 0.5-2.5c, overround 2-6c, under ~433 contracts traded) applied unchanged, all periods, one trade per market, t over event days. **Fails**: 751 trades, 14 losses (1.9%, break-even about 0.9%), -0.96c a contract, t -1.98. S&P +0.90c (89 trades, 0 losses), Nasdaq -4.90c (138, 8 losses), EUR/USD -0.10c, USD/JPY -0.43c. Buying NO on 1-2c tails is not a general edge; the weather rules lean on the forecast. |
| **Daily-markets mass search**, S&P, Nasdaq, EUR/USD, USD/JPY, WTI oil, gold: 33,594 markets, 1.30 million hourly quotes | `python -m kbot.mass_search --source daily` | Every 1-3 feature box over 20 market-only features x 6 trades: 39.2 million rules; discovery Dec-May, validation Jun-Aug, holdout Sep-Dec, t over event days, Holm with the cross-test counted. 8 finalists, 2 pass, and they are one trade: **buy NO at 99c on a far gold "above X" rung (YES under 3.5c) for events settling Monday or Tuesday**. Holdout 418 / 496 trades, 1 loss, +0.66 / +0.70c a contract, t 2.57 / 3.02 over 26 days (p 0.005 / 0.001). Post-hoc context, not a test: the same trade on gold any weekday lost (-1.5c holdout, -2.2c earlier), Wednesday-Friday lost badly (-3.6c, 20 losses in 28 days); the weekday filter is the whole edge (fits big US releases landing Wed-Fri, unproven). Small: about $0.38 a day at 10 contracts. Rules frozen in `kbot/daily_rules.json`; forward paper test `python -m kbot.daily_paper` since 2026-12-04. |
| **Gold Mon/Tue tail-NO on 7 other ladders** (silver, copper, Brent, GBP/USD, USD/JPY, AUD/USD, USD/CAD; 19,890 markets, Mar-Dec 2026) | `python -m kbot.ladder_xtest run` | Declared and committed before the data was downloaded: NO on an "above X" rung under 3.5c for Monday/Tuesday events, one trade per market. **Fails**: 2,264 trades, 16 losses (0.71%), +0.19c a contract, t 0.64 (p 0.26). Copper alone works (+0.78c, 1 loss in 798), silver is flat (+0.09c), Brent loses (-0.57c); the FX ladders almost never quote 1c tails. The weekday contrast does show up: Wednesday-Friday events lose -1.26c (52 losses in 2,406, 2.2%), silver -2.65c. So late-week tails are underpriced on metals and oil, but early-week NO is not a reliable edge on its own. |
| **Natural gas: tails underpriced on EIA-report Thursdays?** (KXNATGASD, 11,706 markets, Mar-Dec 2026) | `python -m kbot.natgas_xtest run` | Declared and committed before the data was downloaded: the late-week tail story predicts NO on far natural-gas rungs (YES under 3.5c) loses on Thursdays, the day of the weekly EIA storage report. **Fails**: Thursday 571 trades, 8 losses (1.4%), -0.50c a contract, t -0.63 over 29 days (one-sided p 0.26 that it loses). Right direction, not significant. Other weekdays -0.11c (14 losses in 1,387); by day Mon +0.14c, Tue -0.97c, Wed +0.29c, Thu -0.50c, no Friday events. No weekday pattern a trade can use. |
| **All-category Kalshi mass search** (every settled yes/no market closing Oct 6 - Dec 4 2026, no combos, up to 4,000 a series: 6.4M hourly rows, 19 features) | `python -m kbot.mass_search --source all ...`; forward test `python -m kbot.all_paper --minutes 115` | 29.25 million rules scored (1-3 feature boxes x 6 trades). 1,972 kept on discovery (to Nov 8), 37 passed validation (to Nov 22), 20 went to the holdout (Nov 22 - Dec 4), **2 pass Holm**, and both are the same tail-NO pattern found before: buy NO when YES is under 5c. Rule 0: politics/elections/world events whose mids sum to 94.5-100.5%: 930 trades over all three periods, 4 losses, about +0.8c a contract; holdout 41 trades over 9 days, +1.0c. Rule 1: sub-cent spreads in events with under 10 quoted markets: mostly the Nov 2026 House races, holdout only 7 trades. The edges are about 1c a contract against a 95-99c stake, so one surprise wipes out ~100 wins, and the losses cluster (one news event moves many markets at once). Frozen in `kbot/all_rules.json`; forward paper test started Dec 4 (10 contracts a signal, NO ask + 1c, taker fee). Every other finalist failed the holdout, including the high-mid YES boxes (best: crypto YES above 65c, holdout +8.9c but t 1.8). Dec 7 check: that crypto box is a lookahead artifact. Its edge sits in monthly min/max markets, which close early only when the price touches, and the search places its rows back from the actual close, so it only sees the week before a touch (169 trades, no losses, +14.4c); in fixed-close crypto markets it made +4.0c on 97 trades with 6 losses. The same window can flatter the 2 tail-NO rules where an event resolves at an unscheduled moment, so their forward test is the real check. |
| **Basket arbitrage in mutually exclusive events** (all open Kalshi events, Dec 4 2026) | `python -m kbot.basket_arb --once` | If at most one market of an event can settle YES, NO on every leg pays at least k - 1, so YES bids summing to more than $1 after fees lock in a profit. Two scans of 20,064 open events (11,351 flagged mutually exclusive): **no locked-in basket**. The best of 10,760 possible baskets loses 2c (two-sided games whose bids sum to exactly $1, minus the 1c rounded fee per leg); the highest bid sums (1.02-1.05, e.g. NCAA FCS champion over 16 teams) are eaten by the 0.07 p(1-p) fee per leg. Median bid sum 0.94. The mirror trade (YES on every leg under $1) shows up in 81 events, all named-candidate lists that are not exhaustive (Twitch CEO: 8 names for 8c), so it is not an arbitrage. Also fixed here: the range-vs-ladder scanner counted the fee once per leg instead of once per contract; re-priced, 2 of its 35 hits stay positive on the order books, about +$0.84 in a day. |
| **Range-vs-ladder arbitrage, one full day** (Dec 4 08:09 - Dec 5 09:27 UTC, BTC, ETH, S&P 500, Nasdaq-100) | `python -m kbot.struct_arb --minutes 115 --every 120` | Every 2 minutes, a linear program looks for a basket of range (B) and above/below (T) contracts on the same event time that pays more than it costs in every outcome, with Kalshi's rounded fee per order. 4,886 event-time snapshots: the cheapest basket paying $1 in every outcome costs a median $1.009 with fees, and under $1 in 2% of snapshots (BTC 80, ETH 17, S&P 0, Nasdaq 0), at the listed quotes with sizes ignored. Of the 9 hits after the fee fix, 1 held up on the order books: **+$0.81 on $299** (BTC 2-leg, Dec 4 23:27). The other 8 were stale listing quotes, gone or under 1/20 of their size when the books were read. Verdict: about $1 a day, not a strategy. The recorder keeps running. |
| **Locked-profit baskets in every open ladder** (all categories, Dec 5 2026 13:05-14:58 UTC, 13 scans of ~20,200 open events, ~8,200 ladders each; markets combined only within one ladder: same custom strike and close time) | `python -m kbot.ladder_arb --minutes 115 --every 600` | None. The linear program found no basket whose worst-case payout beats its cost after taker fees in any scan. The cheapest basket paying $1 in every outcome cost $1.0121 at the 1st percentile and $1.013-1.016 at the 10th; the one ladder under $1 was not tradable at the shown sizes. Ladders across all of Kalshi are priced tightly to the fee. |
| **Date and path dominance between markets** (all open Kalshi events, Dec 5 2026 17:15 UTC snapshot) | scratch scan, not a module | Two kinds of locked baskets the ladder scan cannot see. (1) Deadline ladders, "Before Jan 1" vs "Before Jul 1" of one question: YES on the later date always pays when the earlier one does, so an earlier YES bid above a later YES ask (after both fees) would lock a profit. 550 ladders, 4,503 pairs: **none**; the earlier bid minus the later ask is -24c at the median and 0 at the 99.9th percentile. (2) Across events on one underlying: a close above X on any day implies the period high is above X (BTC, ETH, SOL, XRP, DOGE, S&P, Nasdaq, WTI, US gas, 10-year yield; daily, weekly, monthly and yearly highs and lows). 4,106 pairs, 1 apparently positive (+2c on 68 contracts, ETH December low vs 2026 low), and it is not locked: both settle on trimmed means of minute values since each market's own issuance, so they are not nested. Kalshi's related markets are priced consistently. |
| **Do liquidity rewards cover makers' fills?** (14,274 finished, paid-out Kalshi liquidity programs on 6,000 settled markets, newest first, at most 150 per series; 159 million maker contracts) | `python -m kbot.lip_hist fetch`, `run` | Declared and committed before any trade was read. Kalshi pays a reward pool per market to resting orders (rules: its Liquidity Incentive Program notice, in force to Jan 1 2027). All resting orders together get at most the pool and take every maker fill, so reward + maker P&L at settlement bounds what quoting made for the group. Total: rewards $1.32M (0.83c per maker contract), maker P&L -$10.5M, bound -$9.2M, **t -1.00 over 738 events: does not pass** (needed t >= 2). One event (Nvidia CEO, -$9.1M) dominates; the median event is +$174 and 70% of events are positive, but dropping the 10 best and 10 worst events leaves -$18 an event (t -0.13). Steady rewards, rare large losses when news moves the price: about break-even for the group. No category holds in both halves (Sports t 1.95 / 1.38, Crypto 8.1 / 1.3, Commodities 26 on $6k total / 8 events). Makers buying under 20c gained (+6.6c and +27c a contract); makers buying over 80c lost (-40c and -11c), volume-weighted, so a few big events dominate. |
| **Liquidity-reward census** (every live program, Dec 5 2026 10:12 UTC) | `python -m kbot.lip census` | 8,131 markets pay $154,799 a day; 6,665 of them ($128,392 a day) have 1,000 contracts on both sides now, so they pay someone. Scoring counts orders from the best bid down until 1,000 contracts, so in a thin book a 1,000-lot at 1-2c is counted in full and can push bigger orders below it out of the count. A 1,000-lot per side at each market's reference price would earn $43,256 a day on $7.5M if nobody reacted (median 0.38% a day of the capital, 90th percentile 1.5%). The thin markets are the cheapest: 1-2c orders worth $20-50 earning $7-20 a day. That cheap pool is small: only 25 markets (all YouTube-views series) let both orders sit at 3c or less, $303 a day of rewards, about $202 a day for us if nobody reacted, and in 6 of them other deep orders already take over half. A forward paper test (`python -m kbot.lip paper`, declared in the same commit) quotes the 20 best of them; it cannot see other traders' reactions to a real order. |
| **Do fills eat the reward of 1-3c orders in YouTube-views markets?** (2,421 settled markets, 204 events, Jul-Dec 2026, that the earlier liquidity test never fetched; declared before download) | `python -m kbot.lip_deep fetch`, `backfill`, `run` | **Passes the declared rule.** A Target-size bid at 1c on both sides, filled by every taker contract at or through 1c (worst case), stopping a side at 2,000 contracts: 3.15M contracts filled, fill P&L -$26,713 against $274,630 of reward paid in the same windows, so fills cost 9.7% of the reward (2c: 22%, 3c: 35%). Assuming we win half the reward: +$111k, t 16.6 over events, positive in both halves (81 and 123 events). Corrected run: the first run missed every trade before Oct 6 2026, which Kalshi serves only from its archive (`historical/trades`); with the 8,083 archived trades merged the verdict is unchanged (it read 9.2%). Checked afterwards on the first run, not part of the rule: capping the reward when a side stops changes the cost to 9.8-10.4%; 70% of fills come more than 24 h before the close, a steady trickle rather than a final sweep; uncapped 1c taker flow on the losing side averages 1,753 contracts a market (about $17.50), the winning side almost never trades at 1c. What this does NOT test: the share of the reward we would actually win (the paper test shows 77-92% in today's thin books, but in 5 of 20 markets another trader holds 30-50x our size at 1c and moves it between markets), or Kalshi revoking a program it deems abusive. |
| **Liquidity rewards in long-dated markets: do makers' fills lose more than the reward?** (3,000 sampled markets closing 30+ days after a paid-out program that ended Oct 1 - Dec 3 2026; 1,355 events, 5,458 programs, 18.9M maker contracts; declared before download) | `python -m kbot.lip_markout fetch`, `backfill`, `run` (`--tag r2` for the replication) | **Passes the declared rule.** Rewards paid $598,615; every maker fill marked to the mid 24 h later lost $130,833 in total, so rewards beat the group's markout by $467,783 (t 4.83 over events, positive in both halves). A quoter whose fills are average needs 22% of the reward per dollar of fills to break even; if fills and reward are shared in the same proportion, it keeps that share of the margin. Corrected run: the first run missed trades before Kalshi's Oct 6 archive cutoff (536 markets); merged from `historical/trades` the verdict is unchanged (it read $477,553, 20%). Checked afterwards on the first run: 92% of events positive, median +$150; without Commodities (one +$64.7k outlier) t 5.68; trimming 2% of events at each end t 21.5; dropping the 10 largest t 14.1. Markout is worst in Elections (63% of the reward) and Financials (39%), smallest in Politics (12%) and Sports (19%). NOT tested: a newcomer's queue position (back-of-queue fills are worse than average; the earlier live market-making test lost on exactly that), competitors' reaction, and the program itself, which runs to Jan 1 2027 unless Kalshi renews it. **Replication (declared before its download): passes.** Same rules on programs that ended Aug 1 - Sep 30 2026, a fresh sample (seed 12) of 2,745 markets, 1,115 events, 6.4M maker contracts, all trades from Kalshi's archive: rewards $376,430, 24 h markout -$121,583, margin $254,847 (t 11.55 over events, positive in both halves); break-even share 32%, higher than Oct-Dec. |
| **Kalshi game winners vs Polymarket's price** (2,063 matched games, NFL/NBA/NHL/college football/college basketball, Sep 1 - Dec 4 2026, hourly marks up to 24 h before the start; declared before any price download) | `python -m kbot.sports_xv fetch`, `run` | **Fails, both ways.** (Kalshi archives markets settled before Oct 6 2026, so the games actually covered run Oct 6 - Dec 4.) Buying a team on Kalshi when its ask (+1c, + fee) is at least 2c below Polymarket's price: 363 trades, -3.2c a trade although the measured gap averaged +7.6c (t -1.78; 1c, 3c, 5c thresholds also lose). The mirror, NO on Kalshi when Kalshi is dearer, also loses (-3.5c a trade). Gaps of this size almost never appear in the NFL and NHL; they come from college basketball and the NBA and look like a stale Polymarket history price, not a mispriced Kalshi. |
| **"Nothing ever happens": NO on Polymarket deadline questions** ("... by June 30?", 2024-2026; 837,588 closed Polymarket markets listed, 6,204 non-sports deadline questions with $10k+ volume; declared before download) | `python -m kbot.poly_nothing list`, `fetch`, `run` | A strategy traders argue for (a well-known bot bets NO on everything; public analyses say ~73% of long-running markets resolve NO, and that the bot's owner still loses). Entry on the 1st of each month, YES 5-40c, NO bought at 1c over the price, held to resolution. **Fails**: 994 trades on 742 events, YES came true 16.7% of the time against an average price of 17.8%, so the price was right: +0.07c a contract, t 0.04, first half -$8.62, second +$9.30. With a 2c cost or Kalshi's fee it loses (-0.9c, -0.8c). Asset-price paths ("Bitcoin reach $X by ...") lose 6.2c; YES at 40-60c loses 6.8c. Reported only, not the declared test: the far tail, YES 2-5c, won: 288 trades, 1 came true (0.35% vs 3.25% priced), +1.9c a contract, t 5.4 over events, both halves positive, the same tail-NO pattern as the weather and gold rules (and the politics rule that failed on older Kalshi data). 3,905 markets had no usable price (2,508 never open on a month's first day, the rest had no price history). |
| **Mass rule search on monthly snapshots of long-dated Kalshi markets** (21,073 market-months of the deadline, other-wording and long-dated samples, 8,978 markets in 2,175 events; discovery to Jan 2026, validation Feb-Jun, holdout Jul-Nov 2026; declared before the search) | `python -m kbot.snap_mass build`, `search` | 160,274 rules (1-3 feature boxes over kind, category, price, days left, spread, event size, age, 30-day move, x YES/NO). 5,127 kept on discovery, 324 passed validation, the best 20 went to the holdout and **8 pass Holm**, all of them NO at YES 2-10c. Most of their strength is the known deadline edge: e.g. deadline politics NO at 5-10c, holdout 66 trades +6.4c; deadline NO at 2-10c with 30-90 days left, holdout 202 trades +4.0c (t 4.6). The one new pattern is on markets that are not deadline questions: **NO at YES 2-5c in events of at most 5 markets that have been open 60+ days**, 139 trades, 0 losses, +1.2c a contract (holdout 41 trades, 0 losses). With no losses the t-values (often above 10) say nothing about the rare -95c loss, and the broad long-dated tail lost in its declared test, so this is a lead, not a strategy: it is forward tested as book D of `kbot.deadline_paper` from Dec 6. |
| **Out-of-sample replication of the Kalshi deadline-NO rule on other wordings** ("Before July" with no year, "Before Nov 5, 9:00 PM EST", "By Dec 31, 2026": deadline questions the original parser skipped; whole events disjoint from the original test; 255 markets in 94 events; declared before download) | `python -m kbot.deadline_oos fetch`, `run` | The frozen rule, unchanged. **Narrowly misses the declared bar, so not a pass**: 122 trades on 62 events, YES came true 11.5% of the time against 22.4% priced, **+7.3c a contract** (the original: +5.6c), both halves positive (+$4.82 / +$4.04), t over months 2.14, but **t over events 1.94 < 2**. The sample was always small (expected t about 1.6 if the effect is the original's size). Reported only: YES 2-5c, 40 trades, none came true, +1.9c; YES 40-60c +9.6c (t 1.29); "By" wording +12.1c (t 2.63), "Before" +5.9c (t 1.27). Read as supportive in direction and size, not as confirmation. |
| **NO on long-dated Kalshi markets that are not deadline questions** (same series as the deadline test: one-off/custom/annual/quarterly, all categories; 4.1M markets listed, 144,203 settled and open on a month's first day in 17,397 events, 12,008 sampled by event hash; declared before download) | `python -m kbot.kalshi_longdated list --part 0/2` (and 1/2), `fetch`, `run` | Asks whether the deadline edge is about deadline questions or about long-dated Kalshi markets in general (championships and season totals, awards, Fed and rate paths, elections, mentions...). Same entries and costs as the deadline test. **Fails both declared tests.** YES 5-40c: 3,105 trades on 926 events, YES came true 16.7% of the time against 18.0% priced, so the mid is about right and after the spread and fee **-2.2c a contract, t -2.64**, both halves negative. YES 2-5c: 1.6% vs 3.0%, -0.9c, t -3.39. YES 40-60c -1.4c. Sports carry half the trades (-$30); politics -$15. The overpricing of YES on Kalshi belongs to its "Before <date>" questions, not to long-dated markets. |
| **Favorites on Kalshi economic-release markets** (every Economics series with monthly or weekly frequency: CPI and its parts, payrolls, unemployment, PCE, PPI, jobless claims, gas prices, TSA counts, foreign inflation...; 14,398 settled markets in 1,332 releases, closing Aug 2024 - Nov 2026, all of them; declared before download, suggested by the Polymarket economics winners) | `python -m kbot.kalshi_econ list`, `fetch`, `run` | Three days before the release, buy the favorite side at its ask plus the taker fee and hold. **Fails both declared tests.** Favorite at 90-98c: 4,472 trades on 1,000 releases, the long shot came true 2.3% of the time against 4.3% priced, yet after the spread and fee **-0.68c a contract, t -2.38**, both halves negative. Favorite at 60-90c: -3.3c, t -4.04. Reported only: favorite YES -1.0c, favorite NO -0.4c; weekly -0.3c, monthly -1.0c; buying 1 day before instead of 3 changes nothing (-0.7c, -2.7c). Kalshi prices its release ladders about right; paying the ask loses. |
| **Kalshi mention markets: is long-shot YES overpriced?** ("What will X say during Y?"; every Mentions series in Kalshi's list, 440 series, close Aug 2024 - Nov 2026; earnings calls: all 525 events / 7,233 markets; other appearances: 15,024 markets of 1,497 events sampled by event hash, rolling "this week" series dropped; entry the evening before the event at the daily candle's ask + fee; declared before download, with one recorded deviation before any price: earnings tickers often carry an outer deadline, so the call date comes from the event's close) | `python -m kbot.kalshi_mentions list --part 0/2` (and 1/2), `fetch --part 0/2` (and 1/2), `run` | **All three declared tests fail.** NO at YES 5-40c on earnings calls: 1,971 trades on 450 calls, YES came true 19.3% vs 22.4% priced, **-0.2c a contract, t -0.22**; on other appearances: 2,126 trades, 19.4% vs 23.2%, **+0.2c, t 0.25** (both: halves of opposite sign). YES on earnings-call favorites at 60-95c: came true 76.8% vs 79.9% priced, **-6.2c, t -7.5**. On earnings calls YES is overpriced in the middle and favorite bands (40-60c: came true 44.5% vs 50.9%), not in the long shots, but the mirror trade (NO at YES 40-95c, looked at after the verdict) makes only +0.65c a contract after spread and fee, t 0.84; mention markets outside earnings calls are priced about right. No tradable edge for a taker. |
| **Rotten Tomatoes score markets: does the score drift down after early reviews?** (every Kalshi series titled Rotten Tomatoes/Tomatometer plus KXRT, 2024 - Nov 2026: 2,619 "above N" rungs on 200 films; declared before download; NO at the ask + fee on rungs with YES mid 10-90c) | `python -m kbot.kalshi_rt list`, `fetch`, `run` | Motivated by makers profiting on fills in KXRT (lip_hist) and by the folk rule that early Tomatometer scores run high. **Both declared tests fail.** Early entry (first full day after the market opens): 1,119 trades on 182 films, YES came true 52.6% vs 52.8% priced, the price is right and NO loses the spread and fee, **-3.8c a contract, t -1.52**. Late entry (day before close): **-8.2c, t -2.96**. No drift down: if anything, late favorites are underpriced (YES at 60-90c came true 88% vs 78.5%, +6.4c on 117 trades, t 2.01, seen after the verdict, not tested). |
| **Gas-price trend vs Kalshi's daily AAA markets** (US and 50 state ladders "above $X on <date>", Oct 16 - Dec 6 2026, and state change buckets "+0.5 to +1.5 cents", Nov 19 - Dec 6; 15,966 markets, hourly quotes) | `python -m kbot.gas_momentum run` | Declared before download. Daily changes carry on (phi 0.575 on Aug-Oct 15), so buy when trend plus fitted errors beat the 5 pm quote by 5c after a 1c slip and the fee. **FAIL**: ladders -7.2c a contract (5,981 trades, 1,374 events, t -23.6; by date t -6.9), change buckets -11.7c (1,204 trades, t -12.6). Without the trend term it is no better. The market is the better forecaster: its prices are well calibrated, a little underconfident at the ends (mid 90c wins 98.5%). Change buckets close minutes after AAA's update (median 08:33 UTC), so there is no window where the result is known and still cheap. Only the side priced 95-99c made money at the ask (+0.6c ladders, +1.1c buckets), found by looking, so it was tested on the unseen Aug-Oct 15 ladders (T3, declared before that download): **T3 passes, but small**: 2,234 trades / 899 events, +0.57c a contract at the ask, t 2.34 by event and 2.03 by date (164 dates), both halves positive, 18 losses. Live books are thin (1-50 contracts at the best price), so it is worth dollars a day at most; forward paper test `python -m kbot.gas_paper` (Dec 6) logs the depth. |
| **What do sellers of Kalshi combos (parlays) earn?** (every settled KXMVE* combo closing Nov 1 - Dec 5 2026: 52.9M markets, 97.6B contracts, $4.19B of YES premium at the last price) | `python -m kbot.mve_study run` | Declared before download. A measurement, not a paper strategy: combos are made on request (RFQ) and only API users can quote them. **PASS**: sellers kept $448M, a 10.7% margin; by close date +$12.8M a day, t 4.55, 28 of 35 dates positive, both halves positive. Exact trades on 2,000 sampled combos give the same sign at about 55-65% of the last-price figure. The margin is in cheap, many-leg combos: 59% at 0-2c, 40% at 2-5c, 23% at 10-25c, 12% at 25-50c, and none above 50c (-0.3%); 2 legs 5.7%, 10+ legs 18%. Losing dates are Sunday NFL slates (worst -$31M, -15%). Sellers earn 0.48% of the NO collateral they post. Capturing it means quoting combos through Kalshi's API against the makers who already do, which is the account owner's decision. |
| **Would a simple combo quoter have made money?** (5,000 settled combos sampled by hash from `mve_study`'s listing, Nov 1 - Dec 5 2026, 9,240 fills; 29,316 leg markets' hourly prices; declared before download) | `python -m kbot.mve_quote combos`, `legs`, `run` | Replay: price each taker-YES fill as the product of its legs' latest hourly mids times (1 + markup), win it when that quote is below the fill price, sell YES at the quote. **FAIL**: legs from different games, 25% markup: won 7% of contracts, -$9,520 on $18,497 of premium (-51%), t -1.40 over 35 dates; 10% -7%, 50% -39%, 100% -49%; same-game combos -34% to -103%. Only combos under 5c come out ahead (+$1.1k, found after the run). Sellers as a group keep 10.7%, but a newcomer with a plain pricer wins only what it underprices (winner's curse). Leg prices are up to 3 h old, which hurts the replay, though not the pattern. |
| **Does the quoter earn on cheap combos (5c or less)?** (replication of the under-5c pocket: 5,000 fresh combos priced 5c or less, hash-sampled from `mve_study`'s listing, none from `mve_quote`'s sample; 33,398 leg markets; declared before download, with a hit-count test) | `python -m kbot.mve_cheap combos`, `legs`, `run` | Same rule, legs from different games, 25% markup, fills under 5c. **PASS, narrowly**: 3,498 trades, 459 won, +$2,844 on $3,199 of premium sold, t 2.48 over 35 dates, both halves up; 2 won trades settled YES against 6.5 expected at our quotes (P 0.042, needed < 0.05). Holds are short (median 1.5 h): average collateral $873, peak $79k. After the run: 10 of 301 combos make $1,809 of it, one day lost $329, a maker fee would cost about $56. Kalshi's 1c floor is the likely source. Tradable only through combo quoting (API access, the owner's decision). |
| **Is there any kind of combo that buyers beat?** (all 52.9M settled combos of `mve_study`'s listing, Nov 1 - Dec 5 2026; 14,862 cells by sport, kind of leg, number of legs and price band; discovery Nov 1-20, holdout Nov 21 - Dec 5; declared before running) | `python -m kbot.mve_mass run` | Buyer P&L at the last price, with Kalshi's taker fee. 29 discovery candidates, 20 carried; 3 cells passed the holdout, all priced 75-100c: NCAAWB combos (holdout +2.1%, t 3.57), the same cell restricted to game winners, and NBA+NHL 3-leg lines (+3.3%, t 3.19). Suspected after the run: the last price is set late, so a 75-100c last price leans toward combos that won. **Second stage FAIL** (`mve_exact`, below): an artifact of last-price measurement. Cells worst for buyers: 2-leg combos priced under 5c, where buyers lose nearly everything they pay. |
| **Do buyers of those combo cells win at the prices they paid?** (second stage of `mve_mass`: 5,000 NCAAWB combos, 4,000 NBA+NHL 3-leg lines combos and 3,000 random combos as a control, sampled by hash on features only; every trade, 11,993 combos; declared before download) | `python -m kbot.mve_exact sample`, `fetch --part i/2`, `run` | Buy YES as a taker on every taker-YES trade at 75-100c, at its price and size, taker fee, hold to settlement; by close date, t >= 2, both halves, Holm. **FAIL**: NCAAWB 506 trades in 237 combos, $103.7k paid, -$5,941 (-5.7%), t -0.60, halves +$3.8k / -$9.8k (last hour before close -32%). NBA+NHL 3-leg lines 75 trades in 68 combos, $15.2k paid, +$2,284 (+15.1%), t 1.94 (p 0.026 against Holm's 0.025), halves +$364 / +$1,921: too few trades, and the best of 14,862 cells. Control +4.0%, t 0.23. Fewer than 5% of each cell's combos ever trade at 75c or more. |
| **Are Polymarket's earnings-beat markets underpriced?** ("Will X beat quarterly earnings?": YES if non-GAAP EPS beats the consensus stated at creation; 1,626 resolved markets, Oct 2025 - Dec 2026; declared before download) | `python -m kbot.poly_earn list`, `fetch`, `run` | Price at 3 pm ET the day before the release day, 2c cost, no fee; by week, t >= 2, halves, Holm over 3 rules. **FAIL**: mean price 71.2% vs beat rate 73.4%. YES on all +0.18c a contract (t 0.18); NO on all -4.18c (t -3.43); YES at 75c or less +1.19c (t 0.64). Calibrated in every price band; at 1c cost +1.18c (t 1.13). |
| **Do makers earn before the game in Kalshi game-winner markets?** (KXNFLGAME, KXNBAGAME, KXNHLGAME, KXNCAAFGAME, KXNCAAMBGAME, KXMLBGAME settled Oct 6 - Dec 7 2026, up to 300 games each by hash, 1,348 games; every trade before close - 4 h; declared before download) | `python -m kbot.sports_maker list`, `fetch --part i/2`, `run` | Maker P&L at settlement, per game; t >= 2, halves. **FAIL**: 359.6M contracts, +$16.7M, +4.6c a contract, but t 1.24 (halves +$4.8M / +$11.9M); less a 1.75% maker fee +4.3c, t 1.14. NFL alone 184M contracts (t 0.67), MLB's 25 postseason games 49.6M (t 0.94); every league, price band and trade size under t 1.4. In-game (newest 20,000 trades) +0.25c, t 0.63. |
| **Do pre-game takers lose to the closing price in Kalshi game winners?** (markout instead of settlement, which swamped `sports_maker`: 811 fresh archived games, Jul 1 - Oct 5 2026, NFL/NHL/college football/MLB, 783 kept, 186.7M contracts; declared before download) | `python -m kbot.sports_clv list`, `fetch`, `refetch`, `run` | **FAIL.** Each pre-game fill marked to the price just before the game (the volume-weighted last 500 contracts): makers +0.04c a contract before the maker fee (t 0.20), -0.32c after it (t -1.72). The closing price is calibrated (result minus close +0.013, t 0.84). On `sports_maker`'s 1,235 Oct-Dec games the same: -0.15c before the fee, -0.53c after (t -4.75), so their +4.67c at settlement was the game results. Spread earned is lost to price moves after the fill. Corrected run: the first fetch read only `markets/trades`, which returns nothing for games settled before Kalshi's Oct 6 archive cutoff (726 games empty); refetched from `historical/trades`, rules unchanged. |
| **Do liquidity rewards beat fills in the 29 other big-reward series?** (the top non-YouTube series of the Dec 7 census, KXCPIYOY dropped for maker fees: 4,233 settled markets with paid-out programs, 464 events, Feb-Dec 2026; declared before download) | `python -m kbot.lip_series meta`, `fetch`, `backfill`, `run`, `touch` | **First verdict void, second FAIL.** `run` (1c bids, each series' census reward share capped at 0.5) passed: fills cost 1.1% of the $1.45M paid, net +$396k, t 14.2. But it credited 1c bids with the share the census computes for an order at the Reference Price, and Kalshi discounts 0.5 per tick below it, so a 1c bid in a market trading at 30c earns about nothing; it only shows that 1c fills are cheap. `touch` (declared on the same data before computing it): quote at the touch, every maker contract on our side fills us until 2,000 contracts a side, reward stops at that cap. Makers there lose 0.88c a contract at settlement; fills -$252k against $214k of reward, net -$38.5k, t -2.13, first half -$42k, second +$4k. By series: Rotten Tomatoes -$20k (65 events), Critics Choice nominations -$13k, Trump actions -$13k; only the Grammys pass (29 events, +$2.6k, t 2.64, makers +5.8c a contract), one of 17 scored series, so possibly chance. Forward: variant G quotes the Grammy markets (Dec 7). `touch-yt` (the same test on the YouTube markets of `lip_deep`, declared before computing): net +$20.5k over 204 events, both halves up, but t 1.92, so FAIL by the rule; makers there lose 2.1c a contract and half the reward only just covers it. So at the touch YouTube is marginal and the other series lose; the reward clearly beats fills only at 1c in thin books (`lip_deep`). |
| **Are Polymarket's daily-high temperature brackets mispriced against the NWS forecast?** ("Highest temperature in <city> on <date>?", US stations only: 2,005 events / 19,818 priced brackets in 13 cities, Feb 2025 - Dec 6 2026; declared before download) | `python -m kbot.poly_temp list`, `wx`, `fetch`, `run` | Model: NWS blend (NBS) max-temperature forecast plus the mean and spread of the station's own forecast errors over the previous 120 days (past only; the target is the highest of the station's reports, which lands in the resolved bracket in 99.4% of events). Entries at 16:00 UTC the day before and 03:00 UTC on the day; price + 1c, plus a Kalshi-size fee where Polymarket's fees are on. **FAIL**: at a 5c margin 7,085 trades in 503 days, -1.0c a contract, t -2.15; halves +86 / -155. By quarter +8.6c, +7.4c, +10.8c, +4.1c (2025), +1.3c (2026Q1), then -3.6c, -3.4c, -3.2c. Polymarket's price beats the model (Brier 0.0603 vs 0.0684, per-day t -5.63). The 2025 profit is not evidence: bracket prices of an event then added up to 1.11-1.26 (median), so they were not tradeable; from 2026 they add up to 1.02-1.03. |
| **Are NEW weather markets mispriced? Polymarket's US lowest-temperature brackets, each city's first 90 days** (659 events, 7,249 brackets, 12 stations, Apr - Dec 2026; declared before download, after the two weather tests above) | `python -m kbot.poly_low list`, `fetch`, `run` | Same model and rules as `poly_temp`, forecast of the overnight minimum. **FAIL** (halves -9.0 / +448.1). The +15.2c a contract (t 5.84) is all in ten cities launched Aug 21, whose 11 bracket prices added up to a median 2.6-3.4: prices from empty books, not tradeable. In the liquid cities, NYC -2.2c, Miami +0.7c. |
| **Are Kalshi's daily rain markets mispriced against the NWS forecast?** ("Will it rain in <city> on <date>?", series KXRAIN: 3,895 settled markets, 40 stations, Jul 15 - Dec 6 2026; declared before download) | `python -m kbot.rain_day list`, `wx`, `fetch`, `run` | Model: logistic fit of the NWS blend's (NBS) 6-hour rain probabilities and amounts on 14,721 station-days before the series began (Jul 2025 - Jul 14 2026, outcome from the NWS daily climate report, which matched Kalshi's result in all 3,893 markets with one). Entries at 16:00 UTC the day before and 03:00 UTC on the day, both before the day starts. **FAIL**: at a 5c margin 1,206 trades in 138 days, +1.3c a contract, t 1.02; halves +34.7 / -19.0. By month +9.8c (Jul), +7.8c (Aug), +0.4c (Sep), -3.5c (Oct), -4.1c (Nov): a new series was mispriced for about two months, then the market caught up. Kalshi's mid beats the model (Brier 0.0767 vs 0.0793). Always NO loses 2.5c, always YES 4.9c. |
| **Are NEW Kalshi temperature series mispriced in their first 90 days?** (28 series: every KXLOWT city plus KXHIGHT Newark, San Diego, Louisville and Trenton, launched Dec 2025 - Aug 2026; 26,578 settled markets of each series' first 180 days, 24 stations; declared before download, after `rain_day`) | `python -m kbot.kalshi_newwx list`, `wx`, `fetch`, `run` | Same model as `poly_temp` (NWS blend forecast plus the station's past 121-day errors), outcome from the NWS daily climate report (matched Kalshi's result in 99.97% of markets), hourly Kalshi bid/ask at 16:00 UTC the day before and 03:00 UTC on the day. **FAIL**: first 90 days at a 5c margin, 6,172 trades in 261 days, -5.9c a contract, t -10.5, both halves negative; days 90-179 -6.4c. Every kind, launch wave, side and entry time loses; 24 of 28 series lose. Kalshi's mid beats the model in both phases (Brier 0.122 vs 0.132 first 90 days, 0.109 vs 0.129 later): new series are a little less sharp, not beatable with this forecast. |
| **Does the gas favorite rule transfer to other slow daily indexes?** (Kalshi daily diesel KXDIESELD, Aug 3 - Dec 7 2026, 1,002 strikes within 2c of yesterday's value; daily SOFR KXSOFRD, 529 markets; declared before download) | `python -m kbot.slow_index list`, `fetch`, `run` | gas_momentum's frozen T3 rule, imported: buy the side priced 95-99c at 22:00 UTC the day before at its ask, hold. **Diesel FAIL**: 181 trades on 89 days, +0.87c a contract, t 1.54, 1 loss (+1.4c before Oct 6, +0.3c after). **SOFR passes the declared rule** (93 trades on 37 days, +1.17c, t 11.3, no loss), **but is not evidence**: with no losses the t-test only measures how evenly sized the small wins are; at the break-even loss rate (1.2%) zero losses in 93 happens 34% of the time (diesel: 1 in 181, 27%). Gas T3, by contrast, had 18 losses in 2,234 against 31 expected (p 0.009). Both series are thin: a few dollars a day even if real. |
| **Are Kalshi's crypto touch markets mispriced against a path model?** ("ever above / below K by <date>": every settled market of 86 crypto max/min series, 2024 - Dec 2026, 1,973 used over 15 coins; declared before download) | `python -m kbot.crypto_touch list`, `spot`, `fetch`, `run` | Model: the coin's own Coinbase hourly path over the past year, maxima scaled by recent volatility, entries once a day at 17:00 UTC with 6 h - 31 days to the scheduled end (time left is measured to the scheduled end, so the early close on a touch cannot leak in). **FAIL**: at a 5c margin 1,030 trades, +5.5c a contract, but t 1.05 over 31 period ends (needs 2); ZEC alone made +45.9 of +57.0. Per period end, Kalshi's mid is better calibrated than the model (Brier gain -0.034, t -1.22), clearly so on BTC, ETH, SOL, XRP and HYPE. Plain tail-NO in these markets loses (-2.4c). |
| **Are Kalshi's S&P 500 brackets mispriced against a statistical price?** (KXINX 4 pm close, Dec 2025 - Nov 13 2026; model: spot from a minute feed plus the previous day's basis, 250 days of same-hour-to-close returns scaled by 20-day volatility; declared f7770ae before computing) | `python -m kbot.spx_fair run` | **FAIL.** Buy when the model beats the ask + 1c + fee by 5c, one trade per market: 860 trades on 224 days, -5.4c a contract, t -4.4, both halves negative; YES -6.1c, NO -4.8c; 3c and 10c margins lose too. At noon ET the Kalshi mid is better calibrated than the model (Brier 0.0347 vs 0.0375). The S&P brackets price in what a spot-and-volatility model misses. |
| **What Polymarket's most profitable wallets trade** (descriptive, not a profit test: leaderboard top 50 all-time and top 50 last month in 10 categories, 744 wallets, vs 400 ordinary active wallets sampled from the tape by hash; up to 3,000 recent trades each) | `python -m kbot.poly_whales fetch`, `run` | Winners are selected on outcomes, so this only suggests rules. Outside sports and crypto, winners put most of their buying into the near-certain side: the median economics winner 55-73% of buy dollars at 90c or more, politics (last month) 55%, weather 54%, culture 38-42%, against 5% for ordinary wallets; they buy NO more often (53-68% of Yes/No dollars vs 40%) and trade out more (sells 25-39% of buys vs 15%). Their biggest bucket is **NO on deadline questions at 90c+** (21% of winners' near-certain dollars), then politics and Fed decisions. On 2,276 such buys that have resolved: 61% of the dollars went in the last day before close at 98.6c and won 99.45% (+0.9%); buys 3-30 days out returned +2-3%, deadline questions +2.8%. Ordinary wallets buy near-certain sides too, but at 96.9c in the last day, won 95% and lost 2%. Sports and overall winners buy at 50-90c and hold. Reading: it independently points at the Kalshi deadline-NO edge (next rows); late "bonding" was already unprofitable at Kalshi's ask (calibration row). |
| **Copy-trading Polymarket's past winners: does a wallet's profit persist?** (declared before download; 4,000 wallets sampled by hash from the 63,883 that traded in 800 hash-sampled markets ending Jun 15 - Sep 1 2026; 133 bots with 6,000+ trades left out; 3,298 with 10+ markets resolved before Sep 1 ranked on Jun-Aug profit; their first Sep-Oct buy of each market copied at their price +1c and held to resolution, 234k markets looked up) | `python -m kbot.poly_copy wallets`, `fetch --part 0/2` (and 1/2), `markets`, `run` | Lookahead-free version of the leaderboard question: wallets are chosen only on what was known on Sep 1. **Fails both declared selections.** Top 10% by consistency of past profit (t-stat): 15,300 copies on 11,482 markets, **+1.3% a copy, t 0.97**, September +$222, October -$20; -2.1% at 2c slippage, -5.0% at 3c. Top 10% by past dollar profit (what a leaderboard shows): **-1.4% a copy, t -1.53**, both months negative. Every other group loses: all eligible wallets -3.6% (t -8.5), bottom 10% -7.8% (t -5.8). Skill persists only weakly (rank correlation of past and future edge 0.066, t 2.3 over 1,266 wallets): bad wallets stay bad, good ones are barely break-even after a 1c copy cost. Copying Polymarket's winners is not a strategy. |
| **Far-tail NO on Polymarket questions that are not deadline questions** (poly_nothing's listing, Yes/No, non-sports, $10k+ volume; 8,000 markets sampled whole-event by hash, plus 1,727 asset-price "path" markets kept apart; declared before any of their prices was downloaded) | `python -m kbot.poly_tail fetch`, `run` | Checks whether the Polymarket deadline-tail lead (above) is a general Polymarket longshot bias. Same entries and costs as poly_nothing, YES 2-5c, NO at 1c over the price. **Fails**: 419 trades on 260 events, YES came true 2.15% of the time against 3.25% priced, +0.1c a contract, t 0.14, first half -$1.00, second +$1.42. With a 2c cost -0.9c; Kalshi's fee -0.06c; YES 5-10c -0.9c; 10-20c -3.1c; asset-price paths 2-5c +0.4c (t 0.29). Losses were spread over weather totals, election turnout, box office and listings. So Polymarket prices its far tails about right outside deadline questions; the bias that survives is Kalshi's deadline markets (next row). |
| **"Nothing ever happens" on Kalshi: NO on "Before <date>" deadline markets** (every series in Kalshi's 17,445-series list with frequency one-off/custom/annual/quarterly; 3,310 settled deadline markets with deadlines Aug 2024 - Nov 2026, 2,070 with daily quotes; declared before download, the 2-5c tail added as a second test after the Polymarket run and before any Kalshi price was read) | `python -m kbot.kalshi_nothing list --part 0/2` (and 1/2), `fetch`, `run`; forward test `python -m kbot.deadline_paper --minutes 115` | **Passes both declared tests (Holm).** Entry on the 1st of each month, NO bought at the real NO ask (1 - YES bid) plus the taker fee, held to settlement. YES mid 5-40c: 1,198 trades on 710 events, YES came true 10.5% of the time against 19.9% priced, **+5.6c a contract, t 4.55 over events**, both halves positive (+$22.52 / +$44.58 a contract each), t 4.52 over 28 months, about 18% a year on the capital held (median 92 days). YES 2-5c: 689 trades on 387 events, 0.29% came true against 3.49% priced, **+1.1c, t 4.85**, both halves positive. Unlike Polymarket, where the same questions were priced right (test above), Kalshi's deadline questions are priced too high on YES at every price: 5-10c +1.4c, 10-20c +4.7c, 20-30c +8.1c, 30-40c +8.2c, 40-60c +7.5c (t 2.25, reported only). Checked afterwards, not part of the rule: 86% of events positive; without the 20 best events t 2.7; trimming 2% at each end t 7.1; 661 series, the best one adds +$3.07 a contract; worst: SpaceX IPO (-$4.68), Maduro out (-$3.66). Politics carries half the trades (+$35). Capacity is the limit: today 1,147 open deadline markets (605 events) are in the 5-40c band, but the median best YES bid shows only 5 contracts (75th percentile 123, 90th 622); about $98k of NO is offered at the touch counting at most 500 contracts a market. Losses cluster when news makes things happen. A forward paper test (10 NO a market, rules unchanged except entry at the first 2-hourly scan that qualifies) started Dec 5. |
| **Backward out-of-sample test of the 2 all-category rules** (markets closing Jul 1 - Oct 5 2026, never seen by the search: 6,599 politics/elections/world markets and 50,521 sub-cent markets elsewhere, whole events, Kalshi's historical endpoints) | `python -m kbot.all_oos run` | Declared and committed before the data was downloaded (`kbot/all_oos.py`, with two dated notes: the historical listing runs by open date so long-lived markets were added per series, and a first download misread the historical price field and stored no quotes, so it was fetched again; that first run had 0 rows and revealed nothing). **Both rules fail.** Rule 0 (politics tail-NO): 335 trades, 10 losses (3.0%), **-1.74c a contract**, -$58 on 10 contracts a trade, t -1.99 over 66 days: it lost money, worst in Aug (-1.9c) and Sep (-3.2c). Rule 1 (sub-cent spreads): 84 trades, 1 loss, +0.30c, t 0.24, nothing. The search's 0.5% loss rate on politics tails did not hold: 3% here, enough to turn a 1c edge into a loss. Their forward paper test keeps running unchanged, but there is no evidence left for either rule. |
| **Do sharp one-order jumps in slow Kalshi markets snap back?** (non-sports, non-combo markets open 2+ days, 1,000+ contracts, closing Oct 10 - Dec 4 2026: 6,000 sampled by hash, at most 30 a series; 6,148 jumps of 8c+ by one burst of same-side trades, at most one a market a day, not in the last 6 h; declared before download) | `python -m kbot.shock_fade list`, `fetch --part i --parts 2`, `candles`, `run` | **FAIL, both ways.** Taker 60 s after the burst at the 1-minute quote, 10 contracts held to settlement: fading the jump -5.49c a contract (3,524 trades, 1,177 events, t -7.55, both halves down), following it -5.13c (t -6.66). Negative in every category except Crypto (fade +0.1c), every jump size and every starting price. Afterwards, descriptive: 60 s after the burst the mid keeps a median 61% of the jump and an hour later 62%, so the snap-back happens inside the minute (the book refilling behind one order that swept it) and nothing moves after; the median spread then is 8c, which is what a taker pays either way. Only an order already resting when the burst hits could catch it, which is the maker side tested in the liquidity-reward rows. |
| **Do resting orders a few cents from the last trade earn when a sweep goes through them?** (follow-up to the jump test: 2,300 fresh non-sports markets from events the jump test did not use, same eligibility; declared before download) | `python -m kbot.deep_maker list`, `fetch --part i --parts 2`, `run` | **FAIL at every depth.** One 10-lot each side at the last trade +/- d, re-centred after every trade, filled when one burst goes strictly through it, held to settlement, worst-case maker fee: d 5c -3.30c a contract (15,353 fills, 746 events, t -4.74, both halves down), d 10c -1.83c (t -1.22), d 15c +1.04c (t 0.41, halves +$887 / -$407). An hour after the fill the price has moved another 5-6c against the order. On the jump test's own markets (check only) -7.7c, -8.6c and -6.7c. A burst big enough to reach an order 5-15c away is mostly news. |
| **Kalshi's public trader leaderboard** (aggregate only, Dec 9 2026: top 100 by projected profit per category, weekly / monthly / all-time; no individual data kept) | scratch query, not a module | Copying is not possible: every leaderboard trader checked (260) hides their trades. Where the winners make money, top 100 this month: Sports $8.5M (the 100th made $29.7k), Crypto $2.2M, Elections $0.69M, Commodities $0.38M, Financials $0.38M, Entertainment $0.36M, Politics $0.30M, Weather $0.20M (the 100th made $353), Economics $0.19M, Mentions $0.02M (all-time $12.2M: that edge has gone). Winners only; the losers on the other side are not listed. Matches what the tests here found: the money is in sports and crypto volume, the weather and economics edges are small. |
| Momentum, Kalshi tape, 150 markets | (scratch study) | Takers buying with the last 5 s of spot movement do ~0.8c/contract better than those buying against it (z 4.5), but the taker fee (~1.5c mid-range) exceeds it: every group loses after fees. |
| **Cross-venue pairs** | `python -m kbot.xvenue_watch`, `python -m kbot.basis_study --hist` | Buy one outcome on Polymarket and the other on Kalshi when the pair costs < $1 after both fees. It pays $1 unless the venues settle differently. Positive expected value only after filtering out the split risk, and only a little is left for a bot that is not the fastest; see the next section. |

### Basis risk: when the two venues settle differently

Polymarket settles on Chainlink BTC/USD, Kalshi on CF BRTI, and each venue
takes its strike from its own feed at the open. Over 1,326 windows settled
on both (`python -m kbot.basis_study`):

- They split in 9 windows (0.68%), and only when BRTI closed within $10 of
  Kalshi's strike (17.5% of windows that closed within $5, 4.9% at $5-10,
  none further away). "The BRTI move is smaller than the change in the
  Chainlink-BRTI gap over the window" explains 100% of the splits.
- The gap (median +$1, 5-95% range -$6 to +$9) changes by a median $2.27
  in a window (99th percentile $13). It mean-reverts: correlation -0.45
  between its level at the open and its change.
- A split is not a coin flip. A pair (Polymarket Up + Kalshi NO) is worth
  exactly $1 + P(Polymarket Up) - P(Kalshi YES), so it looks cheap exactly
  when the venues expect their feeds to disagree. In the one live split
  window the pairs looked 28-89c underpriced in the last minute, and every
  one of them lost both legs.

On the historical tapes (every second a Polymarket taker and a Kalshi taker
bought opposite sides, 155 windows, split windows reweighted to 0.68%;
`python -m kbot.basis_study --hist`), expected P&L per window at up to 500
pairs, filling at the signal vs. arriving 2 s late:

| Rule | At signal | Loss in a split window | Break-even split rate | 2 s late, limit (edge >= 0) | 2 s late, any price |
|---|---|---|---|---|---|
| edge >= 1c after fees | +$3.93 | -$247 | 2.2% | -$0.13 | -$3.78 |
| edge - P(split) >= 0.5c | +$4.81 | -$191 | 3.1% | +$0.15 | -$2.60 |
| edge >= 0.5c and P(BRTI ends within $15 of strike) < 10% | +$2.93 | -$9 | 25% | +$0.46 (+0.8c/pair) | -$1.41 |

Two conclusions. The zone rule (skip when BRTI may close near the strike)
gives up some expected value to nearly remove the tail. And the gaps close
within a second or two: matched historical fills were taken by someone,
possibly arbitrageurs doing both legs, and a bot that arrives 2 s later
keeps only about +$0.5 a window, and only with limit orders. That is a
small edge that belongs to the fastest bots. The rule was chosen from about
30 variants on the same windows, so the live recorder
(`kbot/xvenue_watch.py`: reads both books every second, logs BRTI, strike
and volatility, and reports fills 1-2 reads late with a limit) is the real
test. Live so far (250 settled windows, three splits; per window, expected value
uses the historical 0.68% split rate):

| Rule (edge >= 0.5c), live | Normal windows | Split windows (mean of 3) | Expected |
|---|---|---|---|
| at signal | +$5.56 | -$221 | +$4.03 |
| zone < 10%, at signal | +$2.72 | -$124 | +$1.86 |
| filled 1 read later, limit | +$1.80 | -$160 | +$0.70 |
| zone < 10%, 1 read later, limit | +$0.65 | -$13 | +$0.55 |
| zone < 10%, 2 reads later, limit | +$0.48 | +$5 | +$0.51 |

A normal window cannot lose: both legs together pay exactly $1, and a fill is
only counted at a net edge of at least zero. The zone rule's late fills match
history (+$0.4-0.6 vs +$0.46). Late fills without the zone rule did better
live than on the tapes (+$1.80 vs about $0), and their expected value held at
+$1.5-1.6 a window from 104 to 242 windows, until the third split (24 Nov,
13:15 ET) cost them $381 at once and took their total from +$335 to -$36. It only looks at BRTI against
Kalshi's strike; a split needs the other feed on the other side of its
own strike. The recorder now also logs Polymarket's live Chainlink price
(its real-time data socket) and the window's Chainlink strike, so the split
risk can be measured from both feeds instead of guessed from one.

The third split was the first with both feeds logged, and it shows how a
split works. Polymarket's strike was $6.95 above Kalshi's (the opening
averages of two different feeds), and at every read the Chainlink distance
to its strike was $5-9 below the BRTI distance to Kalshi's. A close between
the two strikes, which happened (BRTI $0.29 above Kalshi's strike, Chainlink
$6.54 below Polymarket's), could only pay Polymarket Up + Kalshi NO $0 and
the other pair $2: the "edge" on Up + NO all window was the market pricing
that. In all three live splits Polymarket's strike was $4-7 above Kalshi's.
Across 1,343 tape windows the strike difference alone predicts splits only
weakly (1.5-2.3% of windows with |difference| over $6, 0.5-0.6% below),
because the Chainlink-BRTI basis at the close moves too.

`two_feed_paper` values each pair with both feeds: the gap at the close is
fitted on the basis now and the strike difference (the strike difference
carries over 0.74-1.04 to one, the basis about half), BRTI's final move comes
from the empirical table, and a pair is taken only if expected pay minus
cost clears the threshold (and is still >= 0 at the late fill). Out of
sample (the gap model refitted every 20 windows on earlier windows only; 146
windows, one split):

| 1 read later, limit | Entries | P&L | Normal windows | The split |
|---|---|---|---|---|
| edge >= 0.5c | 467 | -$122 | +$1.79 | -$381 |
| edge >= 0.5c & two-feed value >= 0.5c | 274 | +$180 | +$1.53 | -$42 |
| edge >= 1c | 291 | -$147 | +$1.62 | -$381 |
| edge >= 1c & two-feed value >= 1c | 172 | +$189 | +$1.34 | -$5 |

It gives up 15-17% of the normal-window profit to remove most of the split
loss. That rests on one split; the recorder keeps logging both feeds to test
it on the next ones.

Polymarket's strike (priceToBeat) and final price are not the Chainlink print
at the open and close. They match its 60-second average before them (to
about $0.60 over the first windows checked; the print at the open was $10-45
off). So both venues settle on a 60-second average of their own feed, and a
window's final price is always the next window's strike (1,338 of 1,338).

Can the split be predicted per pair? A split needs the final BRTI move to land
between the two feeds' distances to their strikes, so the sign of the final
gap between those distances says which pair loses. Predicting that gap from
the open (it mean-reverts: -0.40 x the strike offset, residual sd $3.61)
pointed the wrong way in both live splits (predicted -$2.1 and -$1.4, actual
+$12.4 and +$1.9), and filtering pairs on it did worse than the zone rule
(58 windows). Within a window the gap is steadier (sd $2-3, about $2 of
change left to the close), so the recorder now logs it live; it has not seen
a split yet.

Polymarket restricts some regions, including the US on its main exchange;
check your own eligibility before considering it. Fill risk (both legs
filling at the quoted prices) is not tested by paper trading.

### Same-venue box: the 15-minute window vs Kalshi's hourly markets

The 15-minute window that closes on the hour and Kalshi's hourly "BTC above
$X" markets (KXBTCD, strikes $100 apart) settle on the same number, the
60-second BRTI average before the hour. So in the last 15 minutes of every
hour:

- 15m YES + hourly NO at the next strike up pays $1, or $2 if BTC settles
  between the two strikes;
- 15m NO + hourly YES at the next strike down, likewise.

That pays at least $1 whatever BTC does, with no second venue and no basis
risk. On the tapes of 164 hour closes (7 days, `python -m kbot.hourly_watch
--hist`), takers bought both legs for under $1 after fees in the same second
in 89 closes: +$7.34 an hour at 50 boxes per entry, never a losing hour.
Arriving 1 s later with a limit at those prices, takers traded both legs
again at or below them in only 27 closes (+$0.23 an hour). That is a
pessimistic test (a quote can rest without trading), so the live recorder
(`python -m kbot.hourly_watch`) reads both live order books every 1.5 s in
the last 15 minutes of each hour. Note: the per-market bid/ask on Kalshi's
events listing is a snapshot 15-20 s stale; only `/orderbook` is live. The
first live hour, read from that snapshot, showed a $0.985 box that was not
real.

Live so far (42 hour closes, 54,317 reads, all legs read in parallel in a
median 0.12 s): boxes under $1 showed up in 5 closes, for 20 reads (cheapest
$0.914, median 105 contracts deep). Taking 50 per entry, at most one per
5 s, made 381 boxes and +$6.04 on paper, all riskless ($1 paid; $2 never).
Boxes at $1.00-2.00 lost 0.7-3.3c each on average, $1.20+ included (paid $2
21% of the time). The riskless boxes on the tape last
well under a second: a bot polling through MaxyCharts does not see them.

Update, Dec 9 2026 03:17 UTC (374 hour closes over 16.3 days, 476,533 reads, a median
0.6 s apart): boxes under $1 showed up in 53 closes; taking 50 per entry at the read
prices made 5,449 boxes and +$108.77 (about $6.70 a day). A limit order at those prices
that only fills if the next read (about 0.6 s later) still offers both legs at or below
them: 3,136 boxes, +$30.32 in 36 closes (about $1.90 a day); two reads later (about
1.2 s): +$1.09. Riskless but tiny, and only for an order sent within a second.

Also tried on the 164 tape hours, neither worth trading: resting an order
on one leg and hedging on the other is adversely selected (70-80% of fills
end with the box above $1; positive only through rare $2 payouts, not
significant); and the hourly market lags the 15-minute one by 1-2 s
(correlation of price changes 0.39 at once, 0.14 one second later), but
taking stale hourly quotes after a 15-minute jump loses after fees.

## How it works

- **Data (`kbot/data.py`).** The BRTI index Kalshi settles on, second by
  second; Kalshi quotes, book and trades. Requests are rate-limited (0.3 s
  apart by default).
- **Model (`kbot/model.py`).** A physics prior: settlement is the 60-second
  average of BRTI before close compared with the strike. MaxyCharts' index
  already is that average (its print at the close equals the settlement in
  every cached window), so P(UP) = P(index now + remaining move > strike),
  with the remaining move drawn from an empirical table of standardized final
  moves fitted on the oldest 60 days (`state/brti-z.json`), and volatility
  from 60-second changes of the averaged index. The earlier prior averaged
  the average again and measured volatility from smoothed 1-second changes,
  which made it badly overconfident (with 5 minutes left it said < 2% or
  > 98% in 58% of windows and was wrong 8% of the time there). Out of
  sample the fixed prior cuts log-loss by a third or more at every horizon,
  but it does not change the scalp model's results: in a walk-forward A/B
  over Jul-Nov 2026 with identical rows except the two prior columns, the
  correlation of predicted with realized P&L was +0.0971 (old) vs +0.0973
  (fixed), with a handful of trades either way. LightGBM had already learned
  around the overconfident input from time left and strike distance. An online logistic layer then
  blends that prior with the market's own price and RSI-14, MACD histogram,
  EMA 9/21 gap, 60-second velocity and book imbalance, learning the weights
  from outcomes.
- **Engine (`kbot/strategy.py`).** The four states, Kalshi taker fees
  (`ceil(0.07·C·P·(1−P))`), and trough/peak estimates from the expected
  excursion of a random walk over the next 60 s, scaled by momentum.
- **Memory (`kbot/memory.py`).** Every trade gets a post-mortem
  (`premature_entry`, `early_exit`, `false_breakout`, `shaken_out`,
  `thesis_failed`, plus missed opportunities). Setups are bucketed by time
  left, momentum and price; a bucket that loses money gets a stricter entry
  threshold.
- **Backtest (`kbot/backtest.py`).** Walk-forward: each decision uses only
  data printed before it, and the model updates only after a window settles.
  Buys fill at the ask + 1¢, sells at the bid − 1¢, fees on both sides.

## Limitations

- Historical order-book depth isn't available, only the 1-minute
  top-of-book close. Backtest fills assume your size fits at the touch and can
  only happen once a minute, and the imbalance feature is 0 in backtests.
- maxycharts.com is a free third-party site with no documented API. It can
  change or block clients at any time.
- The trough and peak numbers are statistical expectations, not exact
  predictions.
- The headline number to check is the Brier score in the report: the model
  must beat `market_mid` to have a real edge.
