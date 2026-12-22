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
    data: { url: data.url || "./" },
  }));
});

// A tap on a notification opens the app (or brings it to the front), or the Twitch channel it is about.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || "./", self.registration.scope).href;
  if (!url.startsWith(self.registration.scope)) { event.waitUntil(self.clients.openWindow(url)); return; }
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((open) => {
    for (const client of open) {
      if (client.url.startsWith(self.registration.scope) && "focus" in client) return client.focus();
    }
    return self.clients.openWindow(url);
  }));
});
