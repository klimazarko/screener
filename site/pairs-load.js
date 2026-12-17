/* pairs-load.js: данные для скринера на сайте.
   Источники те же, что у Python-скринера, только через прокси сайта:
     список бумаг TQBR и дневные свечи   MOEX ISS через /api/iss
     биржевые фонды                       до 19.06.2026 торговались в TQTF, с 22.06.2026 в TQBR: история склеивается
     индекс IMOEX                         MOEX ISS через /api/iss
     дивиденды                            T-Invest API через /api/tinvest, иначе divs.json (smart-lab)
     можно ли шортить, лот, название      T-Invest API через /api/tinvest
   Свечи кэшируются в браузере: за день скачиваются один раз, потом докачивается только хвост. */
(function (root) {
  'use strict';
  const START = '2022-06-01';
  const SH = '/engines/stock/markets/shares/boards/TQBR/securities';
  const TF = '/engines/stock/markets/shares/boards/TQTF/securities';
  const FUND_MOVE = '2026-06-22';                  // первый день торгов фондов в TQBR
  const IDX = '/engines/stock/markets/index/boards/SNDX/securities/';
  const today = () => new Date(Date.now() + 3 * 36e5).toISOString().slice(0, 10);   // дата по Москве

  async function getJSON(url, tries = 3) {
    for (let k = 0; ; k++) {
      try {
        const r = await fetch(url);
        if (r.ok) return await r.json();
        if (k >= tries - 1 || r.status < 500) throw new Error(url + ' → ' + r.status);
      } catch (e) { if (k >= tries - 1) throw e; }
      await new Promise(res => setTimeout(res, 600 * (k + 1)));
    }
  }
  const iss = (path, q = {}) => getJSON('/api/iss?' + new URLSearchParams({path, 'iss.meta': 'off', ...q}));

  // ---------- кэш ----------
  const store = {
    get(k) { try { return JSON.parse(localStorage.getItem('ps2:' + k)); } catch (e) { return null; } },
    set(k, v) {
      try { localStorage.setItem('ps2:' + k, JSON.stringify(v)); }
      catch (e) {   // место кончилось: чистим свечи и пишем снова
        try { Object.keys(localStorage).filter(x => x.startsWith('ps2:c:')).forEach(x => localStorage.removeItem(x)); localStorage.setItem('ps2:' + k, JSON.stringify(v)); } catch (e2) {}
      }
    },
  };

  async function universe() {
    const c = store.get('u');
    if (c && c.at === today()) return c;
    const j = await iss(SH + '.json', {'iss.only': 'securities,marketdata', 'securities.columns': 'SECID,SHORTNAME,LOTSIZE', 'marketdata.columns': 'SECID,VALTODAY'});
    const col = (t, n) => j[t].columns.indexOf(n);
    const secs = j.securities.data.map(r => ({t: r[col('securities', 'SECID')], name: r[col('securities', 'SHORTNAME')], lot: r[col('securities', 'LOTSIZE')]}));
    const u = {at: today(), secs};
    store.set('u', u);
    return u;
  }

  // свечи: [[дата, close, volume]] с START; кэш по бумаге с датой загрузки
  async function candles(t, base = SH + '/', fund = false) {
    const key = 'c:' + t, c = store.get(key);
    if (c && c.at === today() && c.rows.length) return c.rows;
    let rows = c && c.rows && c.rows.length ? c.rows : [];
    let from = START;
    if (rows.length) { const d = new Date(rows[rows.length - 1][0]); d.setDate(d.getDate() - 7); from = d.toISOString().slice(0, 10); }
    const fresh = [];
    for (const b of fund && from < FUND_MOVE ? [TF + '/', base] : [base]) {
      for (let start = 0; ; ) {
        const j = await iss(b + t + '/candles.json', {from, interval: '24', start: String(start)});
        const cs = j.candles, ib = cs.columns.indexOf('begin'), ic = cs.columns.indexOf('close'), iv = cs.columns.indexOf('volume');
        if (!cs.data.length) break;
        for (const r of cs.data) fresh.push([String(r[ib]).slice(0, 10), +r[ic], iv >= 0 ? +r[iv] : 0]);
        start += cs.data.length;                    // листаем страницы до пустой
      }
    }
    const m = new Map(rows.map(r => [r[0], r]));
    for (const r of fresh) m.set(r[0], r);
    rows = [...m.values()].filter(r => r[0] >= START).sort((a, b) => a[0] < b[0] ? -1 : 1);
    store.set(key, {at: today(), rows});
    return rows;
  }

  let DV = null;
  async function dividends(t) {
    try {
      const r = await fetch('/api/tinvest?op=divs&t=' + t);
      if (r.ok) { const rows = await r.json(); if (Array.isArray(rows)) return {src: 'T-API', rows: rows.map(([d, v]) => ({d, v}))}; }
    } catch (e) {}
    DV = DV || fetch('/divs.json').then(r => r.json()).catch(() => ({}));
    const d = await DV;
    return {src: d[t] ? 'smart-lab' : 'нет', rows: (d[t] || []).map(([dd, v]) => ({d: dd, v}))};
  }
  async function shares(op = 'shares') {
    try { const r = await fetch('/api/tinvest?op=' + op); if (r.ok) { const j = await r.json(); if (!j.error) return j; } } catch (e) {}
    return null;
  }

  async function pool(items, n, fn) {
    const out = new Array(items.length); let i = 0;
    await Promise.all(Array.from({length: Math.min(n, items.length)}, async () => {
      while (i < items.length) { const k = i++; out[k] = await fn(items[k], k); }
    }));
    return out;
  }

  // Всё, что нужно движку. progress(этап, сделано, всего)
  async function loadAll(cfg, progress = () => {}) {
    progress('Список бумаг TQBR', 0, 1);
    const [u, sh0, etf] = await Promise.all([universe(), shares(), shares('etfs')]);
    const funds = root.PE.fundTickers(cfg);
    const sh = sh0 && {...sh0};
    if (sh) for (const t of funds) { if (etf && etf[t]) sh[t] = etf[t]; }
    const secids = u.secs.map(s => s.t);
    const pairs = root.PE.candidatePairs(cfg, secids);
    const tickers = [...new Set(pairs.flat())].sort();
    let done = 0; const total = tickers.length + 1;
    const raw = {}, divs = {}, divSrc = {}, errors = [];
    progress('Свечи и дивиденды', 0, total);
    await pool(tickers, 6, async (t) => {
      try {
        const fund = funds.has(t);                  // фонды дивиденды не платят, они реинвестируются
        const [rows, dv] = await Promise.all([candles(t, SH + '/', fund), fund ? {src: 'фонд', rows: []} : dividends(t)]);
        raw[t] = rows.map(r => ({d: r[0], c: r[1], v: r[2], o: r[1], h: r[1], l: r[1]}));
        divs[t] = dv.rows; divSrc[t] = dv.src;
      } catch (e) { errors.push(t); }
      progress('Свечи и дивиденды', ++done, total);
    });
    let index = null;
    try {
      const rows = await candles('IMOEX', IDX);
      index = {d: rows.map(r => r[0]), c: rows.map(r => r[1])};
    } catch (e) { errors.push('IMOEX'); }
    progress('Свечи и дивиденды', ++done, total);
    // шорт и лоты из T-API: бумаги без шорта уходят в no_short
    const noShort = sh ? tickers.filter(t => sh[t] && !sh[t].s) : [];
    const shortUnknown = sh ? tickers.filter(t => funds.has(t) && !sh[t]) : [];
    const names = Object.fromEntries(u.secs.map(s => [s.t, (sh && sh[s.t] && sh[s.t].n) || s.name]));
    const lots = Object.fromEntries(u.secs.map(s => [s.t, (sh && sh[s.t] && sh[s.t].lot) || s.lot]));
    return {at: u.at, secids, raw, divs, divSrc, index, noShort, shortUnknown, shortKnown: !!sh, names, lots, errors};
  }

  // Быстрое обновление внутри дня: один запрос текущих цен по всем бумагам TQBR.
  // Последняя дневная свеча = последняя сделка (LAST), объём = VOLTODAY. Если сегодняшней свечи ещё нет, она добавляется.
  // IMOEX не трогаем: индекс нужен только для беты спреда на окне подбора, на сегодняшний сигнал он не влияет.
  async function quickRefresh(data) {
    const sh = await iss(SH + '.json', {'iss.only': 'marketdata', 'marketdata.columns': 'SECID,LAST,VOLTODAY,SYSTIME'});
    const patch = (rows, d, c, v) => {
      if (!rows.length || !(c > 0) || !d) return false;
      const last = rows[rows.length - 1];
      if (last[0] === d) { last[1] = c; if (v != null) last[2] = v; return true; }
      if (last[0] < d) { rows.push([d, c, v || 0]); return true; }
      return false;
    };
    let n = 0;
    const col = (j, n) => j.marketdata.columns.indexOf(n);
    const iT = col(sh, 'SECID'), iC = col(sh, 'LAST'), iV = col(sh, 'VOLTODAY'), iS = col(sh, 'SYSTIME');
    for (const r of sh.marketdata.data) {
      const t = r[iT], c = iC >= 0 ? r[iC] : null, v = iV >= 0 ? r[iV] : null, sys = iS >= 0 ? r[iS] : '';
      if (!data.raw[t] || !(v > 0)) continue;              // сегодня сделок ещё не было: свечу не трогаем
      const key = 'c:' + t, cache = store.get(key);
      const rows = cache && cache.rows ? cache.rows : data.raw[t].map(r => [r.d, r.c, r.v]);
      if (patch(rows, String(sys || '').slice(0, 10), c, v)) {
        n++;
        if (cache) store.set(key, {at: cache.at, rows});
        data.raw[t] = rows.map(r => ({d: r[0], c: r[1], v: r[2], o: r[1], h: r[1], l: r[1]}));
      }
    }
    return n;
  }

  root.PL = {loadAll, quickRefresh, today, START};
})(typeof window !== 'undefined' ? window : globalThis);
