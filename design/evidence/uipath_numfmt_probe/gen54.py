import json, pathlib, uuid
R = pathlib.Path("proj54"); R.mkdir(exist_ok=True)
src = open("/home/cuzic/tmp/r47/gen47.py").read()
exec(src.split("T = []")[0].replace('R = pathlib.Path("proj47"); R.mkdir(exist_ok=True)', ""))
JA = 'CultureInfo.GetCultureInfo("ja-JP")'
V = {"i5":"5","im5":"-5","i0":"0","ibig":"1234567","imin":"Integer.MinValue","l5":"5L","lbig":"123456789012L",
     "d25":"2.5","d35":"3.5","dm25":"-2.5","dm04":"-0.4","d05":"0.5","dbig":"1234567.5","d1005":"1.005","d2675":"2.675",
     "d0125":"0.125","d1e16":"1E16","d1e20":"123456789012345678901.0","dnan":"Double.NaN","dinf":"Double.PositiveInfinity",
     "dninf":"Double.NegativeInfinity","dec25":"2.5D","decm25":"-2.5D","dec1005":"1.005D","s5":"CSng(2.5)","dneg0":"-0.0",
     "b5":"CByte(5)","dint":"5.0"}
F = ["D3","D","d3","D0","D9","000","0000000000","N0","N2","N","n0","N1"]
T = []
for vk, v in V.items():
    for f in F:
        T.append((f"{vk}_{f}_ja", f'({v}).ToString("{f}", {JA})'))
        T.append((f"{vk}_{f}_cur", f'({v}).ToString("{f}")'))
T.append(("ja_info", f'{JA}.NumberFormat.NumberGroupSeparator & "|" & {JA}.NumberFormat.NumberDecimalSeparator & "|" & {JA}.NumberFormat.NumberDecimalDigits.ToString & "|" & {JA}.NumberFormat.NumberNegativePattern.ToString & "|" & String.Join(",", {JA}.NumberFormat.NumberGroupSizes.Select(Function(g) g.ToString)) & "|" & {JA}.NumberFormat.NegativeSign & "|" & {JA}.NumberFormat.NaNSymbol & "|" & {JA}.NumberFormat.PositiveInfinitySymbol & "|" & {JA}.NumberFormat.NegativeInfinitySymbol'))
body = "".join(test(l, e) for l, e in T) + al('"DONE"')
(R/"Main.xaml").write_text(HDR + "<Sequence>" + body + "</Sequence></Activity>\n")
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_numfmt_probe54"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
print(len(T))
