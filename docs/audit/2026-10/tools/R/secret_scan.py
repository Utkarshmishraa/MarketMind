"""Secret scan over ALL git history blobs. Never prints secret values: only path, first commit, pattern, value length, masked 2-char prefix hash."""
import subprocess, re, sys, hashlib, collections
REPO = sys.argv[1]
PATS = {
 'private_key': re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
 'jwt': re.compile(rb'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'),
 'bearer_literal': re.compile(rb'[Bb]earer\s+[A-Za-z0-9._~+/=-]{20,}'),
 'kite_style_assign': re.compile(rb'(?i)(KITE_(?:API_KEY|API_SECRET|ACCESS_TOKEN|REQUEST_TOKEN)|ZERODHA_[A-Z_]*(?:KEY|SECRET|TOKEN))\s*[=:]\s*["\']?([A-Za-z0-9]{12,})'),
 'generic_secret_assign': re.compile(rb'(?i)\b([A-Z0-9_]*(?:SECRET|PASSWORD|PASSCODE|PASSWD|API_KEY|ACCESS_TOKEN|AUTH_TOKEN|BOT_TOKEN)[A-Z0-9_]*)\s*[=:]\s*["\']?([A-Za-z0-9/+_\-.]{16,})["\']?'),
 'telegram_bot_token': re.compile(rb'\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b'),
 'aws_key': re.compile(rb'\bAKIA[0-9A-Z]{16}\b'),
 'github_token': re.compile(rb'\bgh[pousr]_[A-Za-z0-9]{36,}\b'),
 'slack_token': re.compile(rb'\bxox[baprs]-[A-Za-z0-9-]{10,}\b'),
 'anthropic_openai_key': re.compile(rb'\bsk-(?:ant-)?[A-Za-z0-9_-]{32,}\b'),
 'sha256_hash_literal': re.compile(rb'(?i)(?:passcode|pass)[a-z_]*hash[a-z_]*\s*[=:]\s*["\']?[0-9a-f]{64}'),
}
PLACEHOLDER = re.compile(rb'(?i)(your|example|changeme|placeholder|xxxx|<|\$\{|\$\(|test|dummy|fake|sample|redacted|\.\.\.|process\.env|os\.environ|getenv|secret_value|token_value|env\.|self\.|config\.)')
objs = subprocess.run(['git','-C',REPO,'rev-list','--objects','--all'],capture_output=True).stdout.decode(errors='replace').splitlines()
blobs = {}
for l in objs:
    p = l.split(' ',1)
    if len(p)==2: blobs.setdefault(p[0],[]).append(p[1])
# which commit first introduced? use git log --all --diff-filter=A per path lazily for hits only
cb = subprocess.Popen(['git','-C',REPO,'cat-file','--batch'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
hits = collections.defaultdict(list)
n=0
for sha,paths in blobs.items():
    cb.stdin.write(sha.encode()+b'\n'); cb.stdin.flush()
    hdr = cb.stdout.readline().split()
    if len(hdr)<3: continue
    typ,size = hdr[1],int(hdr[2]); data = cb.stdout.read(size); cb.stdout.read(1)
    if typ!=b'blob' or b'\0' in data[:4000] : continue
    n+=1
    for name,rx in PATS.items():
        for m in rx.finditer(data):
            line_start = data.rfind(b'\n',0,m.start())+1; line_end = data.find(b'\n',m.end()); line = data[line_start: line_end if line_end>0 else len(data)]
            val = m.group(m.lastindex) if m.lastindex else m.group(0)
            if name in ('generic_secret_assign','kite_style_assign') and (PLACEHOLDER.search(line) or PLACEHOLDER.search(val)): continue
            lineno = data.count(b'\n',0,m.start())+1
            hits[(name,paths[0],sha[:10])].append((lineno,len(val),hashlib.sha256(val).hexdigest()[:8]))
print('text blobs scanned',n,'unique blobs',len(blobs))
for (name,path,sha),lst in sorted(hits.items()):
    print(f'{name}\t{path}\tblob {sha}\tlines {[x[0] for x in lst][:5]}\tlen {[x[1] for x in lst][:3]}\tvalhash {[x[2] for x in lst][:3]}')
print('total hit groups',len(hits))
