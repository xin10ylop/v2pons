#!/usr/bin/env python3
"""base2433.py HOURS [FEE TS]: the v4 launch line on Base that carries the 2.433 token code (native ETH pools, fee 5000, tick spacing 100,
no hook). Is it a seat like Robinhood's 2.433 line was (an outsider buys early, sells into the operator's bot buying, and the pool is
not pulled on it), or a trap like its 3.0 / 5.0 lines (pulled within blocks of an outside buy)?

For every such pool launched in the last HOURS (followed WIN blocks, or to its pull):
  launch       value, sender (and its nonce), target and selector, token code hash, liquidity added
  life         blocks to the pull, buys and ETH in, the first buy after the launch block
  who          every swap's sender (tx.from) and target (tx.to); the fleet = senders in a quarter of the pools or more
  outsiders    buys by everyone else: size, blocks from the buy to the pull, whether they sold before it and at what return
  baseline     how often a random moment in a pulled pool's life is within 10 / 30 blocks of its pull
  seat         paper trade: buy STAKE at launch + k (state at the end of block bn+k-1), sell h blocks later into the pool's state then,
               fee 0.5% both ways, -100% on a pull; our own buy's impact included
Read-only. Output: base2433_*.out."""
import os, sys, collections, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../src"))
import hlib as H, v4math, watchfee0 as W
from eth_utils import keccak

HOURS = float(sys.argv[1]); FEE = int(sys.argv[2]) if len(sys.argv) > 2 else 5000; TS = int(sys.argv[3]) if len(sys.argv) > 3 else 100
C = H.CH[os.environ.get("CHAIN", "base")]; url = C["rpc"]; PM = C["pm"]; SPAN = C["span_addr"]
BT = float(os.environ.get("BLOCK_S", "2")); WIN = int(os.environ.get("WIN", "3600")); STAKE = int(float(os.environ.get("STAKE", "0.05")) * 1e18)
HOOK = os.environ.get("HOOK", "0x" + "0" * 40).lower()                 # a hook address or its prefix; default no hook
TOK2433 = "63ad5291cdef5d82cddf8e5d8d4c48bd6ad1de2394616ab66a6c6c6cceae63bb"
head = int(H.rpc(url, "eth_blockNumber", []), 16)
sg = W.sg


def logs(lo, hi, topics):
    out = []
    for a in range(lo, hi + 1, SPAN):
        out += H.rpc(url, "eth_getLogs", [{"fromBlock": hex(a), "toBlock": hex(min(hi, a + SPAN - 1)), "address": PM, "topics": topics}]) or []
    return out


lo = head - int(HOURS * 3600 / BT)
init = logs(lo, head - 30, [W.T_INIT4])
fam = collections.defaultdict(list)
for l in init:
    d = l["data"][2:]
    if l["topics"][2] != "0x" + "0" * 64 or int(d[0:64], 16) != FEE or H.i256(d[64:128]) != TS or not ("0x" + d[128 + 24:192]).startswith(HOOK):
        continue
    fam[int(d[192:256], 16)].append((l["topics"][1], int(l["blockNumber"], 16), l["transactionHash"], "0x" + l["topics"][3][-40:]))
print(f"{os.environ.get('CHAIN', 'base')}: native fee {FEE} ts {TS} hook {HOOK} launches in the last {HOURS:g} h, by launch price:")
for sp, v in sorted(fam.items(), key=lambda kv: -len(kv[1])):
    print(f"   sqrtP {sp}  {len(v)} launches")
pools = [x for v in fam.values() for x in v]
pools.sort(key=lambda x: x[1])
if not pools:
    sys.exit()

