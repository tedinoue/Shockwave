"""Is an answer valid for its own statement? Every condition holds and the sum equals the official answer's sum (the least possible).
Needs two files that are not in this repository: tests.json, a list of {"input", "output"} with the tests of the problem from LiveCodeBench, and sol.py, the solution to check."""
import json,subprocess
T=json.load(open('tests.json')); same=valid=bad=0
for i,t in enumerate(T):
    o=subprocess.run(['python3','sol.py'],input=t['input'],capture_output=True,text=True,timeout=60).stdout.split(); w=t['output'].split()
    if o==w: same+=1; continue
    L=t['input'].split(); n,m=int(L[0]),int(L[1]); E=list(zip(*[iter(map(int,L[2:2+3*m]))]*3))
    ok=lambda A:len(A)==n and all(A[x-1]^A[y-1]==z for x,y,z in E)
    A=list(map(int,o)); W=list(map(int,w))
    if W!=[-1] and A!=[-1] and ok(A) and ok(W) and sum(A)==sum(W) and min(A)>=0: valid+=1
    else: bad+=1; print('BAD',i,o[:8],w[:8])
print('tests',len(T),'same as official',same,'different but valid and equally small',valid,'wrong',bad)
