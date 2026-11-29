// Service worker de LePourcent : rend le site installable et l'ouvre même sans réseau.
// Stratégie « réseau d'abord » : si Internet marche, on prend toujours la dernière version
// du site ; sinon on affiche la copie gardée en mémoire.
// Les données de bourse (Supabase) ne sont jamais mises en cache : elles viennent toujours du réseau.

const CACHE = "lepourcent-v3";
const FICHIERS = [
  "./",
  "./index.html",
  "./logo.png",
  "./logo-sombre.png",
  "./favicon.png",
  "./icon-192.png",
  "./apple-touch-icon.png",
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

// ---------------------------------------------------------------- notifications
// Le script du soir envoie { titre, corps, url, tag } ; on l'affiche, même appli fermée.
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { corps: e.data ? e.data.text() : "" }; }
  e.waitUntil(
    self.registration.showNotification(d.titre || "LePourcent", {
      body: d.corps || "Ton rapport du soir est disponible.",
      icon: "icon-192.png",
      badge: "favicon.png",
      tag: d.tag || "rapport",          // un nouveau rapport remplace l'ancien au lieu de s'empiler
      renotify: true,
      data: { url: d.url || "./" },
    })
  );
});

// Un clic sur la notification ouvre (ou ramène au premier plan) LePourcent sur la bonne page
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const cible = new URL(e.notification.data?.url || "./", self.registration.scope).href;
  e.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((fenetres) => {
      for (const f of fenetres) {
        if (f.url.startsWith(self.registration.scope) && "focus" in f) return f.navigate(cible).then((c) => (c || f).focus());
      }
      return self.clients.openWindow(cible);
    })
  );
});
