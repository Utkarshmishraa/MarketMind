import json
T=json.load(open(r'C:\DONOTDELETE\MarketMind\docs\designs\design-system\tokens.json',encoding='utf-8'))
def h2r(h): h=h.lstrip('#'); return [int(h[i:i+2],16)/255 for i in (0,2,4)]
def lin(c): return c/12.92 if c<=0.03928 else ((c+0.055)/1.055)**2.4
def L(h): r,g,b=map(lin,h2r(h)); return 0.2126*r+0.7152*g+0.0722*b
def cr(a,b):
    la,lb=L(a),L(b); return (max(la,lb)+0.05)/(min(la,lb)+0.05)
def blend(fg,bg,a):
    f,b=h2r(fg),h2r(bg); return '#'+''.join('%02x'%round((a*x+(1-a)*y)*255) for x,y in zip(f,b))
surf=['bg','surface1','surface2','surface3','plot']
text=[('text',4.5),('textMuted',4.5),('textDim',4.5),('up',4.5),('down',4.5),('critical',4.5),('action',4.5),('decide',4.5),('info',4.5),('ok',4.5),('learn',4.5)]
pairs=[('critical','criticalBg'),('action','actionBg'),('decide','decideBg'),('info','infoBg'),('ok','okBg'),('learn','learnBg'),('onDemo','demo'),('testText','testStripeA'),('testText','testStripeB'),('onPrimary','primary'),('textDim','decideBg'),('text','decideBg'),('textMuted','surface3'),('textDim','surface3'),('up','surface3'),('down','surface3'),('critical','surface3'),('textDim','actionBg'),('textDim','criticalBg'),('text','criticalBg'),('up','decideBg')]
ui=[('focus','bg'),('focus','surface1'),('focus','surface2'),('focus','primary'),('line','surface1'),('lineStrong','surface1'),('lineStrong','surface2'),('criticalLine','surface1'),('decideLine','surface3'),('primaryLine','bg'),('primary','bg'),('primary','surface1'),('ok','surface2'),('action','surface2'),('critical','surface2'),('demo','bg'),('demo','surface1'),('textDim','surface1'),('info','surface1'),('actionLine','surface1')]
for th in ('dark','light'):
    P=T['color'][th]; print('=====',th)
    print('-- text on surfaces (min over bg,s1,s2,s3,plot)')
    for k,m in text:
        vals={s:round(cr(P[k],P[s]),2) for s in surf}
        flag=' FAIL' if min(vals.values())<m else ''
        print(f'{k:10s}',vals,flag)
    print('-- named pairs')
    for a,b in pairs: v=cr(P[a],P[b]); print(f'{a} on {b}: {v:.2f}', 'FAIL' if v<4.5 else '')
    print('-- UI 3:1')
    for a,b in ui: v=cr(P[a],P[b]); print(f'{a} vs {b}: {v:.2f}', '<3' if v<3 else '')
    # disabled btn: mu at opacity .8 over s2 (button bg s2, page s1)
    d=blend(P['textMuted'],P['surface2'],0.8); print('btn-off text (mu @0.8 on s2):',round(cr(d,P['surface2']),2))
    # stale numbers dim on s1
    print('lightness up/decide/primary/focus:',[round(L(P[k]),3) for k in ('up','decide','primary','focus')])
    print('up vs decide:',round(cr(P['up'],P['decide']),2),' crit vs down:',round(cr(P['critical'],P['down']),2),' down vs action:',round(cr(P['down'],P['action']),2),' crit vs action:',round(cr(P['critical'],P['action']),2), ' ok vs up', round(cr(P['ok'],P['up']),2))
    print('surface steps s1/s2',round(cr(P['surface1'],P['surface2']),2),'s1/s3',round(cr(P['surface1'],P['surface3']),2))
