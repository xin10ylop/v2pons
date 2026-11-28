# Runbook: from a fresh wallet to the $3 test

Everything runs on the Ohio box beside the Pons engine and touches none of it: its own wallet, relay, venv, env file, service and log.

## 0. What has been verified before this runbook (Oct 8)

- The operator is still launching: 14 launches between 10:30 and 11:45 UTC on Oct 8, about 7 an hour; fees that morning 0.06-0.47%,
  one at 1% at 12:00 (the fee moves; the engine selects by fee and logs the rest).
- The pricing: `v4math` reproduces 33,769 real buys to a median relative error of 6e-15 and the relay's simulated buy to one unit.
- The relay: a buy and a sell through `FlipRelay` on a live operator pool, simulated on the real PoolManager (`deploy/relay_sim.py`):
  the buy returned exactly the predicted tokens, the sell returned the ETH minus the two fees, nothing left behind, `minOut` enforced.
- Gas: a swap on these pools uses about 110k gas, $0.006; a round trip about $0.015.
- The feed: every crowd buy carries its ETH as the transaction value and the token address in its calldata, so the trigger is
  readable from the feed with no decoding of the router's commands.
- The engine on a scripted feed (`tests/test_engine.py`): armed from the receipt, fired at the reserved nonce with the predicted
  `minOut`, the sell at the next nonce on a buy behind ours worth `TAKE_PROFIT` or at the buy block + 2, the trade priced from the
  receipts; the gates; the dry run; stale frames; the halt.

## 1. Install (once)

    cd ~ && git clone https://github.com/xin10ylop/v2pons && cd v2pons && sudo bash deploy/flip_setup.sh

This creates `/opt/flip-venv`, `/etc/flip/engine.env` (DRY_RUN=1, no wallet), `/var/log/flip/engine.jsonl` and the `flip-engine`
service, and starts the dry run. Nothing is signed or sent until `DRY_RUN=0`, and that needs `WALLET`, `PRIVATE_KEY` and `RELAY`.

## 2. The dry run (one to two days)

The engine watches every launch and logs what it would do. Read it:

    sudo python3 ~/v2pons/deploy/englog.py 24 | grep -c '"ev":"armed"'                 # launches seen
    sudo python3 ~/v2pons/deploy/englog.py 24 | grep '"ev":"would_fire"' | tail -5
    sudo /opt/flip-venv/bin/python3 ~/v2pons/src/score.py /var/log/flip/engine.jsonl 24   # every decision priced from the chain

The dry run passes when, over at least 10 decisions:

1. `arm_ms` (launch seen to pool armed) is under 300 ms on most launches, and `first_buy` offsets sit near the backtest's 22/44/64 blocks
   (p10/50/90), i.e. the engine sees the launch before the crowd's first buy.
2. `react_ms` on `would_fire` is under 20 ms.
3. `score.py`'s paper return at land 2 is near the backtest (about +6% mean at hold 7, 90%+ winning) **on the days of the dry run**: the
   edge must still be there when we go live, not only on Oct 5-8.
4. The launcher is still the same contract and its launches still carry sub-1% fees (`armed` lines: `fee`, `eligible`). If the operator
   moved to a new launcher, add it to `LAUNCHERS`; if its fees are back above 1%, there is no trade, stop here.

## 3. The wallet and the relay

1. Make a new wallet (never the Pons wallet). Fund it with about 0.003 ETH for gas (a deploy and a hundred round trips).
2. Put `WALLET=0x...` and `PRIVATE_KEY=0x...` in `/etc/flip/engine.env` (`sudo nano`, keep mode 600).
3. Deploy the relay and write its address into the env file:

        sudo systemctl stop flip-engine
        sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_deploy.py --write-env

   It refuses an artifact that does not match the source, checks the code on the chain byte for byte with the owner and the PoolManager
   filled in, checks `owner()` and `pm()`, and simulates a buy on the operator's latest live pool.
4. Put the stake in the relay: ten trades at $3 is 0.012 ETH; the stake is reused, so 0.003 ETH (two stakes) is enough:

        sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_ops.py deposit 0.003
        sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_ops.py status

## 4. Go live: the $3 test

    set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
    set_kv DRY_RUN 0 && set_kv STAKE_ETH 0.0012 && set_kv MAX_TRADES_PER_DAY 10 && set_kv DAILY_STOP_USD 15
    sudo systemctl restart flip-engine && sleep 8 && sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1

The start line must show `"dry_run":false`, the relay's owner equal to the wallet, `relay_eth` at or above the stake. The engine then
trades at most ten times a day and stops for the day at -$15.

After every trade (`"ev":"trade_done"` in the log, and `score.py`), the three questions the test exists to answer:

| question | where to read it | the trap answer | the edge answer |
|---|---|---|---|
| Did our buy fill where planned? | `buy_offset` (blocks after the trigger), `buy.status` | reverted on `minOut` (a crowd ahead of us) or offset above 3 | offset 1-2, filled near `expected_tokens` |
| Did the crowd keep buying behind us? | `score.py`: buys and ETH behind in the hold | 0-1 buys | 3+ buys, as in the backtest |
| Did the operator pull on us? | `pull_after_buy_blocks` against `hold_blocks` | a pull inside the hold, or within 20 blocks of our buy | no pull near our buy; `ret` near the paper return |

**Stop rules (any one ends the test; back to DRY_RUN=1):**

- one trade with a liquidity pull at or before our sell (release 0.3 halts itself on it: `/var/log/flip/HALTED`), or three with a pull
  within 20 blocks of our buy (the operator reacts to us);
- five trades done with a mean return under +1% while `score.py`'s paper return on the same launches is above +3% (we land or sell
  too late: fix the timing before spending more);
- the daily stop (-$15) or three reverted buys in a row (the guard is wrong for this tier, re-set `BUY_SLIP` from the landings);
- the operator stops launching sub-1% pools (no `eligible` launch for six hours).

**Pass:** eight or more fills, 70%+ positive, mean return within 2 points of the paper, no pull inside any hold. Then the stake steps
straight to $50: `STAKE_ETH 0.0195`, `DAILY_STOP_USD 150`, and 0.04 ETH in the relay (`relay_ops.py deposit 0.04`), and the same three
questions are asked again over the next ten trades. The $50 step is the one that tests whether the operator's reaction depends on
the size of the buy (in the data, bigger outside buys were pulled more often); the $3 step proves the mechanics for a few dollars
and a couple of hours first.

## 4b. Release 0.4: the exit, through the relay (read this before any more live trades)

What the eight live trades say (`research/live_trades.py`, `research/data/live_trades_oct8.txt`; the README has the table): every
-100% is a sell that landed after the operator's pull, every other trade a sell that landed before it. On the relay the pull came
5-13 blocks after each of our buys; the money in every win was one crowd buy already on its way, landing 1-3 blocks behind ours.
Release 0.3 sells on the first buy behind ours worth 1%, lands by our buy + 4 in any case, and halts itself if a pull ever beats the
sell. Release 0.4 removes release 0.2's router route (its one trade, 14:32, was not pulled on, but lost 9.3% by selling 90% of its
tokens, and its approvals made the sell a block slower): the relay is the only route again, so the stake goes back into the relay.

The leftovers of the first eight trades are worthless (their pools were pulled): the relay holds the tokens of trades 2, 3 and 7, the
wallet 10% of trade 8's (token `0x5f9215b0...`). Nothing to sell.

1. Stop the live engine (release 0.2) and switch the env file to the dry run before anything restarts it:

        sudo systemctl stop flip-engine
        set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
        set_kv DRY_RUN 1

2. The code, and the env file without the router's settings:

        cd ~/v2pons && git fetch origin claude/pensive-rubin-rkj996 && git checkout -B claude/pensive-rubin-rkj996 origin/claude/pensive-rubin-rkj996
        sudo sed -i '/^ROUTE=/d;/^UNIVERSAL_ROUTER=/d' /etc/flip/engine.env
        set_kv BUY_DEADLINE_S 3 && set_kv GAS_HEADROOM 3 && set_kv BUY_SLIP 0.03 && set_kv HOLD_BLOCKS 4 && set_kv SELL_LEAD_BLOCKS 2 && set_kv SELL_FALLBACK_S 0.5 && set_kv TAKE_PROFIT 0.01 && set_kv MAX_TRADES_PER_DAY 3

   The env file was written with `BUY_SLIP=0.10`, `HOLD_BLOCKS=7` and `SELL_FALLBACK_S=1.2`, and release 0.2 set `BUY_DEADLINE_S 0` and
   `GAS_HEADROOM 1.5`; the code's defaults only apply to a fresh file, so every value is set here.

3. The tests and a relay round trip on a live pool (no transaction is sent):

        /opt/flip-venv/bin/python3 tests/test_v4math.py && /opt/flip-venv/bin/python3 tests/test_engine.py
        /opt/flip-venv/bin/python3 deploy/relay_sim.py

   Every test line starts with `ok`. The simulation ends with `accounting ok` and `TooLittleOut ok`. If it says `no unpulled operator
   pool`, the operator has no live pool at that moment: run it with any live ETH pool's id as its argument (the relay works on any
   hookless ETH pool), or skip it (the relay itself has not changed since its seven fills).

4. The stake back into the relay (the engine must be stopped), and the dry run:

        sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_ops.py deposit 0.003
        sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_ops.py status
        sudo bash deploy/flip_setup.sh

   `status` must show the relay at 0.003 ETH and `owner ... == wallet`. The setup's last line (the start line) must show
   `"release":"0.4"`, `"dry_run":true`, `"hold_blocks":4`, `"take_profit":0.01`, `"buy_slip":0.03`, `"halted":null`, and `relay_eth` 0.003.

5. Wait for two operator launches in the dry run. Each `would_fire` is followed by a `buy_seen` with `"dry":true` at the planned block
   and a `would_sell` with `after_buy` 2 or less, its `why` either `take profit: ...` or `deadline: ...`. `score.py` prices them with the
   same exit. Then live, three trades:

        set_kv DRY_RUN 0 && sudo systemctl restart flip-engine && sleep 8 && sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1

   The start line must show `"release":"0.4"`, `"dry_run":false`, `relay_eth` at 0.0012 or more and `"halted":null`.

To see every trade as it happens (one line per step, a beep on each finished trade or alarm; Ctrl-C stops the watching, not the
engine; inside tmux it survives the SSH session):

    sudo bash ~/v2pons/deploy/watch.sh
    tmux new -s watch 'sudo bash ~/v2pons/deploy/watch.sh'          # detach with Ctrl-b d, come back with: tmux attach -t watch

After each `trade_done`, the line that matters:

| field | expected | if not |
|---|---|---|
| `sell_after_buy_blocks` | 2-4 | over 4: the feed or the send is slow; read `sell_sent.ms_since_fire` |
| `pulled_before_sell` | `false` | `true`: the engine halted itself; the operator's reaction is now faster than our exit. Stop here. |
| `pull_after_buy_blocks` | above `sell_after_buy_blocks` (5-13 on the seven relay trades) | |
| `sell_why` | `take profit` when a crowd buy came behind ours, else `deadline` | |
| `ret` | +5% to +8% with a crowd buy behind ours; -0.5% to -0.8% without | |

The halt: `/var/log/flip/HALTED` holds the reason; the engine logs an alarm and skips every trigger (`skip`, `why` `halted: ...`) until
the file is removed and the service restarted (`sudo rm /var/log/flip/HALTED && sudo systemctl restart flip-engine`). Remove it only
once the reason is understood. A pull that beats a sell landing at +2 to +4 means the window this trade lives in is gone.

After three clean trades, `MAX_TRADES_PER_DAY 10` and section 4's ten-trade test. `HOLD_BLOCKS` stays at 4: on the relay the operator
reacts at 5-13 blocks, and a longer hold sits inside that reaction. `BUY_DELAY_BLOCKS 1` is the one entry change worth a test: the
four trades that landed two blocks after the trigger all had a crowd buy right behind them, two of the three that landed one block
after it had none.

## 4c. Release 0.5: the seat, ahead of the operator's burst

Why (README, "The operator's new scheme"): from 14:59 the operator launches through a fresh launcher each time, which the engine did
not see, and bunches its crowd's first three buys into one block 8-9 blocks after the launch; nothing follows them. The seat buys
one or two blocks before that burst and sells on it. The question one live trade answers: does the burst still come after our buy?

    cd ~/v2pons && git pull
    /opt/flip-venv/bin/python3 tests/test_engine.py
    set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
    set_kv ENTRY seat && set_kv LAUNCH_SELECTORS 2fcb9108 && set_kv SEAT_FIRE_AT 6 && set_kv DRY_RUN 1 && sudo systemctl restart flip-engine
    sleep 8 && sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1

The start line shows `"release":"0.5"`, `"dry_run":true`, `"entry":"seat"`, `"launch_selectors":["2fcb9108"]`, `"seat_fire_at":6`. Ten minutes
of dry run (three or four launches), then:

    sudo python3 ~/v2pons/deploy/englog.py 1 | grep -E '"ev":"(would_fire|would_sell|skip)"' | cut -c1-220 | tail -8

Each launch shows a `would_fire` and a `would_sell` with `after_buy` 0-2 and `why` `take profit: ...` (a `deadline` on a late burst).
Then live, one trade first:

    set_kv DRY_RUN 0 && set_kv MAX_TRADES_PER_DAY 1 && sudo systemctl restart flip-engine

| the first trade's `trade_done` | reading | next |
|---|---|---|
| `sell_why` take profit, `ret` +5% to +10%, `pulled_before_sell` false | the burst came after our buy | `MAX_TRADES_PER_DAY 3`, then 10 |
| `sell_why` deadline, `ret` about -0.5% | the operator held its burst back when it saw us | two more to be sure; if the same, stop |
| `pulled_before_sell` true (the engine halted) | it pulled on us before our sell | stop: the seat is a trap here too |

## 4d. Release 0.8: auto entry, and the review's fixes

Overnight Oct 8-9 the operator went back to its original launcher, whose crowd buys 40-60 blocks in and then every few blocks: the
follow entry's trade (13 of 14 priced positive, +2.4%), not the seat's. `ENTRY=auto` picks per launch: the original launcher, follow;
a per-launch copy of the launcher (known by its code), the seat. 0.8 also sends our buy from its own thread (a reply that never comes
can no longer hold up the feed or the sell), puts the chain's nonce back after every trade (retrying until the chain answers, with no
new trade meanwhile), reads a launcher's code again at the launch's block when the first read finds none, and gives back the day's
trade when a buy never went in.

    cd ~/v2pons && git pull
    /opt/flip-venv/bin/python3 tests/test_engine.py 2>&1 | tail -3
    set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
    set_kv ENTRY auto && set_kv LAUNCH_SELECTORS 2fcb9108 && set_kv MAX_TRADES_PER_DAY 3 && sudo systemctl restart flip-engine
    sleep 10 && sudo python3 ~/v2pons/deploy/results.py | head -4

The tests end with `ok auto: ...`; the results header shows `release 0.8   LIVE   entry auto   max 3 trades a day` and `halted: no`.

## 4e. Release 0.9: the front strategy (a second strategy, its own switch)

