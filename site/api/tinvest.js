// Прокси к T-Invest API (T-Банк). Токен берётся из переменной окружения TINVEST_TOKEN на сервере
// и никогда не уходит в браузер. Разрешены только четыре запроса на чтение.
//   op=shares            - акции режима TQBR: можно ли шортить, лот, название
//   op=etfs              - биржевые фонды: можно ли шортить, лот, название
//   op=divs&t=SBER       - дивиденды бумаги (дата закрытия реестра и сумма на акцию)
//   op=book&t=SBER,SBERP - лучшие цены в стакане и спред в б.п.
// Сервер T-API подписан российским корневым сертификатом Минцифры (Russian Trusted Root CA,
// SHA-256 D2:6D:2D:02:...:CA:8E:CF:31), он вставлен ниже и добавляется к стандартному списку. Проверка сертификата не отключается.
const https = require('https'), tls = require('tls');

const HOST = 'invest-public-api.tbank.ru';
const BASE = '/rest/tinkoff.public.invest.api.contract.v1.';
const RU_ROOT = `-----BEGIN CERTIFICATE-----
MIIFwjCCA6qgAwIBAgICEAAwDQYJKoZIhvcNAQELBQAwcDELMAkGA1UEBhMCUlUx
PzA9BgNVBAoMNlRoZSBNaW5pc3RyeSBvZiBEaWdpdGFsIERldmVsb3BtZW50IGFu
ZCBDb21tdW5pY2F0aW9uczEgMB4GA1UEAwwXUnVzc2lhbiBUcnVzdGVkIFJvb3Qg
Q0EwHhcNMjIwMzAxMjEwNDE1WhcNMzIwMjI3MjEwNDE1WjBwMQswCQYDVQQGEwJS
VTE/MD0GA1UECgw2VGhlIE1pbmlzdHJ5IG9mIERpZ2l0YWwgRGV2ZWxvcG1lbnQg
YW5kIENvbW11bmljYXRpb25zMSAwHgYDVQQDDBdSdXNzaWFuIFRydXN0ZWQgUm9v
dCBDQTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBAMfFOZ8pUAL3+r2n
qqE0Zp52selXsKGFYoG0GM5bwz1bSFtCt+AZQMhkWQheI3poZAToYJu69pHLKS6Q
XBiwBC1cvzYmUYKMYZC7jE5YhEU2bSL0mX7NaMxMDmH2/NwuOVRj8OImVa5s1F4U
zn4Kv3PFlDBjjSjXKVY9kmjUBsXQrIHeaqmUIsPIlNWUnimXS0I0abExqkbdrXbX
YwCOXhOO2pDUx3ckmJlCMUGacUTnylyQW2VsJIyIGA8V0xzdaeUXg0VZ6ZmNUr5Y
Ber/EAOLPb8NYpsAhJe2mXjMB/J9HNsoFMBFJ0lLOT/+dQvjbdRZoOT8eqJpWnVD
U+QL/qEZnz57N88OWM3rabJkRNdU/Z7x5SFIM9FrqtN8xewsiBWBI0K6XFuOBOTD
4V08o4TzJ8+Ccq5XlCUW2L48pZNCYuBDfBh7FxkB7qDgGDiaftEkZZfApRg2E+M9
G8wkNKTPLDc4wH0FDTijhgxR3Y4PiS1HL2Zhw7bD3CbslmEGgfnnZojNkJtcLeBH
BLa52/dSwNU4WWLubaYSiAmA9IUMX1/RpfpxOxd4Ykmhz97oFbUaDJFipIggx5sX
ePAlkTdWnv+RWBxlJwMQ25oEHmRguNYf4Zr/Rxr9cS93Y+mdXIZaBEE0KS2iLRqa
OiWBki9IMQU4phqPOBAaG7A+eP8PAgMBAAGjZjBkMB0GA1UdDgQWBBTh0YHlzlpf
BKrS6badZrHF+qwshzAfBgNVHSMEGDAWgBTh0YHlzlpfBKrS6badZrHF+qwshzAS
BgNVHRMBAf8ECDAGAQH/AgEEMA4GA1UdDwEB/wQEAwIBhjANBgkqhkiG9w0BAQsF
AAOCAgEAALIY1wkilt/urfEVM5vKzr6utOeDWCUczmWX/RX4ljpRdgF+5fAIS4vH
tmXkqpSCOVeWUrJV9QvZn6L227ZwuE15cWi8DCDal3Ue90WgAJJZMfTshN4OI8cq
W9E4EG9wglbEtMnObHlms8F3CHmrw3k6KmUkWGoa+/ENmcVl68u/cMRl1JbW2bM+
/3A+SAg2c6iPDlehczKx2oa95QW0SkPPWGuNA/CE8CpyANIhu9XFrj3RQ3EqeRcS
AQQod1RNuHpfETLU/A2gMmvn/w/sx7TB3W5BPs6rprOA37tutPq9u6FTZOcG1Oqj
C/B7yTqgI7rbyvox7DEXoX7rIiEqyNNUguTk/u3SZ4VXE2kmxdmSh3TQvybfbnXV
4JbCZVaqiZraqc7oZMnRoWrXRG3ztbnbes/9qhRGI7PqXqeKJBztxRTEVj8ONs1d
WN5szTwaPIvhkhO3CO5ErU2rVdUr89wKpNXbBODFKRtgxUT70YpmJ46VVaqdAhOZ
D9EUUn4YaeLaS8AjSF/h7UkjOibNc4qVDiPP+rkehFWM66PVnP1Msh93tc+taIfC
EYVMxjh8zNbFuoc7fzvvrFILLe7ifvEIUqSVIC/AzplM/Jxw7buXFeGP1qVCBEHq
391d/9RAfaZ12zkwFsl+IKwE/OZxW8AHa9i1p4GO0YSNuczzEm4=
-----END CERTIFICATE-----`;
const CA = tls.rootCertificates.concat([RU_ROOT]);
const agent = new https.Agent({ca: CA, keepAlive: true});

