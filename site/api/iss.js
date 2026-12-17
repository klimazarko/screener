// Прокси к MOEX ISS. Браузер ходит сюда, а не на биржу напрямую.
// Пропускает только чтение котировок, свечей и дивидендов по акциям основного режима TQBR, биржевым фондам режима TQTF
// и дневных свечей индекса IMOEX (для беты спреда к рынку).
// Сервер биржи подписан российским корневым сертификатом Минцифры (Russian Trusted Root CA), которого нет в списке Node.
// Он вставлен ниже и добавляется к стандартному списку. Проверка сертификата не отключается.
const https = require('https'), tls = require('tls');

const OK_PATH = /^((\/history)?\/engines\/stock\/markets\/shares\/boards\/(TQBR|TQTF)\/securities(\/[A-Z0-9]{1,12}\/candles)?|\/engines\/stock\/markets\/index\/boards\/SNDX\/securities\/IMOEX\/candles|\/securities\/[A-Z0-9]{1,12}\/dividends)\.json$/;
const HOST = 'iss.moex.com';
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
const agent = new https.Agent({ ca: tls.rootCertificates.concat([RU_ROOT]), keepAlive: true });

function get(path) {
  return new Promise((resolve, reject) => {
    const req = https.request({
      host: HOST, path, method: 'GET', timeout: 8000,
      headers: { 'User-Agent': 'algo-screener/1.0', Accept: 'application/json' },
      agent,
    }, (r) => {
      let b = '';
      r.setEncoding('utf8');
      r.on('data', (c) => { b += c; });
      r.on('end', () => resolve({ status: r.statusCode, body: b }));
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', reject);
    req.end();
  });
}

module.exports = async (req, res) => {
  if (req.method !== 'GET' && req.method !== 'HEAD') { res.setHeader('Allow', 'GET, HEAD'); res.status(405).json({ error: 'method not allowed' }); return; }
  const q = req.query || {};
  const path = String(q.path || '');
  if (!OK_PATH.test(path)) { res.status(400).json({ error: 'path not allowed' }); return; }
  const rest = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (k === 'path') continue;
    const val = Array.isArray(v) ? v[0] : v;
    if (/^[A-Za-z0-9_.,:\-]{0,200}$/.test(k) && /^[A-Za-z0-9_.,:\-]{0,300}$/.test(String(val))) rest.set(k, String(val));
  }
  const url = '/iss' + path + (rest.toString() ? '?' + rest.toString() : '');
  // две попытки с проверкой сертификата: при пачке запросов биржа иногда не успевает ответить за 8 секунд
  let out, lastErr;
  for (let attempt = 0; attempt < 2 && !out; attempt++) {
    try { out = await get(url); } catch (e) { lastErr = e; }
  }
  if (!out) { res.status(502).json({ error: 'moex unreachable', detail: String(lastErr && lastErr.message || lastErr), code: lastErr && lastErr.code }); return; }
  const hist = path.startsWith('/history/'), short = path.endsWith('/candles.json'), divs = path.endsWith('/dividends.json');
  const daily = short && String(q.interval) === '24';
  res.setHeader('Cache-Control', divs ? 's-maxage=43200, stale-while-revalidate=86400' : hist ? 's-maxage=3600, stale-while-revalidate=7200' : daily ? 's-maxage=900, stale-while-revalidate=3600' : short ? 's-maxage=30, stale-while-revalidate=60' : 's-maxage=5, stale-while-revalidate=15');
  res.setHeader('X-Moex-Tls', 'verified');
  res.status(out.status === 200 ? 200 : 502).setHeader('Content-Type', 'application/json; charset=utf-8');
  res.send(out.body);
};
