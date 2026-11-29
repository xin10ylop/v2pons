#!/usr/bin/env python3
"""regime.py HOURS: does the fee-0 trade only pay while its crowd is deep, and can a rule that sees only the past tell when to sit out?

For every fee-0 launch in the last HOURS (pools followed 2000 blocks; cached in the scratchpad like earlyentry.py): the trade's return
(behind the first crowd buy of 0.02 ETH+, landing 3 blocks late, +8% / -5% / cap 2000, sells 3 blocks late, our own price impact
included, at STAKE ETH) and the crowd's gross buys in the pool's first 2000 blocks.
Then the rules, each deciding from pools whose 2000 blocks ended before this trade's trigger:
  depth K T     trade only if the median crowd gross buys of the last K finished pools is at least T ETH
  streak K      trade only if the mean return of the last K finished trades is positive
Prints the return by UTC hour, by day, and each rule's trades, mean, and ETH a day. Read-only."""
import os, sys, pickle, statistics as st, collections, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../src"))
import hlib as H, v4math, watchfee0 as W

HOURS = float(sys.argv[1]); WIN = 2000; LAG = 3; GAS = W.GAS; SP = 2505036234966386302045715536678303
STAKE = int(float(os.environ.get("STAKE", "0.5")) * 1e18)
CACHE = os.environ.get("CACHE", "/tmp/claude-0/-home-user-v2pons/48f7dd16-3073-5667-9085-af9d544164ac/scratchpad/fee0cache.pkl")
url = W.url; head = int(H.rpc(url, "eth_blockNumber", []), 16)
cache = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
init = W.getlogs(head - int(HOURS * 36000), head - WIN - 100, [W.T_INIT4], W.PM)
fam = [(l["topics"][1], int(l["blockNumber"], 16)) for l in init if l["topics"][2] == "0x" + "0" * 64 and int(l["data"][2:][128 + 24:192], 16) == 0
       and int(l["data"][2:][0:64], 16) == 0 and H.i256(l["data"][2:][64:128]) == 60 and int(l["data"][2:][192:256], 16) == SP]
print(f"{len(fam)} launches in {HOURS:g} h", flush=True)
for i, (pid, bn) in enumerate(fam):
    if pid in cache:
        continue
    sw = W.getlogs(bn, bn + 6000, [W.T_SWAP4, pid], W.PM); ml = W.getlogs(bn + 1, bn + 6000, [W.T_ML, pid], W.PM)
    pull = min((int(m["blockNumber"], 16) for m in ml if W.sg(m["data"][2 + 128:2 + 192]) < 0), default=None)
    ev = sorted((int(s["blockNumber"], 16), int(s["logIndex"], 16), -W.sg(s["data"][2:66]), int(s["data"][2:][128:192], 16), int(s["data"][2:][192:256], 16)) for s in sw)
    cache[pid] = {"bn": bn, "ev": ev, "pull": pull}
    if i % 25 == 24:
        pickle.dump(cache, open(CACHE, "wb")); print(f"  fetched {i + 1}/{len(fam)}", flush=True)
pickle.dump(cache, open(CACHE, "wb"))
# block times: one header per launch
ts = {}
bl = sorted({bn for _, bn in fam})
for i in range(0, len(bl), 200):
    for b, x in zip(bl[i:i + 200], H.batch(url, [("eth_getBlockByNumber", [hex(b), False]) for b in bl[i:i + 200]], size=50, workers=4, tries=8)):
        ts[b] = int(x["timestamp"], 16) if x else None


def ride(c, tp=0.08, stop=0.05, cap=2000):
    bn, ev, pull = c["bn"], c["ev"], c["pull"]
    t = next((e for e in ev if e[0] > bn and e[2] >= 0.02e18), None)
    if not t:
        return None, None
    entry = t[0] + 1 + 2
    pre = [e for e in ev if e[0] < entry]
    sp0, L0 = pre[-1][3], pre[-1][4]
    q = v4math.buy_out_int(sp0, L0, STAKE, 0)
    post = [e for e in ev if e[0] >= entry]

    def ret_at(b):
        if pull is not None and pull <= b:
            return -1.0
        sp = sp0
        for e in post:
            if e[0] > b:
                break
            sp = e[3]
        return (v4math.sell_out_int(int(v4math.sqrt_after_buy(sp, L0, STAKE)), L0, q, 0) - STAKE - GAS) / STAKE
    for b in sorted({e[0] for e in post}):
        if b > entry + cap:
            break
        if pull is not None and pull <= b:
            return -1.0, t[0]
        r = ret_at(b)
        if r >= tp or r <= -stop:
            return ret_at(b + LAG), t[0]
    return ret_at(entry + cap), t[0]


