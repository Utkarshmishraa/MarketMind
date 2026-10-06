import glob,collections,datetime as dt,sys
import duckdb
R="/opt/marketmind/mia/replay_lab/data/market_minds"
con=duckdb.connect(":memory:")
con.execute(f"create view t as select * from read_parquet('{R}/ticks/symbol=*/date=*/part.parquet',hive_partitioning=true)")
print(con.execute("select date,count(*),count(distinct symbol),min(ts_exchange),max(ts_exchange),min(ts_recv),max(ts_recv) from t group by 1").fetchall())
print(con.execute("select symbol,count(*) n,min(ts_exchange),max(ts_exchange),min(ltp),max(ltp),max(volume_cum),count(*) filter (where ts_exchange is null) nullts,count(*) filter (where volume_cum is null) nullvol, any_value(prev_close) from t group by 1 order by n desc limit 8").fetchall())
print("order violations (ts_exchange decreasing in seq order per symbol):")
print(con.execute("""select symbol,count(*) from (select symbol,ts_exchange,lag(ts_exchange) over (partition by symbol order by seq) p from t) where ts_exchange<p group by 1 order by 2 desc limit 8""").fetchall())
print("volume decreases:",con.execute("""select symbol,count(*) from (select symbol,volume_cum,lag(volume_cum) over (partition by symbol order by seq) p from t) where volume_cum<p group by 1 order by 2 desc limit 8""").fetchall())
print("dup (symbol,ts_exchange,ltp,volume_cum):",con.execute("select count(*) from (select symbol,ts_exchange,ltp,volume_cum,count(*) c from t group by all having c>1)").fetchall())
print("recv-exch lag s quantiles:",con.execute("select quantile_cont(extract(epoch from ts_recv-ts_exchange),[0.01,0.5,0.99,0.999]),min(extract(epoch from ts_recv-ts_exchange)),max(extract(epoch from ts_recv-ts_exchange)) from t where ts_exchange is not null").fetchall())
print("nonpositive ltp:",con.execute("select count(*) from t where ltp<=0").fetchall())
print("hour dist exch IST:",con.execute("select extract(hour from ts_exchange at time zone 'Asia/Kolkata') h,count(*) from t group by 1 order by 1").fetchall())
print("hour dist recv IST:",con.execute("select extract(hour from ts_recv at time zone 'Asia/Kolkata') h,count(*) from t group by 1 order by 1").fetchall())
