// for (X,Y), N: do two words with the same D3 (ordered 0-positions mod Y, ordered 1-positions mod X) have different normal forms?
#include <bits/stdc++.h>
using namespace std; typedef unsigned long long u;
int main(int c,char**v){int X=atoi(v[1]),Y=atoi(v[2]),N=atoi(v[3]);int L=X+Y;
 // bit i = char i (0 = leftmost)
 u pat=((1ull<<Y)-1)<<X, rep=(1ull<<Y)-1, msk=(1ull<<L)-1;
 auto nf=[&](u w){bool ch=true;while(ch){ch=false;for(int i=0;i+L<=N;i++)if(((w>>i)&msk)==pat){w=(w&~(msk<<i))|(rep<<i);ch=true;i=max(-1,i-L);}}return w;};
 unordered_map<u,vector<u>> m; m.reserve(1<<18); long bad=0; u a=0,b=0;
 for(u w=0;w<(1ull<<N);w++){ if(nf(w)!=w) continue; // one word per class: its normal form
   u h1=1469598103934665603ull,h2=h1; for(int i=0;i<N;i++) if((w>>i)&1) h1=(h1^(i%X+1))*1099511628211ull; else h2=(h2^(i%Y+1))*1099511628211ull;
   u h=h1*31+h2*1000003; auto&t=m[h]; for(u q:t){bad++; if(!a&&!b){a=q;b=w;}} t.push_back(w);}
 printf("X=%d Y=%d N=%d classes-pairs merged=%ld",X,Y,N,bad); if(bad){printf("  e.g. ");for(int i=0;i<N;i++)putchar('0'+((a>>i)&1));printf(" / ");for(int i=0;i<N;i++)putchar('0'+((b>>i)&1));} puts("");}
