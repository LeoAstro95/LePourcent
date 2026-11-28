// Service worker de LePourcent : rend le site installable et l'ouvre même sans réseau.
// Stratégie « réseau d'abord » : si Internet marche, on prend toujours la dernière version
// du site ; sinon on affiche la copie gardée en mémoire.
// Les données de bourse (Supabase) ne sont jamais mises en cache : elles viennent toujours du réseau.

const CACHE = "lepourcent-v1";
const FICHIERS = [
  "./",
  "./index.html",
  "./logo.png",
  "./logo-sombre.png",
  "./favicon.png",
  "./icon-192.png",
  "./manifest.webmanifest",
];

self.addEventListener("install", (e) => {
  // fichier par fichier : si l'un manque sur le serveur, les autres sont quand même gardés
  e.waitUntil(
    caches.open(CACHE)
      .then((c) => Promise.all(FICHIERS.map((f) => c.add(f).catch(() => console.warn("Pas en cache :", f)))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (e) => {
  // supprime les anciennes versions du cache
  e.waitUntil(
    caches.keys()
      .then((cles) => Promise.all(cles.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return; // Supabase, polices… : on ne touche pas

  e.respondWith(
    fetch(e.request)
      .then((rep) => {
        const copie = rep.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copie));
        return rep;
      })
      .catch(() =>
        caches.match(e.request).then((r) => r || (e.request.mode === "navigate" ? caches.match("./index.html") : undefined))
      )
  );
});
