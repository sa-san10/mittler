// Only local clients (the editor and mittler_api.py) may register files.
// This port is independent of the read-only listener, even in loopback mode.
'use strict';
const fs = require('fs'), os = require('os'), path = require('path'), http = require('http');
const { spawn } = require('child_process');
const { randomBytes } = require('crypto');
const host = '127.0.0.1';
const testPort = Number(process.env.MITTLER_WEB_TEST_PORT);
const port = testPort || 47381;
const keyFile = path.join(os.tmpdir(), 'mittler-web-' + port + '.key');

async function body(req, limit) {
  const chunks = [];
  let size = 0;
  for await (const data of req) {
    size += data.length;
    if (size > limit) throw Error('size');
    chunks.push(data);
  }
  return JSON.parse(Buffer.concat(chunks).toString());
}

function listen(dispatch, ready) {
  const key = randomBytes(32).toString('hex');
  const server = http.createServer(async (req, res) => {
    if (req.method !== 'POST' || req.headers.origin || req.headers.authorization !== key) {
      res.writeHead(403); return res.end();
    }
    try {
      const result = await dispatch(await body(req, 65536));
      res.end(JSON.stringify(result));
    } catch { res.end('{"ok":false}'); }
  });
  server.on('error', () => process.exit(1)); // simultaneous starts: only one owns the port
  server.listen(port, host, () => {
    fs.writeFileSync(keyFile, key, { mode: 0o600 });
    process.on('exit', () => { try { if (fs.readFileSync(keyFile, 'utf8') === key) fs.unlinkSync(keyFile); } catch {} });
    ready();
  });
  return server;
}

function request(message) {
  return new Promise((resolve, reject) => {
    const key = fs.readFileSync(keyFile, 'utf8');
    const req = http.request({ host, port, method: 'POST', agent: false, headers: { Authorization: key } }, res => {
      let data = '';
      res.setEncoding('utf8');
      res.on('data', chunk => { data += chunk; });
      res.on('error', reject);
      res.on('end', () => { try { resolve(JSON.parse(data)); } catch (e) { reject(e); } });
    });
    req.setTimeout(5000, () => req.destroy(Error('timeout')));
    req.on('error', reject);
    req.end(JSON.stringify(message));
  });
}

async function command(action, file, local, image = false) {
  const message = { action, file, local, image };
  try { return await request(message); } catch (e) {
    if (!['ENOENT', 'ECONNREFUSED', 'ECONNRESET'].includes(e.code)) throw e;
  }
  if (action !== 'start') return { ok: true, running: false, scenes: [], viewers: [] };
  const child = spawn(process.execPath, [path.join(__dirname, 'web_server.js')], {
    detached: true, windowsHide: true, stdio: 'ignore', cwd: __dirname,
    env: { ...process.env, ELECTRON_RUN_AS_NODE: '1', PYTHONDONTWRITEBYTECODE: '1' }
  });
  let failure;
  child.on('error', e => { failure = e; });
  child.unref();
  for (let i = 0; i < 80; i++) {
    if (failure) throw failure;
    await new Promise(resolve => setTimeout(resolve, 100));
    try { return await request(message); } catch { /* initializing */ }
  }
  throw Error('Mittler Web Preview startup failed');
}

module.exports = { command, listen, body, testPort };
if (require.main === module) {
  const [action, file, image] = process.argv.slice(2);
  const local = { python: process.env.MITTLER_WEB_PYTHON, ffmpegDir: process.env.MITTLER_WEB_FFMPEG_DIR,
    cacheDir: process.env.MITTLER_WEB_CACHE_DIR };
  if (local.python && require('./pyrender').checkPython(local.python)) delete local.python;
  command(action, file, local, image === 'image').then(result => {
    process.stdout.write(JSON.stringify(result));
  }).catch(e => { console.error(e.message); process.exitCode = 1; });
}