# launches: tx, sender nonce, token code
lt = H.batch(url, [("eth_getTransactionByHash", [p[2]]) for p in pools], size=50, workers=4, tries=8)
lt = [t or H.rpc(url, "eth_getTransactionByHash", [p[2]]) for p, t in zip(pools, lt)]
codes = H.batch(url, [("eth_getCode", [p[3], "latest"]) for p in pools], size=50, workers=4, tries=8)
vals = collections.Counter(round(int(t["value"], 16) / 1e18, 7) for t in lt if t)
print(f"\nlaunch values: {vals.most_common(8)}")
print(f"launch targets/selectors: {collections.Counter(((t['to'] or '')[:10], t['input'][:10]) for t in lt if t).most_common(4)}")
print(f"launch senders: {len({t['from'] for t in lt if t})} distinct for {len(lt)} launches; nonce median {st.median(int(t['nonce'], 16) for t in lt if t):.0f}")
ch = collections.Counter((keccak(hexstr=c).hex() if c and c != "0x" else "-") for c in codes)
print(f"token code hashes: {[(h[:8] + (' = 2.433 TOKEN CODE' if h == TOK2433 else ''), n) for h, n in ch.most_common(4)]}; token addresses ending 777: "
      f"{sum(p[3].endswith('777') for p in pools)}/{len(pools)}")

P = []
for (pid, bn, tx, tok), t in zip(pools, lt):
    hi = min(head, bn + WIN)
    sw = logs(bn, hi, [W.T_SWAP4, pid]); ml = logs(bn, hi, [W.T_ML, pid])
    adds = [m for m in ml if sg(m["data"][2 + 128:2 + 192]) > 0 and int(m["blockNumber"], 16) == bn]
    pull = min((int(m["blockNumber"], 16) for m in ml if sg(m["data"][2 + 128:2 + 192]) < 0), default=None)
    L0 = sum(sg(m["data"][2 + 128:2 + 192]) for m in adds)
    ev = sorted((int(s["blockNumber"], 16), int(s["logIndex"], 16), -sg(s["data"][2:66]), int(s["data"][2:][128:192], 16), int(s["data"][2:][192:256], 16), s["transactionHash"]) for s in sw)
    P.append(dict(pid=pid, bn=bn, tok=tok, pull=pull, ev=ev, L0=L0, sp0=next(k for k, v in fam.items() if any(x[0] == pid for x in v)),
                  lw=t["from"].lower() if t else None, val=int(t["value"], 16) / 1e18 if t else 0))
hashes = sorted({e[5] for p in P for e in p["ev"]})
frm, to = {}, {}
for i in range(0, len(hashes), 500):
    for h, x in zip(hashes[i:i + 500], H.batch(url, [("eth_getTransactionByHash", [h]) for h in hashes[i:i + 500]], size=50, workers=4, tries=8)):
        frm[h] = x["from"].lower() if x else None; to[h] = (x["to"] or "").lower() if x else None
for h in [h for h in hashes if frm.get(h) is None]:                    # the public RPCs drop some batch answers: retry one by one
    for _ in range(4):
        x = H.rpc(url, "eth_getTransactionByHash", [h])
        if x:
            frm[h] = x["from"].lower(); to[h] = (x["to"] or "").lower(); break
print(f"swap transactions: {len(hashes)}, sender unknown for {sum(frm.get(h) is None for h in hashes)}")
seen = collections.Counter()
for p in P:
    for u in {frm.get(e[5]) for e in p["ev"]}:
        seen[u] += 1
fleet = {u for u, n in seen.items() if n >= max(3, len(P) / 4)}
pulled = [p for p in P if p["pull"]]
life = [p["pull"] - p["bn"] for p in pulled]
print(f"\npools {len(P)}; pulled within {WIN} blocks: {len(pulled)}; life to the pull: median {st.median(life) if life else 0:.0f} blocks "
      f"({st.median(life) * BT / 60 if life else 0:.1f} min), range {min(life) if life else 0}-{max(life) if life else 0}")
