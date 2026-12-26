import re, sys, unicodedata
L = {"Lu", "Ll", "Lt", "Lm", "Lo"}
K = {"IsUpper": {"Lu"}, "IsLower": {"Ll"}, "IsDigit": {"Nd"}, "IsLetter": L, "IsLetterOrDigit": L | {"Nd"},
     "IsNumber": {"Nd", "Nl", "No"}, "IsPunctuation": {"Pc", "Pd", "Ps", "Pe", "Pi", "Pf", "Po"},
     "IsWhiteSpace": {"Zs", "Zl", "Zp"}}
print("python unicodedata", unicodedata.unidata_version)
txt = open(sys.argv[1], encoding="utf-8", errors="replace").read()
for m, cats in K.items():
    mm = re.search(rf"ci_{m}=([0-9A-F,-]*)", txt)
    if not mm: print(m, "MISSING"); continue
    net = {i for r in mm.group(1).split(",") if r for a, _, b in [r.partition("-")] for i in range(int(a, 16), int(b or a, 16) + 1)}
    py = {i for i in range(65536) if unicodedata.category(chr(i)) in cats or (m == "IsWhiteSpace" and i in (9, 10, 11, 12, 13, 0x85))}
    d1, d2 = sorted(net - py), sorted(py - net)
    print(m, len(net), "net-only", [f"{c:04X}" for c in d1][:20], "py-only", [f"{c:04X}" for c in d2][:20])
