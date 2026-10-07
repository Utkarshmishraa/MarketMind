import sys
BS = chr(92)
keep = set(sys.argv[2]) if len(sys.argv) > 2 else set()
p = sys.argv[1]
s = open(p, encoding='utf-8').read()
found = sorted({hex(ord(c)) for c in s if ord(c) > 127 and c not in keep})
print(p, found)
out = ''.join(c if (ord(c) < 128 or c in keep) else (BS + 'u' + format(ord(c), '04x')) for c in s)
open(p, 'w', encoding='utf-8', newline='\n').write(out)
