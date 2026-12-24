import json, pathlib, uuid
R = pathlib.Path("proj55"); R.mkdir(exist_ok=True)
src = open("/home/cuzic/tmp/r47/gen47.py").read()
exec(src.split("T = []")[0].replace('R = pathlib.Path("proj47"); R.mkdir(exist_ok=True)', ""))
JA = 'CultureInfo.GetCultureInfo("ja-JP")'
R17 = 'ToString("R")'
S = ["1,234.5", " 12 ", "1e3", "1E+3", "-1.5", "(1)", "$1", "１２", "1_0", "NaN", "Infinity", "-Infinity", "∞", "",
     " ", "&H10", "1.", ".5", "1,2,3", ",5", "1 000", "+5", "0x10", "−5", "1.5e", "5-", "1.5.", "１.5", "1e400", "1e-400",
     "0.1", "123456789012345678901234567890", "\t3\n", "　3　", "-0", "nan", "infinity", "1,,2", "1.234,5", "1d", "1f", "١"]
T = []
for i, s in enumerate(S):
    lit = "(" + " & ".join(f"ChrW({ord(c)})" for c in s) + ")" if s else '""'
    disp = "U+" + "-".join("%04X" % ord(c) for c in s)
    T.append((f"cs{i}_ja", f'"{disp} -> " & Convert.ToDouble({lit}, {JA}).{R17}'))
    T.append((f"cs{i}_cur", f'"{disp} -> " & Convert.ToDouble({lit}).{R17}'))
for k, e in {"nothing": "CType(Nothing, Object)", "nothingstr": "CType(Nothing, String)", "true": "CType(True, Object)",
             "false": "CType(False, Object)", "int": "CType(3, Object)", "dec": "CType(2.5D, Object)", "long": "CType(123456789012345678L, Object)",
             "dt": "CType(New DateTime(2026,1,5), Object)", "char": "CType(\"5\"c, Object)", "objstr": "CType(\"1,5\", Object)"}.items():
    T.append((f"co_{k}", f'Convert.ToDouble({e}).{R17}'))
for k, e in {"s15": "TimeSpan.FromSeconds(1.5)", "s10": "TimeSpan.FromSeconds(10)", "ms05": "TimeSpan.FromMilliseconds(0.5)",
             "ms1234": "TimeSpan.FromMilliseconds(1.23456789)", "ms00001": "TimeSpan.FromMilliseconds(0.00001)",
             "msneg": "TimeSpan.FromMilliseconds(-1.5)", "m01": "TimeSpan.FromMinutes(0.1)", "h": "TimeSpan.FromHours(1.000000001)",
             "d": "TimeSpan.FromDays(1)", "s1e": "TimeSpan.FromSeconds(1E-7)", "s5e8": "TimeSpan.FromSeconds(0.00000005)",
             "s15e8": "TimeSpan.FromSeconds(0.00000015)", "s25e8": "TimeSpan.FromSeconds(0.00000025)", "ms_int": "TimeSpan.FromMilliseconds(1500)",
             "s_dec": "TimeSpan.FromSeconds(CDbl(1.5D))", "s_big": "TimeSpan.FromSeconds(1E15)", "s_nan": "TimeSpan.FromSeconds(Double.NaN)",
             "s_str": "TimeSpan.FromSeconds(CDbl(\"2\"))", "s_neg": "TimeSpan.FromSeconds(-0.00000005)", "s_m3": "TimeSpan.FromSeconds(0.1 + 0.2)"}.items():
    T.append((f"ts_{k}", f'{e}.Ticks.ToString & " " & {e}.ToString'))
body = "".join(test(l, e) for l, e in T) + al('"DONE"')
(R/"Main.xaml").write_text(HDR + "<Sequence>" + body + "</Sequence></Activity>\n")
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_todouble_probe55"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
print(len(T))
