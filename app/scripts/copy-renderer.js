// Copy the screen files that tsc does not handle (works on Mac and Windows).
const fs = require('fs');
const path = require('path');
const src = path.join(__dirname, '..', 'src', 'renderer');
const dst = path.join(__dirname, '..', 'dist', 'renderer');
fs.mkdirSync(dst, { recursive: true });
for (const f of fs.readdirSync(src)) {
  if (/\.(html|css)$/.test(f)) fs.copyFileSync(path.join(src, f), path.join(dst, f));
}
