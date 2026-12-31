/** Loopback-only server for the compiled OpenBMB app. No npm modules at runtime. */
import { createServer, request } from 'node:http';
import { createReadStream, readFileSync, statSync } from 'node:fs';
import { resolve, extname, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const dist = fileURLToPath(new URL('./dist', import.meta.url));
const port = Number(process.env.OMNI_WEB_PORT || process.argv[2] || 9529);
const gatewayPort = Number(process.env.OMNI_GATEWAY_PORT || process.argv[3] || 8066);
if (![port, gatewayPort].every(p => Number.isInteger(p) && p > 0 && p <= 65535) || port === gatewayPort)
  throw new Error('Invalid local port');
const gateway = 'http://127.0.0.1:' + gatewayPort;
const allowed = new Set(['127.0.0.1:' + port, 'localhost:' + port]);
const validRequest = req => allowed.has(req.headers.host) &&
  (!req.headers.origin || req.headers.origin === 'http://' + req.headers.host);
const catalog = JSON.parse(readFileSync(resolve(dist, 'config.json'), 'utf8'));
const mime = {
  '.html':'text/html; charset=utf-8', '.js':'text/javascript; charset=utf-8',
  '.css':'text/css; charset=utf-8', '.json':'application/json; charset=utf-8',
  '.png':'image/png', '.jpg':'image/jpeg', '.jpeg':'image/jpeg', '.svg':'image/svg+xml',
  '.gif':'image/gif', '.ico':'image/x-icon', '.webp':'image/webp', '.woff2':'font/woff2',
  '.wasm':'application/wasm', '.wav':'audio/wav', '.txt':'text/plain; charset=utf-8',
};
function json(response, code, data) {
  response.writeHead(code, {'Content-Type':'application/json; charset=utf-8', 'Cache-Control':'no-store'});
  response.end(JSON.stringify(data));
}
const server = createServer(async (req, res) => {
  if (!validRequest(req)) return json(res,403,{detail:'仅允许本机访问'});
  const {host} = req.headers;
  res.setHeader('Content-Security-Policy', [
    "default-src 'self'", "script-src 'self' 'wasm-unsafe-eval' blob:", "style-src 'self' 'unsafe-inline'",
    "media-src 'self' blob: data:", "img-src 'self' data: blob:", "worker-src 'self' blob:",
    "connect-src 'self' blob: ws://" + host, "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'",
  ].join('; '));
  res.setHeader('Permissions-Policy','geolocation=(),camera=(self),microphone=(self),display-capture=(self)');
  res.setHeader('Referrer-Policy','no-referrer');
  res.setHeader('X-Content-Type-Options','nosniff');
  if (!['GET','HEAD'].includes(req.method)) return json(res,405,{detail:'只读服务'});
  let route;
  try { route = decodeURIComponent(new URL(req.url, 'http://' + host).pathname); }
  catch { return json(res,400,{detail:'无效地址'}); }
  if (route === '/health') return json(res,200,{status:'ok',service:'minicpm-local-web',revision:catalog.revision,gatewayPort});
  if (route === '/metrics' || route === '/v1/models') {
    try {
      const response = await fetch(gateway + route, { signal: AbortSignal.timeout(3500), redirect:'error' });
      return json(res,response.status,await response.json());
    } catch { return json(res,503,{status:'offline',detail:'本机推理服务尚未连接'}); }
  }
  if (Object.hasOwn(catalog.paths, route)) return json(res,200,catalog.paths[route]);
  const file = resolve(dist,'.' + route + (route.endsWith('/') ? 'index.html' : ''));
  if (!file.startsWith(dist + sep) || file.includes('\0') || !Object.hasOwn(mime,extname(file)))
    return json(res,404,{detail:'没有找到文件'});
  const info = statSync(file,{throwIfNoEntry:false});
  if (!info?.isFile()) return json(res,404,{detail:'没有找到文件'});
  res.writeHead(200,{'Content-Type':mime[extname(file)],'Content-Length':info.size,
    'Cache-Control':route.startsWith('/assets/') ? 'public, max-age=31536000, immutable' : 'no-cache'});
  if (req.method==='HEAD') return res.end();
  const source = createReadStream(file);
  source.on('error',()=>res.destroy());
  res.on('close',()=>source.destroy());
  source.pipe(res);
});

// Pass websocket bytes through unchanged. The gateway always stays on loopback.
server.on('upgrade', (req, client, head) => {
  const refuse = () => client.end('HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n');
  if (!validRequest(req) || req.headers.upgrade?.toLowerCase() !== 'websocket' ||
      !req.url?.startsWith('/v1/realtime?') || !req.headers['sec-websocket-key']) return refuse();
  const headers = { Connection:'Upgrade', Upgrade:'websocket',
    'Sec-WebSocket-Key':req.headers['sec-websocket-key'], 'Sec-WebSocket-Version':'13' };
  const proxy = request(gateway + req.url,{headers});
  let upstream;
  client.on('error',()=>client.destroy());
  client.on('close',()=>{ proxy.destroy(); upstream?.destroy(); });
  proxy.on('error',()=>{ if (!client.destroyed && !upstream) refuse(); });
  proxy.on('response',r=>{ r.resume(); refuse(); });
  proxy.setTimeout(8000,()=>proxy.destroy());
  proxy.on('upgrade', (r, peer, first) => {
    upstream = peer;
    if (client.destroyed) return peer.destroy();
    peer.on('error',()=>peer.destroy());
    peer.on('close',()=>client.destroy());
    client.setNoDelay(true); peer.setNoDelay(true); peer.setTimeout(0);
    client.write('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: ' +
      r.headers['sec-websocket-accept'] + '\r\n\r\n');
    if (first.length) client.write(first);
    if (head.length) peer.write(head);
    peer.pipe(client); client.pipe(peer);
  });
  proxy.end();
});
server.listen(port,'127.0.0.1',()=>console.log('MiniCPM-o 5.5 · http://127.0.0.1:' + port));
