import math
L=65
def charges(buy,sell,orders=2):
    brk=20*orders; nse=(buy+sell)*0.03553/100; sebi=(buy+sell)*10/1e7; ipft=(buy+sell)*0.01/1e7
    stt=sell*0.15/100; stamp=buy*0.003/100; gst=0.18*(brk+nse+sebi+ipft)
    return dict(brk=brk,nse=nse,sebi=sebi,ipft=ipft,stt=stt,stamp=stamp,gst=gst,total=brk+nse+sebi+ipft+stt+stamp+gst)
c=charges(120*L,96*L); print("ex1 charges",{k:round(v,4) for k,v in c.items()})
slip=(120*.005+96*.005)*L; print("slip",slip)
allin=1560+round(c['total'],2)+slip; print("allin",allin, allin/3000)
buyc=charges(7800,0,1); buyc_t=buyc['total']; print("buy charges",{k:round(v,4) for k,v in buyc.items()})
print("cash lot", 7800+buyc_t, 286000/(7800+buyc_t), "worst R",(7800+buyc_t)/3000)
c2=charges(7800,9750); print("ex2 E->T1",round(c2['total'],4)); s2=(0.6+0.75)*65; print(s2)
win=1950-round(c2['total'],2)-s2; print("win",win); p=allin/(win+allin); print("p*",p, 1/(1+30/24))
print("R win",win/1560,"loss",allin/1560)
b=win/allin; print("b",b,"kelly",0.52-0.48/b)
# ex3
cA=charges(110*L,74*L); print("A charges",{k:round(v,4) for k,v in cA.items()}, "net", -2340-cA['total'])
ex=charges(0,6240,1); print("exit chg",{k:round(v,4) for k,v in ex.items()})
orisk=(121.5-96)*65+round(ex['total'],2)+0.48*65; print("open risk",orisk)
used=2399.65+orisk; print("used",used,9000-used)
# ex4
print(25/38,60/38,60/230,260/230)
# ex5
cB=charges(120*L,95*L); print("B charges",round(cB['total'],4),"net",-1625-cB['total'])
real=-2399.65-1625-round(cB['total'],2); print("realised",real, 9000+real)
print(9000-(-real+2000), -real+2000+3100)
print("Rnet",(-1625-round(cB['total'],2))/1560, 65/1560)
# alt: with 1R
# ex7
n=100;q=.55
r=math.log(n*(1-q))/math.log(1/q); print("run",r, math.log(n*(1-q)), math.log(1/q))
for f in (.01,.02):
    v=(1-f)**r; Lx=1-v; print(f,v,Lx,Lx/(1-Lx))
# ex6 BS
from math import log,sqrt,exp,erf
N=lambda x:0.5*(1+erf(x/sqrt(2)))
def bs(S,K,t,s,r=0.052):
    if t<=0: return max(S-K,0)
    d1=(log(S/K)+(r+s*s/2)*t)/(s*sqrt(t)); d2=d1-s*sqrt(t)
    return S*N(d1)-K*exp(-r*t)*N(d2)
y=365*24*60
a=bs(25000,25000,85/y,.12); bb=bs(25000,25000,15/y,.12); print("exp day",a,bb,(a-bb),(a-bb)*65,(a-bb)*65/3000)
# 6 calendar days: from 14:05 to expiry 15:30 six days later
t1=(6*1440+85)/y; t2=(6*1440+15)/y
a6=bs(25000,25000,t1,.12); b6=bs(25000,25000,t2,.12); print("6d",a6,b6,(a6-b6)*65)
t1=(6*1440)/y; t2=(6*1440-70)/y
a6=bs(25000,25000,t1,.12); b6=bs(25000,25000,t2,.12); print("6d exact",a6,b6,(a6-b6)*65)
# theta per day check ~ -14.61
th=(bs(25000,25000,(6*1440+85)/y,.12)-bs(25000,25000,(5*1440+85)/y,.12)); print("theta/day approx",th)
print("----")
c=charges(7800,95.5*65); print("H2",c['total'], -1592.5-c['total'], (1592.5+c['total'])/1560,(1592.5+c['total'])/3000)
ex=charges(0,96*130,1); print("H5", (110-96)*130+round(ex['total'],2)+0.48*130)
# analytic theta 6 DTE
S=K=25000;s=.12;r=.052;t=(6*1440)/y
d1=(log(S/K)+(r+s*s/2)*t)/(s*sqrt(t)); d2=d1-s*sqrt(t)
pdf=lambda x:exp(-x*x/2)/sqrt(2*math.pi)
th=-S*pdf(d1)*s/(2*sqrt(t))-r*K*exp(-r*t)*N(d2); print("theta/yr",th,"per day",th/365)
t=(6*1440+85)/y
d1=(log(S/K)+(r+s*s/2)*t)/(s*sqrt(t)); d2=d1-s*sqrt(t)
th=-S*pdf(d1)*s/(2*sqrt(t))-r*K*exp(-r*t)*N(d2); print("per day(85)",th/365)
# loss at stop from entry for B
print("B loss from entry", 1560+27.11+35.58+31.2)
# LTP below entry case
ltp=100; print("open risk if LTP 100", (ltp-96)*65+35.58+31.2, "true loss at stop vs entry", 1560+27.11+35.58+31.2)
