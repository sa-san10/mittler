// Local QR encoder for the short ASCII preview URL. Version 4-L, one block, mask 0.
// The capability URL must never be submitted to a third-party QR service.
function previewQR(url, canvas) {
  const bytes = new TextEncoder().encode(url);
  if (bytes.length > 78) throw Error('URL too long');
  const bits = [];
  function append(value, n) {
    for (let i = n - 1; i >= 0; i--) bits.push((value >>> i) & 1);
  }
  append(4, 4);
  append(bytes.length, 8);
  bytes.forEach(b => append(b, 8));
  append(0, 4);
  for (let i = 0; bits.length < 640; i++) append(i % 2 ? 17 : 236, 8);

  // Reed-Solomon parity over GF(256), 80 data and 20 parity bytes.
  function mul(a, b) {
    let out = 0;
    while (b) {
      if (b & 1) out ^= a;
      a = (a << 1) ^ (a & 128 ? 0x11d : 0);
      b >>>= 1;
    }
    return out;
  }
  let g = [1];
  for (let i = 0, root = 1; i < 20; i++, root = mul(root, 2)) {
    g = [...g, 0].map((x, j) => x ^ (j ? mul(g[j - 1], root) : 0));
  }
  const parity = new Array(20).fill(0);
  for (let i = 0; i < 640; i += 8) {
    const factor = parity.shift() ^ bits.slice(i, i + 8).reduce((a, b) => a * 2 + b);
    parity.push(0);
    for (let j = 0; j < 20; j++) parity[j] ^= mul(g[j + 1], factor);
  }
  parity.forEach(b => append(b, 8));

  const n = 33, rows = Array.from({ length: n }, () => new Array(n));
  for (let i = 0; i < n; i++) rows[6][i] = rows[i][6] = !(i % 2);
  function target(cx, cy, size) {
    for (let y = -size; y <= size; y++) for (let x = -size; x <= size; x++) {
      const d = Math.max(Math.abs(x), Math.abs(y));
      if (rows[cy + y] && cx + x >= 0 && cx + x < n) rows[cy + y][cx + x] = size === 4 ? d !== 4 && d !== 2 : d !== 1;
    }
  }
  target(3, 3, 4); target(n - 4, 3, 4); target(3, n - 4, 4); target(26, 26, 2);
  for (let i = 0; i < 15; i++) {
    const bit = (0x77c4 >>> i) & 1;
    if (i < 8) rows[i < 6 ? i : i + 1][8] = rows[8][n - 1 - i] = bit;
    else rows[8][i === 8 ? 7 : 14 - i] = rows[n - 15 + i][8] = bit;
  }
  rows[n - 8][8] = true;
  let k = 0, up = true;
  for (let right = n - 1; right > 0; right -= 2, up = !up) {
    if (right === 6) right--;
    for (let j = 0; j < n; j++) {
      const y = up ? n - j - 1 : j;
      for (const x of [right, right - 1]) {
        if (rows[y][x] === undefined) rows[y][x] = (bits[k++] || 0) ^ ((x + y) % 2 === 0);
      }
    }
  }
  const ctx = canvas.getContext('2d');
  canvas.width = canvas.height = (n + 8) * 6;
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = 'black';
  rows.forEach((row, y) => row.forEach((bit, x) => { if (bit) ctx.fillRect((x + 4) * 6, (y + 4) * 6, 6, 6); }));
}
