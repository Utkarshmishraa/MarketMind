def edit(p, reps):
    s = open(p, encoding='utf-8', newline='').read()
    crlf = '\r\n' in s
    for a, b in reps:
        if crlf:
            a = a.replace('\n', '\r\n'); b = b.replace('\n', '\r\n')
        assert s.count(a) == 1, (p, s.count(a), a[:80])
        s = s.replace(a, b)
    open(p, 'w', encoding='utf-8', newline='').write(s)
