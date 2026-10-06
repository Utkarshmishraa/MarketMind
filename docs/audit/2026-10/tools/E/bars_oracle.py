"""Agent E oracle: drive production BarBuilder with synthetic ticks and compare to an independent first-principles bar builder."""
import sys; sys.path.insert(0,"/opt/marketmind/mia")
from datetime import datetime, timedelta, timezone
from signal_engine.bars import BarBuilder, IST
from signal_engine.types import Tick
def T(h,m,s,ltp,cum,recv_delay=0.2,naive=False):
    ex=datetime(2026,10,6,h,m,s,tzinfo=IST)
    return Tick(1,"X",ex.astimezone(timezone.utc),ex.astimezone(timezone.utc)+timedelta(seconds=recv_delay),ltp,cum,1,100.0)
def run(ticks,flush_to=None):
    b=BarBuilder("X"); out=[]
    for t in ticks: out+=b.on_tick(t)
    if flush_to: out+=b.flush(flush_to)
    return b,out
def show(name,b,out): print(name,[(x.ts_open.strftime("%H:%M"),x.o,x.h,x.l,x.c,x.v) for x in out],"late",b.late_ticks,"resets",b.volume_resets,"oos",b.out_of_session)
# 1 normal with pre-open baseline
b,o=run([T(9,10,0,100,1000),T(9,15,1,101,1500),T(9,15,30,103,1700),T(9,16,2,102,1900),T(9,17,1,102,2000)]); show("1 baseline",b,o)
# oracle: 09:15 volume = 1700-1000=700 (if pre-open volume counted in first bar) -> official 09:15 bar volume excludes pre-open? flag
# 2 mid-day start (restart w/o spool): first bar volume
b,o=run([T(10,0,5,100,500000),T(10,0,40,101,500800),T(10,1,3,100,501000),T(10,2,1,100,501100)]); show("2 midday start",b,o)
# 3 disconnect gap: 3 minutes with no ticks; volume accrues to the next bar
b,o=run([T(10,0,5,100,1000),T(10,1,5,100,1100),T(10,5,5,100,9100),T(10,6,1,100,9200)]); show("3 gap",b,o)
# 4 out-of-order within same minute: ticks arrive 10:00:50 then 10:00:10 (exchange time earlier)
b,o=run([T(10,0,50,105,200),T(10,0,10,100,100),T(10,1,2,105,300)]); show("4 out-of-order (open should be 100@:10, close 105@:50)",b,o)
# 5 late tick for closed bar (arrives after next minute began)
b,o=run([T(10,0,5,100,100),T(10,1,5,101,200),T(10,0,58,110,250),T(10,2,1,101,300)]); show("5 late",b,o)
# 6 duplicate tick (same exch ts, same cum)
b,o=run([T(10,0,5,100,100),T(10,0,5,100,100),T(10,1,5,100,150)]); show("6 dup",b,o)
# 7 cumulative volume glitch down then back up
b,o=run([T(10,0,5,100,1000),T(10,0,20,100,900),T(10,0,40,100,1100),T(10,1,5,100,1200)]); show("7 vol dip",b,o)
# 8 tick exactly 15:30:00 and 15:29:59, 15:14 equity last bar in CAS, flush
b,o=run([T(15,14,5,100,1000),T(15,15,3,101,1100),T(15,29,59,101,1200),T(15,30,0,102,1300)]); show("8 close",b,o)
# 9 flush timing: bar closes only by later tick or flush(now>=end+2s)
b=BarBuilder("X"); b.on_tick(T(10,0,5,100,100)); print("9 flush before grace",len(b.flush(datetime(2026,10,6,10,1,1,tzinfo=IST))),"after grace",len(b.flush(datetime(2026,10,6,10,1,3,tzinfo=IST))))
