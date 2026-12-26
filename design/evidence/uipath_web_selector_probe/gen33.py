import sys
src = open("gen30.py").read()
pre, post = src.split("# innertext のワイルドカード")[0], src[src.index("base = open"):]
exec(pre)
P = lambda parent, child: f"<webctrl {parent} /><webctrl {child} />"
T("g-idx1", P("tag='DIV' class='grp'", "tag='SPAN' idx='1'"))
T("g-idx3", P("tag='DIV' class='grp'", "tag='SPAN' idx='3'"))
T("g-idx5", P("tag='DIV' class='grp'", "tag='SPAN' idx='5'"))
T("g-noidx-b2", P("tag='DIV' class='grp'", "tag='SPAN' id='b2'"))
T("g-id-idx2", P("tag='DIV' id='g2'", "tag='SPAN' idx='2'"))
T("g-pidx2-idx1", P("tag='DIV' class='grp' idx='2'", "tag='SPAN' idx='1'"))
T("n-idx2", P("tag='DIV' class='nest'", "tag='SPAN' idx='2'"))
T("n-idx4", P("tag='DIV' class='nest'", "tag='SPAN' idx='4'"))
T("n-idx5", P("tag='DIV' class='nest'", "tag='SPAN' idx='5'"))
T("z-idx1", P("tag='DIV' class='z'", "tag='SPAN' idx='1'"))
T("z-noidx", P("tag='DIV' class='z'", "tag='SPAN'"))
exec(post)
