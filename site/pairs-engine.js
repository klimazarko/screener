/* pairs-engine.js: движок парного скринера для сайта.
   Это перенос Python-скринера (pairs_data.py, pairs_research.py, pairs_backtest.py,
   pairs_screener.py) один в один: те же формулы, те же пороги, те же уровни.
   ADF считается как statsmodels.adfuller (константа, лаги по AIC, p-value по МакКиннону),
   KPSS как statsmodels.kpss (константа, лаги по Хобейну). Совпадение с Python проверено
   скриптом tools/parity.js на одних и тех же данных.
   Файл работает и в браузере (window.PE), и в Node (require). */
(function (root) {
  'use strict';
  const NaN_ = Number.NaN, INF = Number.POSITIVE_INFINITY;
  const isNum = (v) => typeof v === 'number' && !Number.isNaN(v);

  // ---------- мелочи как в Python ----------
  // round() в Python округляет половину к чётному: round(2.5) = 2
  function pyRound(x, nd = 0) {
    if (!Number.isFinite(x)) return x;
    const m = Math.pow(10, nd), y = x * m, f = Math.floor(y), d = y - f;
    let r;
    if (Math.abs(d - 0.5) < 1e-9) r = (f % 2 === 0) ? f : f + 1;
    else r = Math.round(y);
    return r / m;
  }
  const sum = (a) => { let s = 0; for (const v of a) s += v; return s; };
  const mean = (a) => a.length ? sum(a) / a.length : NaN_;
  function std(a) {                                   // pandas: ddof = 1
    if (a.length < 2) return NaN_;
    const m = mean(a); let s = 0; for (const v of a) s += (v - m) ** 2;
    return Math.sqrt(s / (a.length - 1));
  }
  const diff = (a) => a.map((v, i) => i ? v - a[i - 1] : NaN_);

  // ---------- линейная алгебра ----------
  function solve(A, b) {
    const n = b.length, M = A.map((r, i) => [...r, b[i]]);
    for (let c = 0; c < n; c++) {
      let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
      if (Math.abs(M[p][c]) < 1e-300) return null;
      [M[c], M[p]] = [M[p], M[c]];
      for (let r = 0; r < n; r++) if (r !== c) {
        const f = M[r][c] / M[c][c]; if (!f) continue;
        for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
      }
    }
    return M.map((r, i) => r[n] / r[i]);
  }
  // OLS: y по столбцам X (массив столбцов). Возвращает коэффициенты, их ошибки и сумму квадратов остатков.
  function ols(y, X, withSe = true) {
    const k = X.length, n = y.length;
    const XtX = Array.from({length: k}, () => new Array(k).fill(0)), Xty = new Array(k).fill(0);
    for (let i = 0; i < k; i++) {
      for (let j = i; j < k; j++) { let s = 0; const a = X[i], b = X[j]; for (let t = 0; t < n; t++) s += a[t] * b[t]; XtX[i][j] = XtX[j][i] = s; }
      let s = 0; const a = X[i]; for (let t = 0; t < n; t++) s += a[t] * y[t]; Xty[i] = s;
    }
    const beta = solve(XtX, Xty); if (!beta) return null;
    let ssr = 0;
    for (let t = 0; t < n; t++) { let f = 0; for (let i = 0; i < k; i++) f += beta[i] * X[i][t]; ssr += (y[t] - f) ** 2; }
    const s2 = ssr / (n - k), se = [];
    if (withSe) for (let i = 0; i < k; i++) { const e = new Array(k).fill(0); e[i] = 1; const col = solve(XtX, e); se.push(Math.sqrt(s2 * col[i])); }
    return {beta, se, ssr, n, k};
  }
  // np.polyfit(x, y, 1)[0]: наклон прямой
  function slope(x, y) {
    const mx = mean(x), my = mean(y); let sxy = 0, sxx = 0;
    for (let i = 0; i < x.length; i++) { sxy += (x[i] - mx) * (y[i] - my); sxx += (x[i] - mx) ** 2; }
    return sxy / sxx;
  }

  // ---------- нормальное распределение ----------
  function normCdf(z) {                               // точность около 1e-7
    const t = 1 / (1 + 0.3275911 * Math.abs(z) / Math.SQRT2);
    const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z / 2);
    return z >= 0 ? (1 + y) / 2 : (1 - y) / 2;
  }

  // ---------- ADF как statsmodels.adfuller(x) ----------
  function mackinnonp(stat) {                         // regression="c", N=1
    if (stat > 2.74) return 1;
    if (stat < -18.83) return 0;
    const c = stat <= -1.61 ? [2.1659, 1.4412, 0.038269] : [1.7339, 0.93202, -0.12745, -0.010368];
    let v = 0; for (let i = c.length - 1; i >= 0; i--) v = v * stat + c[i];
    return normCdf(v);
  }
  function adfRegress(x, xd, lags, fromRow, withSe = true) {
    // строки t = fromRow .. xd.length-1: xd[t] ~ x[t] + xd[t-1..t-lags] + константа
    const y = [], cols = [[]]; for (let l = 1; l <= lags; l++) cols.push([]);
    for (let t = fromRow; t < xd.length; t++) {
      y.push(xd[t]); cols[0].push(x[t]);
      for (let l = 1; l <= lags; l++) cols[l].push(xd[t - l]);
    }
    cols.push(new Array(y.length).fill(1));
    return ols(y, cols, withSe);
  }
  function adf(xIn) {
    const x = Array.from(xIn), nobs = x.length;
    let maxlag = Math.ceil(12 * Math.pow(nobs / 100, 0.25));
    maxlag = Math.min(Math.floor(nobs / 2) - 1 - 1, maxlag);
    const xd = []; for (let i = 1; i < nobs; i++) xd.push(x[i] - x[i - 1]);
    let best = null;
    for (let lags = 0; lags <= maxlag; lags++) {      // одинаковые строки для сравнения AIC
      const r = adfRegress(x, xd, lags, maxlag, false); if (!r) continue;
      const llf = -r.n / 2 * (Math.log(2 * Math.PI) + Math.log(r.ssr / r.n) + 1);
      const aic = -2 * llf + 2 * r.k;
      if (!best || aic < best.aic - 1e-12) best = {aic, lags};
    }
    const used = best ? best.lags : 0;
    const r = adfRegress(x, xd, used, used);
    const stat = r ? r.beta[0] / r.se[0] : NaN_;
    return {stat, p: mackinnonp(stat), lags: used};
  }
  const adfP = (x) => adf(x).p;

  // ---------- KPSS как statsmodels.kpss(x, "c", nlags="auto") ----------
  function kpssP(xIn) {
    const n = xIn.length, m = mean(xIn), u = Array.from(xIn, v => v - m);
    const dot = (l) => { let s = 0; for (let t = l; t < n; t++) s += u[t] * u[t - l]; return s; };
    const covlags = Math.floor(Math.pow(n, 2 / 9));
    let s0 = dot(0) / n, s1 = 0;
    for (let i = 1; i <= covlags; i++) { const p = dot(i) / (n / 2); s0 += p; s1 += i * p; }
    const sh = s1 / s0, gamma = 1.1447 * Math.pow(sh * sh, 1 / 3);
    const lags = Math.min(Math.floor(gamma * Math.pow(n, 1 / 3)), n - 1);
    let S = 0, eta = 0; for (const v of u) { S += v; eta += S * S; } eta /= n * n;
    let s = dot(0); for (let i = 1; i <= lags; i++) s += 2 * dot(i) * (1 - i / (lags + 1)); s /= n;
    const stat = eta / s, crit = [0.347, 0.463, 0.574, 0.739], pv = [0.10, 0.05, 0.025, 0.01];
    if (stat <= crit[0]) return pv[0];
    if (stat >= crit[3]) return pv[3];
    for (let i = 0; i < 3; i++) if (stat <= crit[i + 1]) return pv[i] + (stat - crit[i]) / (crit[i + 1] - crit[i]) * (pv[i + 1] - pv[i]);
    return pv[3];
  }

  // ---------- полураспад спреда ----------
  function halfLife(s) {
    const lag = s.slice(0, -1), d = []; for (let i = 1; i < s.length; i++) d.push(s[i] - s[i - 1]);
    const phi = slope(lag, d);
    return phi < 0 ? -Math.log(2) / phi : INF;
  }

  // ======================= данные (pairs_data.py) =======================
  // bars: [{d:'YYYY-MM-DD', o,h,l,c,v}] по возрастанию даты
  function adjustSplits(bars, splits) {
    let out = bars.map(b => ({...b}));
    for (const [date, ratio] of splits || []) for (const b of out) if (b.d < date) {
      b.o /= ratio; b.h /= ratio; b.l /= ratio; b.c /= ratio; b.v *= ratio;
    }
    return out;
  }
  // Дивиденд: цены до отсечки x (1 - D/P). divs: [{d: дата закрытия реестра, v: руб на акцию}].
  // Первый день без дивиденда: при расчётах T+1 (с 31.07.2023) это день закрытия реестра,
  // при T+2 (раньше) торговый день перед ним.
  function exIndex(bars, rec) {
    let i = bars.findIndex(b => b.d >= rec);
    if (i < 0) return -1;
    if (rec < '2023-07-31') i -= 1;
    return i;
  }
  function adjustDividends(bars, divs) {
    const out = bars.map(b => ({...b})), used = [];
    for (const dv of [...(divs || [])].sort((a, b) => a.d < b.d ? -1 : 1)) {
      const ex = exIndex(out, dv.d);
      if (ex <= 0) continue;                          // отсечка вне истории
      const p = out[ex - 1].c;
      if (dv.v / p > 0.5) { used.push(dv.d + ' пропущен'); continue; }
      const k = 1 - dv.v / p, pe = out[ex].c;
      // дивиденд не сходится с ценой: без поправки скачка нет, с поправкой он больше 30%
      if (Math.abs(pe / (p * k) - 1) > 0.3 && Math.abs(pe / p - 1) <= 0.3) { used.push(dv.d + ' не сходится с ценой, пропущен'); continue; }
      for (let i = 0; i < ex; i++) { const b = out[i]; b.o *= k; b.h *= k; b.l *= k; b.c *= k; }
      used.push(dv.d + ' ' + dv.v);
    }
    return {bars: out, used};
  }
  // проверка свечей: дубликаты, нулевые цены, скачки, пропуски
  function check(bars) {
    const pr = [];
    const seen = new Set(); let dup = false; for (const b of bars) { if (seen.has(b.d)) dup = true; seen.add(b.d); }
    if (dup) pr.push('дубликаты');
    if (bars.some(b => !(b.c > 0))) pr.push('нулевые цены');
    let jump = false, gap = false;
    for (let i = 1; i < bars.length; i++) {
      if (Math.abs(bars[i].c / bars[i - 1].c - 1) > 0.3) jump = true;
      if ((Date.parse(bars[i].d) - Date.parse(bars[i - 1].d)) / 864e5 > 5) gap = true;
    }
    if (jump) pr.push('скачок больше 30%: сплит?');
    if (gap) pr.push('пропуск больше 5 дней');
    return pr;
  }
  function candidatePairs(cfg, secids) {
    const S = new Set(secids), out = [], key = new Set();
    const add = (a, b) => { const k = a + '/' + b; if (!key.has(k) && S.has(a) && S.has(b)) { key.add(k); out.push([a, b]); } };
    if (cfg.auto_pref_pairs !== false) [...S].sort().forEach(t => { if (S.has(t + 'P')) add(t, t + 'P'); });
    for (const p of cfg.pairs || []) add(p[0], p[1]);
    for (const g of [...(cfg.groups || []), ...(cfg.etf_groups || [])]) for (let i = 0; i < g.length; i++) for (let j = i + 1; j < g.length; j++) add(g[i], g[j]);
    if (cfg.stock_etf) for (const t of cfg.stock_etf.stocks) add(t, cfg.stock_etf.fund);
    return out;
  }
  // биржевые фонды, которые участвуют в парах
  function fundTickers(cfg) {
    return new Set([...(cfg.etf_groups || []).flat(), ...(cfg.stock_etf ? [cfg.stock_etf.fund] : [])]);
  }
  function pairType(a, b, cfg) {
    const f = fundTickers(cfg), n = f.has(a) + f.has(b);
    return n === 2 ? 'etf' : n === 1 ? 'stock_etf' : b === a + 'P' ? 'pref' : 'sector';
  }
  // raw: {T: bars}, divs: {T: [{d,v}]}. Возвращает цены закрытия по датам, обороты и таблицу базы.
  function prepareBase(cfg, tickers, raw, divs) {
    const prices = {}, turnover = {}, table = [];
    for (const t of tickers) {
      const row = {t, rows: 0, period: '', problems: '', splits: '', divs: '', excluded: ''};
      let bars = raw[t];
      if (!bars || !bars.length) { row.excluded = 'нет данных'; table.push(row); continue; }
      const m = new Map(); for (const b of bars) if (!m.has(b.d)) m.set(b.d, b);
      bars = [...m.values()].sort((a, b) => a.d < b.d ? -1 : 1);
      const sp = (cfg.splits || {})[t];
      if (sp) { bars = adjustSplits(bars, sp); row.splits = sp.map(s => s[0] + ' ' + s[1] + ':1').join('; '); }
      if (divs) { const r = adjustDividends(bars, divs[t] || []); bars = r.bars; row.divs = r.used.length ? r.used.length + ' шт.' : 'нет'; }
      const problems = check(bars);
      const zero = bars.filter(b => !(b.v > 0)).length / bars.length;
      if (zero > cfg.max_zero_volume) problems.push('дней без торгов ' + Math.round(zero * 100) + '%');
      // праздники дают паузу до 10 дней; месяц без торгов это остановка бумаги, данные склеены через дыру
      let maxGap = 0; for (let i = 1; i < bars.length; i++) maxGap = Math.max(maxGap, (Date.parse(bars[i].d) - Date.parse(bars[i - 1].d)) / 864e5);
      if (maxGap > (cfg.max_gap_days ?? 30)) problems.push('остановка торгов ' + Math.round(maxGap) + ' дн.');
      row.rows = bars.length; row.problems = problems.join(', ') || 'OK';
      row.period = bars[0].d + ' .. ' + bars[bars.length - 1].d;
      const serious = problems.filter(p => !p.startsWith('пропуск'));
      if (serious.length) row.excluded = serious.join(', ');
      else {
        prices[t] = {d: bars.map(b => b.d), c: bars.map(b => b.c)};
        const tail = bars.slice(-21); turnover[t] = mean(tail.map(b => b.c * b.v));
      }
      table.push(row);
    }
    return {prices, turnover, table};
  }

  // ======================= исследование (pairs_research.py) =======================
  function fitPair(la, lb, shortDays) {
    const beta = slope(lb, la), spread = la.map((v, i) => v - beta * lb[i]);
    const bs = slope(lb.slice(-shortDays), la.slice(-shortDays));
    return {beta, p_adf: adfP(spread), p_kpss: kpssP(spread), half_life: halfLife(spread),
            beta_drift: Math.abs(bs - beta) / Math.abs(beta)};
  }
  const zWindow = (hl, s) => Math.min(s.z_window_max, Math.max(s.z_window_min, pyRound(s.z_window_hl * hl)));
  // окно заканчивается вчера, σ не ниже границы
  function zscore(sp, w, floor) {
    const n = sp.length, z = new Array(n).fill(NaN_);
    for (let i = w; i < n; i++) {
      const win = sp.slice(i - w, i);
      if (win.some(v => !isNum(v))) continue;
      const m = mean(win), sd = Math.max(std(win), floor);
      z[i] = (sp[i] - m) / sd;
    }
    return z;
  }
  function eventStudyZ(sp, z, zIn, horizon, beta) {
    const r = [];
    for (let i = 0; i < z.length; i++) {
      const up = z[i] >= zIn, dn = z[i] <= -zIn;
      const upPrev = i > 0 && z[i - 1] >= zIn, dnPrev = i > 0 && z[i - 1] <= -zIn;
      if (!((up && !upPrev) || (dn && !dnPrev))) continue;
      if (i + horizon >= sp.length) continue;
      const side = -Math.sign(z[i]);
      r.push(side * (sp[i + horizon] - sp[i]) / (1 + Math.abs(beta)) * 1e4);
    }
    if (r.length < 2) return {n: r.length, mean_bp: NaN_, std_bp: NaN_, t_stat: NaN_, share_pos: NaN_};
    const m = mean(r), s = std(r);
    return {n: r.length, mean_bp: pyRound(m, 1), std_bp: pyRound(s, 1),
            t_stat: pyRound(m / (s / Math.sqrt(r.length)), 2), share_pos: pyRound(r.filter(v => v > 0).length / r.length, 2)};
  }
  // index: {d:[], c:[]}; dates: даты la/lb
  function marketBeta(dates, la, lb, beta, index) {
    if (!index) return NaN_;
    const xs = [], ys = [];
    for (let i = 1; i < dates.length; i++) {
      const ri = indexRet(index, dates[i]);       // доходность индекса по его собственному ряду
      if (!isNum(ri)) continue;
      xs.push(ri); ys.push(((la[i] - la[i - 1]) - beta * (lb[i] - lb[i - 1])) / (1 + Math.abs(beta)));
    }
    if (xs.length < 60) return NaN_;
    return slope(xs, ys);
  }
  function indexRet(index, d) {
    if (!index._pos) index._pos = new Map(index.d.map((x, i) => [x, i]));
    const i = index._pos.get(d);
    if (i === undefined || i === 0) return NaN_;
    return Math.log(index.c[i]) - Math.log(index.c[i - 1]);
  }
  function recentLink(la, lb, beta, days) {
    const sp = la.map((v, i) => v - beta * lb[i]).slice(-days);
    return [adfP(sp), halfLife(sp)];
  }

  // ======================= бэктест (pairs_backtest.py) =======================
  function signals(z, zIn, zOut, zStop, maxDays) {
    let pos = 0, days = 0; const out = [], reasons = [];
    for (const v of z) {
      if (pos === 0) {
        if (zIn <= v && v < zStop) { pos = -1; days = 0; }
        else if (-zStop < v && v <= -zIn) { pos = 1; days = 0; }
      } else {
        days += 1;
        const x = -pos * v; let reason = null;
        if (x < zOut) reason = 'возврат';
        else if (x > zStop) reason = 'стоп';
        else if (days >= maxDays) reason = 'время';
        if (reason) { pos = 0; reasons.push(reason); }
      }
      out.push(pos);
    }
    return {pos: out, reasons};
  }
  function backtestPair(dates, la, lb, beta, z, s, maxDays, costMult = 1, lag = 1) {
    const side = (s.fee + s.slip_bp / 1e4) * costMult;
    const {pos: sig, reasons} = signals(z, s.z_in, s.z_out, s.z_stop, maxDays);
    const n = sig.length, pos = sig.map((_, i) => i >= lag ? sig[i - lag] : 0);
    const gross = new Array(n), net = new Array(n);
    for (let i = 0; i < n; i++) {
      const sr = i ? ((la[i] - la[i - 1]) - beta * (lb[i] - lb[i - 1])) / (1 + Math.abs(beta)) : 0;
      gross[i] = pos[i] * sr;
      const tr = i ? Math.abs(pos[i] - pos[i - 1]) : Math.abs(pos[i]);
      net[i] = gross[i] - tr * side;
    }
    const trades = [];
    let i = 0;
    while (i < n) {
      let j = i; while (j + 1 < n && pos[j + 1] === pos[i]) j++;
      if (pos[i] !== 0) {
        let g = 0; for (let k = i; k <= j; k++) g += gross[k];
        trades.push({entry: dates[i], entryIdx: i, exitIdx: j, days: j - i + 1, side: pos[i], gross_bp: g * 1e4, net_bp: (g - 2 * side) * 1e4});
      }
      i = j + 1;
    }
    trades.forEach((t, k) => { t.exit = reasons[k] || 'открыта'; });
    return {net, trades};
  }
  function stats(net, trades) {
    let eq = 1, peak = 1, dd = 0; const equity = [];
    for (const r of net) { eq *= 1 + r; peak = Math.max(peak, eq); dd = Math.min(dd, eq / peak - 1); equity.push(eq); }
    const years = net.length / 252, total = eq - 1;
    const cagr = years > 0 ? Math.pow(1 + total, 1 / years) - 1 : NaN_;
    const negs = net.filter(v => v < 0), downside = std(negs) * Math.sqrt(252), vol = std(net) * Math.sqrt(252);
    const n = trades.length, pnl = trades.map(t => t.net_bp);
    const wins = pnl.filter(v => v > 0), losses = pnl.filter(v => v <= 0), sd = n > 1 ? std(pnl) : NaN_;
    const sdNet = std(net);
    return {
      n_trades: n,
      trades_year: years ? pyRound(n / years, 1) : 0,
      avg_gross_bp: n ? pyRound(mean(trades.map(t => t.gross_bp)), 1) : NaN_,
      avg_net_bp: n ? pyRound(mean(pnl), 1) : NaN_,
      t_stat: n > 1 && sd > 0 ? pyRound(mean(pnl) / sd * Math.sqrt(n), 2) : NaN_,
      share_pos: n ? pyRound(wins.length / n, 2) : NaN_,
      profit_factor: losses.length && sum(losses) < 0 ? pyRound(sum(wins) / -sum(losses), 2) : NaN_,
      days_avg: n ? pyRound(mean(trades.map(t => t.days)), 1) : NaN_,
      bp_per_day: n ? pyRound(sum(pnl) / sum(trades.map(t => t.days)), 1) : NaN_,
      'total_%': pyRound(total * 100, 2),
      'cagr_%': pyRound(cagr * 100, 2),
      'vol_%': pyRound(vol * 100, 2),
      sharpe: sdNet > 0 ? pyRound(mean(net) / sdNet * Math.sqrt(252), 2) : 0,
      sortino: downside > 0 ? pyRound(mean(net) * 252 / downside, 2) : NaN_,
      'max_dd_%': pyRound(dd * 100, 2),
      calmar: dd < 0 ? pyRound(cagr / -dd, 2) : NaN_,
      equity,
    };
  }
  const pick = (a, mask) => a.filter((_, i) => mask[i]);
  function runWindow(P, fit, test, s, costMult = 1, lag = 1, f0 = null) {
    const f = f0 || fitPair(pick(P.la, fit), pick(P.lb, fit), s.beta_short_days);
    const hl = f.half_life;
    if (!Number.isFinite(hl) || hl <= 0) return {f, res: null};
    const window = zWindow(hl, s), maxDays = Math.max(5, pyRound(s.max_hold_hl * hl));
    const spread = P.la.map((v, i) => v - f.beta * P.lb[i]);
    const floor = std(pick(spread, fit)) * s.sigma_floor;
    const z = zscore(spread, window, floor);
    const bt = backtestPair(pick(P.dates, test), pick(P.la, test), pick(P.lb, test), f.beta, pick(z, test), s, maxDays, costMult, lag);
    return {f, res: {window, maxDays, z, spread, floor, net: bt.net, trades: bt.trades, testDates: pick(P.dates, test)}};
  }
  function walkForward(P, s, yearsFit = 2) {
    const yr = P.dates.map(d => +d.slice(0, 4)), rows = [];
    const y0 = Math.min(...yr), y1 = Math.max(...yr);
    for (let y = y0 + yearsFit; y <= y1; y++) {
      const fit = yr.map(v => v >= y - yearsFit && v < y), test = yr.map(v => v === y);
      if (fit.filter(Boolean).length < 250 || test.filter(Boolean).length < 60) continue;
      const {res} = runWindow(P, fit, test, s);
      if (!res) { rows.push({year: y, n_trades: 0, 'total_%': 0}); continue; }
      const st = stats(res.net, res.trades);
      rows.push({year: y, n_trades: st.n_trades, 'total_%': st['total_%'], sharpe: st.sharpe});
    }
    return rows;
  }
  function paramMap(P, fit, test, s, zIns = [1.5, 2.0, 2.5], zOuts = [0.0, 0.5, 1.0]) {
    const f = fitPair(pick(P.la, fit), pick(P.lb, fit), s.beta_short_days);
    return zIns.map(zi => zOuts.map(zo => {
      const {res} = runWindow(P, fit, test, {...s, z_in: zi, z_out: zo}, 1, 1, f);
      return res ? stats(res.net, res.trades)['total_%'] : NaN_;
    }));
  }

  // ======================= скринер (pairs_screener.py) =======================
  const LEVELS = ['—', 'Базовый', 'Хороший', 'Отличный', 'Топовый'];
  function alignPair(A, B) {
    const mb = new Map(B.d.map((d, i) => [d, B.c[i]])), dates = [], a = [], b = [];
    A.d.forEach((d, i) => { const v = mb.get(d); if (v !== undefined && isNum(A.c[i]) && isNum(v)) { dates.push(d); a.push(A.c[i]); b.push(v); } });
    return {dates, a, b, la: a.map(Math.log), lb: b.map(Math.log)};
  }
  function kellyHalf(trades) {
    const pnl = trades.map(t => t.net_bp), w = pnl.filter(v => v > 0), l = pnl.filter(v => v <= 0);
    if (!w.length || !l.length || mean(l) === 0) return NaN_;
    const p = w.length / pnl.length, b = mean(w) / -mean(l);
    return pyRound(Math.max(0, p - (1 - p) / b) / 2, 2);
  }
  // итог по календарным годам из тех же сделок, что и в основном прогоне (год с менее чем 20 днями пропускаем)
  function yearlyFromRun(dates, net) {
    const by = new Map();
    dates.forEach((d, i) => { const y = +d.slice(0, 4); if (!by.has(y)) by.set(y, []); by.get(y).push(net[i]); });
    return [...by.entries()].sort((p, q) => p[0] - q[0]).filter(([, v]) => v.length >= 20)
      .map(([year, v]) => ({year, 'total_%': pyRound((v.reduce((e, r) => e * (1 + r), 1) - 1) * 100, 2)}));
  }
  function screenPair(a, b, prices, cfg, index, extra = {}) {
    const s = cfg.screener, P = alignPair(prices[a], prices[b]), n = P.dates.length;
    const cut = Math.trunc(n * s.fit_share);
    if (cut < 250 || n - cut < 120) return null;
    const fit = P.dates.map((_, i) => i < cut), test = fit.map(v => !v);
    const {f, res} = runWindow(P, fit, test, s);
    const hl = f.half_life;
    const row = {a, b, beta: pyRound(f.beta, 3), p_adf: pyRound(f.p_adf, 4), p_kpss: pyRound(f.p_kpss, 3),
                 half_life: Number.isFinite(hl) ? pyRound(hl, 1) : INF, beta_drift: pyRound(f.beta_drift, 2), _P: P, _cut: cut};
    if (!res) { row.level = LEVELS[0]; row.why = 'полураспад в коридоре'; return row; }
    const ev = eventStudyZ(pick(res.spread, fit), pick(res.z, fit), s.z_in, Math.max(1, pyRound(hl)), f.beta);
    for (const k in ev) row['ev_' + k] = ev[k];

    const base = stats(res.net, res.trades);
    const r2 = runWindow(P, fit, test, s, 2, 1, f).res, rl = runWindow(P, fit, test, s, 1, 2, f).res;
    const st2 = stats(r2.net, r2.trades), lagged = stats(rl.net, rl.trades);
    const a0 = base.avg_gross_bp, a1 = lagged.avg_gross_bp;
    const drop = (a0 && a0 > 0 && isNum(a1)) ? 1 - a1 / a0 : NaN_;
    const wf = yearlyFromRun(pick(P.dates, test), res.net);
    const [pRecent, hlRecent] = recentLink(P.la, P.lb, f.beta, s.recent_days);
    const zNow = res.z[n - 1];       // на β подбора, как весь бэктест
    const trades = res.trades, stops = trades.filter(t => t.exit === 'стоп');
    const cnt = (k) => trades.filter(t => t.exit === k).length;
    Object.assign(row, {
      z_window: res.window, max_days: res.maxDays,
      p_adf_test: pyRound(adfP(pick(res.spread, test)), 4),
      ...Object.fromEntries(Object.entries(base).filter(([k]) => k !== 'equity')),
      'total_%_costs_x2': st2['total_%'], avg_net_bp_x2: st2.avg_net_bp,
      leak_drop: isNum(drop) ? pyRound(drop, 2) : NaN_, leak: drop > 0.5 ? 'утечка' : 'чисто',
      wf_years: wf.length,
      wf_pos_share: wf.length ? pyRound(wf.filter(w => w['total_%'] > 0).length / wf.length, 2) : NaN_,
      'wf_median_%': wf.length ? pyRound(median(wf.map(w => w['total_%'])), 2) : NaN_,
      market_beta: pyRound(marketBeta(pick(P.dates, fit), pick(P.la, fit), pick(P.lb, fit), f.beta, index), 3),
      p_adf_recent: pyRound(pRecent, 4),
      hl_recent: Number.isFinite(hlRecent) ? pyRound(hlRecent, 1) : INF,
      stop_share: trades.length ? pyRound(stops.length / trades.length, 2) : NaN_,
      risk_bp: stops.length ? pyRound(stops.length / trades.length * -mean(stops.map(t => t.net_bp)), 1) : 0,
      kelly_half: kellyHalf(trades),
      exits: {возврат: cnt('возврат'), стоп: cnt('стоп'), время: cnt('время'), открыта: cnt('открыта')},
      z_now: pyRound(zNow, 2),
      h_shares: pyRound(f.beta * P.a[n - 1] / P.b[n - 1], 3),
      turnover_mln: pyRound(Math.min(cfg._turnover[a], cfg._turnover[b]) / 1e6, 1),
      ...extra,
    });
    row._res = res; row._wf = wf; row._equity = base.equity; row._fit = fit; row._test = test;
    row._zAll = res.z;              // Z на β подбора: последняя точка и есть сегодняшний сигнал
    const g = grade(row, cfg); row.level = g[0]; row.why = g[1]; row.checks = g[2];
    row.signal = signalText(row, s, fundTickers(cfg));
    row.flag = row.sharpe > 2 ? 'Sharpe > 2: искать ошибку' : '';
    return row;
  }
  function median(a) { const b = [...a].sort((x, y) => x - y), m = b.length >> 1; return b.length % 2 ? b[m] : (b[m - 1] + b[m]) / 2; }

  // Возвращает [уровень, первое невыполненное условие, все проверки по ступеням]
  function grade(r, cfg) {
    const g = cfg.grade, s = cfg.screener, cost = 2 * (s.fee * 1e4 + s.slip_bp), ns = new Set(cfg.no_short || []);
    const steps = [
      [['ADF p < порога', r.p_adf < g.p_adf_max],
       ['полураспад в коридоре', g.hl_min <= r.half_life && r.half_life <= g.hl_max],
       ['ликвидность', r.turnover_mln >= g.min_turnover_mln],
       ['обе ноги шортятся', !ns.has(r.a) && !ns.has(r.b)]],
      [['событий хватает', r.ev_n >= g.min_events],
       ['событие больше издержек', r.ev_mean_bp > cost],
       ['сделок хватает', r.n_trades >= g.min_trades],
       ['после издержек в плюсе', r.avg_net_bp > 0 && r['total_%'] > 0],
       ['β не плывёт', r.beta_drift <= g.beta_drift_max],
       ['спред не ходит за рынком', !(Math.abs(r.market_beta) > g.market_beta_max)]],
      [['издержки x2 в плюсе', r.avg_net_bp_x2 > 0],
       ['t-stat сделок', r.t_stat >= g.t_stat_min],
       ['KPSS не против', r.p_kpss > g.p_kpss_min],
       ['связь на тесте', r.p_adf_test < g.p_adf_test_max],
       ['годы в плюсе', r.wf_pos_share >= g.wf_pos_share_min],
       ['leak-тест', r.leak === 'чисто'],
       ['Sharpe не больше 2', r.sharpe <= 2]],
      [['шорт проверен', cfg.short_known !== false && !(cfg.short_unknown || []).some(t => t === r.a || t === r.b)],
       ['связь жива сейчас', r.p_adf_recent < g.p_adf_recent_max],
       ['полураспад не вырос', r.hl_recent <= g.hl_growth_max * r.half_life],
       ['сигнал сейчас', s.z_in <= Math.abs(r.z_now) && Math.abs(r.z_now) < s.z_stop]],
    ];
    let level = 0;
    for (const checks of steps) {
      const failed = checks.filter(c => !c[1]);
      if (failed.length) return [LEVELS[level], failed[0][0], steps];
      level += 1;
    }
    return [LEVELS[level], '', steps];
  }
  function signalText(r, s, funds = new Set()) {
    const z = r.z_now;
    if (!isNum(z) || Math.abs(z) < s.z_in) return 'нет';
    if (Math.abs(z) >= s.z_stop) return 'за стопом';
    const fund = funds.has(r.a) || funds.has(r.b);
    const lots = 'на 1 ' + (fund ? 'бумагу ' : 'акцию ') + r.a + ' ' + r.h_shares + (fund ? ' бумаг ' : ' акций ') + r.b;
    return z > 0 ? 'продать ' + r.a + ', купить ' + r.b + ' (' + lots + ')' : 'купить ' + r.a + ', продать ' + r.b + ' (' + lots + ')';
  }
  // юнит-экономика: маржа, годовая доходность, безубыточный капитал
  function unitEconomics(edge, cost, risk, n, share, fixed, capital) {
    const margin = edge - cost - risk, annual = margin / 1e4 * share * n, gross = annual * capital;
    return {margin_bp: margin, annual_pct: pyRound(annual * 100, 2), result_rub: pyRound(gross), net_rub: pyRound(gross - fixed),
            breakeven: annual > 0 ? pyRound(fixed / annual) : INF};
  }
  function businessPlan(r, cfg) {
    const s = cfg.screener, bp = cfg.business, cost = 2 * (s.fee * 1e4 + s.slip_bp), risk = Math.max(r.risk_bp, bp.risk_bp_min);
    const runs = [['база', cost, r.trades_year], ['издержки x2', 2 * cost, r.trades_year], ['сделок /2', cost, r.trades_year / 2]];
    return runs.map(([name, c, n]) => ({name, cost_bp: c, risk_bp: risk, trades_year: n,
      ...unitEconomics(r.avg_gross_bp, c, risk, n, bp.capital_share, bp.fixed_costs, bp.capital)}));
  }

  // весь прогон: secids, raw {T: bars}, divs {T: [{d,v}]}, index {d,c}
  function run(cfg, secids, raw, divs, index, extraFor = () => ({}), onPair) {
    const pairs = candidatePairs(cfg, secids);
    const tickers = [...new Set(pairs.flat())].sort();
    const base = prepareBase(cfg, tickers, raw, divs);
    cfg._turnover = base.turnover;
    const rows = [];
    for (const [a, b] of pairs) {
      if (!(a in base.prices) || !(b in base.prices)) { rows.push({a, b, level: '—', why: 'данные не прошли проверку', excluded: true}); continue; }
      const r = screenPair(a, b, base.prices, cfg, index, extraFor(a, b));
      rows.push(r || {a, b, level: '—', why: 'мало истории', excluded: true});
      if (onPair) onPair(rows[rows.length - 1]);
    }
    rows.sort((x, y) => (LEVELS.indexOf(y.level) - LEVELS.indexOf(x.level)) || ((isNum(y.t_stat) ? y.t_stat : -1e9) - (isNum(x.t_stat) ? x.t_stat : -1e9)));
    return {pairs, rows, base};
  }

  const PE = {pyRound, mean, std, ols, slope, normCdf, adf, adfP, kpssP, halfLife, adjustSplits, adjustDividends, exIndex, check,
              candidatePairs, fundTickers, pairType, prepareBase, fitPair, zWindow, zscore, eventStudyZ, marketBeta, recentLink, signals, backtestPair,
              stats, runWindow, walkForward, yearlyFromRun, paramMap, alignPair, screenPair, grade, signalText, kellyHalf, unitEconomics,
              businessPlan, run, LEVELS, pick};
  if (typeof module !== 'undefined' && module.exports) module.exports = PE; else root.PE = PE;
})(typeof window !== 'undefined' ? window : globalThis);