function call(method, body) {
  const token = process.env.TINVEST_TOKEN;
  if (!token) return Promise.reject(Object.assign(new Error('no token'), {code: 503}));
  const data = JSON.stringify(body);
  return new Promise((resolve, reject) => {
    const req = https.request({host: HOST, path: BASE + method, method: 'POST', agent, timeout: 9000,
      headers: {Authorization: 'Bearer ' + token, 'Content-Type': 'application/json', Accept: 'application/json',
                'Content-Length': Buffer.byteLength(data), 'x-app-name': 'algo-screener.hse-study'}}, (r) => {
      let b = ''; r.setEncoding('utf8');
      r.on('data', (c) => { b += c; });
      r.on('end', () => {
        if (r.statusCode !== 200) return reject(Object.assign(new Error('tinvest ' + r.statusCode + ' ' + b.slice(0, 200)), {code: 502}));
        try { resolve(JSON.parse(b)); } catch (e) { reject(Object.assign(new Error('bad json'), {code: 502})); }
      });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', (e) => reject(Object.assign(e, {code: 502})));
    req.end(data);
  });
}
const q2n = (q) => q ? Number(q.units || 0) + Number(q.nano || 0) / 1e9 : NaN;
const TK = /^[A-Z0-9]{1,12}$/;

module.exports = async (req, res) => {
  const q = req.query || {};
  const op = String(q.op || '');
  try {
    if (op === 'shares') {
      const j = await call('InstrumentsService/Shares', {instrumentStatus: 'INSTRUMENT_STATUS_BASE'});
      const out = {};
      for (const s of j.instruments || []) if (s.classCode === 'TQBR') out[s.ticker] = {s: !!s.shortEnabledFlag, lot: s.lot, n: s.name};
      res.setHeader('Cache-Control', 's-maxage=43200, stale-while-revalidate=86400');
      return res.status(200).json(out);
    }
    if (op === 'etfs') {
      const j = await call('InstrumentsService/Etfs', {instrumentStatus: 'INSTRUMENT_STATUS_BASE'});
      const out = {};
      for (const s of j.instruments || []) if (s.classCode === 'TQTF' || s.classCode === 'TQBR') out[s.ticker] = {s: !!s.shortEnabledFlag, lot: s.lot, n: s.name};
      res.setHeader('Cache-Control', 's-maxage=43200, stale-while-revalidate=86400');
      return res.status(200).json(out);
    }
    if (op === 'divs') {
      const t = String(q.t || '');
      if (!TK.test(t)) return res.status(400).json({error: 'bad ticker'});
      const to = new Date(Date.now() + 365 * 864e5).toISOString();
      const j = await call('InstrumentsService/GetDividends', {instrumentId: t + '_TQBR', from: '2018-01-01T00:00:00Z', to});
      const rows = (j.dividends || []).filter(d => d.recordDate && d.dividendNet && (d.dividendNet.currency || 'rub').toLowerCase() === 'rub')
        .map(d => [String(d.recordDate).slice(0, 10), +q2n(d.dividendNet).toFixed(6)]).filter(r => r[1] > 0)
        .sort((a, b) => a[0] < b[0] ? -1 : 1);
      res.setHeader('Cache-Control', 's-maxage=43200, stale-while-revalidate=86400');
      return res.status(200).json(rows);
    }
    if (op === 'book') {
      const ts = String(q.t || '').split(',').filter(t => TK.test(t)).slice(0, 2);
      if (!ts.length) return res.status(400).json({error: 'bad ticker'});
      const out = {};
      await Promise.all(ts.map(async (t) => {
        const j = await call('MarketDataService/GetOrderBook', {instrumentId: t + '_TQBR', depth: 1});
        const bid = q2n(j.bids && j.bids[0] && j.bids[0].price), ask = q2n(j.asks && j.asks[0] && j.asks[0].price);
        out[t] = {bid, ask, bp: bid > 0 && ask > 0 ? +((ask - bid) / ((ask + bid) / 2) * 1e4).toFixed(1) : null};
      }));
      res.setHeader('Cache-Control', 's-maxage=10, stale-while-revalidate=20');
      return res.status(200).json(out);
    }
    return res.status(400).json({error: 'unknown op'});
  } catch (e) {
    return res.status(e.code === 503 ? 503 : 502).json({error: String(e.message || e).replace(/Bearer\s+\S+/g, '')});
  }
};
