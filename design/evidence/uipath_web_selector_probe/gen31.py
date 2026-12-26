import sys
src = open("gen30.py").read()
pre, post = src.split("# innertext のワイルドカード")[0], src[src.index("base = open"):]
exec(pre)
R = lambda label, pat, extra="", tag="BUTTON": T(label, f"<webctrl tag='{tag}' innertext='{pat}' matching:innertext='regex'{extra} />")
R("re-topalt-idx2", "Start|xStart", " idx='2'")
R("re-topalt-idx3", "Start|xStart", " idx='3'")
R("re-nl", "a b", tag="P")
R("re-nl2", "a.b", tag="P")
R("re-sp", " *sp *", tag="P")
R("re-sp-trim", "sp", tag="P")
T("it-sp-glob", "<webctrl tag='P' innertext='*sp*' />")
E("it-star-only-ex", "<webctrl tag='BUTTON' innertext='*' idx='6' />")
exec(post)
