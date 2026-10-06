import sys,asyncio; sys.path.insert(0,"/opt/marketmind/mia")
import httpx
from datetime import datetime,timezone
from orchestrator.candles import fetch_zerodha_candles
from orchestrator.ideas.barcache import BarCache
from orchestrator.ideas.series import Bar
for code in (429,500,502):
    async def go():
        t=httpx.MockTransport(lambda r: httpx.Response(code,json={"status":"error"}))
        async with httpx.AsyncClient(transport=t) as c:
            return await fetch_zerodha_candles(c,"http://x","k","t",1,"1m",datetime.now(timezone.utc),datetime.now(timezone.utc))
    print(code,"->",asyncio.run(go()),"(empty list = indistinguishable from 'no new bars')")
# cache wipe: replace=True with empty fresh
from datetime import timedelta
IST=timezone(timedelta(hours=5,minutes=30)); s=datetime(2026,10,6,9,15,tzinfo=IST)
bc=BarCache(); bc.merge(1,"1m",s,[Bar(s,1,1,1,1,1)],replace=True); print("before",len(bc.bars(1,"1m",s)))
bc.merge(1,"1m",s,[],replace=True); print("after merge(fresh=[], replace=True)",len(bc.bars(1,"1m",s)))