buys = [sum(e[2] for e in p["ev"] if e[2] > 0 and e[0] > p["bn"]) / 1e18 for p in P]
print(f"ETH bought per pool after the launch block: median {st.median(buys):.2f}, mean {st.mean(buys):.2f}")
first = [next((e[0] - p["bn"] for e in p["ev"] if e[0] > p["bn"] and e[2] > 0), None) for p in P]
print(f"first buy after the launch block at +{st.median([f for f in first if f is not None]) if any(f is not None for f in first) else '-'} blocks (median)")
print(f"fleet: {len(fleet)} senders in {max(3, len(P) / 4):.0f}+ pools; top senders by pools: "
      f"{[((u or '?')[:10], n) for u, n in seen.most_common(6)]}")
tgt = collections.Counter(to.get(e[5]) for p in P for e in p["ev"] if e[2] > 0)
print(f"buy targets: {[(a[:10], n) for a, n in tgt.most_common(5)]}")
lwsell = [sum(-e[2] for e in p["ev"] if frm.get(e[5]) == p["lw"] and e[2] < 0) / 1e18 for p in P]
print(f"launch wallet sells per pool: median {st.median(lwsell):.2f} ETH")

rows = []
for p in P:
    for b, i, eth, sp, L, h in p["ev"]:
        u = frm.get(h)
        if u is None or u in fleet or u == p["lw"] or eth <= 0 or b <= p["bn"]:
            continue
        sells = [e for e in p["ev"] if frm.get(e[5]) == u and e[2] < 0 and e[0] >= b and (p["pull"] is None or e[0] <= p["pull"])]
        rows.append(dict(eth=eth / 1e18, gap=(p["pull"] - b) if p["pull"] else None, sold=bool(sells), back=sum(-e[2] for e in sells) / 1e18, u=u, at=b - p["bn"]))
print(f"\noutsider buys: {len(rows)} from {len({r['u'] for r in rows})} senders")
for lo_, hi_, name in ((0, 0.001, "dust <0.001"), (0.001, 0.05, "0.001-0.05"), (0.05, 999, "0.05+")):
    r = [x for x in rows if lo_ <= x["eth"] < hi_]
    if not r:
        continue
    g = [x["gap"] for x in r if x["gap"] is not None]
    print(f"   {name:12s} n {len(r):4d} | pulled within 10 blocks {sum(x <= 10 for x in g) / len(r):4.0%}, within 30 {sum(x <= 30 for x in g) / len(r):4.0%},"
          f" never {sum(x['gap'] is None for x in r) / len(r):4.0%} | sold before the pull {sum(x['sold'] for x in r) / len(r):4.0%}"
          f" | at launch + median {st.median(x['at'] for x in r):.0f}")
if life:
    pts = [(p, b) for p in pulled for b in range(p["bn"] + 1, p["pull"] + 1, 5)]
    print(f"baseline: a random moment in a pulled pool's life is within 10 blocks of its pull {sum(p['pull'] - b <= 10 for p, b in pts) / len(pts):.0%},"
          f" within 30 {sum(p['pull'] - b <= 30 for p, b in pts) / len(pts):.0%}")
byu = collections.defaultdict(lambda: [0.0, 0.0])
for x in rows:
    byu[x["u"]][0] += x["eth"]; byu[x["u"]][1] += x["back"]
print("outsiders by ETH in: " + ", ".join(f"{u[:10]} in {a:.3f} back {b:.3f}" for u, (a, b) in sorted(byu.items(), key=lambda kv: -kv[1][0])[:8]))


def state(p, b):
    """(sqrtP, L) at the end of block b"""
    sp, L = p["sp0"], p["L0"]
    for e in p["ev"]:
        if e[0] > b:
            break
        sp, L = e[3], e[4]
    return sp, L


