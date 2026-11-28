#!/usr/bin/env python3
"""lineoutsiders.py FEE TS SQRTP HOURS: does one Robinhood v4 launch line (native pools of fee FEE, tick spacing TS, launch sqrtPriceX96
SQRTP, no hook) still pull on outside buyers? Its pools launched in the last HOURS (each followed to its pull or 6000 blocks): every swap's
buyer (the transaction's sender), the fleet (senders in a quarter of the pools or more, at least 3) and the outsiders (everyone else).
For each outsider buy: its size, the blocks from it to the pool's pull, and whether that outsider sold before the pull. A pull that
follows outsider buys within a few blocks far more often than the line's normal life explains is a detector; a seat has none. Read-only."""
import os, sys, collections, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hlib as H, watchfee0 as W

FEE, TS, SQ, HOURS = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
url = W.url; head = int(H.rpc(url, "eth_blockNumber", []), 16); WIN = 6000
init = W.getlogs(head - int(HOURS * 36000), head - 200, [W.T_INIT4], W.PM)
pools = [(l["topics"][1], int(l["blockNumber"], 16)) for l in init if l["topics"][2] == "0x" + "0" * 64 and int(l["data"][2:66], 16) == FEE
         and H.i256(l["data"][66:130]) == TS and int(l["data"][2 + 128 + 24:2 + 192], 16) == 0 and int(l["data"][2 + 192:2 + 256], 16) == SQ]
print(f"line fee {FEE} ts {TS} sqrtP {str(SQ)[:12]}..: {len(pools)} pools in the last {HOURS:g} h", flush=True)
P = []
for pid, bn in pools:
    hi = min(head, bn + WIN)
    sw = W.getlogs(bn, hi, [W.T_SWAP4, pid], W.PM); ml = W.getlogs(bn + 1, hi, [W.T_ML, pid], W.PM)
    pull = min((int(m["blockNumber"], 16) for m in ml if W.sg(m["data"][2 + 128:2 + 192]) < 0), default=None)
    P.append(dict(pid=pid, bn=bn, pull=pull, sw=[(int(s["blockNumber"], 16), int(s["logIndex"], 16), -W.sg(s["data"][2:66]), s["transactionHash"]) for s in sw]))
hashes = sorted({s[3] for p in P for s in p["sw"]})
frm = {}
for i in range(0, len(hashes), 500):
    for h, x in zip(hashes[i:i + 500], H.batch(url, [("eth_getTransactionByHash", [h]) for h in hashes[i:i + 500]], size=50, workers=4, tries=8)):
        frm[h] = x["from"].lower() if x else None
seen = collections.Counter()
for p in P:
    for u in {frm.get(s[3]) for s in p["sw"]}:
        seen[u] += 1
fleet = {u for u, n in seen.items() if n >= max(3, len(P) / 4)}
pulled = [p for p in P if p["pull"]]
life = [p["pull"] - p["bn"] for p in pulled]
print(f"fleet: {len(fleet)} senders; pools pulled {len(pulled)}/{len(P)}, life to the pull median {st.median(life) if life else 0:.0f} blocks", flush=True)
rows = []
for p in P:
    for b, i, eth, h in p["sw"]:
        u = frm.get(h)
        if u in fleet or eth <= 0 or b <= p["bn"]:
            continue
        sold = any(frm.get(s[3]) == u and s[2] < 0 and (p["pull"] is None or s[0] <= p["pull"]) for s in p["sw"] if s[0] >= b)
        rows.append(dict(eth=eth / 1e18, gap=(p["pull"] - b) if p["pull"] else None, sold=sold, u=u, at=b - p["bn"]))
print(f"outsider buys: {len(rows)} from {len({r['u'] for r in rows})} senders")
for lo, hi, name in ((0, 0.001, "dust <0.001"), (0.001, 0.05, "0.001-0.05"), (0.05, 99, "0.05+")):
    r = [x for x in rows if lo <= x["eth"] < hi]
    if not r:
        continue
    g = [x["gap"] for x in r if x["gap"] is not None]
    print(f"   {name:12s} n {len(r):4d} | pulled within 10 blocks {sum(x <= 10 for x in g) / len(r):4.0%}, within 30 {sum(x <= 30 for x in g) / len(r):4.0%},"
          f" never pulled {sum(x['gap'] is None for x in r) / len(r):4.0%} | the buyer sold before the pull {sum(x['sold'] for x in r) / len(r):4.0%}"
          f" | bought at launch + median {st.median(x['at'] for x in r):.0f}")
if life:
    rand = [sum(1 for p in pulled for b in range(p["bn"] + 1, p["pull"] + 1, 25) if p["pull"] - b <= 10) / max(1, sum(1 for p in pulled for b in range(p["bn"] + 1, p["pull"] + 1, 25)))]
    print(f"baseline: a random moment in a pulled pool's life is within 10 blocks of its pull {rand[0]:.0%} of the time")
