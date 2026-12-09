import sys, re
L = open(sys.argv[1], encoding="utf-8").read().splitlines()
tabs = {"SC9 I LT":22660,"SC9 I HT":22758,"SC9 II LT":22856,"SC9 II HT":22954,"SC9 III LT":23052,"SC9 III HT":23150}
glue = lambda t: re.sub(r"(?<=[\d,]) (?=[\d,])", "", t)
for name, start in tabs.items():
    rows, tot = {}, 0
    for ln in L[start:start+50]:
        m = re.match(r"^(\d{7})-(\d{7})\s+(.*)$", ln.strip())
        if m:
            nums = re.findall(r"[\d,]+", glue(m.group(3)))
            rows[(int(m.group(1)), int(m.group(2)))] = int(nums[-1].replace(",","")) if nums else 0
        elif ln.startswith("Total"):
            tot = int(re.findall(r"[\d,]+", glue(ln))[-1].replace(",","")); break
    print(f"{name}: bills {tot:,} (rows sum {sum(rows.values()):,}) -> ~{tot/12:,.0f} accounts")
    for thr in (20001, 30001, 40001, 50001, 100001):
        n = sum(v for (lo,hi),v in rows.items() if lo >= thr)
        print(f"   monthly kWh >= {thr-1:,}: {n:,} bills (~{n/12:,.0f} accounts)")