A volume bot launches about 330 pools a day through the PositionManager (multicall, 1,444-byte calldata, exactly 2.4333285 ETH, fee 0.25%) and
buys each one 0.05-0.25 ETH at launch + 7..13, at a price it quoted at launch. Bought in the launch's next block, our position sells into that buy:
+13-14% a trade in an exact replay of 49 pools (24/24 and 25/25 positive). The one open question is whether its operator pulls on a real-size buy
that lands before its bot's first buy; it pulls 5-12 blocks after outsiders who buy later, and nobody has bought this early with real size. The engine
arms these launches from the launch transaction itself (the pool is in its calldata), fires in the launch block, sells on the bot's buy or at our buy
+ 18 (`FRONT_HOLD_BLOCKS`; 12 until Oct 10: the bot's buy came after it in 15 of 435 pools, never with a pull before it). It has its own dry-run switch, daily cap and halt file (HALTED.front): a pull before a front sell stops the front strategy only.

    cd ~/v2pons && git pull
    /opt/flip-venv/bin/python3 tests/test_engine.py 2>&1 | tail -6
    set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
    set_kv FRONT 1 && set_kv FRONT_DRY_RUN 1 && sudo systemctl restart flip-engine
    sleep 10 && sudo python3 ~/v2pons/deploy/results.py | head -5

The header shows `release 0.9   LIVE` and the LINES table shows the line `dry`. After an hour, its row shows `dry: N would-have-traded in 24 h,
M priced ...%`; check those against the chain before the live probe:

    set_kv FRONT_DRY_RUN 0 && set_kv FRONT_STAKE_ETH 0.0012 && sudo systemctl restart flip-engine

If the operator pulls on our early buy, the first front trade it catches halts the front strategy (about $3); follow keeps trading.

What keeps front from touching follow (release 0.9 after its review): front has its own daily stop (`FRONT_DAILY_STOP_USD`, $5) and its own
halt file for a pull or a sell that sold nothing; a relay too short for the front stake turns front off for that run (the header says `OFF
for this run`), not the engine; while a follow launch that follow can still trade is waiting for its crowd, front does not take the position
slot, and a front trade gives the slot back as soon as both its receipts are in (follow can trade during front's pull check; the next front
trade waits for it). A front launch is
known by its value (2.4333285 ETH) and its calldata; if the bot changes its fee (within sub-1%), tick spacing, launch price or liquidity, the
launch is still traded and results.py shows `front launches with a fingerprint not seen before` (set `FRONT_PIN=1` to skip such launches
instead). Front skips a pool with more than `FRONT_AHEAD_MAX_ETH` (0.008) bought ahead of the bot's buy counting ours, and sells at once
when the bot's buy would fail its own minOut (`front_bot_reverts` in the log; the dry-run summary counts them). The bot's buy behind ours
(any buy through the bot's router, `FRONT_BOT_ROUTERS`, at any size; the size rule `FRONT_SELL_ON_ETH` is off by default since Oct 10 18:00:
the operator's decoys behind our buy went 0.00012 -> 0.001485 -> 0.00495 ETH, each just above the threshold then set, and sold 323 positions
ahead of the bot's buy; the two Oct 10 -100% trades were 0.00495 ETH bot buys under the old 0.005 threshold, section 4f) sells at once even below the take-profit: in the
operator's quick-pull hours the pull comes 2-4 blocks after that buy, and a small one would otherwise leave our sell to the deadline.
Live, `results.py` lists the last 8 live trades of every line and, per line, the count, $, average and worst return and the pulls (section 9.3 of the handoff).

## 4f. Oct 10 afternoon: the bot's buy by its router, follow's near-miss halt, payout (HANDOFF section 16)

Why: the two front trades the operator's pull beat on Oct 10 (10:49 and 11:12 UTC) were pools where the volume bot's first buy was 0.00495 ETH,
its smallest size and just under the 0.005 ETH sell-on threshold; the engine waited for its deadline and the pull came 3 blocks after the bot's
buy, as it does in every pool. Now a buy through the bot's router behind ours is the bot's buy at any size (`FRONT_BOT_ROUTERS`), and the size
rule is off (`FRONT_SELL_ON_ETH` 0; the box has 1, which is never met): the operator raised its decoys to each threshold within the hour
(0.001485 at 15:04, 0.00495 at 15:45) and sold us out of 323 positions ahead of its bot's buy; HANDOFF 16.10. Follow got its own halt for a pull that lands within 4 blocks of our buy even behind our sell (`HALTED.follow`; front
goes on). `relay_ops.py payout 0xADDRESS ETH` sends from the wallet to your own address. The commands, numbered, are in HANDOFF 16.6: the
state, the fetch check, the fast-forward and the tests (46), the optional cap and stake changes, the restart and its start line, the gas
top-up, the log export, the payout.

### 4g. Two launch lines at once (Oct 11): the bot's 2.4333 and 3.0 ETH lines

Front trades every launch line listed in `FRONT_FAMILIES` beside the FRONT_* one, each with its own fee, fingerprint, room, take-profit and
hold (HANDOFF 16.13). To add the 3.0 ETH line (fee 1%, the bot's minOut 0.95 of the launch quote):

    set_kv FRONT_FAMILIES '[{"name":"v3.0","value_wei":"3000000000000000000","fee":10000,"tick_spacing":200,"sqrt_p":"679394651928963067279918579724198","liq":"25725498245903809899643","bot_minout":0.95,"ahead_max_eth":0.07,"take_profit":9,"hold_blocks":20,"stake_eth":0.002,"dry_run":true,"pin":true}]'
    sudo systemctl restart flip-engine && sleep 8 && sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1 | grep -o '"front_families":\[[^]]*\]'

That dry-runs the 3.0 line (`"dry_run":true`: its fires are `would_fire` lines) while the FRONT_* line trades live. The start line lists
the families the engine will trade; a wrong JSON (an unknown key, a missing field, a stake over 0.012 ETH) stops the start with a message naming
the family. A launch's `fam` is in its `armed`, `launch`, `would_fire` and `trade_done` lines. After the dry run's gates (HANDOFF 16.12): the
same JSON with `"dry_run":false` for 50 trades at 0.002 ETH, then `"stake_eth":0.0058`. Remove the setting (an empty value) to go back to
the FRONT_* line alone. `FRONT_NONBOT_HALT` (5) halts front, with its own file, after that many live front trades of one family in a row
that paid under +2% (the decoy signal of Oct 10); clear it like any front halt once the cause is understood:
`sudo rm /var/log/flip/HALTED.front && sudo systemctl restart flip-engine` (the restart starts that family's count again at 0). A listed
family's halts (a pull before its sell, a sell that sold none, the decoy run) write its own file, `/var/log/flip/HALTED.front.<name>`
(for example `HALTED.front.v3.0`), and stop that family alone; the FRONT_* line goes on. The `flow` line's `fam_halted` shows them. A wrong
`FRONT_FAMILIES` value does not stop the service: front is off for that run and the start logs an alarm naming the family and the field;
follow runs. Check after any change: `sudo python3 ~/v2pons/deploy/englog.py 1 | grep -E '"ev":"(start|alarm)"' | tail -2 | cut -c1-300`. A line whose bot buys late takes `"fire_at":N` (fire when the feed
shows launch + N; 0 = the launch block) and a longer `"hold_blocks"`; the study of HANDOFF 16.14 gives the numbers per line.

**Known fingerprints and the auto stake (Oct 11 evening).** The 2.4333 line moved from fee 2500 / tick spacing 50 to 5000 / 100 at 15:32 and
may move back: `FRONT_FEES_ALSO=2500` and `FRONT_TICK_SPACINGS_ALSO=50` (comma lists; `fees_also` / `tick_spacings_also` per listed family)
make the line trade at any pair it is known to use, still refusing anything unseen. `FRONT_AUTO_STAKE=1` sizes the stake to the room the bot's
decoys leave: at every bot buy the engine computes how much ETH could have sat ahead of it before its fill fell under its minOut (the room,
~0.0126 ETH on this pool), subtracts what others put there, and keeps the last 30 such observations per family (`room` events); the next fire's
stake is their 25th percentile less `FRONT_AUTO_STAKE_MARGIN_ETH` (0.0004), never under `FRONT_AUTO_STAKE_MIN_ETH` (0.002) nor over
`FRONT_STAKE_ETH` (the ceiling), and the minimum until `FRONT_AUTO_STAKE_OBS` (5) observations exist. With the decoys of Oct 11 16:28
(0.0099 ahead) that is 0.0023; with none it climbs to the ceiling. A raised stake that pays under +2% drops the observations (the minimum
again for five launches) unless it sold into a bot buy the feed itself priced under +2%, a small one like Oct 12 01:45's, which keeps
them (`room_obs_kept` in its `trade_done`, HANDOFF 16.20). A restart reads the last run's observations back from the log and its `.1`
(`room_obs_restored` in the start line), so the stake goes on where it was instead of starting at the minimum, unless the launch line's last
`room` line is older than `FRONT_AUTO_STAKE_RESTORE_MIN` (60; 0 = off) minutes. The `flow` line carries `auto_stake_eth`, the
`fire`/`trade_done` lines the stake used. Settings for the box: `FRONT_STAKE_ETH=0.0097 FRONT_AUTO_STAKE=1 FRONT_FEES_ALSO=2500
FRONT_TICK_SPACINGS_ALSO=50`. These two rules need no setting: `git pull` on the box and a restart.

**`nonbot_halt` per family.** The flat-trade streak halt (`FRONT_NONBOT_HALT`, 8 on the box) was built for the 2.4333 pattern, where a trade
under +2% means the bot's buy did not come; a follow-type line such as C-1 has most trades flat and a few large winners, so its family sets
`"nonbot_halt":0` (off for that family) or its own count; a family without the key uses the setting. The threshold travels with the position.

A **wave family** (Oct 11 evening, for the operator C-1) is a listed family with a `trigger`: its launches (`calldata_len` 2276, `value_wei` 0,
fee 100, tick spacing 1, a token-only range up to the launch tick) are armed from the calldata like any front launch, but nothing fires at the
launch: the operator's own buy through its router (a value-0 call whose calldata carries the token, word `token_word`, the ETH amount in word
`value_word` and the buy flag `flag_word == flag_value`), of at least `min_eth` and within `max_blocks` of the launch, is the trigger; we buy
behind it (landing + 2) and sell `hold_blocks` later (or at `take_profit`). A pull-shaped call before the trigger, a trigger past the window
or no trigger make the pool late. The C-1 line as a dry run (its halt file, when live: `HALTED.front.c1`):

    sudo sed -i '/^FRONT_FAMILIES=/d' /etc/flip/engine.env; sudo tee -a /etc/flip/engine.env >/dev/null <<'EOF'
    FRONT_FAMILIES='[{"name":"v3.0","value_wei":"3000000000000000000","fee":10000,"tick_spacing":200,"sqrt_p":"679394651928963067279918579724198","liq":"25725498245903809899643","bot_minout":0.95,"ahead_max_eth":0.07,"take_profit":9,"hold_blocks":60,"stake_eth":0.002,"dry_run":true,"pin":true,"fire_at":12,"fire_max":3},{"name":"c1","value_wei":0,"calldata_len":2276,"fee":100,"tick_spacing":1,"sqrt_p":"792280926924313289846529216293289","liq":"100000088127620690885293","bot_minout":1,"ahead_max_eth":0.5,"take_profit":9,"hold_blocks":60,"stake_eth":0.002,"dry_run":true,"pin":true,"trigger":{"router":"0xd6d35b56237a05afd4cd7e441226fefc3f78c4e6","selector":"e6cb474f","value_word":2,"token_word":8,"flag_word":7,"flag_value":0,"min_eth":0.005,"max_eth":10,"max_blocks":400}}]'
    EOF
    sudo systemctl restart flip-engine

(The setting is one list: a family left out is dropped, so the 3.0 dry watch stays listed beside c1.) `flag_word`/`flag_value` are required
(the router's sell has the same shape as its buy); `max_eth` (10) ignores a call with an absurd amount (the feed shows calls that revert);
`max_blocks + hold_blocks` must stay under 2,600 (armed pools are forgotten after 3,000). `FRONT_DRY_RUN=1` dries every family;
`FRONT_BASE_DRY_RUN=1` dries the FRONT_* line alone (so a listed family can trade live while the 2.4333 line only watches).

Its dry trades log `would_fire` (the trigger block, `plan_buy_seq` = + 2), `buy_seen` (`dry` true) and `would_sell` with `dry_ret`, the sell's
return as the engine's price copy (the operator's router buys and strangers' ETH buys) prices it; `trade_done` (`dry` true, `fam` c1,
`dry_ret`). The verifier's gate before a live probe (HANDOFF 16.15): 24 h and 100 triggers at a dry mean of +8% or more with the operator still
buying 0.3 ETH or more by + 60; then `"dry_run":false` at 0.002 ETH for 40 trades, its own halt file, scale only after +5% mean with at most 5%
pulled before the sell.

A **V3 family** (`"dex":"v3"`, Oct 11 evening, the V3 crowd line of REPORT_C/REPORT_W, HANDOFF 16.16) trades the launches of a Uniswap
V3 PositionManager (`target`): a value-0 multicall of 836 bytes that creates the pool (WETH, the token, fee 100), mints the token alone
up to the launch price and refunds. The engine decodes it like a front launch (the pool's address by CREATE2) and fires in the launch
block (our buy at + 2); the crowd's buys (value-0 calls of the `shapes` through any contract, `any_to`; the token found in the call,
`token_anywhere`) and anyone's ETH-value buys move the price copy; the first of `min_eth` at or after our buy starts the exit: the sell
goes `exit_after_blocks` (18) later, so that it lands about 20 blocks after the crowd's first buy, as the research's rule; at the latest
when the feed shows launch + `hold_blocks` (78: lands about + 80; the line's earliest no-crowd pull was + 83). **Dry run only** while `RELAY_V3` is empty (4j): `"dry_run":false`
is then forced to true with an alarm at start (the list is not dropped). The launch price varies per launch, so the JSON gives no `sqrt_p`/`liq`; launches with WETH as token1 (about 3%) are logged
and skipped. The box's list with it:

    sudo sed -i '/^FRONT_FAMILIES=/d' /etc/flip/engine.env; sudo tee -a /etc/flip/engine.env >/dev/null <<'EOF'
    FRONT_FAMILIES='[{"name":"v3.0","value_wei":"3000000000000000000","fee":10000,"tick_spacing":200,"sqrt_p":"679394651928963067279918579724198","liq":"25725498245903809899643","bot_minout":0.95,"ahead_max_eth":0.07,"take_profit":9,"hold_blocks":60,"stake_eth":0.002,"dry_run":true,"pin":true,"fire_at":12,"fire_max":3},{"name":"c1","value_wei":0,"calldata_len":2276,"fee":100,"tick_spacing":1,"sqrt_p":"792280926924313289846529216293289","liq":"100000088127620690885293","bot_minout":1,"ahead_max_eth":0.5,"take_profit":9,"hold_blocks":60,"stake_eth":0.002,"dry_run":true,"pin":true,"trigger":{"router":"0xd6d35b56237a05afd4cd7e441226fefc3f78c4e6","selector":"e6cb474f","value_word":2,"token_word":8,"flag_word":7,"flag_value":0,"min_eth":0.005,"max_eth":10,"max_blocks":400}},{"name":"v3crowd","dex":"v3","target":"0x73991a25c818bf1f1128deaab1492d45638de0d3","value_wei":0,"calldata_len":836,"fee":100,"tick_spacing":1,"hold_blocks":78,"exit_after_blocks":18,"take_profit":9,"stake_eth":0.0058,"ahead_max_eth":0.5,"dry_run":true,"pin":true,"trigger":{"shapes":[{"selector":"3593564c","calldata_len":484,"value_word":9},{"selector":"a0193551","calldata_len":452,"value_word":8},{"selector":"49f74a5d","calldata_len":452,"value_word":8}],"any_to":true,"token_anywhere":true,"min_eth":0.005,"max_eth":10}}]'
    EOF
    sudo systemctl restart flip-engine && sleep 8 && sudo python3 ~/v2pons/deploy/englog.py 1 | grep -E '"ev":"(start|alarm)"' | tail -2 | cut -c1-300

The start line's `front_families` shows it with `"dex":"v3"` and its trigger as `any:3593564c/484,...`. Its dry trades: `armed` and
`would_fire` with `"dex":"v3"`, `first_buy` (`"trigger":true` for the crowd's call shape), `would_sell` and `trade_done` (`"fam":"v3crowd"`)
with `dry_ret` and the reason ("the crowd's buy behind ours (...) and the 18 blocks of its wave", or "deadline: launch + 78, the V3
line's cap"). The day's numbers: `sudo python3 ~/v2pons/deploy/englog.py 24 | grep '"trade_done"' | grep '"v3crowd"' | grep -o '"dry_ret":[-0-9.e]*'`.
`dry_ret` ignores sells (the crowd sells too), counts the a0193551 calls' whole amount word (they swap 99% of it) and prices our buy at + 2
exactly: check the run against the chain (`research/session_oct11/lines/analysis/W/w07_forward.py`) before trusting it. A V3 dry position
holds the one slot for its ~8 s, as the c1 one does. REPORT_W's gate to build the live path: 100 launches or more at +4% mean or better, no
pull before + 80, 120 launches a day.

A **launch-rule family** (`"launch"`, Oct 11 night, REPORT_V23 line 1, HANDOFF 16.18) is a V3 family known by its launch call: the
356-byte value-0 call `d27d1e00` to a launcher contract whose code's keccak is the line's (a new launcher each launch: one `eth_getCode` a
launch), the pool from the launch's receipt (a code or a receipt not read is `launch_not_armed` or `launch_no_receipt`, with an alarm at
most once a minute). No trigger: a dry buy when the feed shows launch + 60 (up to + 70 if the feed lags or the slot is busy, else `late`), a
dry sell at launch + 260, or at once on the pull (the launch position's `decreaseLiquidity` of half its liquidity or more: `dry_ret` -1.0;
less is a `partial_pull`). **Dry run only** while `RELAY_V3` is empty (4j): `"dry_run":false` is forced to true with an alarm at start. The fingerprint is pinned (fee 100,
WETH as token0, one token-only mint 1,094,515 ticks wide within 2%, L 3.16e22 within a factor of 3); anything else is `armed` with
`"eligible":false` and `"fingerprint":"new: ..."`. The object to add:

    {"name":"p356","dex":"v3","launch":{"selector":"d27d1e00","calldata_len":356,"code_hash_prefix":"89885b75fd29af130416accacb0351226a4259b3090dc0a2bb56189489efe08a","value_wei":0},"fee":100,"tick_spacing":1,"buy_at":60,"sell_at":260,"stake_eth":0.0058,"ahead_max_eth":0.5,"dry_run":true,"pin":true}

`code_hash_prefix` holds the launcher code's full keccak (64 hex digits). A shorter prefix (8 hex digits or more) is accepted but weak: 8 hex
digits are 32 bits, which anyone can grind a contract to match.

**A mistake in this object (an unknown key, a bad hash, a `sell_at` under `buy_at` + 13, a selector another family uses) drops the whole
`FRONT_FAMILIES` list at start, the live c1 with it: after the restart, check the start line and results.py as below.**

Add it to the box's list as it stands (the families already there, c1 live among them, are not touched; the old file is kept as
`/etc/flip/engine.env.bak`; run twice, the snippet refuses and changes nothing). The first line pulls the engine that knows launch-rule
families and stops before editing anything if the pull or that check fails; the restart runs only after the edit succeeded:

    cd ~/v2pons && git pull -q --ff-only && grep -q '^def launch_family' src/flip_engine.py && sudo python3 - <<'EOF' && sudo systemctl restart flip-engine && sleep 8 && echo restarted
    import json, os, shutil
    P = "/etc/flip/engine.env"
    P356 = json.loads('{"name":"p356","dex":"v3","launch":{"selector":"d27d1e00","calldata_len":356,"code_hash_prefix":"89885b75fd29af130416accacb0351226a4259b3090dc0a2bb56189489efe08a","value_wei":0},"fee":100,"tick_spacing":1,"buy_at":60,"sell_at":260,"stake_eth":0.0058,"ahead_max_eth":0.5,"dry_run":true,"pin":true}')
    lines = open(P).read().splitlines()
    at = [k for k, l in enumerate(lines) if l.startswith("FRONT_FAMILIES=")]
    assert len(at) == 1, "FRONT_FAMILIES must be set exactly once in " + P
    v = lines[at[0]][len("FRONT_FAMILIES="):].strip()
    if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"":
        v = v[1:-1]
    fams = json.loads(v)
    assert isinstance(fams, list) and all(f.get("name") != P356["name"] and "launch" not in f for f in fams), "not a list, or a launch-rule family is listed already: nothing changed"
    shutil.copy2(P, P + ".bak")
    lines[at[0]] = "FRONT_FAMILIES='" + json.dumps(fams + [P356], separators=(",", ":")) + "'"
    tmp = P + ".tmp"; open(tmp, "w").write("\n".join(lines) + "\n"); shutil.copymode(P, tmp); os.replace(tmp, P)
    print("FRONT_FAMILIES:", [(f.get("name"), f.get("dry_run")) for f in fams + [P356]])
    EOF
    sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1 | python3 -c 'import sys, json; s = json.loads(sys.stdin.read()); print("error:", s.get("front_family_error"), "warnings:", s.get("front_family_warnings")); [print(f["name"], f.get("dex", "v4"), "dry_run", f["dry_run"]) for f in s["front_families"]]'
    sudo python3 ~/v2pons/deploy/results.py 1 | head -12

The check must print `error: None`, c1 with `dry_run False` (as before), p356 with `v3 dry_run True`; results.py must show c1 LIVE and p356
dry. If not: `sudo cp /etc/flip/engine.env.bak /etc/flip/engine.env && sudo systemctl restart flip-engine`.

The start line lists p356 with `"dex":"v3"`, its `launch` and `"trigger":"timer: launch + 60 (to + 70), sell at launch + 260"`. Its
`trade_done` lines (`"fam":"p356"`, `"dry":true`) carry `dry_ret` and what the line is judged on: `wave_eth` and `wave_buys` (others' buys from
our buy to our sell), `wave_sells`, `fleet_buys` and `fleet_eth` (SwapRouter02 `0xcaf681a6` with ETH as value: the fleet's way in),
`router_weth_buys` and `router_weth_eth` (SwapRouter02 paid in WETH), `ahead_eth`, `pull_offset` and `partial_pull_offset` (the feed), and from
the chain's Burn logs of the launch position (`burn_check`): `first_burn_offset` (half its liquidity gone), `partial_burn_offset`,
`pulled_before_sell`, `burn_by_landing` (by our sell + 2, where a live sell would land), `other_burns`. The day's numbers:
`sudo python3 ~/v2pons/deploy/englog.py 24 | grep '"trade_done"' | grep '"p356"' | grep -o '"dry_ret":[-0-9.e]*'`. A p356 dry position holds
the one slot about 20 s (other dry fires are skipped meanwhile; a live fire drops it; a stop or restart does not wait for it, and its record
is then lost).

## 4h. The sell's second path (Oct 12, HANDOFF 16.19)

Oct 12 00:00:09 UTC: our buy landed at block 86236845; the time fallback sent the sell 1.7 s later, and the sequencer's public intake
accepted it only ~11.5 s after that: it landed at 86236972, 127 blocks after our buy, one block behind the bot's buy, 11 before the pull.
Blocks came at 9-10 a second and the feed was live throughout; the bot's own buy was delayed by the same stall.
Under the quick pulls of Oct 10-11 (3 blocks after the bot's buy) such a stall is a -100% trade.

The settings (nothing changes while they are unset):

- `SELL_ALT_URL` (empty = off): a second endpoint for the sell, an RPC that forwards transactions to the sequencer (the box's `RPC_URL`, or
  the public `https://rpc.mainnet.chain.robinhood.com`). The same signed sell goes there at the same time as to the sequencer, on its own warm
  connection (one slot, the same keepalive, a fixed 2 s socket timeout), each of the sell's 4 tries mirrored; the first reply that says it is
  in (`ok`, or `already known`, `nonce too low` and the like: one signed transaction has one hash, a second copy is harmless) wins, and a hung
  path no longer holds the sell. After the alternate's win the sequencer keeps its own loop (to its own `ok`/`in` or its 4th try), and after
  the sequencer's win the alternate stops at its first definite reply unless all its replies were lost (the winner's "in" may be only a
  forwarder's own). `sell_sent` then carries `via` (`seq` or `alt`), `accept_kind`, `accept_ms`,
  `seq_tries`/`seq_posts`/`seq_reply` and `alt_tries`/`alt_posts`/`alt_reply` (tries: replies in hand; posts: posts made, one still waiting
  included; reply null: that path was still waiting); a reply after that is a `late_reply` line and changes nothing; the "not accepted" alarm
  comes only when both paths failed, or when neither got it in within the wait's cap (65 s; "a path still waiting"). Its keepalive sends
  that endpoint one `eth_chainId` every 5 s when idle (about 17,000 a day).
- `BUY_ALT` (0): 1 sends the buy on both paths too (one try each): in if either says so, refused only if both refuse, otherwise "no reply"
  (the position kept, the sell on schedule; one refusal beside a lost reply has its own alarm). Leave it 0 until the sell's second path has
  run for a day.
- `SEND_TIMEOUT_S` (4): the sequencer connections' socket timeout, as before; 0.5 to 30 s, anything else falls back to 4 with an alarm at start.

To point it at the RPC endpoint already in the env file (its last `RPC_URL` line, the one the engine reads; the value is copied, never
printed: the URL may hold the provider's key; the old line is deleted first so that `set_kv` appends, since its `sed` replacement would garble
a URL holding `&` or `|`, and the file is given a final newline first so the append is a line of its own):

    cd ~/v2pons && git pull -q --ff-only && grep -q '^SELL_ALT_URL' src/flip_engine.py && echo code
    set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
    v=$(sudo grep '^RPC_URL=' /etc/flip/engine.env | tail -n1 | cut -d= -f2-); [ -n "$v" ] && sudo sed -i '/^SELL_ALT_URL=/d' /etc/flip/engine.env && sudo sed -i -e '$a\' /etc/flip/engine.env && set_kv SELL_ALT_URL "$v" && echo set; unset v
    sudo systemctl restart flip-engine && sleep 8 && sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1 | python3 -c 'import sys, json; s = json.loads(sys.stdin.read()); print("sell_alt:", s.get("sell_alt"), "buy_alt:", s.get("buy_alt"), "send_timeout_s:", s.get("send_timeout_s"))'

The first line prints `code` (else stop: the pull failed and the engine would not know the setting), the third `set`; without `set` the env
file has no `RPC_URL` line: the box is then on the public RPC, and `set_kv SELL_ALT_URL https://rpc.mainnet.chain.robinhood.com` does it.
The check must print the RPC's host after `sell_alt:` (the host only, never the path); `None` with the engine live means the URL was refused
(an alarm in the log says so: not https, no host, user:password@, or a space or control character; the sequencer path runs as before).
A restart mid-trade is safe (section 5). Off again: `sudo sed -i '/^SELL_ALT_URL=/d' /etc/flip/engine.env && sudo systemctl restart
flip-engine`. Which path wins, over the day:
`sudo python3 ~/v2pons/deploy/englog.py 24 | grep '"ev":"sell_sent"' | grep -o '"via":[a-z"]*' | sort | uniq -c`, and `accept_ms` on each line.

## 4i. The BNB dry run (Oct 12, HANDOFF 16.21)

A second, separate program: `src/bnb_engine.py`, the dry run of the one BNB Chain line the research kept
(`research/session_oct12/bnb/REPORT_BNB.md`: the PancakeSwap V2 launcher 0xc9b7cc61; $15 at L+50, sold at L+260, the 15-BNB pools
skipped). It reads the chain through BNB's public endpoints and logs what the rule would have done. It has no wallet, no key and no code
that signs or sends. Its own service (`flip-bnb`), settings (`/etc/flip/bnb.env`) and log (`/var/log/flip/bnb.jsonl`); flip-engine and its
files are not touched, and it runs below flip-engine's CPU priority (Nice 10 against -5, at most half a core and 400 MB). The unit
gives it a read-only file system except `/var/log/flip`, shows it nothing of `/etc/flip` but its own `bnb.env` and `bnb.key` (an empty
read-only tmpfs there: flip-engine's `engine.env`, which holds that wallet's key, and any copy of it such as `engine.env.bak` are not
visible, whatever renames them), keeps no capability but reading files (so flip-engine's `/proc/<pid>/environ`, where its key also is,
is refused to it), dumps no core, and restarts it 5 s after an exit; at its start it waits up to 5 minutes for the RPC (a network or DNS
failure at boot) before it exits. That is a mask on what the service's own code sees, not a wall against hostile code inside it (it still
runs as root; its own user is open: HANDOFF 16.23). Release bnb-0.2 adds a live path, off unless `BNB_LIVE=1`: section 4k.

Install (once). The code first; the first line prints the two paths and `82` (the tests, the count 4k step 1 expects too; `20` before
release bnb-0.2), else stop. If it also prints
`flip_engine.py CHANGED`, the pull brought changes to the live engine as well, which flip-engine would pick up at its next restart:
deploy those per their own section first (or ask), then come back here:

    cd ~/v2pons && OLD=$(git rev-parse HEAD) && git pull -q --ff-only && { git diff --quiet $OLD HEAD -- src/flip_engine.py || echo 'flip_engine.py CHANGED: deploy it per its own section first'; } && ls src/bnb_engine.py deploy/flip-bnb.service && /opt/flip-venv/bin/python3 tests/test_bnb_engine.py | grep -c '^ok'
    sudo mkdir -p /var/log/flip
    sudo test -f /etc/flip/bnb.env || printf '%s\n' '# the BNB dry run (src/bnb_engine.py); no key belongs in this file' BNB_LOG_PATH=/var/log/flip/bnb.jsonl BNB_WS_URL=wss://bsc-rpc.publicnode.com BNB_RPC_URL=https://bsc-rpc.publicnode.com BNB_STAKE_USD=15 BNB_BUY_AT=50 BNB_SELL_AT=260 BNB_SKIP_POOL_BNB=15 BNB_USD=750 | sudo tee /etc/flip/bnb.env >/dev/null; sudo chmod 600 /etc/flip/bnb.env
    echo '/var/log/flip/bnb.jsonl { daily rotate 30 missingok notifempty compress delaycompress copytruncate }' | sudo tee /etc/logrotate.d/flip-bnb >/dev/null
    sudo cp ~/v2pons/deploy/flip-bnb.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now flip-bnb
    sleep 90 && systemctl is-active flip-bnb && sudo python3 ~/v2pons/deploy/bnb_results.py | head -6

The last line prints `active`, then the screen's head: `service RUNNING`, the rule, and a `reader:` line with a block number, `2 blocks
behind the head` or so and `heads by ws` (`poll`: publicnode's websocket refused or sent no heads, and the reader polls `eth_blockNumber`
instead: it still works). The unit's paths are `/home/ubuntu/v2pons`; if the clone is elsewhere, edit `ExecStart` and `WorkingDirectory` in
`/etc/systemd/system/flip-bnb.service` before the `enable`.

The settings (`/etc/flip/bnb.env`; `sudo systemctl restart flip-bnb` after a change): `BNB_STAKE_USD` (15), `BNB_BUY_AT` (50: the buy at the
start of block L+50, priced on the reserves after L+49), `BNB_SELL_AT` (260), `BNB_SKIP_POOL_BNB` (15; a comma list), `BNB_USD` (750: used
only until the USDT/WBNB pair is read, at the start and every 133 blocks), `BNB_WS_URL` / `BNB_RPC_URL` (publicnode; a provider's URL with
its key in it, e.g. nodereal, may go here: only the host is ever logged and the file is mode 600). Others, with their defaults:
`BNB_POOL_SIZES` (1,2.5,10,15,25: a size outside it is an alarm and not traded), `BNB_GAS_UNITS` (370000) and `BNB_GAS_GWEI` (0.1) for the
net result, `BNB_DUMP_SHARE` (0.5), `BNB_WATCH_TO` (8000 blocks a pool is watched for its dump), `BNB_LAG_BLOCKS` (2),
`BNB_LAUNCHER`, `BNB_SELECTOR`, `BNB_CALLDATA_LEN` (196).

Every day (the last 24 hours; a number for more: `bnb_results.py 72`):

    sudo python3 ~/v2pons/deploy/bnb_results.py

It shows the launches per pool size (about 177 a day, half of them 15 BNB and skipped), the would-have-traded count and the dry results
per size and in all (mean, median, share up, pulled before the sell, the crowd's buys), the creator's dumps per size, the gate, the last 8
launches with their decision, and the alarms. What the research expects: mean +23.6%, median +11.1% without the 15-BNB pools (1 BNB about
+100%, 10 about +35%, 25 and 2.5 about +8%); dumps from +997 (1 BNB), +2,028 (10), ~+4,000 (2.5 and 15), ~+6,800 (25). The gate's lines
(`a dump before +997`, `no crowd buy in +60..+260`, the median of the first 10) would each halt the line once it trades: any of them
tripped is a reason to stop and look, not to go live. The median is over the first 10 trades since the engine's last start, read from
all the logs kept. A trade with a missed log (`breaks`) or a gap (the reader jumped past its sale, `gaps`; `clean: false` in its line)
is left out of every number and of the gate, and the screen prints how many were left out. The raw lines:
`sudo grep '"trade_done"' /var/log/flip/bnb.jsonl | tail -3`.

A restart (`sudo systemctl restart flip-bnb`, e.g. after a `git pull`) loses the pools in flight: those open then never get a `trade_done`.
Stop it: `sudo systemctl disable --now flip-bnb` (the log stays). Remove it: that, then `sudo rm /etc/systemd/system/flip-bnb.service
/etc/logrotate.d/flip-bnb && sudo systemctl daemon-reload`.

## 4j. A V3 family live (Oct 12, HANDOFF 16.22)

With `RELAY_V3` set to the V3 relay's address (`contracts/FlipRelayV3.sol`), the engine checks the relay at start and a V3 family (v3crowd or
p356) whose object says `"dry_run":false` trades live through it. The flow is the v4 one: the buy at the reserved nonce, the presigned sell at
the next, the same wallet, gas price rule and send paths (`SELL_ALT_URL` included). Each family keeps its own entry and exit:

- v3crowd: it buys in the launch block. It sells 18 blocks after the crowd's first buy behind ours, at the latest when the feed shows launch + 78.
- p356: it buys at launch + 60. It sells at launch + 260, or at once on the pull.

Every live V3 stake is at most `V3_STAKE_CAP_ETH` (0.004 ETH, about $10), whatever the family's `stake_eth`. Nothing changes while
`RELAY_V3` is empty.

What this can trade today:

- **p356 arms nothing.** Its 356-byte launches stopped on Oct 11 at 19:56 UTC (`research/session_oct12/p356/REPORT_P356B.md`).
- **v3crowd stays dry** while the sell check is on (below).
- **The first live V3 line** will be decided by its own gate.

**The live V3 day.** The live V3 trades keep their own day: `v3_today`, `v3_pnl_today_usd`, and their own stop, `V3_DAILY_STOP_USD`
(10; 1 to 100, else 10 with an alarm). Front's own stop (`FRONT_DAILY_STOP_USD`) still holds them too. A V3 loss no longer counts in
front's day, so it never stops the v4 lines. A restart reads the day back from the log.

**One wallet, one nonce stream, one slot.** A live V3 position holds the slot from its buy to both receipts, because its presigned sell
holds nonce n + 1. The v2.433 launches in that time are skipped ("position open"). That is about 7% of v2.433 launches per V3 trade's
~24 s hold, or about 0.4% a day at 16 V3 trades a day. Its pull check after that holds only the next V3 fire, never a v2.433 one. The
full fix is for later: a second wallet owning a second V3 relay (a relay deploy costs about 0.00005 ETH), with its own nonce stream.

Three rules come from the relay as built:

- **Fixed gas.** Both transactions are signed with a fixed gas limit, `V3_GAS` (500,000), never estimated; unused gas is not charged.
  Measured on the final relay:
  - buys of 0.002-0.004 ETH 235k-286k;
  - one initialized tick crossed 333k;
  - 0.05 ETH up to 364k;
  - about 48k for each further tick;
  - sells 167k-181k.

  On a pulled pool the swap walks to the price limit (about 31 million gas) and the buy runs out of gas: the cost is that gas, nothing
  more.
- **Strict deadlines.** The relay refuses a block later than the deadline, and 0 is the past. The buy carries the fire's time +
  `BUY_DEADLINE_S` (2 h if that is 0); the presigned sell carries the fire's time + 2 h.
- **The sell check.** Before a live buy, the pool's buy and sell are simulated through the relay by `eth_call`, nothing sent: some
  tokens refuse any outsider's transfer into the pool, so the relay could buy and never sell.
  - **When it runs:** when the pool is armed, which leaves p356 about 6 s before its buy at + 60.
  - **Refused:** a simulated sell that reverts, or less than 0.99 x the stake less the two fees back (0.9898 x at fee 100, 0.9703 x at
    fee 10000; the eight live pools measured gave 0.99980 and 0.98010-0.98013). The pool is never bought (skip "v3: the token cannot
    be sold").
  - **No verdict:** an RPC failure, or the relay's `NoPool` from a node behind the feed, is its own skip ("v3: the sell check could not
    run"). The check is asked again each block, after that block's fire, until launch + buy_at + fire_max (+ 70 for p356).
  - **Who is checked:** a launch-rule family (p356) is always checked when live. `V3_SELL_CHECK` (1) only decides for a crowd family:
    v3crowd buys in its launch block, before its pool exists, so it cannot be checked. With 1 it trades dry (an alarm at start says so);
    with 0 it trades unchecked.

Before: the relay is deployed with WALLET as its owner, and it holds at least 0.004 ETH (its own steps; the engine only reads it).

**1. The code and the setting.** The first line prints `code`, else stop. `deploy/relay_v3_deploy.py --write-env` writes `RELAY_V3`
and `RELAY_V3_CODEHASH` itself (docs/RELAY_V3.md). By hand, put the relay's address in place of `0x...`, and set `RELAY_V3_CODEHASH` to the
line the deployment printed (`set_kv RELAY_V3_CODEHASH 0x...`). With `RELAY_V3_CODEHASH` set, the engine also requires the relay's code
to have that keccak (any case, 0x optional; the value is never logged):

    cd ~/v2pons && git pull -q --ff-only && grep -q '^def relay_v3_check' src/flip_engine.py && echo code
    set_kv() { sudo grep -q "^$1=" /etc/flip/engine.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/engine.env || echo "$1=$2" | sudo tee -a /etc/flip/engine.env >/dev/null; }
    sudo sed -i -e '$a\' /etc/flip/engine.env && set_kv RELAY_V3 0x...

**2. One family live.** The two words after `-` are the family and the mode. The snippet edits only that family's object in
`FRONT_FAMILIES`, keeps the old file as `/etc/flip/engine.env.bak`, and restarts only after the edit succeeded:

    cd ~/v2pons && sudo python3 - v3crowd live <<'PY' && sudo systemctl restart flip-engine && sleep 8 && echo restarted
    import json, os, re, shutil, sys
    P = "/etc/flip/engine.env"; NAME, MODE = sys.argv[1], sys.argv[2]
    assert MODE in ("live", "dry"), "the mode is live or dry: nothing changed"
    lines = open(P).read().splitlines()
    at = [k for k, l in enumerate(lines) if l.startswith("FRONT_FAMILIES=")]
    assert len(at) == 1, "FRONT_FAMILIES must be set exactly once in " + P
    relay = [l.split("=", 1)[1].split(" #", 1)[0].strip().strip("'\"") for l in lines if l.startswith("RELAY_V3=")]
    assert MODE == "dry" or (relay and re.fullmatch("0x[0-9a-fA-F]{40}", relay[-1])), "no RELAY_V3 address in " + P + ": nothing changed"
    v = lines[at[0]][len("FRONT_FAMILIES="):].strip()
    if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"":
        v = v[1:-1]
    fams = json.loads(v)
    mine = [f for f in fams if isinstance(f, dict) and f.get("name") == NAME] if isinstance(fams, list) else []
    assert len(mine) == 1 and mine[0].get("dex") == "v3", NAME + " is not one V3 family of FRONT_FAMILIES: nothing changed"
    assert mine[0].get("dry_run", True) != (MODE == "dry"), NAME + " is already " + MODE + ": nothing changed"
    mine[0]["dry_run"] = MODE == "dry"
    shutil.copy2(P, P + ".bak")
    lines[at[0]] = "FRONT_FAMILIES='" + json.dumps(fams, separators=(",", ":")) + "'"
    tmp = P + ".tmp"; open(tmp, "w").write("\n".join(lines) + "\n"); shutil.copymode(P, tmp); os.replace(tmp, P)
    print("FRONT_FAMILIES:", [(f.get("name"), f.get("dex", "v4"), f.get("dry_run")) for f in fams])
    PY

It refuses, and changes nothing (no restart), in these cases:

- the family is not one V3 family of the list;
- it is already in that mode;
- (for `live`) the env file has no `RELAY_V3=` address.

**3. The check.** The start line, then the last alarms:

    sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"start"' | tail -1 | python3 -c 'import sys, json; s = json.loads(sys.stdin.read()); print("relay_v3:", s.get("relay_v3"), "verified:", s.get("relay_v3_live"), "codehash:", s.get("relay_v3_codehash"), "checked:", s.get("relay_v3_codehash_set"), "owner:", s.get("relay_v3_owner"), "eth:", s.get("relay_v3_eth"), "cap:", s.get("v3_stake_cap_eth"), "error:", s.get("front_family_error")); [print(f["name"], f.get("dex", "v4"), "dry_run", f["dry_run"], "live", f.get("live"), "stake", f.get("live_stake_eth", f.get("stake_eth"))) for f in s["front_families"]]'
    sudo python3 ~/v2pons/deploy/englog.py 1 | grep '"ev":"alarm"' | tail -3 | cut -c1-300

It must print:

- the relay's address, `verified: True`, its code's keccak with `checked: True` (`RELAY_V3_CODEHASH` set), the wallet as `owner`, its
  balance, `cap: 0.004` and `error: None`;
- the family with `dry_run False live True stake 0.004` (v3crowd shows `live False` while `V3_SELL_CHECK` is 1, with an alarm);
- every other family as before (c1 `dry_run False`, the dry ones `dry_run True`).

`verified: False` means an alarm says why; every V3 family then trades dry and the rest as before. The reasons: no code at the address,
another owner (or `owner()` reverting), code without the relay's `buy`/`sell`, a keccak other than `RELAY_V3_CODEHASH`, the v4 relay's
address, not an address, or the RPC failed. A mistake in one V3 family's object (a wrong `dry_run`, an unknown key, a bad hash, a stake
over the cap) drops that family alone, with an alarm; the other families are kept. The `flow` line carries `v3_today`,
`v3_pnl_today_usd` and `relay_v3_eth`.
p356's sell check is a `sell_check` line in the log at each arming (`ok`, or `why`). `results.py` shows the
line LIVE with its capped stake. Its money line shows the V3 relay's balance (`?` when that read fails; nothing if `RELAY_V3` is not an
address, read as the engine reads it, or is `RELAY`). Its trades are `trade_done` lines with `"dex":"v3"`, `pool`,
the fills (`buy.eth_in`, `sell.eth_out`), `pnl_usd`, `ret` and the pull fields.

**Off.** The same snippet with `dry` in place of `live` (`sudo python3 - v3crowd dry <<'PY'` ...), then the same check. Remove
`RELAY_V3` (`sudo sed -i '/^RELAY_V3=/d' /etc/flip/engine.env`) only after every V3 family says `"dry_run":true` again. If it is
removed first, a V3 family that still says `false` is forced dry with an alarm at the next start. The list is not dropped and c1 keeps
trading. A stop or restart waits for an open live V3 trade: a p356 hold is about 20 s, then its
settle; the wait is at most `STOP_WAIT_S`, 40 s.

**The cap.** `V3_STAKE_CAP_ETH` (0.004; 0.0005 to 0.012; anything else is 0.004 with a start alarm) raises it: `set_kv V3_STAKE_CAP_ETH
0.0058` and a restart. The family's `stake_eth` still bounds the stake. These are set the same way:

- `V3_GAS` (500000; 200000 to 800000, else 500000 with an alarm);
- `V3_SELL_CHECK` (1; 0 lets a crowd family trade unchecked);
- `V3_DAILY_STOP_USD` (10).

**The probe's halts.**

- **This family alone**, through its own file `/var/log/flip/HALTED.front.<name>` (for example `HALTED.front.v3crowd`). The v4 lines go on.
  - A pull at or before our sell, from the pool's Burn logs read after the trade (an amount above 0 counts). For v3crowd, any liquidity
    removed. For p356, the launch position's Burns reaching half its liquidity.
  - A buy that filled and a sell whose receipt shows it sold none. A V3 family halts alone for that, since the path is the V3 relay's.
  - `FRONT_NONBOT_HALT` live trades in a row that paid under +2%. That is 8 on the box; v3crowd may set its own `nonbot_halt`, but a
    launch-rule family cannot.

  Once the cause is understood: `sudo rm /var/log/flip/HALTED.front.v3crowd && sudo systemctl restart flip-engine`.
- **Front as a whole** (`HALTED.front`): a buy that filled and a sell with no receipt at all. The send path is the one the v4 lines share,
  so front halts as a v4 line would.
- **The day**:
  - `V3_DAILY_STOP_USD` stops the V3 fires for the day.
  - Front's own stop (`FRONT_DAILY_STOP_USD`) stops them too.
  - `FRONT_MAX_PER_DAY` caps the V3 day's count as well.
- **No halt, the fire skipped**: the V3 relay holds less than the stake (read at start and every minute; the skip says `"relay":"v3"`);
  the pool's sell check refused it (`v3: the token cannot be sold`), could not run, or has not finished; the last V3 trade's pull
  check is still running.
- **No halt, no trade**: a buy that took no token (a pulled pool: the relay keeps its ETH) is "not filled" (`buy.filled` false), as a
  reverted buy; its sell reverts with nothing to sell.
- **An alarm, no halt**: the pull check could not be read (check the pool by hand), as on the v4 lines.

## 4k. The BNB line live: the $5 probe (Oct 12, HANDOFF 16.23)

Release bnb-0.2 adds the live path to the BNB engine (`src/bnb_live.py`, loaded only when `/etc/flip/bnb.env` says `BNB_LIVE=1`).
`BNB_LIVE=0` (the default, and what the box runs after a plain `git pull` and restart) keeps the dry run exactly as it was: the same
lines, field for field; only the start line's `release` reads `bnb-0.2`. Live, every 2nd launch of the 1, 10 and 25-BNB pools is bought
with $5 from the line's own wallet straight through the PancakeSwap router and sold at L+260; the other launches of those sizes stay dry
as the control. The 2.5-BNB pools stay dry (`role` dry_size) until `BNB_LIVE_POOL_BNB` lists them (REPORT_BNB section 5: 1, 10 and 25
first, then 2.5). Its own wallet and key file (never the flip engine's), its own halt file (`/var/log/flip/HALTED.bnb`) and positions file
(`/var/log/flip/bnb_positions.json`); flip-engine and its files are not touched.

What one live trade is, in order (each step a line in `/var/log/flip/bnb.jsonl`):

1. At the launch: `live_arm` (`role` live, control, held or dry_size, with why), then `live_check`: the token's code must be one of the
   launcher's two templates (`BNB_TOKEN_CODEHASHES`; a new one is refused, with an alarm), and the round trip of the stake is simulated
   by `eth_call` on the pool as it is (`contracts/BnbRoundTrip.sol` placed by state override; nothing is sent). The pool is refused
   (`role` refused) when the simulated sell reverts, returns under 99% of the stake (a clean round trip returns 99.5%), or a leg would
   need more gas than its limit.
2. At L+50 seen: the buy (`live_send` kind buy: `swapExactETHForTokensSupportingFeeOnTransferTokens`, value the stake, minOut the tokens
   expected on the reserves x 0.95, raised to the same bound on the pool's reserves read just before the send, deadline 60 s), 0.1 gwei,
   200k gas. Not sent when, by the chain's head (read once more just before the send), it would land more than 7 blocks after L+50
   (`BNB_BUY_LATE`), when the pool lost its WBNB since, or when the price moved more than 5% against it (it would revert, and a revert
   halts). A buy not mined by the time the head makes it late is cancelled at its nonce (a 0-value transfer to the wallet), not left to
   land late.
3. After its receipt (`live_receipt`): `approve(router, max)` at the next nonce, 80k gas.
4. At L+260 seen, at once on a dump seen first, or when the chain's head is 20 blocks past L+260 while the reader lags behind it
   (`BNB_SELL_LATE`): the sell of the whole token balance (`swapExactTokensForETHSupportingFeeOnTransferTokens`, minOut the BNB expected
   on the reserves x 0.95), 180k gas. A reverted sell is sent again on the reserves then at 10%, then 20%. A sell (or approve) a node
   holds unmined is signed anew at its nonce every 8 s, 1/8 dearer, 3 times, then once at `BNB_MAX_GWEI` (an alarm).
5. `trade_done` with `live: true`: BNB in, tokens, BNB out, gas, `pnl_bnb`, `pnl_usd`, `pnl_pct`, and `dry_ret` (the dry price of the same
   trade). The pool's own dry `trade_done` line is still written (`live: false`, `role: live`).

The gate halts the line (writes `HALTED.bnb`): a dump before +997 on any pool of the line (traded, control or not traded live; the
15-BNB pools aside), no crowd buy in +60..+260 on a traded pool whose logs were all read (after a restart it is an alarm), any reverted
buy, approve or sell, a negative median over the first 10 live trades, then over any 10 live trades in a row, and 3 live trades in a row
under -50%. A halt stops new buys and still sells what is open. `BNB_DAILY_STOP_USD` ($10) of losses in a UTC day stops new buys
until 00:00 UTC (no file). A restart keeps the open positions (`bnb_positions.json`, written before each send): one past its sell block is
sold at once, one whose last transaction has no receipt waits for it. One live engine at a time: a second one (a manual run beside the
service, even with another positions file) stops at its start (`bnb_positions.json.lock` and a lock on the key file, which
`bnb_wallet.py withdraw`/`sweep` take too).

### 1. The code (on the box)

    cd ~/v2pons && OLD=$(git rev-parse HEAD) && git pull -q --ff-only && { git diff --quiet $OLD HEAD -- src/flip_engine.py || echo 'flip_engine.py CHANGED: deploy it per its own section first'; } && ls src/bnb_live.py deploy/bnb_wallet.py contracts/BnbRoundTrip.json && /opt/flip-venv/bin/python3 tests/test_bnb_engine.py | grep -c '^ok'

It prints the three paths and `82`, else stop (`SKIP the live path's tests` means the python has no eth_account: use the venv's). Then the
unit (its isolation changed: `/etc/flip` is an empty read-only tmpfs inside it with only `bnb.key` and `bnb.env` bound in, its only
capability reads files, no core dumps; and a crash restarts in 5 s, a stop waits up to 30 s) and a restart, still dry:

    sudo cp ~/v2pons/deploy/flip-bnb.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl restart flip-bnb
    sleep 60 && sudo python3 ~/v2pons/deploy/bnb_results.py | head -4
    P=$(systemctl show -p MainPID --value flip-bnb); sudo nsenter -t $P -m ls /etc/flip; sudo grep CapBnd /proc/$P/status; unset P

The screen says `BNB DRY RUN` and `release bnb-0.2`. The third line prints names and a mask only, nothing secret: `/etc/flip` as the
engine sees it must list `bnb.env` alone (and `bnb.key` once step 2 made it and the service restarted), never `engine.env`, and `CapBnd`
must read `0000000000000004` (CAP_DAC_READ_SEARCH alone). If not, the unit was not copied: stop and look.

### 2. The wallet (once)

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/bnb_wallet.py

It writes a new key to `/etc/flip/bnb.key` (mode 600; it refuses to replace a file that exists) and prints two lines: `new BNB wallet:
0x...` and `add this line to /etc/flip/bnb.env: BNB_WALLET=0x...`. The key is never printed, and nothing here needs it on a screen: the
BNB comes back with `bnb_wallet.py withdraw` (step 6), signed on the box. A copy that prints nothing (on the same box: it guards against a
deleted file, not a lost box, which is enough for a $20 wallet):

    sudo install -m 600 /etc/flip/bnb.key /root/bnb.key.bak

Do not display the key file: a terminal's output ends up pasted into chats and tickets. This is not the flip engine's wallet: send nothing
from one to the other.

### 3. Fund it with about $20 of BNB

From an exchange: withdraw BNB to the address printed, network **BNB Smart Chain (BEP20)** (not "BNB Beacon Chain", not opBNB). From
another chain: a bridge to BNB Smart Chain, native BNB. $20 covers the two $5 positions that can be open at once (`BNB_MAX_OPEN`), the
day's stop ($10) and the gas (a round trip is about 300k gas, $0.02 at 0.1 gwei). Check it arrived (the address in the second line):

    curl -s -X POST -H 'Content-Type: application/json' --data '{"jsonrpc":"2.0","id":1,"method":"eth_getBalance","params":["0xYOURADDRESS","latest"]}' https://bsc-rpc.publicnode.com | python3 -c 'import sys, json; print(int(json.load(sys.stdin)["result"], 16) / 1e18, "BNB")'

### 4. Live

`BNB_STAKE_USD=15` is in the env file from 4i (the dry run's stake): it must go to 5 for the probe (live, the engine refuses to start with
more than $10). The wallet line, the stake and the switch, with this section's own helper `set_bnb`, which writes `/etc/flip/bnb.env` and
nothing else (the `set_kv` of the other sections writes flip-engine's env file; never use it here); replace `0xYOURADDRESS` with the
printed address:

    set_bnb() { sudo grep -q "^$1=" /etc/flip/bnb.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/bnb.env || echo "$1=$2" | sudo tee -a /etc/flip/bnb.env >/dev/null; }
    set_bnb BNB_WALLET 0xYOURADDRESS && set_bnb BNB_STAKE_USD 5 && set_bnb BNB_GATE_DUMP_BEFORE 700 && set_bnb BNB_LIVE 1 && sudo grep -E '^BNB_(WALLET|STAKE_USD|GATE_DUMP_BEFORE|LIVE)=' /etc/flip/bnb.env
    sudo systemctl restart flip-bnb && sleep 20 && sudo grep '"ev":"start"' /var/log/flip/bnb.jsonl | tail -1 | python3 -c 'import sys, json; s = json.loads(sys.stdin.read()); print({k: s.get(k) for k in ("release", "dry_run", "live", "wallet", "stake_usd", "balance_bnb", "nonce", "live_off", "halted", "resumed", "send", "live_pool_bnb")})'

`BNB_GATE_DUMP_BEFORE 700` (Oct 14): the dry run saw a 1-BNB pool drained at +996, one block under the gate's +997 (REPORT_BNB's
earliest), which would halt the line for a schedule edge, not a change that reaches our sale at L+260; at 700 a drift toward the sale
still halts it 440 blocks (about 3 minutes) ahead. The last line must show `dry_run: False`, `live: True`, the wallet, `stake_usd: 5.0`, the balance funded, `live_off: None`,
`halted: None`, `live_pool_bnb: [1.0, 10.0, 25.0]`. `live_off` set means the start's self-test of the pre-buy check failed (the RPC took
no `eth_call` state override): the run stays dry and every live slot is `held`; with publicnode it passes. If the service is not
`active` (`systemctl is-active flip-bnb`), `journalctl -u flip-bnb -n 20` says why: a missing `BNB_WALLET`, a stake over $10, a key file
open to other users or not owned by root, a key for another address, a setting out of its bounds, a halt or positions file that is not
the line's own, another live engine holding the lock.

### 5. The checks

    sudo python3 ~/v2pons/deploy/bnb_results.py

The screen says `BNB LIVE PROBE` and adds, under the gate:

- `LIVE (the receipts, after gas)`: count, mean, median, share up, $; `LIVE's pools at the dry price`: the same trades priced by the
  dry replay; `CONTROL (the other launches, dry)`: the alternate launches. The research expects about +23.6% mean / +11.1% median at
  the dry price; the live line pays the gas and lands a few blocks after L+50 and L+260 (the `live gross minus its dry price's gross`
  line).
- `live slots not traded`: held (halted, the daily stop, two open, the wallet short of funds, a buy that would land more than 7 blocks
  after L+50, a pool drained or a price moved before the buy), refused (the pre-buy check, a new token template among them), unsent (the
  node refused the transaction, it was never mined, or it was cancelled: still pending past its deadline, not mined once late, or its
  nonce filled under a later one of ours); dry_size (a 2.5-BNB pool) is no slot.
- `HALTED: <reason>` or `halt: none`; `open live positions` with their state, today's $ against the stop, the gate's median count; the
  wallet's balance (read from the RPC; the key file is never opened).

The first live trades, raw: `sudo grep -E '"ev":"(live_send|live_receipt|live_check)"' /var/log/flip/bnb.jsonl | tail -6` and
`sudo grep '"live":true' /var/log/flip/bnb.jsonl | tail -3`. Every transaction is on `https://bscscan.com/address/0xYOURADDRESS`.

`sudo bash ~/v2pons/deploy/health.sh` now ends with the BNB line's trouble only (`bnb_results.py --alerts`; nothing when all is
well): `BNB HALTED` (from `HALTED.bnb`, or from the positions file when that file could not be written or was removed while the engine
still holds the halt), `BNB NOT READING` (no flow line for 3 minutes while flip-bnb is active: the reader hangs; sales still go by the
chain's head), `BNB STUCK` (a position whose sale reverted 3 times, or whose token balance read 0 six times: the tokens may still be in
the wallet; a restart tries to sell again; look at the wallet on bscscan), `BNB SALE OVERDUE` (100 blocks past L+260 by the clock, not by
the reader's last head), `BNB SELL PENDING` (over a minute) and the last alarm. Any of the first five: look now.

The alarm `the buy|sell|approve|cancel 0x... has no receipt on <host> and <host> did not answer (...): nothing is dropped or settled
until it does`, again and again (every 5 minutes for the same transaction): the second read endpoint (`BNB_READ_ALT_URL`, by default
bsc-dataseed, which rate-limits) cannot answer, and a transaction `BNB_RPC_URL` does not show stays unsettled until it does (a buy whose
tokens `BNB_RPC_URL` shows, its count showing the buy's nonce mined, is still kept and sold). Point it at another https endpoint that
serves `eth_getTransactionByHash`, `eth_getBlockReceipts` (or `eth_getTransactionReceipt`), `eth_getTransactionCount` and `eth_call`
(another public one, or a provider's URL with its key in it: only its host is logged; one with `&`, `|` or `\` in it: edit
`/etc/flip/bnb.env` by hand), or set it to 0 (`BNB_RPC_URL`'s word alone), then restart (a restart keeps the open positions); one of the
two lines, each whole (it defines step 4's `set_bnb` itself, so it works in a new SSH session too). When the second host named is
`BNB_RPC_URL`'s own (the same as the first), a read of `BNB_RPC_URL`'s own failed (its count, a balance, an allowance or its pool: each
endpoint is read alone, never one for the other): a rate limit passes by itself; for more than a few minutes it is `BNB_RPC_URL`'s
trouble, not the second endpoint's, and these two lines do not help (the third one does):

    set_bnb() { sudo grep -q "^$1=" /etc/flip/bnb.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/bnb.env || echo "$1=$2" | sudo tee -a /etc/flip/bnb.env >/dev/null; }; set_bnb BNB_READ_ALT_URL https://OTHER_ENDPOINT && sudo systemctl restart flip-bnb
    set_bnb() { sudo grep -q "^$1=" /etc/flip/bnb.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/bnb.env || echo "$1=$2" | sudo tee -a /etc/flip/bnb.env >/dev/null; }; set_bnb BNB_READ_ALT_URL 0 && sudo systemctl restart flip-bnb

When `BNB_RPC_URL`'s own reads keep failing for more than a few minutes while a sale is open, do not wait: a sell or approve that no
pool holds any more is held until `BNB_RPC_URL` answers its own count, and past the creator's drain (L+997, about 5 minutes after the
sale was due at L+260) the tokens can no longer be sold, so the stake can be lost. Point `BNB_RPC_URL` at another https endpoint that
serves the same calls and restart (a restart keeps the open positions), in one whole line:

    set_bnb() { sudo grep -q "^$1=" /etc/flip/bnb.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/bnb.env || echo "$1=$2" | sudo tee -a /etc/flip/bnb.env >/dev/null; }; set_bnb BNB_RPC_URL https://OTHER_ENDPOINT && sudo systemctl restart flip-bnb

The alarm `the buy|sell|... 0x...: a node answered 'nonce too low' at it, but no endpoint counts its nonce N mined ... held (nothing
dropped, sent again or settled) until one does` (or `... the wallet holds the buy's tokens, but ...`), or `the sell has been pending N s:
a node answered 'nonce too low' at its nonce, ...`: the chain has that nonce mined while both read endpoints are behind it. The
transaction waits, the sale behind it too, until one of them shows its receipt or counts its nonce (a 'nonce too low' is never taken as
proof on its own). For more than a few minutes: look at the wallet on bscscan, and point `BNB_READ_ALT_URL` at an endpoint that is up
to date (the first line above).

The alarm `the sell|approve|cancel 0x... is still pending at its nonce N after 3 replacements (X gwei): signed anew once more at
BNB_MAX_GWEI 1 gwei`, then `the sell has been pending N s` every 5 minutes (`BNB SELL PENDING` in `--alerts`), or `the ... 0x... is
pending at X gwei and cannot be replaced under BNB_MAX_GWEI Y (a replacement must be 1/10 dearer): raise it (up to 5) and restart`: a
node holds the transaction unmined at the most the line may pay (the network asks more, or the pools keep it out). A higher
`BNB_MAX_GWEI` and a restart sign it anew once more at the new cap (a restart keeps the open positions; then only the alarms again, and
the next raise once more). Raise it more than a tenth above the price in the alarm, else no node takes it (the same alarm, nothing
sent); 2 here, up to 5, in one whole line:

    set_bnb() { sudo grep -q "^$1=" /etc/flip/bnb.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/bnb.env || echo "$1=$2" | sudo tee -a /etc/flip/bnb.env >/dev/null; }; set_bnb BNB_MAX_GWEI 2 && sudo systemctl restart flip-bnb

A replacement or cancel refused for another reason (`the sell's replacement at nonce N was not taken (rejected: insufficient funds
...)`, or `nonce: replacement transaction underpriced`) is tried again 8 s later (`BNB_REPLACE_S`) and counts among the 3 and the one
at the cap; for funds, top the wallet up, and once the cap alarm above has come, also raise `BNB_MAX_GWEI` (the line above: a top-up
alone sends nothing more at that nonce). Only a 'nonce too low' stops the signing at a nonce for good.

A halt, once understood (its reason is in the file and in the screen):

    sudo cat /var/log/flip/HALTED.bnb && sudo rm /var/log/flip/HALTED.bnb && sudo systemctl restart flip-bnb

### 6. Stop

New buys stop, what is open is still sold (the normal stop; the dry run goes on; the engine sees the file within a second, no restart):

    echo "owner stop" | sudo tee /var/log/flip/HALTED.bnb >/dev/null

When the screen shows `open live positions: 0`, back to a plain dry run (one self-contained line: it writes `/etc/flip/bnb.env` only and
shows the result):

    sudo sed -i 's|^BNB_LIVE=.*|BNB_LIVE=0|' /etc/flip/bnb.env && sudo grep '^BNB_LIVE=' /etc/flip/bnb.env && sudo systemctl restart flip-bnb

(then `sudo rm /var/log/flip/HALTED.bnb` if you like; it is only read live). `BNB_LIVE=0` with a position still open is an alarm at the
start: nothing sells it until live again. In a hurry, `sudo systemctl stop flip-bnb` stops everything: it sends nothing new, lets the
step in flight finish (up to 8 s), and exits; tokens bought stay in the wallet and in `bnb_positions.json`, and the next live start sells
those past their sell block at once.

The BNB back, once the line is dry again with no open position (to an account of yours on BNB Smart Chain, e.g. an exchange's BEP20
deposit address; it shows the amount, asks you to type the address a second time, signs on the box and prints the transaction's hash):

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/bnb_wallet.py withdraw 0xYOUR_OWN_ADDRESS

It refuses while flip-bnb runs live or `bnb_positions.json` holds a position, and a destination that is a contract. A token left in the
wallet that no position holds (a position you moved away, say) is sold back to BNB with `bnb_wallet.py sweep 0xTOKEN` (an approve when
needed, the sale simulated first, a typed yes; a third argument such as 0.3 widens its 10% slippage).

The settings (`/etc/flip/bnb.env`; restart after a change), with their defaults and, live, their bounds (a value out of them stops the
start): `BNB_LIVE` (0), `BNB_WALLET`, `BNB_KEY_FILE` (/etc/flip/bnb.key), `BNB_STAKE_USD` (5 when live; over 10 stops a live start),
`BNB_LIVE_POOL_BNB` (1,10,25: the sizes traded live; add 2.5 later), `BNB_PROBE_EVERY` (2), `BNB_MAX_OPEN` (2; 1..4),
`BNB_DAILY_STOP_USD` (10; 0.1..50), `BNB_SLIP` (0.05; 0.001..0.15), `BNB_GAS_BUY` / `BNB_GAS_APPROVE` / `BNB_GAS_SELL` (200000 / 80000 /
180000), `BNB_MIN_GWEI` (0.1), `BNB_MAX_GWEI` (1; up to 5), `BNB_DEADLINE_S` (60), `BNB_CHECK_MIN` (0.99; 0.8..1),
`BNB_TOKEN_CODEHASHES` (the keccak of the launcher's two token templates, comma-separated), `BNB_MAX_STAKE_BNB` (0.015, about $11: a buy
above it is never sent; 0.0001..0.1), `BNB_SELL_TRIES` (3), `BNB_RECEIPT_WAIT_S` (20: a transaction no node shows is dropped after twice
this and 15 s past its deadline, a late buy's cancel 15 s past the buy's, unless a count shows its nonce mined, when the chain's state at
that endpoint decides, or a node answered 'nonce too low' at it, when it is held until a receipt or a count shows it), `BNB_REBROADCAST_S` (5: with no receipt, a copy to every endpoint this
often, while its deadline is 10 s away or more), `BNB_REPLACE_S` (8: an approve or sell a node holds unmined this long, `BNB_RPC_URL`'s or only
`BNB_READ_ALT_URL`'s, is signed anew at its nonce, 1/8 dearer, 3 times, then once at `BNB_MAX_GWEI` with an alarm, and once more
after a restart with `BNB_MAX_GWEI` raised; one refused for any reason but 'nonce too low' is tried again after this long and counts
among them; a buy still pending past its deadline is replaced by a 0-value transfer to the wallet),
`BNB_BUY_LATE` (7 blocks after L+50, by the head read just before the send; a buy not mined by then is cancelled; `BNB_LAG_BLOCKS` must
stay below it, else the live start stops), `BNB_SELL_LATE` (20
blocks after L+260, by the head, while the reader lags), `BNB_SEND_URL` (BNB_RPC_URL), `BNB_SEND_ALT_URL`
(https://bsc-dataseed.bnbchain.org; 0 for none; every send goes to both at once), `BNB_READ_ALT_URL` (BNB_SEND_ALT_URL: a read
BNB_RPC_URL cannot answer is asked there once, and nothing is dropped or settled for want of a receipt, a nonce or a token balance until
it shows the same; a transaction BNB_RPC_URL holds pending for 40 s, or that a node answered 'nonce too low' for, is looked for there
too; 0 for none: BNB_RPC_URL's word alone, and a 'nonce too low' then waits for BNB_RPC_URL's receipt or count; the 'did not answer'
alarm: step 5), `BNB_HALT_FILE`, `BNB_POSITIONS_FILE` (beside the log; live, the halt file must be named `HALTED.bnb` or start with `bnb`, the
positions file and the log must start with `bnb`, so that no typo can name flip-engine's `HALTED` or `engine.jsonl`).

Round 2 of the review (HANDOFF 16.23 has the list): a dump before +997 on any pool of the line halts; the crowd rule only on a pool whose
logs were all read; every send to both endpoints, copies every 5 s, a pending approve/sell replaced at its nonce, an expired pending buy
cancelled; receipts acted on once final; a second read endpoint; the head read by the worker itself (and extrapolated when nothing
answers); a balance of 0 at the sale read 6 times before the position is called stuck (never settled at -100%); the owner's halt file
read live; a stop lets the step in flight finish; `health.sh` shows the BNB trouble. Not done: the unit's own user (`User=`,
`LoadCredential=`) and a count of the crowd's reverted buys (HANDOFF 16.23, Open).

Round 3 (HANDOFF 16.23 has the list): nothing is dropped or settled on one backend's word (`BNB_READ_ALT_URL` is asked for the receipt,
the nonce and the token balance first); a buy dropped as never mined while a later nonce of ours is out has its nonce filled; the buy's
last lateness check reads the head itself, and a buy not mined once late is cancelled; a hard kill around the `trade_done` line never
settles a trade twice; `--alerts` also shows a hung reader, a sale overdue by the clock and a halt held only in the positions file; the
docs' test counts and the unit's 5 s restart are checked by the tests (68).

Round 4 (HANDOFF 16.23 has the list): after a late buy's cancel, nothing is dropped before the buy's own deadline + 15 s (the cancel has
none, and the buy can land until then); a `BNB_RPC_URL` that holds our mined transaction as pending, never showing a receipt, no longer
leaves it unsold (`BNB_READ_ALT_URL` is asked after 40 s, or at once after a 'nonce too low'); a transaction only `BNB_READ_ALT_URL`
holds is replaced and alarmed like one `BNB_RPC_URL` holds; a node answering the same block again no longer counts as a fresh head (the
sale by the head fires on a node stalled but answering); while `BNB_READ_ALT_URL` cannot answer, a buy whose tokens `BNB_RPC_URL` shows is
still kept and sold (step 5 says what to do about that alarm); a transaction still held after 3 replacements is signed anew once at
`BNB_MAX_GWEI`. The earlier live tests run again with `BNB_READ_ALT_URL` on, as production runs (75 tests).

Round 5 (HANDOFF 16.23 has the list): one rule, written at `Live.outcome()` in `src/bnb_live.py`, decides what a transaction with no
receipt did: a receipt at either read endpoint in a block final there, or the chain's state at an endpoint whose count shows its nonce
mined. A 'nonce too low', or a replacement or late cancel refused, only stops the signing at that nonce and asks both endpoints at once;
anything else is held with alarms (a stalled `BNB_RPC_URL` holding our mined sell, with `BNB_READ_ALT_URL` 0, had the sell sent again
26 to 32 times and the line halted; it now waits for the receipt). Step 5's two lines define `set_bnb` themselves (78 tests).

Round 6 (HANDOFF 16.23 has the list): only a 'nonce too low' stops the signing at a nonce; a replacement or cancel refused for another
reason is tried again after `BNB_REPLACE_S` and counts (round 5 stopped it for good: a sale left pending for hours); what decides a
transaction with no receipt reads each endpoint alone (a failed read of `BNB_RPC_URL` was answered by the second endpoint's stale view,
and a mined sell was sold again); a transaction held at `BNB_MAX_GWEI` is signed anew once more after a restart with it raised (step 5;
before, nothing was ever sent again) (82 tests).

## 4l. The Base line (Oct 14, HANDOFF 16.24)

The 2.433 operator (the Robinhood front line of HANDOFF 3.2, about +14% a trade) moved to Base on Oct 14 (REPORT_BASE2433.md and its 11:30
UTC update in `research/session_oct14/base2433/`): five launches 09:32-10:35 UTC, two 0.133 ETH tests and three real pools of 2.133 ETH,
each with the same fixed sequence: the launch at L, the liquidity at L+3, the bot's first buy at L+8 (0.15-0.20 ETH, in all three real
pools), more buys every block or two, the pull about 4 minutes later (+126, +128). Release base-0.1 is the front on Base, `src/base_engine.py`
(its design, every setting and log line: `docs/BASE.md`): it arms on the launch, fires on the liquidity add (seen pending on the Flashblocks
stream, so our buy lands at about L+4), buys through our own FlipRelay (`contracts/FlipRelay.sol`, unchanged; on Base its PoolKey carries
the operator's hook), and sells into the bot's first buy (seen pending, aiming at the same block), or on the first paying buy behind ours, or
at our buy + 6 blocks. The exit test passed: our relay's buy and sale go through these pools at every block from +3 to +29 at -1.00% (the
two 0.5% fees; the hook takes nothing), and a sale at +8 after a buy at +4 returned +13.1% (09:42 pool) and +18.1% (10:30 pool). **No
outsider has ever traded in these pools, so the operator's reaction to one is unknown**: the first live trade is that test (step 6).

Its own service (`flip-base`), settings (`/etc/flip/base.env`), key (`/etc/flip/base.key`), log (`/var/log/flip/base.jsonl`), halt file
(`/var/log/flip/HALTED.base`) and positions file (`/var/log/flip/base_positions.json`). flip-engine and flip-bnb (stopped for good, 4k) and
their files are not touched. The unit is flip-bnb's hardened unit with Base's names (an empty read-only `/etc/flip` with only `base.env` and
`base.key` bound in, no capability but reading files, no core dumps, Nice 10, half a core, 400 MB).

**The rule for every step: run the lines one at a time, exactly as they are; compare with the expected output; if any fails or prints
something else, stop and paste it.** `0xYOURADDRESS` below is the address step 3 prints; `0xRELAY` the one step 4 prints.

### 1. The code (on the box)

    cd ~/v2pons && OLD=$(git rev-parse HEAD) && git pull -q --ff-only && { git diff --quiet $OLD HEAD -- src/flip_engine.py || echo 'flip_engine.py CHANGED: deploy it per its own section first'; } && ls src/base_engine.py deploy/base_setup.sh deploy/flip-base.service deploy/base_wallet.py deploy/base_relay_deploy.py

It prints the five paths. `flip_engine.py CHANGED`: stop and paste. (The tests come after step 2: they need `brotli`, which step 2 installs.)

### 2. Install and the dry run

    cd ~/v2pons && sudo bash deploy/base_setup.sh

It installs what the engine needs into `/opt/flip-venv` (websockets, brotli for the Flashblocks stream, eth-account, rlp, py-solc-x), writes
`/etc/flip/base.env` from its template (every setting of `docs/BASE.md` section 5 with its default and a comment above it; mode 600; no
key), the logrotate rule and the unit, and starts the engine as a dry run. The end of its output:

    wrote /etc/flip/base.env (BASE_DRY_RUN=1)
    flip-base: active; its last start line:
    {'release': 'base-0.1', 'dry': True, 'head': 5259xxxx}

(Run again later, e.g. after a `git pull`, it says `/etc/flip/base.env exists: not rewritten.`, lists any setting the file lacks, and
restarts the service only while the file says `BASE_DRY_RUN=1`.) `failed` or `(no start line yet ...)`: `journalctl -u flip-base -n 20`,
stop and paste. Then the tests, now that the venv has every package (expect `45`; fewer: stop and paste):

    cd ~/v2pons && /opt/flip-venv/bin/python3 tests/test_base_engine.py | grep -c '^ok'

The isolation (names only, nothing secret):

    P=$(systemctl show -p MainPID --value flip-base); sudo nsenter -t $P -m ls /etc/flip; sudo grep CapBnd /proc/$P/status; unset P

`/etc/flip` as the engine sees it lists `base.env` alone (and `base.key` after step 3 and a restart), never `engine.env` or `bnb.key`;
`CapBnd: 0000000000000004`. Two minutes later, the screen:

    sleep 120 && sudo python3 ~/v2pons/deploy/base_results.py | head -6

    ==============================================================================================================
    BASE DRY RUN (nothing is signed or sent)   service RUNNING   release base-0.1   started 10-14 hh:mm UTC at block 5259xxxx
    the line: fee 5000 / tick spacing 100, hook flags 0x80, launch c3e0ff3d (260 B), pools of 1.0 ETH and more; stake 0.002 ETH (cap 0.005), hold 6 blocks, take profit +1.0%, daily stop $10
    feeds: head 5259xxxx, 0.1 s behind its timestamp; websocket up, flashblocks up; since the start: 0 launches, 0 armed, 0 trades; the last flow line 0 min ago
    report: the last 24 h, to 10-14 hh:mm UTC

The head advances about 30 blocks a minute (one flow line a minute; `sudo tail -2 /var/log/flip/base.jsonl` shows the raw `flow` lines).
The words for the two feeds are the engine's own; the Flashblocks one may read down without harm (it is an accelerator: everything it
does, the confirmed feed does a block later). `<== NOT READING`: stop and paste `journalctl -u flip-base -n 30`.

A launch, in the log (`sudo grep -E '"ev": ?"(launch|add|would_fire|bot_buy|trade_done|skip|pull)"' /var/log/flip/base.jsonl | tail -8`):
`launch` (block, pool, token ending `777`, hook ending `80` (flags 0x80), fee 5000, ts 100, selector `c3e0ff3d`, calldata_len 260, armed),
`add` (eth 2.133329, pending then confirmed), `would_fire` (stake_wei 2000000000000000, via flash or logs), `bot_buy` (the bot's buy at
about L+8, seen pending), `trade_done` (`"dry": true`, `exit`, `ret`), and later `pull` (about L+126). A 0.133 ETH test pool is skipped
(`skip`: under `BASE_MIN_POOL_ETH`); a launch whose token or launcher is not the operator's is logged `launch` with `skip` and the reason.

**How long dry: until the screen's `DRY GATE` line says `PASSED`**: at least 3 dry trades sold into the bot's buy (`exit` bot, or
take_profit on the buy behind ours) with a mean of +10% or better:

    sudo python3 ~/v2pons/deploy/base_results.py | grep -A1 'DRY GATE'

What the design expects: our buy at about L+4, the bot's first buy at L+8 lifts the price, our sale behind it returns +13% to +18% less
the two fees (included in those) and about $0.01 of gas: **+10% or better a trade**. An `exit: deadline` trade (about -1%) means the
bot did not come within 6 blocks of our buy; an `exit: pulled` dry trade is a -100% that would have been: either one more than once in
the first few, stop and paste the screen. The operator was idle from 10:35 UTC (still at 11:27): the dry run may have to wait hours for it
to resume (on BNB it ran 52 pools in 3.7 hours, one every ~4 minutes). Steps 3-5 can be done meanwhile; step 6 waits for the gate.

### 3. The wallet (once)

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_wallet.py

    new Base wallet: 0xAbCd...
    written: /etc/flip/base.key (mode 600, the key: never displayed) and BASE_WALLET=0xabcd... in /etc/flip/base.env
    send about 0.012 ETH to it on Base (chain id 8453; an exchange's withdrawal on the network "Base"); RUNBOOK 4l has the rest

It refuses to replace a key file that exists. The key is never printed, and nothing here needs it on a screen: the ETH comes back with
`base_wallet.py withdraw` (step 9), signed on the box. A copy that prints nothing (it guards against a deleted file, not a lost box):

    sudo install -m 600 /etc/flip/base.key /root/base.key.bak

Never display the key file: a terminal's output ends up pasted into chats. This is not the flip engine's or the BNB line's wallet: send
nothing from one to another.

Fund it with **about 0.012 ETH ($30) on Base**: from an exchange, a withdrawal of ETH on the network **Base** (not Ethereum, not "Base
Sepolia") to the address printed. It covers the two stakes of step 5 (0.004), the relay's margin, the step to 0.005 ETH later (step 8), the
0.001 ETH the wallet keeps for gas, the deployment (about $0.02) and the gas of the trades (about $0.01 a round trip). Check it arrived:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py status

    flip-base: active, dry (BASE_DRY_RUN=1) in /etc/flip/base.env; reads via base-rpc.publicnode.com, mainnet.base.org
    wallet 0xabcd...: 0.012000 ETH ($30.84), nonce 0   https://basescan.org/address/0xabcd...
    relay: BASE_RELAY is not set (base_relay_deploy.py --write-env deploys it and writes the line)
    open positions: 0
    today (UTC): 0 live trade(s), $+0.00 against the daily stop of -$10; N dry trade(s), mean ...

### 4. The relay (once)

The checks and the cost first; nothing is sent:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_relay_deploy.py --check

    artifact: contracts/FlipRelay.json compiled from contracts/FlipRelay.sol (sha256 14616699fe7c1279…), solc 0.8.26, evm cancun: ok
    the key file /etc/flip/base.key is BASE_WALLET 0xabcd...: ok
    chain id 8453 (Base) at base-rpc.publicnode.com, mainnet.base.org: ok; sends go to mainnet-sequencer.base.org, mainnet.base.org
    the runtime the chain must hold: 5,219 bytes (owner 0xabcd..., PoolManager 0x498581ff718922c3f8e6a244956af099b2652b2b filled in), keccak 0x…
    wallet 0xabcd...: 0.012000 ETH ($30.84), nonce 0; the relay will be at 0x...
    the deployment: 5,502 bytes of creation code, eth_estimateGas 1,186,470 (limit 1,542,411); base fee 0.0050 gwei, priority 0.0010, maxFeePerGas 0.0110; L1 data fee at most 0.000000032 ETH
    cost: about 0.00000715 ETH ($0.0184) at today's base fee, at most 0.00001700 ETH ($0.0437)
    (flip-base is active: the deployment itself refuses until sudo systemctl stop flip-base)
    --check: nothing sent. The deployment is the same command with --write-env in place of --check.

(The gas figures are what Base answered on Oct 14; the base fee moves.) Then the deployment, with the engine stopped (same wallet, same
nonce); it asks `deploy the FlipRelay on Base from 0xabcd... now (at most 0.0000... ETH)? type yes:`, and you type `yes`:

    sudo systemctl stop flip-base && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_relay_deploy.py --write-env

After the lines above (without the `(flip-base is active ...)` one):

    sent: 0x...   https://basescan.org/tx/0x...   (taken by mainnet-sequencer.base.org, mainnet.base.org)
    mined in block 5259xxxx: ok; gas 1,1xx,xxx = 0.0000071.. ETH + L1 fee 0.0000000.. ETH
    deployed at 0xRELAY in block 5259xxxx   https://basescan.org/address/0xRELAY
    code on the chain matches the artifact (owner and PoolManager filled in); owner() == wallet: ok; pm() == PoolManager: ok
    simulated buy through the relay on ...: pool 0x... (...) at block ...: 0.0001 ETH -> ... tokens, v4math predicted ... (...relative: ok) via mainnet.base.org

    BASE_RELAY=0xRELAY written to /etc/flip/base.env. Next: base_relay_sim.py, then base_ops.py deposit 0.004 (RUNBOOK 4l steps 4-5)

The simulated buy names its pool: the operator's open pool when one is open, else (the operator pulls each about 4 minutes after its
launch) `a live ETH-paired pool without a hook`, any recent pool with swaps, which only checks that the new relay buys through the
PoolManager. `UNEXPECTED`, `DO NOT USE`, `WRONG`, `MISMATCH` or no receipt within two minutes: stop and paste (do not run it again:
a second run deploys a second relay). Then the full round trip on the operator's latest pool (our relay's code placed by state override
on Tenderly's copy of the chain at the block our buy would have landed; nothing is sent; the first run downloads solc 0.8.26, about 10 MB):

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_relay_sim.py

    the operator's latest pool (fee 5000, tick spacing 100, hook flags 0x80, token code in BASE_TOKEN_CODEHASHES):
    pool 0x909c1fdac64d…: token 0xcff4d5a446438b717ce88167712b8ede39361777, fee 0.5%, tick spacing 100, hook 0x48b8...4080 (flags 0x80); launched block 52592379; liquidity added +3, pulled +128
    the pool was pulled at block 52592507 (+128): simulated at block 52592384 (+5), after the add and before the pull, where our buy would land (Tenderly's state of that block; --block N for another)
    the add's transaction carried 2.133329 ETH (BASE_MIN_POOL_ETH 1.0: traded)
    the pool at block 52592384: sqrtPriceX96 1713625778466099769665432700006961, tick 199645, active liquidity 46141758126452008872417 (0 swap(s) before)
    eth_call in 126 ms via base.gateway.tenderly.co
    buy  0.002000 ETH -> 9.30081e+23 tokens (v4math predicted 9.30081e+23: 9568 raw unit(s) off, +1.0e-20 relative: ok); the relay holds 9.30081e+23
    sell all -> 0.001980 ETH back (-1.00% round trip at the pool's fee 0.5% each way); relay ETH after 0.003980, tokens left 0: accounting ok
    a buy with minOut one above the real output is refused: TooLittleOut ok

(A newer pool by then: other numbers, the same `ok`, `-1.00%` and `TooLittleOut ok`; an open pool is simulated at the head. `REVERTED`
or a round trip worse than -1.1%: stop and paste. `base_relay_sim.py <poolId> [eth] [--block N]` simulates any pool at any block.)

### 5. The stake

Two stakes of 0.002 ETH ($5 each) into the relay, with the engine still stopped:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py deposit 0.004

    deposit 0.004 ETH ($10.28) from the wallet into the relay 0xRELAY: nonce 1, gas limit 32,586 at most 0.0110 gwei (base 0.0050 + priority 0.0010), L1 fee at most 0.000000001 ETH: at most 0.00000036 ETH of fees; the wallet holds 0.011993 ETH
    sent: 0x...   https://basescan.org/tx/0x...   (taken by mainnet-sequencer.base.org, mainnet.base.org)
    mined in block 5259xxxx: ok; gas 21,2xx = 0.00000012. ETH + L1 fee 0.000000030 ETH
    now: wallet 0.007993 ETH, relay 0.004000 ETH

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py status

Its relay line: `relay  0xRELAY: 0.004000 ETH ($10.28) = 2.0 stakes of 0.002 ETH; code FlipRelay for this wallet, owner() == wallet,
pm() == PoolManager`. Then, unless step 6 follows now, the dry run again: `sudo systemctl start flip-base`.

### 6. Live

Only after the dry gate passed (step 2), with steps 3-5 done and `open position: none` on the screen. This section's helper `set_base`
writes `/etc/flip/base.env` and nothing else (never use another section's `set_kv` or `set_bnb` here):

    set_base() { sudo grep -q "^$1=" /etc/flip/base.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/base.env || echo "$1=$2" | sudo tee -a /etc/flip/base.env >/dev/null; }
    set_base BASE_STAKE_ETH 0.002 && set_base BASE_DAILY_STOP_USD 10 && set_base BASE_DRY_RUN 0 && sudo grep -E '^BASE_(DRY_RUN|WALLET|RELAY|STAKE_ETH|STAKE_CAP_ETH|DAILY_STOP_USD)=' /etc/flip/base.env

Six lines: `BASE_DRY_RUN=0`, `BASE_WALLET=0xabcd...`, `BASE_RELAY=0xRELAY`, `BASE_STAKE_ETH=0.002`, `BASE_STAKE_CAP_ETH=0.005`,
`BASE_DAILY_STOP_USD=10`. Then the start:

    sudo systemctl restart flip-base && sleep 20 && systemctl is-active flip-base && sudo grep '"start"' /var/log/flip/base.jsonl | tail -1 | cut -c1-400
    P=$(systemctl show -p MainPID --value flip-base); sudo nsenter -t $P -m ls /etc/flip; unset P
    sudo flock -n /etc/flip/base.key true && echo 'key file NOT locked' || echo 'key file locked by the engine'

`active`, a start line with release base-0.1 and dry false; `base.env  base.key`; `key file locked by the engine` (if it says `NOT
locked`, the engine does not take the key's lock: nothing breaks, because the money scripts also refuse while flip-base is active, but
paste it). Not `active`: `journalctl -u flip-base -n 20` names why (a live start needs `BASE_WALLET`, the key file, a relay whose
`owner()` is the wallet and `pm()` the PoolManager, chain 8453 on every endpoint, and every number in its bounds); stop and paste.

**The first live trade is THE test of the operator's reaction to an outsider.** On BNB the operator pulled 6-7 blocks (about 3 s) after an
outsider's buy; on Base's 2 s blocks that is our buy (about L+4) + 3 or 4, before the bot's buy at L+8: the pull would land first and the
stake (0.002 ETH, $5) is lost. The engine halts on it (`exit: pulled` writes `HALTED.base`), and a pull within 3 blocks after our buy
(`BASE_NEAR_MISS_BLOCKS`) halts it even when our sale landed first: one such trade stops the line, so the worst case is one stake plus the
gas. On Robinhood the operator never reacted; if it does not here either, the first trades sell into the bot's buy at about +10% or more
and the pull comes on its timer, about 120 blocks later. Watch it (Ctrl-C ends the watch, not the engine):

    sudo tail -f /var/log/flip/base.jsonl | grep --line-buffered -E '"ev": ?"(launch|add|fire|buy_sent|bot_buy|sell_sent|pull|trade_done|halt|alarm)"'

In order: `launch`, `add`, `fire`, `buy_sent`, `bot_buy`, `sell_sent`, `trade_done` with `"live": true`, `exit` bot (or take_profit),
`ret` about 0.10-0.15, `pulled_at` far after `sell_block`; the `pull` line minutes later. A `halt`, an `exit` pulled, or a `ret` under
0: stop and paste the lines (and the screen of step 7).

### 7. The checks

    sudo python3 ~/v2pons/deploy/base_results.py

The screen says `BASE LIVE (BASE_DRY_RUN=0: real trades)` and shows: the feeds; `LAUNCHES` seen, armed and skipped with the reasons;
`ADDS`; `FIRES` (would_fire dry, fire live; not fired, with the reasons); `BOT BUYS`; `TRADES`, one row dry and one live: count, mean,
median, share up, the exits by kind (bot, take_profit, deadline, pulled), pulled, dollars; `PULLS` (before our fire, before our sale,
after); `DRY GATE`; `HALTED: <reason>` or `halt: none`; `today`: the live trades and their dollars against the daily stop of -$10
(`<== STOPPED FOR THE DAY` once reached: new buys resume at 00:00 UTC by themselves); `open position: none` (one listed for more than two
minutes is stuck: paste it); the wallet's and the relay's ETH (read from the RPC; the key is never opened); the last 8 launches, each with
its decision and result; the alarms. `sudo python3 ~/v2pons/deploy/base_results.py 72` covers 72 hours.

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py status
    sudo python3 ~/v2pons/deploy/base_results.py --alerts

`status`: the money (the relay should hold its stakes plus the trades' gains), the relay's code, owner and pm, today's trades. `--alerts`
prints nothing when all is well; otherwise `BASE HALTED`, `BASE NOT READING` (no flow line for 3 minutes while active), `BASE POSITION
OPEN` (over 2 minutes), `BASE STOPPED FOR THE DAY` and the last alarm. `health.sh` does not run it yet: run it beside it. The raw trades:
`sudo grep '"trade_done"' /var/log/flip/base.jsonl | tail -3`; every transaction: `https://basescan.org/address/0xRELAY`.

### 8. The stake steps

- **0.002 ETH ($5)** until 20 live trades with a positive median (the `live` row of `TRADES`: count 20 or more, median above 0) and no halt.
- **Then 0.005 ETH ($13), the cap** (`BASE_STAKE_CAP_ETH`, 0.005: the engine buys the smaller of the stake and the cap). The relay must
  hold the stake plus `BASE_RELAY_MARGIN_ETH` (0.0005): two stakes are 0.010, so 0.006 more goes in. With no position open (the screen):

        sudo systemctl stop flip-base && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py deposit 0.006
        set_base() { sudo grep -q "^$1=" /etc/flip/base.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/base.env || echo "$1=$2" | sudo tee -a /etc/flip/base.env >/dev/null; }; set_base BASE_STAKE_ETH 0.005 && sudo grep -E '^BASE_STAKE_(ETH|CAP_ETH)=' /etc/flip/base.env && sudo systemctl start flip-base

  (`now: wallet 0.00199. ETH, relay 0.0100.. ETH`, then `BASE_STAKE_ETH=0.005` and `BASE_STAKE_CAP_ETH=0.005`; the wallet then holds
  about the 0.001 it keeps for gas plus a little: top it up before the next step.)
- **Beyond 0.005 is your decision**, never above `BASE_STAKE_CAP_ETH`, which you raise first (`set_base BASE_STAKE_CAP_ETH ...`) and
  only on a measured room: none is measured yet (HANDOFF 16.24, open items). The limit is the bot's own: its buys carry a 5% tolerance
  (minOut 0.95 of its quote), so a stake that moves the price against its buy by more than that makes the bot's buy revert, and then
  nothing buys behind ours.

### 9. Stop, withdraw, pay out

Stop new buys (an open position is still sold; the restart reads the file at once and sells an open position at its start):

    echo "owner stop" | sudo tee /var/log/flip/HALTED.base >/dev/null && sudo systemctl restart flip-base

When the screen shows `open position: none`, back to a plain dry run (it writes `/etc/flip/base.env` only and shows the result), or stop it
entirely:

    sudo sed -i 's|^BASE_DRY_RUN=.*|BASE_DRY_RUN=1|' /etc/flip/base.env && sudo grep '^BASE_DRY_RUN=' /etc/flip/base.env && sudo systemctl restart flip-base
    sudo systemctl disable --now flip-base

A halt, once understood (its reason is in the file and on the screen), and the line resumes:

    sudo cat /var/log/flip/HALTED.base && sudo rm /var/log/flip/HALTED.base && sudo systemctl restart flip-base

The money back, in two steps, with flip-base stopped (`sudo systemctl stop flip-base`; both refuse while it is active): the relay's ETH to
the wallet (no amount = all of it), then the wallet's ETH to an account of yours on Base (an exchange's deposit address on the network
Base): all of it with `base_wallet.py withdraw` (it shows the amount, asks you to type the address a second time, signs on the box and
prints the hash; it refuses a contract, the wallet itself and an open position), or a part with `base_ops.py payout` (a typed yes; the
wallet keeps 0.001 ETH for gas):

    sudo systemctl stop flip-base && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py withdraw
    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_wallet.py withdraw 0xYOUR_OWN_ADDRESS
    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_ops.py payout 0xYOUR_OWN_ADDRESS 0.005

Profit taken while the line runs: stop, `withdraw 0.005` (a part), `payout`, `sudo systemctl start flip-base`. A token left in the relay
that no position holds goes to the wallet with `base_ops.py sweep 0xTOKEN` (a pulled pool's token is worth nothing).

### 10. The decisions (yours)

1. **Go live** (step 6): after the dry gate passed. If the operator does not resume, nothing is lost by waiting.
2. **The funding**: 0.012 ETH covers the $5 test and the step to 0.005; more is not needed before step 8's later steps.
3. **The first live trade risks one stake** ($5) on the operator's reaction to an outsider. A pull-first halt (`exit: pulled`, or a pull
   within 3 blocks of our buy) answers it: the operator reacts as on BNB; stop the line (step 9) and paste the trade. Do not resume it.
4. **The stake steps** (step 8): 0.002 -> 0.005 after 20 live trades with a positive median; beyond 0.005 only with `BASE_STAKE_CAP_ETH`
   raised on a measured room.
5. **A decoy halt** (`BASE_NONBOT_HALT`: 5 live trades in a row under +2%) means the bot stopped buying behind us: stop and paste.
6. **A changed operator**: launches logged `skip` with a reason (a new token code, launcher, selector, fee) are not traded; paste the
   reasons. Its BNB move took a day; its Base launches may stop at any time.
7. **Taking profit out** (step 9): when and how much is yours; the relay needs two stakes plus 0.0005 to keep trading.

The settings, their defaults and meanings: `docs/BASE.md` section 5 and the comments in `/etc/flip/base.env`; restart after a change.

## 4m. The Base V2 line (Oct 20, docs/BASE_V2.md)

A second operator runs a pump-and-pull line on Base through Uniswap V2 (749 pairs Oct 15-20, `docs/BASE_V2.md` section 2): a fresh wallet a
launch (nonce 0 the token, 1 the approve, 2 `addLiquidityETH` with the tier as its value: 1.2, 1.4-2.2, 13.79, 15.0, 17.79 ETH), a probe that
buys dust in the creation block, a fleet of about 143 wallets that buys from +2 (dust) and +8 (real), and a pull on a per-tier schedule. On
the 1.2, 13.79, 15.0 and 17.79 tiers every outsider's buy is followed by the pull 2-8 blocks later; on the 1.4-2.2 tier about 40 outsider
buys drew no reaction and the pull came at +198 at the earliest. Release base-v2-0.1 is `src/base_v2_engine.py`: it arms on the creation
(seen pending in a Flashblock), runs the exit test by `eth_call` at block N (a buy tax, a sell tax or a honeypot refuses the pair), buys at
N+1 through our own `FlipRelayV2` (`contracts/FlipRelayV2.sol`), and sells on the first of an outsider's buy (at once), the take profit
(+25%), the fleet's first sell, the hard block (+180), or the pull (-100%, and the line halts when no outsider bought before it). The
tolerant tier only (`BASE_V2_TIER_BAND`, 1.3-2.3): everything else is watched and logged, never traded. **The engine does not re-qualify a
tier by itself, and a zero-trade day is a result: do not widen the band to fill one.**

Its own service (`flip-base-v2`), settings (`/etc/flip/base_v2.env`), key (`/etc/flip/base_v2.key`, which you made with `base_wallet.py
create /etc/flip/base_v2.key /etc/flip/base_v2.env`), roster (`/etc/flip/base_v2_roster.json`), log (`/var/log/flip/base_v2.jsonl`), halt
file (`/var/log/flip/HALTED.base_v2`) and positions file (`/var/log/flip/base_v2_positions.json`). flip-engine, flip-base (idle) and their
files are not touched: the unit is flip-base's hardened unit with the V2 names (an empty read-only `/etc/flip` with only `base_v2.env`,
`base_v2.key` and `base_v2_roster.json` bound in, no capability but reading files, no core dumps, Nice 10, 60% of a core, 600 MB). The
scripts are the Base line's with the V2 names: `base_v2_wallet.py` (`address`, `withdraw`), `base_v2_relay_deploy.py`, `base_v2_ops.py`,
`base_v2_results.py`, `base_v2_roster.py`, `base_v2_sim.py` (the exit test by hand), `base_v2_relay_sim.py` (the relay's round trip). The
key is never printed; nothing here needs it on a screen.

**The rule for every step: run the lines one at a time, exactly as they are; compare with the expected output; if any fails or prints
something else, stop and paste it.** `0xWALLET` below is the address step 5 prints; `0xRELAY` the one step 6 prints. The stages are
`docs/BASE_V2.md` section 9: a short dry run until three correct decisions (step 8), $5 live on 5 pairs (step 9), 0.02 ETH on 10 pairs,
then 0.05 and 0.1 (step 10). **Each stage ends by your hand, never by the engine.**

### 1. The code (on the box)

    cd ~/v2pons && git fetch -q origin && git checkout -q claude/relaxed-lovelace-gpdpv5 && git pull -q --ff-only origin claude/relaxed-lovelace-gpdpv5 && ls src/base_v2_engine.py deploy/base_v2_setup.sh deploy/flip-base-v2.service deploy/base_v2_wallet.py deploy/base_v2_relay_deploy.py deploy/base_v2_ops.py deploy/base_v2_results.py deploy/base_v2_roster.py

It prints the eight paths. (Once the branch is merged into the box's own branch, `cd ~/v2pons && git pull -q --ff-only` is the line.)
Nothing of flip-engine's or flip-base's code moves with it: neither service is restarted.

### 2. Install and the dry run

    cd ~/v2pons && sudo bash deploy/base_v2_setup.sh

It installs what the engine needs into `/opt/flip-venv` (websockets, brotli, eth-account, rlp, coincurve, py-solc-x with solc 0.8.26 for
root), KEEPS `/etc/flip/base_v2.env` (the file `base_wallet.py create` wrote) and completes it: its `BASE_WALLET=` line becomes
`BASE_V2_WALLET=`, `BASE_V2_KEY_FILE=/etc/flip/base_v2.key` is set, and every other setting of `docs/BASE_V2.md` section 5 is added with its
default and a comment above it (mode 600; no key); then the logrotate rule, the roster's daily cron, the unit, and the engine as a dry run.
The end of its output:

    solc 0.8.26: installed
    /etc/flip/base_v2.env kept and completed (57 settings, 55 added with their defaults, BASE_V2_DRY_RUN=1)
    BASE_WALLET=0xwallet (base_wallet.py create's line) is now BASE_V2_WALLET=0xwallet
    installed: /etc/systemd/system/flip-base-v2.service, /etc/logrotate.d/flip-base-v2, /etc/cron.d/flip-base-v2-roster (00:20 UTC)
    flip-base-v2: active; its last start line:
    {'release': 'base-v2-0.1', 'dry': True, 'head': 528xxxxx, 'roster_n': 0}

(`solc 0.8.26 was not installed`: step 3 does it by hand. Run again later, e.g. after a `git pull`, it says `kept and completed (57
settings, 0 added ...)`: every value of yours stays, a setting you deleted comes back with its default, and the service is restarted only
while the file says `BASE_V2_DRY_RUN=1`.) `roster_n: 0` is right until step 4. `failed` or `(no start line yet ...)`: `journalctl -u
flip-base-v2 -n 20`, stop and paste. The isolation (names only, nothing secret):

    P=$(systemctl show -p MainPID --value flip-base-v2); sudo nsenter -t $P -m ls /etc/flip; sudo grep CapBnd /proc/$P/status; unset P

`/etc/flip` as the engine sees it lists `base_v2.env  base_v2.key` (and `base_v2_roster.json` after step 4's restart), never `engine.env`,
`base.key` or `bnb.key`; `CapBnd: 0000000000000004`. Two minutes later, the screen:

    sleep 120 && sudo python3 ~/v2pons/deploy/base_v2_results.py | head -5

    ========================================================================================================================
    BASE V2 DRY RUN (nothing is signed or sent)   service RUNNING   release base-v2-0.1   started 10-20 hh:mm UTC at block 528xxxxx
    stage settings in force: stake 0.02 ETH (cap 0.02), 3 position(s) at once, 20 buys a day, band 1.3-2.3 ETH (never 1.2), hard exit +180 blocks, take profit +25.0%, daily stop 0.15 ETH, halts at 2 losses in a row / 2 late buys; roster 0 wallets
    feeds: head 528xxxxx, 0.x s behind its timestamp; websocket up, flashblocks up; since the start: 0 creations (0 tradable, 0 watched), 0 followed, 0 open; today 0 fires, P&L +0.0000 ETH; last ready -, last guard -; the last flow line 0 min ago
    report: the last 24 h, to 10-20 hh:mm UTC

The head advances about 30 blocks a minute (one flow line a minute; `sudo tail -2 /var/log/flip/base_v2.jsonl` shows the raw `flow` lines).
`flashblocks down` is harmless for a dry run (an accelerator: everything it does, the confirmed feed does a block later) but matters live
(the N+1 landing). `<== NOT READING`: stop and paste `journalctl -u flip-base-v2 -n 30`. The one alarm expected now: `the roster file
/etc/flip/base_v2_roster.json is not readable (No such file or directory): the fleet is unknown, every buy an outsider's` (step 4 ends it).

### 3. The compiler and the exit test by hand

    sudo /opt/flip-venv/bin/python3 -c 'import solcx; print("solc", [str(v) for v in solcx.get_installed_solc_versions()])'

`solc ['0.8.26']`. If it prints `solc []`, install it (about 10 MB from github) and run the line again:

    sudo /opt/flip-venv/bin/python3 -c 'import solcx; solcx.install_solc("0.8.26")'

Then the exit test on the newest pair of the line (the guard's own method, by hand: `contracts/V2RoundTrip.sol` compiled and placed by a
state override, a buy and a sale through the router by `eth_call`, nothing sent) and the relay's round trip the same way (`FlipRelayV2`'s
code placed by a state override; the owner check must refuse a stranger):

    cd ~/v2pons && sudo /opt/flip-venv/bin/python3 deploy/base_v2_sim.py
    cd ~/v2pons && sudo /opt/flip-venv/bin/python3 deploy/base_v2_relay_sim.py

    SELLABLE      pair 0xc19f0abedc06f31328e51c67d2b6cb9b0d430afd  (15.00 ETH, creator nonce 2, open)  at latest: buy 0.010000 ETH -> 2607815428137985686861140 tokens; sell -> 0.009940 ETH (quote 0.009940, 99.4% of the stake back)
    newest fresh-wallet pair: {'pair': '0xc19f0abedc06f31328e51c67d2b6cb9b0d430afd', 'bn': 52858568, 'eth': 15.0, 'creator': '0xdf9b...', 'nonce': 2, 'burn': None}
    FlipRelayV2 on pair 0xc19f0abedc06f31328e51c67d2b6cb9b0d430afd at latest: buy 0.010000 ETH -> 2607815428137985686861140 tokens; sell -> 0.009940 ETH (99.4% of the stake); relay selectors {'buy(address,uint256,uint256,uint256)': '1622dbe4', 'sell(address,uint256,uint256)': '6a272462'}
    owner check: refused (NotOwner)

(Those are the 12:07 UTC Oct 20 pair's numbers; a newer pair by then: other numbers, the same `SELLABLE`, `99.4%` (two 0.3% fees and our
impact; a pulled pair is simulated 30 blocks after its Mint and says `pulled at +NNN`) and `refused (NotOwner)`. `TAXED`, `HONEYPOT`,
`UNREADABLE`, `REVERTED` or `NOT REFUSED`: stop and paste. `base_v2_sim.py <pair> [eth] [--block N]` tests any pair at any block.)

### 4. The roster (once now, then daily by cron)

The fleet's wallets from the chain (every wallet that bought on 3 or more of the line's pairs in the last 3 days with the fleet's shape:
type 2, a 0.001 gwei tip, straight to the router, nonce under 20,000), about 10-20 minutes of reads; the engine refuses a live start
without the file and, in the dry run, calls every fleet buy an outsider's until it has it:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_roster.py

    hh:mm:ss reading 0x8909dc15e40173ff4699343b6eb8132c65e18ec6 on open-platform.nodereal.io: blocks 52,7xx,xxx-52,8xx,xxx (3 days)
    hh:mm:ss WETH pairs created: NNN; their creation transactions:
    ...
    hh:mm:ss pairs of the line (creator nonce 2, 0xf305d719 to the router): NNN; their events and the first 40 swaps' transactions:
    ...
    roster: 1NN wallets (bought on >= 3 of NNN pairs of the line in 3 days, blocks 52,7xx,xxx-52,8xx,xxx; NNN WETH pairs in all; N wallet(s) with the pairs but not the fleet's shape; NNN s)
    written created: /etc/flip/base_v2_roster.json (built 2026-10-2xT..Z); flip-base-v2 reads it within 5 s when it has the file bound in, at its next start otherwise

About 140 wallets (the measured fleet is 143; fewer than 10 and the script refuses to write: the fleet's shape changed, stop and paste).
The file did not exist when the engine started, so one restart binds it in; then the start line carries the count:

    sudo systemctl restart flip-base-v2 && sleep 20 && sudo grep '"start"' /var/log/flip/base_v2.jsonl | tail -1 | grep -o '"roster_n":[0-9]*'

`"roster_n":1NN`. From now on the cron (`cat /etc/cron.d/flip-base-v2-roster`) rebuilds it at 00:20 UTC into the same file (in place: the
running engine sees it within 5 s, no restart), with its output in `/var/log/flip/base_v2_roster.log`; `base_v2_roster.py --show` prints
the file's count and age.

### 5. The wallet (you made it) and its funding

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_wallet.py address

    the key file /etc/flip/base_v2.key is the wallet 0xWALLET; BASE_V2_WALLET in /etc/flip/base_v2.env: the same

(`DIFFERENT`: stop and paste.) A copy that prints nothing (it guards against a deleted file, not a lost box):

    sudo install -m 600 /etc/flip/base_v2.key /root/base_v2.key.bak

Never display the key file. This is not the Base line's wallet (`/etc/flip/base.key`), nor the flip engine's, nor the BNB line's: send
nothing from one to another. Fund it with **about 0.03 ETH ($77) on Base**: from an exchange, a withdrawal of ETH on the network **Base**
(not Ethereum, not "Base Sepolia") to `0xWALLET`. It covers the deployment (about $0.01), stage 1's stake and margin (0.0025), stage 2's
(0.0205), the 0.001 ETH the wallet keeps for gas and the trades' gas (about $0.03 a round trip at 0.03 gwei); stage 3 needs more later
(step 10). Check it arrived:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py status

    flip-base-v2: active, dry (BASE_V2_DRY_RUN=1) in /etc/flip/base_v2.env; reads via base-rpc.publicnode.com, mainnet.base.org
    wallet 0xWALLET: 0.030000 ETH ($77.10), nonce 0   https://basescan.org/address/0xWALLET
    relay: BASE_V2_RELAY is not set (base_v2_relay_deploy.py --write-env deploys it and writes the line)
    key file /etc/flip/base_v2.key: not locked
    roster /etc/flip/base_v2_roster.json: 1NN wallets, built 2026-10-2xT..Z (0.x days ago)
    open positions: 0
    today (UTC): 0 live trade(s), +0.000000 ETH ($+0.00) against the daily stop of -0.15 ETH; N dry trade(s)...

### 6. The relay (once)

The checks and the cost first; nothing is sent:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_relay_deploy.py --check

    artifact: contracts/FlipRelayV2.json compiled from contracts/FlipRelayV2.sol (sha256 89cf645f11a7cf82…), solc 0.8.26, evm cancun: ok
    the key file /etc/flip/base_v2.key is BASE_V2_WALLET 0xWALLET: ok
    chain id 8453 (Base) at base-rpc.publicnode.com, mainnet.base.org: ok; sends go to mainnet-sequencer.base.org, mainnet.base.org
    the runtime the chain must hold: 2,994 bytes (owner 0xWALLET, router 0x4752ba5dbc23f44d87826276bf6fd6b1c372ad24, weth 0x4200000000000000000000000000000000000006 filled in; solc agrees), keccak 0x…
    wallet 0xWALLET: 0.030000 ETH ($77.10), nonce 0; the relay will be at 0xRELAY
    the deployment: 3,325 bytes of creation code, eth_estimateGas 704,618 (limit 916,003); base fee 0.0050 gwei, priority 0.0010, maxFeePerGas 0.0110; L1 data fee at most 0.000000435 ETH
    cost: about 0.00000466 ETH ($0.0120) at today's base fee, at most 0.00001051 ETH ($0.0270)
    (flip-base-v2 is active: the deployment itself refuses until sudo systemctl stop flip-base-v2)
    --check: nothing sent. The deployment is the same command with --write-env in place of --check.

(The gas figures are what Base answered on Oct 20; the base fee moves. `NOT ENOUGH ETH`: step 5's funding has not arrived.) Then the
deployment, with the engine stopped (same wallet, same nonce); it asks `deploy the FlipRelayV2 on Base from 0xWALLET now (at most
0.0000... ETH)? type yes:`, and you type `yes`:

    sudo systemctl stop flip-base-v2 && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_relay_deploy.py --write-env

After the lines above (without the `(flip-base-v2 is active ...)` one):

    sent: 0x...   https://basescan.org/tx/0x...   (taken by mainnet-sequencer.base.org, mainnet.base.org)
    mined in block 528xxxxx: ok; gas 70x,xxx = 0.0000042.. ETH + L1 fee 0.0000000.. ETH
    deployed at 0xRELAY in block 528xxxxx   https://basescan.org/address/0xRELAY
    code on the chain matches the artifact (owner, router and weth filled in); owner() == wallet: ok; router() == BASE_V2_ROUTER: ok; weth() == BASE_V2_WETH: ok
    round trip through the deployed relay on 0x... (15.00 ETH, creator nonce 2, open) at latest: buy 0.02 ETH -> ... tokens; sell -> 0.0198.. ETH (99.40% of the stake: ok); owner check: refused (NotOwner); via open-platform.nodereal.io

    BASE_V2_RELAY=0xRELAY written to /etc/flip/base_v2.env. Next: base_v2_ops.py deposit (RUNBOOK 4m step 7)

The round trip uses the relay's real code (the harness stands at your wallet's address by a state override, and the relay's balance is set
to the stake for the call; nothing is sent) on the newest pair of the line, a live one at the head or the newest pulled one 30 blocks
after its Mint. `UNEXPECTED`, `DO NOT USE`, `WRONG`, `REVERTED`, `WORSE THAN -3%`, `NOT REFUSED` or no receipt within two minutes: stop and
paste (do not run it again: a second run deploys a second relay). The same round trip at any time:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_relay_sim.py --relay 0xRELAY

    newest fresh-wallet pair: {...}
    FlipRelayV2 deployed at 0xRELAY (owner 0xWALLET) on pair 0x... at latest: buy 0.010000 ETH -> ... tokens; sell -> 0.0099.. ETH (99.4% of the stake); owner check: refused (NotOwner)

### 7. The stake

Stage 1's stake (0.002 ETH, $5) plus the margin (`BASE_V2_RELAY_MARGIN_ETH`, 0.0005), rounded up, into the relay, with the engine still
stopped:

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py deposit 0.003

    deposit 0.003 ETH ($7.71) from the wallet into the relay 0xRELAY: nonce 1, gas limit 3x,xxx at most 0.0110 gwei (base 0.0050 + priority 0.0010), L1 fee at most 0.000000001 ETH: at most 0.00000036 ETH of fees; the wallet holds 0.029995 ETH
    sent: 0x...   https://basescan.org/tx/0x...   (taken by mainnet-sequencer.base.org, mainnet.base.org)
    mined in block 528xxxxx: ok; gas 2x,xxx = 0.0000001.. ETH + L1 fee 0.00000003. ETH
    now: wallet 0.026995 ETH, relay 0.003000 ETH

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py status

Its relay line: `relay  0xRELAY: 0.003000 ETH ($7.71) = 0.1 stakes of 0.02 ETH; code FlipRelayV2 for this wallet, owner() == wallet,
router() == BASE_V2_ROUTER, weth() == BASE_V2_WETH` (0.1 stakes: the env still says the default 0.02; step 9 sets 0.002). Then the dry run
again: `sudo systemctl start flip-base-v2`.

### 8. The dry run: three correct decisions

The owner's choice (Oct 20): not a full day, but until the first three creations of the tolerant tier were decided right. A tolerant-tier
creation comes every 20-60 minutes when the tier is running, and **none at all on some days (Oct 18-19 had none): wait, do not widen the
band**. The gate, on the screen:

    sudo python3 ~/v2pons/deploy/base_v2_results.py | grep -A2 'STAGE 0'

    STAGE 0 GATE (RUNBOOK 4m step 8: 3 correct decisions on the tolerant tier): 3 of 3   <== THREE REACHED: section 9 says the stage ends by your hand
      tolerant-tier creations 3: seen within 1 s x3 (seen_ms median -4xx), guard ok under 1 s x3, would_fire ready under 1,500 ms x3, trade_done x3 (dry mean +2x.x%, pulled 0); refused for a cause x0
      watched tiers refused with the right why: N of N; the probe logged as outsider_buy: N (yes), the fleet never: 0 (yes)

A decision is correct when the creation was seen within 1 s of its block (`seen_ms`; negative = seen pending, before the block sealed),
its guard answered `ok` in under 1 s, the dry fire was ready in under 1,500 ms (`ready_ms`: the N+1 landing) and a dry `trade_done` priced
from the recorded swaps followed; every watched tier refused with `value outside the band` or `excluded tier`; the probe's dust logged as
`outsider_buy` (who: probe), the fleet never. The lines themselves, as they come (`creation` with `cls`, `skip` with `why`, `guard` with
`verdict` and `ms`, `arm`, `would_fire` with `ready_ms`, `outsider_buy` with `who`, `pull` with `since_creation` and `reaction`,
`trade_done` with `"dry": true`, `exit` and `ret`):

    sudo grep -E '"ev":"(creation|skip|guard|arm|would_fire|outsider_buy|pull|trade_done|halt|stop)"' /var/log/flip/base_v2.jsonl | tail -12 | cut -c1-300

What the design expects of a dry tolerant-tier trade: `exit` take_profit (+25% or more, the fleet's pump) or hard (+180, about +34% at the
median) or outsider (an outsider's buy sold into at once), `pulled_at` far after `sell_block`; a dry `exit: pulled` (a Burn before +180 with
no outsider before it) is the reaction that must not exist on this tier: one of those in the first three, stop and paste the screen. A
tolerant-tier creation refused for a cause (`guard` taxed/honeypot, `outsider before our fire`, `pulled before our fire`, `late`) is right
too but does not count toward the three. Steps 5-7 can be done meanwhile; step 9 waits for the three.

### 9. Live: $5 on 5 pairs (stage 1)

Only after the three (step 8), with steps 4-7 done, `open positions: none` on the screen and `roster ... wallets` on it not 0. This
section's helper `set_v2` writes `/etc/flip/base_v2.env` and nothing else (never use another section's `set_base`, `set_kv` or `set_bnb` here):

    set_v2() { sudo grep -q "^$1=" /etc/flip/base_v2.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/base_v2.env || echo "$1=$2" | sudo tee -a /etc/flip/base_v2.env >/dev/null; }
    set_v2 BASE_V2_STAKE_ETH 0.002 && set_v2 BASE_V2_STAKE_CAP_ETH 0.002 && set_v2 BASE_V2_MAX_POSITIONS 1 && set_v2 BASE_V2_MAX_PER_DAY 5 && set_v2 BASE_V2_DRY_RUN 0 && sudo grep -E '^BASE_V2_(DRY_RUN|WALLET|RELAY|STAKE_ETH|STAKE_CAP_ETH|MAX_POSITIONS|MAX_PER_DAY|DAILY_STOP_ETH)=' /etc/flip/base_v2.env

Eight lines: `BASE_V2_DRY_RUN=0`, `BASE_V2_WALLET=0xWALLET`, `BASE_V2_RELAY=0xRELAY`, `BASE_V2_STAKE_ETH=0.002`, `BASE_V2_STAKE_CAP_ETH=0.002`,
`BASE_V2_MAX_POSITIONS=1`, `BASE_V2_MAX_PER_DAY=5`, `BASE_V2_DAILY_STOP_ETH=0.15`. The full rule otherwise: hard +180, take profit +25%, the
instant sell on an outsider's buy. Then the start:

    sudo systemctl restart flip-base-v2 && sleep 25 && systemctl is-active flip-base-v2 && sudo grep '"start"' /var/log/flip/base_v2.jsonl | tail -1 | cut -c1-400
    P=$(systemctl show -p MainPID --value flip-base-v2); sudo nsenter -t $P -m ls /etc/flip; unset P
    sudo flock -n /etc/flip/base_v2.key true && echo 'key file NOT locked' || echo 'key file locked by the engine'

`active`; a start line with `"release":"base-v2-0.1","dry":false`, `"roster_n":1NN`, your wallet and relay, and after it a `guard` line
with `"self_test":true` and `"verdict":"ok"` (the exit test on the newest pair of the line, which a live start must pass);
`base_v2.env  base_v2.key  base_v2_roster.json`; `key file locked by the engine`. Not `active`: `journalctl -u flip-base-v2 -n 20` names
why (a live start needs the wallet, the key file and its lock, a relay whose `owner()` is the wallet and `router()`/`weth()` the settings,
the roster file, chain 8453 on every endpoint, the self-test's `SELLABLE`, and every number in its bounds); stop and paste.

**The first live trades answer the reaction question for this tier** (section 10 of the design: the tolerant-tier evidence is about 40
outsider events, 31 of them two bots'): if the operator pulls 2-8 blocks after our buy, the stake ($5) is lost and the engine halts at once
(`exit: pulled` with no outsider before it, or a Burn within `BASE_V2_REACT_BLOCKS` (10) of our buy even when our sell landed first, writes
`HALTED.base_v2`). Watch it (Ctrl-C ends the watch, not the engine):

    sudo tail -f /var/log/flip/base_v2.jsonl | grep --line-buffered -E '"ev":"(creation|guard|fire|buy_sent|outsider_buy|sell_sent|pull|trade_done|halt|stop|alarm)"' | cut -c1-300

In order on a tolerant-tier pair: `creation` (`cls` tradable), `guard` (`verdict` ok), `fire` (`ready_ms`), `buy_sent`, then `sell_sent`
(`reason` take_profit, hard, outsider or fleet_sell), `trade_done` with `"live":true`, `ret` positive, `pulled_at` null or far after
`sell_block`; the `pull` line minutes later. **The stop rules: stop at once (step 12) if a Burn lands inside 10 blocks of our buy on any of
the first 3 trades (the engine halts; the stake is the whole loss); go on to stage 2 when 3 of the first 5 are positive and no pull came
inside 10 blocks of any buy.** A `halt`, an `exit` pulled, `buy_reverted` twice, or `ret` under 0 twice: stop and paste the lines and the
screen of step 11. The screen's `STAGE 1 RULE` line keeps the count.

(The box can make this one switch by itself: `sudo bash ~/v2pons/deploy/base_v2_autolive.sh` watches the dry log and, at three correct dry
decisions with the relay set and funded, no halt and no feed alarm, writes the stage-1 settings above and restarts the service; `--check`
prints its count and switches nothing. It never raises the stake: every stage above $5 is step 10, by your hand.)

### 10. Raising the stake: 0.02 ETH on 10 pairs (stage 2), then 0.05 and 0.1 (stage 3)

- **Stage 2** when stage 1 passed: with no position open (the screen), stop, fund the relay to the new stake plus the margin, set the
  stake, the cap and the day's cap, start:

        sudo systemctl stop flip-base-v2 && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py deposit 0.018
        set_v2() { sudo grep -q "^$1=" /etc/flip/base_v2.env && sudo sed -i "s|^$1=.*|$1=$2|" /etc/flip/base_v2.env || echo "$1=$2" | sudo tee -a /etc/flip/base_v2.env >/dev/null; }; set_v2 BASE_V2_STAKE_ETH 0.02 && set_v2 BASE_V2_STAKE_CAP_ETH 0.02 && set_v2 BASE_V2_MAX_PER_DAY 10 && sudo grep -E '^BASE_V2_(STAKE_ETH|STAKE_CAP_ETH|MAX_PER_DAY)=' /etc/flip/base_v2.env && sudo systemctl start flip-base-v2

  (`now: wallet 0.0089.. ETH, relay 0.0210.. ETH`, then `BASE_V2_STAKE_ETH=0.02`, `BASE_V2_STAKE_CAP_ETH=0.02`, `BASE_V2_MAX_PER_DAY=10`.)
  Pass: 7 of 10 positive and the mean at +10% net or better (the `live` row of `TRADES`). The stops are automatic: a Burn before our exit
  on a pair with no outsider buy (the halt), two losses in a row (`BASE_V2_LOSS_STREAK_HALT`), our buy mined later than N+1 twice
  (`BASE_V2_LATE_HALT`): each writes `HALTED.base_v2`; stop and paste the screen.
- **Stage 3**: 0.05 then 0.1 ETH, 20 pairs each, `BASE_V2_TIER_BAND=1.95,2.3` preferred (0.1 ETH is 5% of a 2.0 pool, the share cap's
  edge), `BASE_V2_MAX_POSITIONS=3`, `BASE_V2_DAILY_STOP_ETH=0.15`, the stage-2 stops; the relay needs three stakes plus the margin (0.15,
  then 0.3 ETH: fund the wallet first, step 5's way) and `BASE_V2_MAX_PER_DAY` 20. Set them the same way (`set_v2 ...`, then
  `sudo systemctl start flip-base-v2`). The tier's pulls moving under +220 end it for the day by themselves (`stop`, what: tier).
- **Beyond 0.1 is not measured** (each doubling of the stake costs about a point; above 0.2 ETH we are the pump): never above
  `BASE_V2_STAKE_CAP_ETH`, which you raise first, on a measured room.

### 11. The daily screens

    sudo python3 ~/v2pons/deploy/base_v2_results.py

The screen says `BASE V2 LIVE (BASE_V2_DRY_RUN=0: real trades)` and shows: the stage settings in force (as the engine logged them at its
start) and the roster; the feeds; `CREATIONS` by tier (seen, tradable, watched, skipped with the top why); `GUARD` (the verdicts and their
time); `FIRES` (would_fire dry, fire live, ready_ms, and the tolerant-tier refusals); `OUTSIDERS` and `PULLS` (since the creation, the
reactions, before our fire / before our sell / after); `TRADES`, one row dry and one live: count, win rate, mean return, net ETH, dollars,
the exits by kind, and the last 10 with their blocks; `STAGE 0 GATE` and `STAGE 1 RULE`; `HALTED: <reason>` or `halt: none`; `today`: the
live P&L in ETH against the daily stop (`<== STOPPED FOR THE DAY` once reached: new buys resume at 00:00 UTC by themselves); `tier stops
today`; `open positions: none` (one listed for more than 8 minutes is stuck: paste it); the wallet's and the relay's ETH (read from the
RPC; the key is never opened); the alarms. `sudo python3 ~/v2pons/deploy/base_v2_results.py 72` covers 72 hours.

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py status
    sudo python3 ~/v2pons/deploy/base_v2_results.py --alerts
    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_roster.py --show

`status`: the money (the relay should hold its stakes plus the trades' gains), the relay's code, owner, router and weth, the lock (`locked`
while the engine runs live), the roster, today's trades. `--alerts` prints nothing when all is well; otherwise `BASE V2 HALTED`, `BASE V2
NOT READING` (no flow line for 3 minutes while active), `BASE V2 POSITION OPEN` (over 8 minutes), `BASE V2 STOPPED FOR THE DAY`, `BASE V2
TIER ... ENDED FOR THE DAY`, `BASE V2 ROSTER MISSING/STALE` (live, the file gone or over 2 days old), `BASE V2 RELAY SHORT` (live, under the
stake plus the margin) and the last alarm; `health.sh` runs it beside the other lines'. `--show`: the roster's count and age (the cron
rebuilt it at 00:20 UTC: `tail -3 /var/log/flip/base_v2_roster.log`). The raw trades: `sudo grep '"trade_done"' /var/log/flip/base_v2.jsonl |
tail -3 | cut -c1-400`; every transaction: `https://basescan.org/address/0xRELAY`. The tiers' `outsider_buy` and `pull` lines are the data
a tier is re-qualified from, by you: `PULLS ... reactions N` on the screen, and `sudo grep '"ev":"pull"' /var/log/flip/base_v2.jsonl | grep
'"reaction":true' | tail -5`.

### 12. Stop and withdraw everything

Stop new buys (an open position is still sold; the restart reads the file at once and sells an open position at its start):

    echo "owner stop" | sudo tee /var/log/flip/HALTED.base_v2 >/dev/null && sudo systemctl restart flip-base-v2

When the screen shows `open positions: none`, back to a plain dry run (it writes `/etc/flip/base_v2.env` only and shows the result), or stop
it entirely:

    sudo sed -i 's|^BASE_V2_DRY_RUN=.*|BASE_V2_DRY_RUN=1|' /etc/flip/base_v2.env && sudo grep '^BASE_V2_DRY_RUN=' /etc/flip/base_v2.env && sudo systemctl restart flip-base-v2
    sudo systemctl disable --now flip-base-v2

A halt, once understood (its reason is in the file and on the screen), and the line resumes:

    sudo cat /var/log/flip/HALTED.base_v2 && sudo rm /var/log/flip/HALTED.base_v2 && sudo systemctl restart flip-base-v2

The money back, in two steps, with flip-base-v2 stopped (`sudo systemctl stop flip-base-v2`; every money command refuses while it is
active or holds the key's lock): the relay's ETH to the wallet (no amount = all of it), then the wallet's ETH to an account of yours on
Base (an exchange's deposit address on the network Base): all of it with `base_v2_wallet.py withdraw` (it shows the amount, asks you to
type the address a second time, signs on the box and prints the hash; it refuses a contract, the wallet itself, the relay and an open
position), or a part with `base_v2_ops.py payout` (a typed yes; the wallet keeps 0.001 ETH for gas):

    sudo systemctl stop flip-base-v2 && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py withdraw
    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_wallet.py withdraw 0xYOUR_OWN_ADDRESS
    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/base_v2_ops.py payout 0xYOUR_OWN_ADDRESS 0.01

    withdraw 0.0xxxxx ETH from the relay to the wallet: nonce N, gas limit 3x,xxx ...
    sent: 0x...   https://basescan.org/tx/0x...   (taken by ...)
    mined in block 528xxxxx: ok; ...
    now: wallet 0.0xxxxx ETH, relay 0.000000 ETH

Profit taken while the line runs: stop, `withdraw 0.01` (a part), `payout`, `sudo systemctl start flip-base-v2`. A token left in the relay
that no position holds goes to the wallet with `base_v2_ops.py sweep 0xTOKEN` (a pulled pair's token is worth nothing). The cron entry
stays harmless (`sudo rm /etc/cron.d/flip-base-v2-roster` removes it).

### 13. The decisions (yours)

1. **Go live** (step 9): after three correct dry decisions. If the tolerant tier does not launch, nothing is lost by waiting.
2. **The funding**: 0.03 ETH covers the $5 test and the 0.02 stage; stage 3 needs 0.15-0.3 ETH in the relay.
3. **The first live trades risk one stake each** ($5) on the tier's reaction to an outsider. A halt (`exit: pulled` with no outsider before
   it, or a Burn within 10 blocks of our buy) answers it: the tier reacts; stop the line (step 12) and paste the trade. Do not resume it.
4. **The stake steps** (step 10): 0.002 -> 0.02 after 3 of 5 positive; 0.02 -> 0.05 -> 0.1 after 7 of 10 positive at +10% or better;
   beyond 0.1 only with `BASE_V2_STAKE_CAP_ETH` raised on a measured room.
5. **A tier ended for the day** (`stop`, what: tier: a Burn earlier than +220, a reaction on someone else's buy, a dump sell) is the engine
   protecting the stake; the band is widened or narrowed by you, from the `pull` and `outsider_buy` lines, never by it.
6. **A changed operator**: creations logged `skip` with `creator nonce`, `create address`, `code size`, `supply share` or `guard` are not
   traded; paste the reasons. The tier mix moves day to day (1.9 -> 2.1-2.2 -> 1.5 -> 1.4): the band is a setting, not a law.
7. **Taking profit out** (step 12): when and how much is yours; the relay needs the stake plus 0.0005 ETH per open position to keep trading.

The settings, their defaults and meanings: `docs/BASE_V2.md` section 5 and the comments in `/etc/flip/base_v2.env`; restart after a change.

## 4n. C-1 again (Nov 2, research/hunt_oct26/REPORT_C1.md)

The operator C-1 (a wave family, 4g) is live at about 116 router-pumped launches a day. Its trigger is unchanged; its launch price and
liquidity now vary (no pin), and the family gets the new exit `quiet_blocks` (sell once its router has not bought for 50 blocks, cap 200:
the Nov 2 evening correction below).
The flip-engine was left stopped with an empty relay (Oct 20): this brings it back for C-1 alone.

1. On the box: `cd ~/v2pons && git pull`, then the tests with the box's venv: `/opt/flip-venv/bin/python3 tests/test_engine.py | tail -3`
   (the last line `ok`, no traceback).
2. The family list, dry (one list: a family left out is dropped; the 2.4333 and 3.0 lines are gone, so c1 alone):

        sudo sed -i '/^FRONT_FAMILIES=/d' /etc/flip/engine.env; sudo tee -a /etc/flip/engine.env >/dev/null <<'EOF'
        FRONT_FAMILIES='[{"name":"c1","value_wei":0,"calldata_len":2276,"fee":100,"tick_spacing":1,"sqrt_p":"792280926924313289846529216293289","liq":"100000088127620690885293","bot_minout":1,"ahead_max_eth":0.5,"take_profit":9,"hold_blocks":200,"quiet_blocks":50,"stake_eth":0.002,"dry_run":true,"pin":false,"nonbot_halt":0,"trigger":{"router":"0xd6d35b56237a05afd4cd7e441226fefc3f78c4e6","selector":"e6cb474f","value_word":2,"token_word":8,"flag_word":7,"flag_value":0,"min_eth":0.005,"max_eth":10,"max_blocks":600}}]'
        EOF
        sudo systemctl start flip-engine
        sleep 10 && sudo python3 ~/v2pons/deploy/results.py | head -8

   The start line must list c1 with `quiet_blocks` 50, `hold_blocks` 200, `pin` false, `dry_run` true. The FRONT_* base line watches
   nothing useful now: `FRONT_BASE_DRY_RUN=1` keeps it dry.
3. Gate 1 (24 h, 100 triggers; or, the owner's fast path, 1-2 h: at least 5 `would_fire` for c1 an hour, their `would_sell` mostly
   "quiet" with `dry_ret` mostly positive, no `dry_ret` of -1 and no alarm, then on to the probe): `would_fire` lines with `fam` c1; `would_sell` with `why` starting "quiet" for most; dry mean +6% or
   better; dry exits after the pull 3% or fewer:

        sudo grep -E '"ev":"(would_fire|would_sell|trade_done)"' /var/log/flip/engine.jsonl | grep '"fam":"c1"' | tail -12 | cut -c1-260

4. Gate 2, the $5 probe: the relay needs the stake and the wallet gas. Stop the engine, `relay_ops.py deposit 0.03` and `status`
   (the commands in the relay_ops.py header), set `"dry_run":false` in the c1 object above, start. 50 trades: mean +4% or better, pulled
   before our sell 5% or fewer, our pools pulled within 100 blocks of our buy at most twice the 1.7% base. A pull before our sell in
   the first 10 trades: stop and look (`HALTED.front.c1` is the family's halt file).
5. Gate 3: `stake_eth` 0.006, then 0.012 (the engine's cap), a step a day while the live mean holds.

**Correction, Nov 2 evening.** The first two dry trades on the box sold flat at "quiet 20". The research's quiet exit was
mis-simulated (`c1lab.py` checked the clock only at swaps, and in C-1's pools the next swap is the router's next buy, so it never saw
the gap: its "quiet 20, +12.1%" was in effect hold 100). Re-tested per block (`c1exit.py`, `c1exit_168h.out`, 913 pumped pools):
the router now buys a median 30 blocks apart; quiet 20 makes +2.7% a trade, hold 100 +11.9% (19 pulled), **quiet 50 with a 200-block
cap +21.4% (19 pulled)**, which the list above now carries. The engine's quiet exit was right; its setting was not.

### 4n-b. The blocks from providers (BLOCK_SOURCE=rpc, Nov 2)

Robinhood's own feed refuses this box's address range (403, HANDOFF 16.x), and the Dwellir feed is not used. The engine reads the blocks
from providers' websockets instead: Alchemy's `alchemy_minedTransactions` stream (filtered to the PositionManager, the C-1 router and the
relay: about one message a second) about half a block behind the feed, and publicnode's and dRPC's newHeads with each full block, about
0.8 blocks behind, which back every transaction up. Sends stay on Robinhood's sequencer (`SEQ_URL`). `deploy/feedrace.py` measures the
sources from the box itself.

    sudo systemctl stop flip-engine
    sudo sed -i '/^BLOCK_SOURCE=/d; /^BLOCK_TX_WS=/d; /^BLOCK_WS_URLS=/d; /^RPC_URL=/d' /etc/flip/engine.env
    sudo nano /etc/flip/engine.env      # add these four lines, with your Alchemy key in the two Alchemy URLs:
        BLOCK_SOURCE=rpc
        BLOCK_TX_WS=wss://robinhood-mainnet.g.alchemy.com/v2/YOUR_KEY
        BLOCK_WS_URLS=wss://robinhood-rpc.publicnode.com,wss://robinhood.drpc.org
        RPC_URL=https://robinhood-mainnet.g.alchemy.com/v2/YOUR_KEY
    sudo systemctl start flip-engine
    sleep 90 && sudo grep -E '"ev":"(start|feed_connected|feed_error|flow)"' /var/log/flip/engine.jsonl | tail -6 | cut -c1-220

Three `feed_connected` lines (the tx stream and two heads), then a `flow` line a minute with `blocks` growing by about 600.

## 4o. The V3 crowd behind its routers (Nov 2, research/hunt_oct26/crowd_v3_836.out)

The V3 crowd line (4g's v3crowd: the 836-byte launches through the V3 PositionManager `0x73991a25`) is live at about 90 launches a day,
of which its crowd pumps about 48 through four routers. October's family bought in the launch block; this week the crowd's first buy comes
a median 61 blocks after the launch, and it never comes in half the pools, so buying at the launch would hold the empty ones to the cap.
The tested ride: buy behind the routers' first buy (landing + 2), sell at a take-profit of +9% or 100 blocks after our buy:
**+8.5% a trade on 335 pools, 302 won, 6 pulled (1.8%)** (`crowd_v3_836_fix.out`, 0.0058 ETH, our own impact and the pool's fee
included). Hold 100 makes +10.9% but 23 pulled (7%); a quiet exit does worse here (quiet 20 +4.4%, quiet 40 cap 200 +7.6%). The
first run's "+10.2% at quiet 20" carried C-1's simulation error (4n's correction). It reacts to outsiders more than C-1 (real-size outside buys pulled within 100 blocks 18% against 4%; in our slot 2 of 13,
and 12 of those 13 got out).

The family is a V3 one with `"wave":true` (the engine change of this date): armed at the launch, nothing fired there; the trigger is
a buy through one of `routers` (the call shapes and the token's buy path, as v3crowd's trigger reads them: 149 of 151 live buys read, no
sell taken for a buy); `hold_blocks` from our buy and `take_profit` (0.09: +9% after gas) as for any wave family, `quiet_blocks` left
out; `exit_after_blocks` does not apply. The take-profit reads the engine's price copy, which counts buys only: the crowd's own sells
are not in it, so a dry or live take-profit may fire with the real price under +9%. It
replaces v3crowd (both launch through the same PositionManager). The list on the box, C-1 and the V3 crowd, both dry:

    sudo sed -i '/^FRONT_FAMILIES=/d' /etc/flip/engine.env; sudo tee -a /etc/flip/engine.env >/dev/null <<'EOF'
    FRONT_FAMILIES='[{"name":"c1","value_wei":0,"calldata_len":2276,"fee":100,"tick_spacing":1,"sqrt_p":"792280926924313289846529216293289","liq":"100000088127620690885293","bot_minout":1,"ahead_max_eth":0.5,"take_profit":9,"hold_blocks":200,"quiet_blocks":50,"stake_eth":0.002,"dry_run":true,"pin":false,"nonbot_halt":0,"trigger":{"router":"0xd6d35b56237a05afd4cd7e441226fefc3f78c4e6","selector":"e6cb474f","value_word":2,"token_word":8,"flag_word":7,"flag_value":0,"min_eth":0.005,"max_eth":10,"max_blocks":600}},{"name":"v3wave","dex":"v3","wave":true,"target":"0x73991a25c818bf1f1128deaab1492d45638de0d3","value_wei":0,"calldata_len":836,"fee":100,"tick_spacing":1,"hold_blocks":100,"take_profit":0.09,"stake_eth":0.002,"ahead_max_eth":0.5,"dry_run":true,"pin":false,"nonbot_halt":0,"trigger":{"routers":["0x7feb3ecbacbd0cc23ec46659d541636d58749a97","0x80e49ed118b932d9538ec817ef8b29fbac31e080","0xaf9d6fa019328d8cf8598d0d5be22cc6622b09f1","0xfc7241d4356564e32b16e8e4838c648efceb8144"],"shapes":[{"selector":"3593564c","calldata_len":484,"value_word":9},{"selector":"a0193551","calldata_len":452,"value_word":8},{"selector":"49f74a5d","calldata_len":452,"value_word":8}],"token_anywhere":true,"min_eth":0.001,"max_eth":10,"max_blocks":600}}]'
    EOF
    sudo systemctl restart flip-engine
    sleep 10 && sudo grep -E '"ev":"(start|alarm)"' /var/log/flip/engine.jsonl | tail -2 | cut -c1-300

The start line lists both, v3wave with `"dex":"v3"`, `"wave":true` and its four routers in `trigger`. Its dry trades are `armed` (`fam`
v3wave), `would_fire`, `would_sell` ("take profit: ..." or "deadline: our buy + 100 ...") and `trade_done` with `dry_ret`:

    sudo grep -E '"ev":"(would_fire|would_sell|trade_done)"' /var/log/flip/engine.jsonl | grep '"fam":"v3wave"' | tail -12 | cut -c1-260

`dry_ret` counts buys only (the crowd's sells and a pull are not in the price copy), as C-1's: it checks the engine's entry and exit, the
research's numbers check the money. If the crowd moves to new routers, v3wave stops firing (its pools are armed, then "wave: no trigger
within the family's window"): find them with `research/hunt_oct26/allfront.py` and add them to `routers`.

**Live** needs the V3 relay (4j: deployed with WALLET as owner, `RELAY_V3` and `RELAY_V3_CODEHASH` set, funded), then 4j's snippet with
`v3wave live`. A live v3wave pool's sell is checked once it is on the chain (the feed at launch + 2; asked again every 5 blocks after an
RPC failure), whatever `V3_SELL_CHECK`; a trigger before the verdict holds the fire up to 3 blocks; a refusal ("v3: the token cannot be
sold") or no verdict is no trade. Every live stake is capped at `V3_STAKE_CAP_ETH` (0.004 ETH unless raised, at most 0.012). Gates: dry
first (the owner's fast path: 5 or more `would_fire` an hour, `would_sell` mostly "quiet", `dry_ret` mostly positive, no alarm); then
0.002 ETH for 50 trades with mean +4% or better and pulled before our sell 5% or fewer (its halt file `HALTED.front.v3wave`); a pull
before our sell in the first 10: stop and look.

## 4o. The fee-0 line (Nov 17, research/hunt_oct26/REPORT_FEE0.md)

A separate engine (`src/fee0_engine.py`, service `flip-fee0`) with its own settings (`/etc/flip/fee0.env`), wallet, relay, log
(`/var/log/flip/fee0.jsonl`) and halt file (`/var/log/flip/FEE0_HALTED`). It touches nothing of flip-engine, flip-bnb or flip-base,
and never uses flip-engine's wallet: each process keeps its own nonces. It reads the chain by polling the RPC's logs (no feed). It buys
behind the crowd's first buy of 0.02 ETH or more in each launch of the line, and sells at +8%, at -5%, after 2000 blocks, or at once on a
pull. Every pool is checked first: the launcher's code, then a simulated buy and sell of the stake through the relay. A pool that fails
either check is never traded.

1. On the box: `cd ~/v2pons && git pull`, then `/opt/flip-venv/bin/python3 tests/test_fee0_engine.py | tail -1`: it must print
   `14 tests passed`.
2. Install and dry run: `sudo bash deploy/fee0_setup.sh`. This writes `/etc/flip/fee0.env` (DRY_RUN=1) on the first run only, then
   starts `flip-fee0`. If the box has its own RPC (an Alchemy URL in engine.env), put the same URL in fee0.env's `RPC_URL`: it is
   faster than the public one and has a higher rate limit. Then watch:

        sudo grep -E '"ev":"(armed|check|trigger|would_fire|exit|settled|skip|alarm|status)"' /var/log/flip/fee0.jsonl | tail -20 | cut -c1-260

   Each launch shows `armed`, then a `check` with `launcher` ok, then a `check` with `exit` ok (a round trip of about -0.00%). When the
   crowd buys, you see `trigger` and `would_fire`, then `exit` (take profit / stop loss / the cap) and `settled` with `ret`. In `trigger`,
   `seen_late` is how many blocks after the crowd's buy the engine saw it: it should stay at 5 or fewer (the edge fades past about 10).
   **Gate 1**: 10 or more `settled`, mean `ret` +3% or better, no `alarm`, `seen_late` mostly 5 or under.
3. The wallet (once): `sudo /opt/flip-venv/bin/python3 deploy/new_wallet.py /etc/flip/fee0.env`. It prints only the address. Send about
   $15 of ETH to it on Robinhood Chain (chain 4663).
4. The relay (once): stop the engine first, then deploy it from the new wallet:

        sudo systemctl stop flip-fee0
        sudo FLIP_ENV=/etc/flip/fee0.env FLIP_SERVICE=flip-fee0 /opt/flip-venv/bin/python3 deploy/relay_deploy.py --write-env

   It must print `matches the artifact`, `owner() == wallet ok` and `pm() ok`. If its simulated buy says no pool was found, that is
   fine (that step looks for the old operator's pools).
5. The stake: `sudo FLIP_ENV=/etc/flip/fee0.env FLIP_SERVICE=flip-fee0 /opt/flip-venv/bin/python3 deploy/relay_ops.py deposit 0.006`,
   then the same command with `status`. That is three $5 stakes; leave about 0.002 ETH in the wallet for gas.
6. **Gate 2, live at $5**: `sudo sed -i 's/^DRY_RUN=1/DRY_RUN=0/' /etc/flip/fee0.env && sudo systemctl start flip-fee0`. The start line
   must show `dry_run` false, your `relay`, and `relay_eth` 0.006. Each trade then logs `fire`, `landed` (with `late`: how many blocks
   after the crowd's buy ours went in), `exit`, `settled`. The first 20 trades must average +3% or better. The engine stops itself (it
   writes `FEE0_HALTED`) if a sell fails twice or comes back with under half of what the pool's price said. If that happens, look at the
   log before removing the file.
7. Stop: `sudo systemctl stop flip-fee0`. A position open at that moment stays in the relay and is sold at the next live start. The
   money: `relay_ops.py withdraw` then `payout`, with the same FLIP_ENV / FLIP_SERVICE in front.
8. Stake steps: after 10-20 good trades, raise `STAKE_ETH` (and the deposit): $5, then 0.1, 0.5 and 1 ETH. `STAKE_ETH` above
   `STAKE_CAP_ETH` is refused: 0.3 unless set, and never above 1.0 (Nov 28: pools of 5-8 ETH launches take about 1 ETH with our own buy
   inside the crowd's own range; REPORT_FEE0 "Nov 28"). Scale the daily stop and count with it: at 1 ETH, for example
   `STAKE_CAP_ETH=1`, `DAILY_STOP_USD=600` (about two bad days' worth of stops), `MAX_TRADES_PER_DAY=100` (the line ran about 50 a day
   Nov 24-28). The relay must hold at least the stake.

## 5. Daily

Everything in one screen (the engine's state, every launch it saw, every trade with its result and whether the pull came first, the
totals, the money):

    sudo python3 ~/v2pons/deploy/results.py            # the last 24 hours; add a number for more hours: results.py 72

Its `LINES` table, under the header, has one row per front line (v2.433, c1, v3.0, v3crowd): LIVE or dry, the stake (the auto stake
and its ceiling, or fixed), then trades and $ after gas over the last hour, today (UTC), the report's window and every log kept; under
it each line's share of winners, $ a trade, average and worst return, and the operator's pulls. Follow is not shown (it is off).
The engine reads today's trades back from its log when it starts, so a restart keeps each strategy's daily cap and stop.
A stop or restart (`systemctl stop/restart`) is safe mid-trade: on SIGTERM the engine starts no new trade, lets the open one sell
on schedule and settle (front's pull check included), then exits (`stopping`, then `stopped` in the log; at most `STOP_WAIT_S`, 40 s,
after which an open trade is logged as an alarm).

    sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_ops.py status
    sudo /opt/flip-venv/bin/python3 ~/v2pons/src/score.py /var/log/flip/engine.jsonl 24

Stop and withdraw everything:

    sudo systemctl stop flip-engine && sudo /opt/flip-venv/bin/python3 ~/v2pons/deploy/relay_ops.py withdraw

## 6. What this is not

A second Pons engine. It is a side bet on one operator's habits, three days old on Oct 8, which that operator can end at any time by
changing its fee, its launcher or its reaction. The test costs about $15-30 of risk and tells us which.
