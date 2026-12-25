import sys


def single_feas(x, b, rho):
    """Exists a valid block assignment where every tight cut (xgap==G) has
    (b[j]-x[k]) % 2 == rho. O(m) single-pass greedy (leftmost cut per block
    transition; exchange argument => exact)."""
    m = len(x)
    s = len(b)
    if s == 1:
        return True
    sm1 = s - 1
    d = 0
    G = b[1] - b[0]
    bd = b[0]
    for k in range(m - 1):
        xk = x[k]
        xg = x[k + 1] - xk
        if xg >= G:
            if xg > G or (bd - xk) & 1 == rho:
                d += 1
                if d >= sm1:
                    return True
                G = b[d + 1] - b[d]
                bd = b[d]
    return False


def solve(A, B):
    x = [i for i, c in enumerate(A) if c == 49]
    b = [i for i, c in enumerate(B) if c == 49]
    m = len(x)
    s = len(b)
    if s > m:
        return -1
    d0 = b[0] - x[0]
    d1 = b[-1] - x[-1]
    D = d0 if d0 >= 0 else -d0
    e = d1 if d1 >= 0 else -d1
    if e > D:
        D = e
    if single_feas(x, b, D & 1):
        return D
    if single_feas(x, b, 1 - (D & 1)):
        return D + 1
    return -1


def main():
    data = sys.stdin.buffer.read().split()
    if not data:
        return
    T = int(data[0])
    out = []
    idx = 1
    ap = out.append
    for _ in range(T):
        A = data[idx + 1]
        B = data[idx + 2]
        idx += 3
        ap(solve(A, B))
    sys.stdout.write('\n'.join(map(str, out)))
    sys.stdout.write('\n')


main()
