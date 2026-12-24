import json, pathlib, uuid, sys
sys.path.insert(0, "/home/cuzic/tmp/r54")
from paths import P
R = pathlib.Path("proj57"); R.mkdir(exist_ok=True)
src = open("/home/cuzic/tmp/r47/gen47.py").read()
exec(src.split("T = []")[0].replace('R = pathlib.Path("proj47"); R.mkdir(exist_ok=True)', ""))
T = [("cwd", "Environment.CurrentDirectory")]
for i, p in enumerate(P + [None]):
    v = "CType(Nothing, String)" if p is None else q(p)
    T += [(f"gfn{i}", nz(f"Path.GetFileName({v})")), (f"gext{i}", nz(f"Path.GetExtension({v})")),
          (f"gstem{i}", nz(f"Path.GetFileNameWithoutExtension({v})")),
          (f"fifull{i}", nz(f"New FileInfo({v}).FullName")), (f"finame{i}", nz(f"New FileInfo({v}).Name")),
          (f"fidir{i}", nz(f"New FileInfo({v}).DirectoryName")), (f"fiext{i}", nz(f"New FileInfo({v}).Extension")),
          (f"fistr{i}", nz(f"New FileInfo({v}).ToString"))]
T += [("len_file", r'New FileInfo("C:\pad2py-verify\proj57\project.json").Length.ToString'),
      ("len_missing", r'New FileInfo("C:\pad2py-verify\proj57\nope.txt").Length.ToString'),
      ("len_dir", r'New FileInfo("C:\pad2py-verify\proj57").Length.ToString'),
      ("ver", "Environment.Version.ToString")]
body = "".join(test(l, e) for l, e in T) + al('"DONE"')
(R/"Main.xaml").write_text(HDR + "<Sequence>" + body + "</Sequence></Activity>\n")
pj = json.load(open("/home/cuzic/tmp/r36/project.json"))
pj["name"] = "pad2py_path_probe57"; pj["entryPoints"][0]["uniqueId"] = str(uuid.uuid4())
json.dump(pj, open(R/"project.json","w"), indent=1)
print(len(T))
