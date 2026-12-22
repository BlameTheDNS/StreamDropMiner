// Lets phones and computers install the page as an app, and shows its push notifications.
// It handles no requests: everything comes live from the container, so the page never shows an old queue.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(self.registration.showNotification(data.title || "StreamDrop Miner", {
    body: data.body || "",
    icon: "icon-192.png",
    badge: "icon-96.png",
    tag: data.tag,
    // an emergency stays on screen until it is tapped (where the phone supports that)
    ...(data.critical ? { requireInteraction: true, vibrate: [400, 150, 400, 150, 800] } : {}),
    data: { url: data.url || "./" },
  }));
});

// A tap on a notification opens the app (or brings it to the front), its reply box for a chat mention, or the channel.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || "./", self.registration.scope).href;
  if (!url.startsWith(self.registration.scope)) { event.waitUntil(self.clients.openWindow(url)); return; }
  const mention = (/#mention\/(\w+)/.exec(url) || [])[1];
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((open) => {
    for (const client of open) {
      if (client.url.startsWith(self.registration.scope) && "focus" in client) {
        if (mention) client.postMessage({ mention });
        return client.focus();
      }
    }
    return self.clients.openWindow(url);
  }));
});
