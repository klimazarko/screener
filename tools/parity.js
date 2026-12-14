// Сверка движка сайта с Python-скринером на одних данных.
// node tools/parity.js in.json py.csv
const fs = require('fs'), PE = require('../site/pairs-engine.js');
const [inFile, csvFile] = process.argv.slice(2);
const J = JSON.parse(fs.readFileSync(inFile, 'utf8'));
const cfg = J.cfg, raw = J.raw, idxBars = raw[cfg.index];
const index = idxBars ? {d: idxBars.map(b => b.d), c: idxBars.map(b => b.c)} : null;
const secids = Object.keys(raw);
const out = PE.run(cfg, secids, raw, cfg.dividends_file ? J.divs : null, index);
// csv Python
const lines = fs.readFileSync(csvFile, 'utf8').replace(/^﻿/, '').trim().split('\n');
const parse = (l) => { const r = []; let cur = '', q = false; for (const ch of l) { if (ch === '"') q = !q; else if (ch === ',' && !q) { r.push(cur); cur = ''; } else cur += ch; } r.push(cur); return r; };
const head = parse(lines[0]), py = lines.slice(1).map(l => Object.fromEntries(parse(l).map((v, i) => [head[i], v])));
const map = {'уровень': 'level', 'почему_не_выше': 'why', 'сигнал': 'signal'};
let bad = 0, checked = 0;
for (const p of py) {
  const j = out.rows.find(r => r.a === p.a && r.b === p.b);
  if (!j) { console.log('нет пары в JS', p.a, p.b); bad++; continue; }
  for (const col of head) {
    if (['exits', 'проверить', 'leak'].includes(col)) continue;
    const jk = map[col] || col; let jv = j[jk], pv = p[col];
    if (pv === '' && (jv === undefined || jv === '' || Number.isNaN(jv))) continue;
    checked++;
    const pn = Number(pv);
    if (pv !== '' && !Number.isNaN(pn) && typeof jv === 'number') {
      const tol = Math.max(1e-6, Math.abs(pn) * 1e-6) + (Number.isInteger(pn) ? 0 : 0.011);
      if (!(Math.abs(pn - jv) <= tol || (pv === 'inf' && jv === Infinity))) { bad++; console.log(p.a + '/' + p.b, col, 'py', pv, 'js', jv); }
    } else if (String(jv) !== pv && !(pv === 'inf' && jv === Infinity)) { bad++; console.log(p.a + '/' + p.b, col, 'py', pv, 'js', jv); }
  }
  const ex = j.exits ? Object.entries(j.exits).map(([k, v]) => k + ':' + v).join(', ') : '';
  if (p.exits && ex !== p.exits) { bad++; console.log(p.a + '/' + p.b, 'exits', p.exits, '|', ex); }
}
console.log(`пар ${py.length}, сравнено значений ${checked}, расхождений ${bad}`);
process.exit(bad ? 1 : 0);
