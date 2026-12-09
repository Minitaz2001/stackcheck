import csv, sys, collections
rows = {}
for r in csv.DictReader(open(sys.argv[1], encoding="utf-8")):
    rows[r["property_id"]] = r
def num(x):
    try: return float(x)
    except: return None
MF = {"Multifamily Housing","Residence Hall/Dormitory","Senior Living Community"}
boro = {"1":"MN","2":"BX","3":"BK","4":"QN","5":"SI"}
stats = collections.Counter(); kw_by = collections.defaultdict(list)
for r in rows.values():
    kwh = num(r["electricity_use_grid_purchase_1"]); t = r["primary_property_type"]
    b = boro.get((r["nyc_borough_block_and_lot"] or " ")[0], "?")
    cls = "MF" if t in MF else "NONRES"
    stats[cls] += 1
    if kwh and kwh > 0:
        kw_by[cls].append(kwh)
        stats[(cls, b)] += 1
print("properties", len(rows), dict((k,v) for k,v in stats.items() if isinstance(k,str)))
for lf in (0.40, 0.50, 0.65):
    thr = 100 * 8760 * lf
    for cls in ("NONRES","MF"):
        n = sum(1 for k in kw_by[cls] if k >= thr)
        print(f"LF {lf}: {cls} with est peak >=100 kW: {n} of {len(kw_by[cls])}")
# nonres type mix above threshold at LF .5
thr = 100*8760*0.5
mix = collections.Counter(r["primary_property_type"] for r in rows.values() if r["primary_property_type"] not in MF and (num(r["electricity_use_grid_purchase_1"]) or 0) >= thr)
print(mix.most_common(12))
gas = collections.Counter()
for r in rows.values():
    if r["primary_property_type"] in MF: continue
    if (num(r["electricity_use_grid_purchase_1"]) or 0) < thr: continue
    b = boro.get((r["nyc_borough_block_and_lot"] or " ")[0], "?")
    g = (num(r["natural_gas_use_therms_"]) or 0) > 0; st = (num(r["district_steam_use_kbtu"]) or 0) > 0
    oil = any((num(r[k]) or 0) > 0 for k in ("fuel_oil_2_use_kbtu","fuel_oil_4_use_kbtu"))
    gas[b] += 1; gas[(b,"gas")] += g; gas[(b,"steam")] += st; gas[(b,"oil")] += oil
print({k:v for k,v in gas.items()})
