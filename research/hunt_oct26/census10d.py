#!/usr/bin/env python3
"""census10d.py DAYS: every Uniswap v4 pool launched on CHAIN (rh default; base, bnb, eth) in the last DAYS, grouped into launch families by (native or not,
fee, tick spacing, hook, launch sqrtPriceX96), with launches per day. For each family with MIN+ launches: a sample launch's value and
selector, its token's code size and hash, and flags for the 2.433 line's traits (fee 5000 / tick spacing 100, its 1,526-byte token code
63ad5291..., its launch value 2.4333285 ETH). Read-only."""
import os, sys, collections, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hlib as H, watchfee0 as W
from eth_utils import keccak
DAYS = float(sys.argv[1]) if len(sys.argv) > 1 else 10; MIN = int(os.environ.get("MIN", "20"))
CHAIN = os.environ.get("CHAIN", "rh"); C = H.CH[CHAIN]; url = C["logs"]; PM = C["pm"]; SPAN = C["span_addr"]
head = int(H.rpc(url, "eth_blockNumber", []), 16); now = time.time(); BPS = {"rh": 10.0, "base": 0.5, "bnb": 1 / 0.45, "eth": 1 / 12}[CHAIN]
TOK2433 = "63ad5291cdef5d82cddf8e5d8d4c48bd6ad1de2394616ab66a6c6c6cceae63bb"
init = []
for a in range(head - int(DAYS * 86400 * BPS), head + 1, SPAN):
    init += H.rpc(url, "eth_getLogs", [{"fromBlock": hex(a), "toBlock": hex(min(head, a + SPAN - 1)), "address": PM, "topics": [W.T_INIT4]}]) or []
fam = collections.defaultdict(list)
for l in init:
    d = l["data"][2:]; w = [d[i:i + 64] for i in range(0, len(d), 64)]
    c0 = "0x" + l["topics"][2][-40:]; c1 = "0x" + l["topics"][3][-40:]
    key = (c0 == "0x" + "0" * 40, int(w[0], 16), H.i256(w[1]), "0x" + w[2][-40:], int(w[3], 16))
    fam[key].append((int(l["blockNumber"], 16), l["transactionHash"], c1 if c0 == "0x" + "0" * 40 else c0))
print(f"last {DAYS:g} days: {len(init)} v4 launches, {len(fam)} families; families with {MIN}+ launches:")
day = lambda b: time.strftime("%m-%d", time.gmtime(now - (head - b) / BPS))
days = sorted({day(b) for v in fam.values() for b, _, _ in v})
print("native fee     ts  hook        sqrtP-prefix  total | " + " ".join(d[3:] for d in days) + " | sample launch value, selector, token code")
for key, v in sorted(fam.items(), key=lambda kv: -len(kv[1])):
    if len(v) < MIN and not (key[1] == 5000 and key[2] == 100):
        continue
    per = collections.Counter(day(b) for b, _, _ in v)
    s = v[-1]; tx = H.rpc(url, "eth_getTransactionByHash", [s[1]]); code = H.rpc(url, "eth_getCode", [s[2], "latest"])
    ch = keccak(hexstr=code).hex() if code != "0x" else "-"
    flags = []
    if key[1] == 5000 and key[2] == 100: flags.append("FEE/TS OF 2.433")
    if ch == TOK2433: flags.append("2.433 TOKEN CODE")
    if abs(int(tx["value"], 16) / 1e18 - 2.4333285) < 0.001: flags.append("2.433 VALUE")
    print(f"{'yes' if key[0] else 'no ':6s} {key[1]:7d} {key[2]:4d} {key[3][:10]} {str(key[4])[:12]:12s} {len(v):6d} | "
          + " ".join(f"{per.get(d, 0):2d}" for d in days)
          + f" | {int(tx['value'], 16) / 1e18:.4f} ETH {tx['input'][:10]} token {len(code) // 2 - 1} B {ch[:8]} {' '.join(flags)}", flush=True)
