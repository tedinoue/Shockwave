// own brute force: BFS from every A over sets of occupied squares (merged pieces stay together); writes every (A,B) with the least number of moves
#include <bits/stdc++.h>
using namespace std; int main(int c,char**v){int lo=atoi(v[1]),hi=atoi(v[2]); long T=0; string in,an; ofstream fi("in.txt"),fa("want.txt"); ostringstream si,sa;
for(int N=lo;N<=hi;N++){int M=1<<N; for(int s=1;s<M;s++){vector<int>d(M,-1);d[s]=0;vector<int>q{s};for(size_t h=0;h<q.size();h++){int x=q[h];for(int i=0;i<N;i++){int l=x&((1<<i)-1),m=x&(1<<i),r=x>>(i+1)<<(i+1);int y=(l<<1)|m|(r>>1);if(d[y]<0){d[y]=d[x]+1;q.push_back(y);}}}
auto w=[&](int x){string t(N,'0');for(int i=0;i<N;i++)if(x>>i&1)t[i]='1';return t;}; string A=w(s); for(int b=1;b<M;b++){si<<N<<"\n"<<A<<"\n"<<w(b)<<"\n";sa<<d[b]<<"\n";T++;}}}
fi<<T<<"\n"<<si.str();fa<<sa.str();cerr<<T<<" cases\n";}
