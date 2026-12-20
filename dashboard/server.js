// Zero-dependency dashboard server: serves index.html and streams events.jsonl over SSE.
// Usage: node dashboard/server.js   then open http://localhost:4545
const http = require('http'), fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const REPO = path.join(__dirname, '..');
const PORT = process.env.PORT || 4545;
const FILE = path.join(__dirname, 'events.jsonl');
if (!fs.existsSync(FILE)) fs.writeFileSync(FILE, '');

const clients = new Set();
let offset = 0;

function pump() {
  const size = fs.statSync(FILE).size;
  if (size < offset) offset = 0; // file truncated
  if (size === offset) return;
  const buf = Buffer.alloc(size - offset);
  const fd = fs.openSync(FILE, 'r'); fs.readSync(fd, buf, 0, buf.length, offset); fs.closeSync(fd);
  offset = size;
  for (const line of buf.toString().split('\n')) {
    if (!line.trim()) continue;
    for (const res of clients) res.write(`data: ${line}\n\n`);
  }
}
fs.watchFile(FILE, { interval: 300 }, pump);

http.createServer((req, res) => {
  if (req.url === '/work') {
    // Work done: this branch's commits and the files not committed yet (read-only git calls).
    try {
      const git = args => execFileSync('git', args, { cwd: REPO, encoding: 'utf8', timeout: 5000 });
      const commits = git(['log', '--format=%h%x09%ad%x09%s', '--date=short', '-n', '100'])
        .split('\n').filter(Boolean).map(l => { const [hash, date, ...s] = l.split('\t'); return { hash, date, subject: s.join('\t') }; });
      const branch = git(['rev-parse', '--abbrev-ref', 'HEAD']).trim();
      const uncommitted = git(['status', '--porcelain']).split('\n').filter(Boolean).map(l => l.slice(3));
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ branch, commits, uncommitted }));
    } catch {
      res.writeHead(500, { 'Content-Type': 'application/json' }); res.end('{"error":"git unavailable"}');
    }
    return;
  }
  if (req.url === '/events') {
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
    // replay history so a fresh page shows the current state
    for (const line of fs.readFileSync(FILE, 'utf8').split('\n')) if (line.trim()) res.write(`data: ${line}\n\n`);
    clients.add(res);
    req.on('close', () => clients.delete(res));
    return;
  }
  res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
  fs.createReadStream(path.join(__dirname, 'index.html')).pipe(res);
}).listen(PORT, '127.0.0.1', () => {
  offset = fs.statSync(FILE).size;
  console.log(`Agent Control Room → http://localhost:${PORT}`);
});
