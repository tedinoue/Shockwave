"""Exact game solver for abc398_g against the formula in our solution. State: the components' side sizes and k = free places for an edge inside components.
Every graph with N vertices is covered: components (a,b) with a+b vertices need at least a+b-1 edges; all numbers of edges in between are possible."""
import sys
from functools import lru_cache
sys.setrecursionlimit(10**6)
@lru_cache(None)
def win(C,k):
    if k and not win(C,k-1): return True
    n=len(C); seen=set()
    for i in range(n):
        for j in range(i+1,n):
            (a,b),(c,d)=C[i],C[j]; R=C[:i]+C[i+1:j]+C[j+1:]
            for (p,q),ok in (((a+d,b+c),a*c+b*d),((a+c,b+d),a*d+b*c)):      # edge between equal sides joins them crosswise, and the other way round
                if not ok: continue
                # new free places: all pairs across the new two sides that lie between the two old components, minus the edge just added
                new=ok-1; D=tuple(sorted(R+((min(p,q),max(p,q)),)))
                if (D,new) in seen: continue
                seen.add((D,new))
                if not win(D,k+new): return True
    return False
def formula(N,C,M):
    if N%2: return M%2==1
    z=o=f=fi=0
    for a,b in C:
        if a+b==1: fi+=1
        elif a%2==0 and b%2==0: z+=1
        elif a%2 and b%2: o+=1
        else: f+=1
    if f==0: s=(o&1)^(M&1)^((fi//2)&1)
    elif f<=2: s=1
    else: s=M&1
    return s==1
def parts(n,mn=(0,1)):
    if n==0: yield (); return
    for s in range(1,n+1):
        for a in range(0,s//2+1):
            b=s-a
            if a==0 and b!=1: continue
            if (s,a,b)>=(sum(mn),)+mn:
                for r in parts(n-s,(a,b)): yield ((a,b),)+r
for N in range(1,int(sys.argv[1])+1):
    n=bad=0; ex=[]
    for C in parts(N):
        C=tuple(sorted(C)); lo=sum(a+b-1 for a,b in C); hi=sum(a*b for a,b in C)
        for M in range(lo,hi+1):
            n+=1; w=win(C,hi-M)
            if w!=formula(N,C,M): bad+=1; ex.append((C,M,'first wins' if w else 'second wins'))
    print('N',N,'positions',n,'formula wrong',bad,ex[:3],flush=True)
