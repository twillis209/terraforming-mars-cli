// Serves the one-screen page (ui/dist) and passes everything else to the game server.
//   node ui/serve.mjs [PORT] [GAME_SERVER]      defaults: 8088 http://localhost:8080
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';

const dist = path.join(import.meta.dirname, 'dist');
const port = Number(process.argv[2] ?? 8088);
const game = new URL(process.argv[3] ?? 'http://localhost:8080');
const TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml',
  '.webp': 'image/webp', '.ttf': 'font/ttf', '.woff': 'font/woff', '.woff2': 'font/woff2'};
const agent = new http.Agent({keepAlive: true});

http.createServer((req, res) => {
  const {pathname} = new URL(req.url, 'http://localhost');
  if (req.method === 'GET' && (pathname === '/player' || pathname === '/the-end')) {
    res.writeHead(200, {'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-cache'});
    return fs.createReadStream(path.join(dist, 'index.html')).pipe(res);
  }
  const file = path.join(dist, pathname);
  if (/^(\/one)?\/[\w-]+(\.[\w-]+)+$/.test(pathname) && fs.existsSync(file)) {
    res.writeHead(200, {'content-type': TYPES[path.extname(file)] ?? 'application/octet-stream', 'cache-control': 'max-age=31536000'});
    return fs.createReadStream(file).pipe(res);
  }
  const out = http.request({agent, hostname: game.hostname, port: game.port || 80, path: req.url, method: req.method,
    headers: {...req.headers, host: game.host}}, (r) => {
    res.writeHead(r.statusCode, r.headers);
    r.pipe(res);
  });
  out.on('error', () => {
    if (!res.headersSent) {
      res.writeHead(502);
    }
    res.end('The game server is not answering.');
  });
  req.pipe(out);
}).listen(port, 'localhost', () => console.log(`One-screen page on http://localhost:${port}, game server ${game.origin}`));
