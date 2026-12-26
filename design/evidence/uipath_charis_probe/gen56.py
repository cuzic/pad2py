import json, pathlib, uuid
R = pathlib.Path("proj56"); R.mkdir(exist_ok=True)
src = open("/home/cuzic/tmp/r47/gen47.py").read()
exec(src.split("T = []")[0].replace('R = pathlib.Path("proj47"); R.mkdir(exist_ok=True)', ""))
T = []
for m in ["IsUpper", "IsLower", "IsDigit", "IsLetter", "IsLetterOrDigit", "IsNumber", "IsPunctuation", "IsWhiteSpace"]:
    T.append((f"ci_{m}", f'String.Join(",", Enumerable.Range(0, 65536).Where(Function(i) Char.{m}(ChrW(i))).Select(Function(i) i.ToString("X")))'))
T += [
 ("ch0", '"abc".Chars(0).ToString & "|" & "abc".Chars(2).ToString'),
 ("ch_neg", '"abc".Chars(-1).ToString'),
 ("ch_over", '"abc".Chars(3).ToString'),
 ("ch_nothing", 'CType(Nothing, String).Chars(0).ToString'),
 ("ch_idx", '"abc"(1).ToString'),
 ("ver", 'Environment.Version.ToString'),
]
body = "".join(test(l, e) for l, e in T) + al('"DONE"')
(R/"Main.xaml").write_text(HDR + "<Sequence>" + body + "</Sequence></Activity>\n")
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_charis_probe56"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
print(len(T))
