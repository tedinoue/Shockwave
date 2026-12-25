"""The five HumanEval+ tasks where our answer seems to follow the text and the test does not: compare our program with the text itself on every test input, and count how the official answers do.
Needs in.json, which is not in this repository: a list of {"n": task number, "item": {"he_meta": {"prompt", "entry_point", "test"}}, "sol": our reply with a python block}, made from HumanEval+."""
import json,re,copy
from decimal import Decimal,ROUND_HALF_UP
from itertools import combinations
def nested(s):      # is there a valid subsequence with a nested bracket, that is '[[]]' as a subsequence
    need='[[]]'; k=0
    for c in s:
        if k<4 and c==need[k]: k+=1
    return k==4
def nested_brute(s):
    ok=lambda t:t.count('[')==t.count(']') and all(t[:i].count('[')>=t[:i].count(']') for i in range(len(t)+1))
    dep=lambda t:max([t[:i].count('[')-t[:i].count(']') for i in range(len(t)+1)]+[0])
    return any(ok(t) and dep(t)>=2 for r in range(4,len(s)+1,2) for t in (''.join(c) for c in combinations(s,r)))
import itertools
assert all(nested(''.join(p))==nested_brute(''.join(p)) for n in range(0,11) for p in itertools.product('[]',repeat=n)); print('nested rule = brute force on all strings to length 10')
def bored(S):
    n=0
    for t in re.split(r'[.?!]',S):
        w=t.split(); n+=bool(w) and w[0]=='I'
    return n
def close(v): return int(Decimal(v).quantize(Decimal(1),rounding=ROUND_HALF_UP))
def fname(s):
    if sum(c in '0123456789' for c in s)>3 or s.count('.')!=1: return 'No'
    a,b=s.split('.'); return 'Yes' if a and re.match('[a-zA-Z]',a) and b in('txt','exe','dll') else 'No'
T={132:nested,91:bored,99:close,141:fname}
import decimal; decimal.getcontext().prec=400
for e in json.load(open('in.json')):
    if e['n'] not in (91,99,116,132,141): continue
    m=e['item']['he_meta']; code=re.findall(r'```python\n(.*?)```',e['sol'],re.S)[-1]; t=m['test']; i=t.rfind('    for i, (inp'); ns={};B={}
    exec(t[:i]+'    return inputs, results\n',ns); exec(m['prompt']+'\n'+code,B); I,R=ns['check'](B[m['entry_point']]); d=[]
    for a,w in zip(I,R):
        r=B[m['entry_point']](*copy.deepcopy(a))
        if r!=w:
            f=T.get(e['n'])
            try: x=f(*a) if f else None
            except Exception as q: x=repr(q)[:40]
            d.append((a,r,w,x))
    f=T.get(e['n']); print('##',e['n'],'inputs',len(I),'ours differs from the official answer',len(d),'| there the text agrees with ours',sum(r==x for _,r,_,x in d),'with the official',sum(w==x for _,_,w,x in d)); print('   ',[ (str(a)[:60],str(r)[:26],str(w)[:26],str(x)[:26]) for a,r,w,x in d if x!=r][:6])
