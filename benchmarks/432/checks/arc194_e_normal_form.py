"""Linear normal form of 0^X 1^Y -> 1^Y 0^X. A block 1^Y passes 0^X and passes 1, so it passes any stretch of 1s and of 0-runs whose length is divisible by X without changing it.
It stops at the nearest 0-run (from the right) whose length is not divisible by X: 0^(qX+r) becomes 0^r 1^Y 0^(qX)."""
import sys,random,time,itertools
def nf(s,X,Y):
    # runs: [char, length]; bar = indexes of 0-runs with length % X != 0 that are closed or last; at[i] = blocks 1^Y waiting right behind 0^(len%X) of run i; at[-1] = at the very front
    Z=[]; O=[]            # Z[i] zeros, then O[i] ones (O[i] < Y once blocks have left)
    W=[]                  # W[i] blocks 1^Y placed inside zero-run i, behind its remainder
    bar=[]; front=0; i=0; n=len(s); Z.append(0); O.append(0); W.append(0)
    for c,g in itertools.groupby(s):
        k=sum(1 for _ in g)
        if c=='0':
            if O[-1]>0: Z.append(0); O.append(0); W.append(0)
            if W[-1]>0 and k>0:                          # blocks sit inside this run: what is right of them is a run of its own
                r=Z[-1]%X; q=Z[-1]-r; Z[-1]=r; Z.append(q); O.append(0); W.append(0)   # 0^r [blocks] | 0^q ...
            if bar and bar[-1]==len(Z)-1: bar.pop()
            Z[-1]+=k
            if Z[-1]%X: bar.append(len(Z)-1)
        else:
            t=O[-1]+k; m,O[-1]=divmod(t,Y)
            if m:
                if bar: W[bar[-1]]+=m
                else: front+=m
    out=['1'*(Y*front)]
    for z,o,w in zip(Z,O,W):
        if w: r=z%X; out+= ['0'*r,'1'*(Y*w),'0'*(z-r),'1'*o]
        else: out+=['0'*z,'1'*o]
    return ''.join(out)
def brute(s,X,Y):
    p='0'*X+'1'*Y; q='1'*Y+'0'*X
    while p in s: s=s.replace(p,q,1)
    return s

if __name__ == '__main__':          # agrees with the slow rewriting on every string up to length 12, X and Y from 1 to 4
    n = bad = 0
    for N in range(1, 13):
        for X in range(1, 5):
            for Y in range(1, 5):
                for b in itertools.product('01', repeat=N):
                    t = ''.join(b); n += 1; bad += nf(t, X, Y) != brute(t, X, Y)
    print('strings', n, 'wrong', bad)
