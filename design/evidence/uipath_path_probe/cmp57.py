import re,sys
sys.path.insert(0,"/home/cuzic/tmp/r54"); from paths import P
P=P+[None]
def load(f):
    d={}
    for l in open(f,encoding="utf-8",errors="replace"):
        l=l.rstrip("\r\n"); m=re.match(r"(\w+?)(\d+)(=| ERR )(.*)",l)
        if m: d[(m[1],int(m[2]))]=(m[3]+m[4])
    return d
n=load("run57.txt"); p=load("py57.txt")
for k in sorted(n, key=lambda k:(k[1],k[0])):
    if k[0]=="fistr": continue
    a=n[k]; b=p.get(k,"MISSING")
    if a!=b: print(repr(P[k[1]]), k[0], "NET:", a, "| PY:", b)
