// protector service worker — 앱 껍데기(HTML/JS/CSS)만 캐시해 재방문 시 즉시 표시.
// /api/ 응답은 개인정보·최신 데이터라 절대 캐시하지 않는다.
const VERSION = 'protector-shell-v2-20261225';
const SHELL = [
  '/',
  '/manager',
  '/admin',
  '/static/css/app.css',
  '/static/css/admin.css',
  '/static/js/common.js',
  '/static/js/guardian.js',
  '/static/js/manager.js',
  '/static/js/admin.js',
  '/static/manifest.json',
  '/static/icon.svg',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.addAll(SHELL.map((u) => new Request(u, { cache: 'reload' }))))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // API는 항상 네트워크 (캐시 금지)
  if (url.pathname.startsWith('/api/')) return;
  // 서비스워커 자신은 캐시하지 않음
  if (url.pathname === '/sw.js' || url.pathname === '/static/sw.js') return;

  // stale-while-revalidate: 캐시가 있으면 즉시 보여주고, 뒤에서 새 버전으로 교체
  event.respondWith(
    caches.open(VERSION).then(async (cache) => {
      const cached = await cache.match(req, { ignoreSearch: req.mode === 'navigate' });
      const network = fetch(req)
        .then((res) => {
          if (res && res.ok) cache.put(req, res.clone());
          return res;
        })
        .catch(() => null);
      if (cached) {
        event.waitUntil(network.catch(() => {}));
        return cached;
      }
      const fresh = await network;
      if (fresh) return fresh;
      if (req.mode === 'navigate') {
        const fallback = await cache.match('/');
        if (fallback) return fallback;
      }
      return new Response('오프라인 상태예요. 연결을 확인하고 다시 열어주세요.', {
        status: 503,
        headers: { 'Content-Type': 'text/plain; charset=utf-8' },
      });
    })
  );
});
