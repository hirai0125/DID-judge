// DID判事くん サービスワーカー（オフラインでも起動・一度見た場所は電波がなくても判定できるようにする）
const VER = 'did-hantei-v18';
const SHELL = VER + '-shell', TILES = VER + '-tiles', AIRC = 'did-hantei-air';   // 空域データは版をまたいで保持
const SHELL_FILES = [
  './', 'index.html', 'manifest.webmanifest',
  'icon-192.png', 'icon-512.png', 'apple-touch-icon.png',
  'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css'
];
const MAX_TILES = 4000;   // 地図・DIDタイルを最大4000枚まで保存（古い順に削除）

self.addEventListener('install', e => {
  // 1つ読み込めないファイルがあっても全体が失敗しないよう、1つずつ保存する
  e.waitUntil(caches.open(SHELL).then(c => Promise.all(SHELL_FILES.map(f => c.add(f).catch(() => {})))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => !k.startsWith(VER) && k !== AIRC).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function networkFirst(req) {
  const c = await caches.open(SHELL);
  try {
    const r = await fetch(req, {cache: 'no-cache'});
    if (r.ok) c.put(req, r.clone());
    return r;
  } catch (e) {
    return (await c.match(req, {ignoreSearch: true})) || (await c.match('index.html')) || Response.error();
  }
}
// 飛行禁止空域は常に最新を取りに行き、電波がないときだけ保存分を使う（保存日時を付ける）
async function airNetworkFirst(req) {
  const c = await caches.open(AIRC);
  try {
    const r = await fetch(req, {cache: 'no-cache'});
    if (r.ok || r.status === 404) {
      const body = await r.clone().arrayBuffer();
      const h = new Headers(r.headers); h.set('x-saved-at', new Date().toISOString());
      c.put(req, new Response(body, {status: r.status, statusText: r.statusText, headers: h}));
    }
    return r;
  } catch (e) {
    const hit = await c.match(req);
    // 保存分であることと保存日時は statusText で知らせる（別オリジンでも読める）
    if (hit) return new Response(await hit.arrayBuffer(), {status: hit.status, statusText: 'cached ' + (hit.headers.get('x-saved-at') || ''), headers: hit.headers});
    return new Response('', {status: 503});
  }
}
async function trimTiles(c) {
  const ks = await c.keys();
  if (ks.length > MAX_TILES) for (const k of ks.slice(0, ks.length - MAX_TILES)) await c.delete(k);
}
async function tileCache(req) {
  const c = await caches.open(TILES);
  const hit = await c.match(req);
  if (hit) return hit;
  try {
    const r = await fetch(req);
    // 404（その場所にDIDがない）も保存して、電波がなくても「DID外」と判定できるようにする
    if (r.ok || r.status === 404) { c.put(req, r.clone()); trimTiles(c); }
    return r;
  } catch (e) {
    return new Response('', {status: 503});
  }
}

self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET') return;
  // 新しいDIDの公開確認（?probe付き）は保存しない（公開前の404を覚えてしまわないように）
  if (u.hostname === 'cyberjapandata.gsi.go.jp' && /\/xyz\/(kokuarea|drone_)/.test(u.pathname)) return e.respondWith(airNetworkFirst(e.request));
  if (u.hostname === 'cyberjapandata.gsi.go.jp') return u.search.includes('probe') ? undefined : e.respondWith(tileCache(e.request));
  if (u.origin === location.origin) {
    // 本体と工業専用地域データは新しいものを優先（電波がなければ保存分）
    if (e.request.mode === 'navigate' || /\/(index\.html|kousen\.json)?$/.test(u.pathname) || u.pathname.endsWith('kousen.json'))
      return e.respondWith(networkFirst(e.request));
    return e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
  }
  if (u.hostname === 'cdnjs.cloudflare.com') return e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
});
