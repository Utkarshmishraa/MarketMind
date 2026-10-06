import sqlite3,sys
for p in sys.argv[1:]:
    print("=====",p)
    c=sqlite3.connect(f"file:{p}?mode=ro",uri=True)
    for (n,) in c.execute("select name from sqlite_master where type='table' order by 1"):
        try: cnt=c.execute(f'select count(*) from "{n}"').fetchone()[0]
        except Exception as e: cnt=str(e)
        cols=[r[1] for r in c.execute(f'pragma table_info("{n}")')]
        print(n,cnt,cols)
