const CACHE_NAME = 'spc-lms-static-v3';
const STATIC_ASSETS = [
  '/static/shivaji_polytechnic_college/css/theme.css?v=20261219c',
  '/static/shivaji_polytechnic_college/css/workspace.css?v=20261219c',
  '/static/shivaji_polytechnic_college/css/assignments.css?v=20261219c',
  '/static/shivaji_polytechnic_college/css/learning-analytics.css?v=20261219c',
  '/shivaji-polytechnic-college/offline/'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))
      );
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // Security: Never cache auth, pdf, json, or state-changing requests
  if (
    event.request.method !== 'GET' ||
    url.pathname.includes('/login/') ||
    url.pathname.includes('/logout/') ||
    url.pathname.includes('/download/') ||
    url.pathname.endsWith('.pdf')
  ) {
    return;
  }

  // Network-first strategy with offline fallback
  event.respondWith(
    fetch(event.request)
      .catch(() => {
        return caches.match(event.request).then((response) => {
          if (response) return response;
          if (event.request.mode === 'navigate') {
            return caches.match('/shivaji-polytechnic-college/offline/');
          }
        });
      })
  );
});