rows = []
for pid, bn in fam:
    c = cache[pid]
    r, trig = ride(c)
    depth = sum(e[2] for e in c["ev"] if bn < e[0] <= bn + WIN and e[2] > 0) / 1e18
    rows.append(dict(bn=bn, t=ts.get(bn), ret=r, trig=trig, depth=depth))
rows.sort(key=lambda x: x["bn"])
tr = [x for x in rows if x["ret"] is not None]
days = max((rows[-1]["t"] - rows[0]["t"]) / 86400, 1e-9)                 # by block time: the chain runs under 10 blocks a second
s = STAKE / 1e18
print(f"stake {s:g} ETH: {len(tr)} trades, mean {st.mean(x['ret'] for x in tr):+.1%}, won {sum(x['ret'] > 0 for x in tr)}, "
      f"{sum(x['ret'] for x in tr) * s / days:+.2f} ETH/day; crowd gross buys per pool median {st.median(x['depth'] for x in rows):.1f} ETH")
eq = pk = dd = 0.0
for x in tr:
    eq += x["ret"] * s; pk = max(pk, eq); dd = max(dd, pk - eq)
print(f"per trade: stdev {st.pstdev(x['ret'] for x in tr):.1%}, worst {min(x['ret'] for x in tr):+.1%}, best {max(x['ret'] for x in tr):+.1%}; "
      f"worst drawdown {dd:.2f} ETH; span {(rows[-1]['t'] - rows[0]['t']) / 86400:.1f} days by block time")
w24 = min((sum(y["ret"] for y in tr if x["t"] <= y["t"] < x["t"] + 86400) * s, x["t"]) for x in tr)
print(f"worst 24 hours (any start): {w24[0]:+.2f} ETH from {datetime.datetime.fromtimestamp(w24[1], datetime.timezone.utc):%m-%d %H:%M} UTC")
print("\nby UTC day:")
byd = collections.defaultdict(list)
for x in tr:
    byd[datetime.datetime.fromtimestamp(x["t"], datetime.timezone.utc).strftime("%m-%d")].append(x)
for d, xs in sorted(byd.items()):
    print(f"   {d}  n {len(xs):3d}  mean {st.mean(x['ret'] for x in xs):+6.1%}  ETH {sum(x['ret'] for x in xs) * s:+6.2f}  crowd median {st.median(x['depth'] for x in xs):5.1f}")
print("\nby UTC hour (6-hour blocks):")
byh = collections.defaultdict(list)
for x in tr:
    byh[datetime.datetime.fromtimestamp(x["t"], datetime.timezone.utc).hour // 6].append(x)
for h, xs in sorted(byh.items()):
    print(f"   {h * 6:02d}-{h * 6 + 6:02d}  n {len(xs):3d}  mean {st.mean(x['ret'] for x in xs):+6.1%}  ETH {sum(x['ret'] for x in xs) * s:+6.2f}  crowd median {st.median(x['depth'] for x in xs):5.1f}")
print("\nby the crowd depth of the pool itself (not knowable at entry; for scale):")
for lo, hi in ((0, 10), (10, 20), (20, 35), (35, 999)):
    xs = [x for x in tr if lo <= x["depth"] < hi]
    if xs:
        print(f"   {lo:3d}-{hi:3d} ETH  n {len(xs):3d}  mean {st.mean(x['ret'] for x in xs):+6.1%}")


def rule(name, ok):
    took = [x for x in tr if ok(x)]
    skip = [x for x in tr if not ok(x)]
    if took:
        print(f"   {name:22s} took {len(took):3d} mean {st.mean(x['ret'] for x in took):+6.1%} ETH/day {sum(x['ret'] for x in took) * s / days:+6.2f}"
              f" | skipped {len(skip):3d} mean {st.mean(x['ret'] for x in skip) if skip else 0:+6.1%}")


def done_before(x):
    return [y for y in rows if y["bn"] + WIN < x["trig"]]


print("\nrules (past only):")
rule("all", lambda x: True)
for K in (3, 5, 8):
    for T in (10, 15, 20, 25):
        rule(f"depth {K} >= {T}", lambda x, K=K, T=T: len(done_before(x)) >= K and st.median(y["depth"] for y in done_before(x)[-K:]) >= T)
for K in (3, 5, 8):
    rule(f"streak {K}", lambda x, K=K: (lambda p: len(p) >= K and st.mean(y["ret"] for y in p[-K:]) > 0)([y for y in tr if y["trig"] + 2010 < x["trig"]]))
