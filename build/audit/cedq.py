import openpyxl, sys, warnings, collections as C; warnings.filterwarnings("ignore")
wb = openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True)
pp = list(wb["Progress - Programs"].iter_rows(values_only=True))
par = list(wb["Progress - Participants"].iter_rows(values_only=True))
progs = set(sys.argv[2].split(","))
act=C.defaultdict(float); pa=C.defaultdict(float)
for r in pp[1:]:
    if r[3] in progs: act[str(r[1])]+=float(r[42] or 0)
for r in par[1:]:
    if r[3] in progs: pa[str(r[1])]+=float(r[5] or 0)
for k in sorted(act):
    if k[:4] >= "2023": print(k, f"${act[k]/1e6:.2f}M", int(pa[k]))