HOLDS = [int(x) for x in os.environ.get("HOLDS", "3,6,10,20,50").split(",")]
print("\noutsider buys, each: ETH, at launch +, blocks to the pull, sold back")
for x in sorted(rows, key=lambda x: x["gap"] if x["gap"] is not None else 1e9):
    print(f"   {x['u'][:10]} {x['eth']:.5f} ETH at +{x['at']:<5d} pull {('+' + str(x['gap'])) if x['gap'] is not None else 'never':>7s} back {x['back']:.5f}")
cum = collections.defaultdict(list)
for p in P:
    tot = 0.0; marks = {}
    for e in p["ev"]:
        if e[0] > p["bn"]:
            for m in (10, 30, 100, 300, 1000):
                if e[0] - p["bn"] > m and m not in marks:
                    marks[m] = tot
            tot += e[2] / 1e18
    for m in (10, 30, 100, 300, 1000):
        cum[m].append(marks.get(m, tot))
print("\nnet ETH into the pool after the launch block, by launch + blocks (median over pools): "
      + ", ".join(f"+{m}: {st.median(v):.2f}" for m, v in cum.items()))
p = P[len(P) // 2]
print(f"sample pool {p['pid'][:12]} launch {p['bn']} pull +{(p['pull'] - p['bn']) if p['pull'] else '-'}: first swaps (block +, ETH, sender, target)")
for e in p["ev"][:25]:
    print(f"   +{e[0] - p['bn']:<5d} {e[2] / 1e18:+.5f} {(frm.get(e[5]) or '?')[:10]} {(to.get(e[5]) or '?')[:10]}{' launch wallet' if frm.get(e[5]) == p['lw'] else ''}")
print("\nevery buy in launch +1..+20, all pools: (sender, pools it bought in, ETH, block +, target)")
early = collections.Counter()
for p in P:
    for e in p["ev"]:
        if p["bn"] < e[0] <= p["bn"] + 20 and e[2] > 0:
            u = frm.get(e[5]); early[(round(e[2] / 1e18, 5), e[0] - p["bn"], (to.get(e[5]) or "")[:10])] += 1
            if u not in fleet:
                print(f"   non-fleet {u[:10]} in {seen[u]} pools, {e[2] / 1e18:.5f} ETH at +{e[0] - p['bn']} via {(to.get(e[5]) or '')[:10]}")
print("   early buys by (ETH, block +, target): " + str(early.most_common(8)))
if os.environ.get("NONCES"):
    us = sorted({x["u"] for x in rows})
    for u, n, b in zip(us, H.batch(url, [("eth_getTransactionCount", [u, "latest"]) for u in us], size=50, workers=4, tries=8),
                       H.batch(url, [("eth_getBalance", [u, "latest"]) for u in us], size=50, workers=4, tries=8)):
        print(f"   outsider {u} nonce {int(n, 16)} balance {int(b, 16) / 1e18:.5f} ETH, in {seen[u]} pools")
print(f"\nseat, paper, {STAKE / 1e18:g} ETH: buy at launch + k, sell h blocks later (fee {FEE / 1e4:g}% each way; -100% on a pull)")
for k in (1, 2, 3, 5, 10):
    line = f"   +{k:<3d}"
    for hold in HOLDS:
        r = []
        for p in P:
            if p["L0"] <= 0 or (p["pull"] is not None and p["pull"] <= p["bn"] + k):
                continue
            sp, L = state(p, p["bn"] + k - 1)
            q = v4math.buy_out_int(sp, L, STAKE, FEE)
            sb = p["bn"] + k + hold
            if p["pull"] is not None and p["pull"] <= sb:
                r.append(-1.0); continue
            sp2, L2 = state(p, sb - 1)
            spx = int(v4math.sqrt_after_buy(sp2, L2, STAKE * (1e6 - FEE) / 1e6))
            r.append(v4math.sell_out_int(spx, L2, q, FEE) / STAKE - 1)
        if r:
            line += f" | h{hold:<3d} n {len(r):3d} mean {st.mean(r):+6.1%} won {sum(x > 0 for x in r):3d}"
    print(line)
