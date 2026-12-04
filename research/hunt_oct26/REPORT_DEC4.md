# Dec 4: what came back (Robinhood and Base, Nov 28 - Dec 4)

Launch census of the last 6 days on both chains (`census6d_rh_dec4.out`, `census6d_base_dec4.out`), then the outsider test on the two
new lines (`base2433.py`).

## The 2.433 token code is on Base, and it is a trap

- **The line:** Base, Uniswap v4, native ETH, fee 5000 / tick spacing 100, no hook, one launch price (sqrtP 1200247827855248915842804089732323),
  4.0 ETH per launch, multicall `0xac9650d8` to the PositionManager. Every token is the 2.433 line's 1,526-byte code (`63ad5291…`) at an
  address ending in 777. A fresh wallet per launch (nonce about 31). About 30 launches a day, steady since at least Nov 28.
- **Its life:** a fleet of 61 wallets buys through one router (`0x987d5db8…`) from about launch + 60 blocks: about 0.2 ETH by +100, 0.8 by
  +300, 2.2 by +1000. The launch wallet then pulls, at a median of +1176 blocks (39 minutes), between +171 and +2097. 32 of 33 pools were
  pulled.
- **Decoys:** in 27 of 33 pools a throwaway wallet (nonce 4-5, now empty, one pool each) buys exactly 0.0001 ETH at launch + 8 through
  the Universal Router.
- **The detector:** every outside buy of 0.00013 ETH or more was followed by the pull within 11 blocks (8 of 8: 3, 3, 4, 4, 4, 6, 6 and
  11 blocks). The two outside buys under 0.0001 ETH were not (58 and 239 blocks). A random moment in a pool's life is within 10 blocks of
  its pull 1% of the time. So the line pulls on any outside buy above about 0.0001 ETH, its decoys' size.
- **So the paper seat is not real:** buying at launch + 1..10 and selling 200 blocks later would win in 32 of 33 pools (+20%), but only
  because nobody outside is allowed to hold. No outside buyer bought before + 165, so an earlier buy is untested. The only test is a
  live dust buy (0.0002 ETH at launch + 2) watched for a pull within about 10 blocks, and the evidence says it will be pulled.

## The fee-0 line on Robinhood is back

53, 25, 80, 142, 104 and 67 launches a day, Nov 29 - Dec 4 (6 days, block-time labels approximate). Same launcher selector `d27d1e00`,
price and pool shape, so the engine would still arm on it. Not re-backtested here (see REPORT_FEE0: about +4.7% a trade at 0.5 ETH over
12 days, very uneven).

## New on Robinhood since Dec 1: a hooked launchpad

- Native ETH, fee 0, tick spacing 200, hook `0xb4961096…`; launched through `0x134216de…` with `0xf7c32e02`; about 170 a day since Dec 1.
- A public launchpad, not an operator's line: a different fresh creator for every token (nonce 0), creator buys of 0.0005-0.11 ETH,
  different token code each time, no pulls in 49 pools over 3 hours, 542 outside buyers, half of whom sold.
- It is memecoin sniping: the crowd puts a median 0.04 ETH into a pool. A few run (one buyer turned 0.49 ETH into 5.5), most do not. The
  paper seat (+7% at 50 blocks) uses single-range pool math that a hook pool may not follow, so it is not a number to trade on.

## Unchanged

The 2.433 operator's 3.0 and 5.0 ETH lines on Robinhood still run (about 150-260 launches a day each) and still pull on outsiders
(REPORT_FEE0, Nov 28). The 2.433 line itself (2.4333285 ETH on Robinhood) has not come back.
