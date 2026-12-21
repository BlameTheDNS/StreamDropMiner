// Reads this browser's kick.com cookies and copies them as one code. Nothing is sent anywhere.
const text = document.getElementById("text"), button = document.getElementById("go");

function show(message, label, action) {
  text.textContent = message;
  button.hidden = !label;
  button.textContent = label || "";
  button.onclick = action;
}

async function start() {
  // Cloudflare's own cookies only work in this browser, so they stay here
  const cookies = (await chrome.cookies.getAll({ domain: "kick.com" })).filter((c) => !/^(cf_|__cf|_cf)/.test(c.name));
  if (!cookies.some((c) => c.name === "session_token" && c.value)) {
    show("You're not signed in to Kick in this browser. Sign in first, then open this again.", "Open Kick",
      () => chrome.tabs.create({ url: "https://kick.com" }));
    return;
  }
  const list = cookies.map((c) => ({
    name: c.name, value: c.value, domain: c.domain, path: c.path, secure: c.secure, httpOnly: c.httpOnly,
    ...(c.expirationDate ? { expiry: Math.floor(c.expirationDate) } : {}),
  }));
  const bytes = new TextEncoder().encode(JSON.stringify(list));
  const code = "SDM1:" + btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(""));
  show("Your Kick login is ready.", "Copy login code", async () => {
    await navigator.clipboard.writeText(code);
    show("Copied. Paste it in StreamDrop Miner on the Accounts page. Don't sign out of Kick in this browser: that ends the miner's login too.");
  });
}

start().catch((error) => show(`That didn't work: ${error.message}`));
