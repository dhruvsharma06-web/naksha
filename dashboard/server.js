// Zero-dependency dashboard server: serves index.html and streams events.jsonl over SSE.
// Usage: node dashboard/server.js   then open http://localhost:4545
const http = require('http'), fs = require('fs'), path = require('path');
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
