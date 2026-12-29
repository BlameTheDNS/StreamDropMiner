"use strict";
// StreamDrop Miner web interface: talks to docker/web/server.py.

const $ = (id) => document.getElementById(id);
let dropsTab = "overview";
let state = { items: [], accounts: [], settings: {}, reward_cases: [] };
let rewardHistory = [];
let dropHistory = [];
let campaigns = [];
let login = null;
const logs = [];

// ---- helpers ---------------------------------------------------------------

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "style") el.style.cssText = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

function clock(seconds) {
  seconds = Math.max(0, Math.floor(seconds || 0));
  const hours = Math.floor(seconds / 3600), minutes = Math.floor((seconds % 3600) / 60);
  if (hours) return minutes ? `${hours}h ${minutes}m` : `${hours}h`;
  return minutes ? `${minutes}m` : `${seconds}s`;
}

function bar(percent, color) {
  return h("div", { class: "bar" }, h("i", { style: `width:${Math.max(0, Math.min(100, percent))}%;background:${color}` }));
}

function toast(title, message, mention, critical) {
  const el = h("div", { class: `toast${critical ? " critical" : ""}`, role: critical ? "alert" : null }, h("b", {}, title), message || "",
    mention ? h("div", {}, h("button", { class: "link", onclick: () => { el.remove(); openReply(mention); } }, "Reply")) : null,
    critical ? h("div", {}, h("button", { class: "link", onclick: () => el.remove() }, "OK")) : null);
  $("toasts").append(el);
  if (!critical) setTimeout(() => el.remove(), mention ? 20000 : 6000);
}

async function command(name, payload = {}) {
  try {
    const response = await fetch(`api/command/${name}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (result && result.items) applyState(result);
    if (result && result.ok === false && result.error && !result.needs_name) toast("Something went wrong", result.error);
    return result || {};
  } catch (error) {
    toast("No connection", String(error));
    return { ok: false, error: String(error) };
  }
}

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---- navigation --------------------------------------------------------------

// Every page and tab has its own address (#points/history, #settings/kick), so Back and
// links work; changing tabs adds a step to the browser history.
let routeReady = false, routing = false, currentPage = "main";
function pageHash() {
  const tab = {
    drops: dropsTab === "overview" ? "" : dropsTab, points: pointsTab === "channels" ? "" : pointsTab,
    rewards: rewardsTab === "drops" ? "" : rewardsTab,
    logs: logTab, following: following.site === "kick" ? "" : following.site, settings: settingsPath(),
  }[currentPage];
  return `#${currentPage}${tab ? `/${tab}` : ""}`;
}
function syncHash() {
  if (!routeReady || routing) return;
  const hash = pageHash();
  if (location.hash !== hash) window.history.pushState(null, "", hash);
}
function route(hash) {
  routing = true;
  // from the address, no tab means the first tab (a click on the menu keeps the last one)
  const first = { drops: "overview", points: "channels", rewards: "drops", logs: "all", following: "kick", settings: "kick" };
  const mention = /^#mention\/(\w+)$/.exec(hash || "");  // a tapped notification
  if (mention) { openReply(mention[1]); hash = `#${currentPage}`; }
  let page = String(hash || "").replace(/^#/, "") || "main";
  if (!page.includes("/") && first[page]) page += `/${first[page]}`;
  try { showPage(page); } finally { routing = false; }
  const hash2 = pageHash();
  if (location.hash !== hash2) window.history.replaceState(null, "", hash2);
}
window.addEventListener("hashchange", () => { if (location.hash !== pageHash()) route(location.hash); });
document.addEventListener("click", (e) => {
  const link = e.target.closest?.("[data-go]");
  if (link) { e.preventDefault(); showPage(link.dataset.go); }
});

// Icons for the phone's bottom bar (hidden on wider screens).
const NAV_ICONS = {
  main: '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
  drops: '<path d="M12 2.7S6 9 6 14a6 6 0 0 0 12 0c0-5-6-11.3-6-11.3z"/>',
  points: '<path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3l-5.5 2.9 1-6.2L3 9.6l6.2-.9z"/>',
  following: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M19 8v6M22 11h-6"/><circle cx="9" cy="7" r="4"/>',
  rewards: '<path d="M20 12v9H4v-9M2 7h20v5H2zM12 21V7M12 7H7.5a2.5 2.5 0 1 1 0-5C11 2 12 7 12 7zM12 7h4.5a2.5 2.5 0 1 0 0-5C13 2 12 7 12 7z"/>',
  logs: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8M8 17h8"/>',
  subs: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21.2l8.8-8.8a5.5 5.5 0 0 0 0-7.8z"/>',
  accounts: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  settings: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
};
document.querySelectorAll(".nav-item[data-page]").forEach((b) => {
  const ico = document.createElement("span");
  ico.className = "ico";
  ico.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${NAV_ICONS[b.dataset.page] || ""}</svg>`;
  b.prepend(ico);
});
// The fade on the right says there is more to swipe to; gone once you're at the end.
const navBar = document.querySelector(".nav");
const navEnd = () => navBar.classList.toggle("at-end", navBar.scrollLeft + navBar.clientWidth >= navBar.scrollWidth - 12);
navBar.addEventListener("scroll", navEnd, { passive: true });
addEventListener("resize", navEnd);

function showPage(page) {
  // "points/history" or "settings/kick" opens that tab too
  const text = String(page || "main");
  const name = text.split("/")[0], tab = text.slice(name.length + 1);
  page = document.getElementById(`page-${name}`) ? name : "main";
  currentPage = page;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  const current = document.querySelector(`.nav-item[data-page="${page}"]`);
  if (current && matchMedia("(max-width: 760px)").matches) current.scrollIntoView({ block: "nearest", inline: "nearest" });
  navEnd();
  document.querySelectorAll(".page").forEach((p) => p.classList.toggle("hidden", p.id !== `page-${page}`));
  if (page === "main") loadToday();
  if (page === "rewards") { loadHistory(); loadDrops(); }
  if (page === "points") { loadPoints(); if (pointsTab === "predictions") { loadPredictions(); fillBetSettings(); } }
  if (page === "subs") loadSubs();
  if (page === "following" && !tab) openFollowing();
  if (page === "drops") { followQueue(); openDrops(); }
  if (tab) {
    if (page === "drops") showDropsTab(tab);
    if (page === "points") showPointsTab(tab);
    if (page === "following") openFollowing(tab);
    if (page === "rewards") showRewardsTab(tab);
    if (page === "logs") showLogTab(tab === "all" ? "" : tab);
  }
  if (page === "settings") showSettingsTab(tab || settingsPath());
  syncHash();
}

// Settings: Kick, Twitch, Notifications, App.
let settingsTab = "kick";
const ownPicked = { kick: "", twitch: "" };  // whose settings are open: an account's id, or "" for all accounts
let ownDrawn = "";
// Addresses from older versions, so links and bookmarks keep working.
const OLD_SETTINGS = {
  general: "app", drops: "kick", queue: "kick", player: "kick", "kick/queue": "kick", "kick/player": "kick",
  "drops/games": "kick", "drops/queue": "kick", "drops/cases": "kick",
  points: "twitch", "drops/twitch": "twitch", "twitch/points": "twitch", "twitch/drops": "twitch",
};
const settingsPath = () => settingsTab;
function showSettingsTab(path) {
  let tab = OLD_SETTINGS[path] || path;
  if (!document.querySelector(`#settings-tabs [data-tab="${tab}"]`)) tab = "kick";
  settingsTab = tab;
  document.querySelectorAll("#settings-tabs [data-tab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
    b.setAttribute("aria-selected", b.dataset.tab === tab ? "true" : "false");
  });
  renderOwnPick();
  if (tab === "kick" || tab === "twitch") fillGameSuggestions();
  if (tab === "twitch") fillFavouriteSuggestions();
  if (tab === "app") loadBackups();
  syncHash();
}
document.querySelectorAll("#settings-tabs [data-tab]").forEach((b) => b.addEventListener("click", () => showSettingsTab(b.dataset.tab)));

// The longer explanation of a setting sits behind an "i" and opens under its row.
document.querySelectorAll(".set-row[data-more]").forEach((row, n) => {
  const more = h("p", { class: "set-more hidden", id: `set-more-${n}` }, row.dataset.more);
  const label = row.querySelector(".set-label");
  const button = h("button", { type: "button", class: "info", "aria-label": "More about this setting", "aria-expanded": "false", "aria-controls": more.id,
    onclick: (e) => {
      e.preventDefault();
      const open = more.classList.toggle("hidden") === false;
      button.setAttribute("aria-expanded", String(open));
    } }, "i");
  label.after(button);
  row.after(more);
});

// Kick: what matters most. It stands for three settings.
const KICK_GOALS = {
  both: { kick_drops: true, farm_reward_cases: true, auto_claim_rewards: true },
  drops: { kick_drops: true, farm_reward_cases: false },
  cases: { kick_drops: false, farm_reward_cases: true, auto_claim_rewards: true },
};
function renderKickGoal(settings) {
  const goal = settings.kick_drops === false ? "cases" : settings.farm_reward_cases && settings.auto_claim_rewards ? "both" : "drops";
  document.querySelectorAll("[data-kickgoal]").forEach((b) => {
    b.classList.toggle("active", b.dataset.kickgoal === goal);
    b.setAttribute("aria-pressed", b.dataset.kickgoal === goal ? "true" : "false");
  });
}
document.querySelectorAll("[data-kickgoal]").forEach((b) => b.addEventListener("click", () => command("update_settings", KICK_GOALS[b.dataset.kickgoal])));
document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => showPage(b.dataset.page)));

// ---- state -------------------------------------------------------------------

function applyState(next) {
  state = { ...state, ...next };
  followQueue();
  const blocked = (state.twitch_accounts || []).map((a) => a.blocked).find(Boolean) || "";
  $("points-blocked").textContent = blocked;
  $("points-blocked").classList.toggle("hidden", !blocked);
  renderMain();
  twitchAccountOptions();
  renderAccounts();
  renderSettings();
  renderCases();
  renderProfiles();
}

function accountOptions(select) {
  const current = select.value;
  select.replaceChildren(...(state.accounts || []).map((a) => h("option", { value: a.id }, a.name || a.id)));
  if (!state.accounts?.length) select.append(h("option", { value: "" }, "No account"));
  if ([...select.options].some((o) => o.value === current)) select.value = current;
}

// The Twitch channels being watched for a drop: [{login, channel, campaign, drop}].
function twitchWatching() {
  const out = [];
  for (const account of twitchDrops) {
    for (const c of account.campaigns || []) {
      if (!c.watching) continue;
      const open = c.drops.filter(isOpen);
      out.push({ login: account.login, channel: c.watching, campaign: c,
        drop: open.find((x) => x.current < x.required) || open[0] || { name: c.name, current: 0, required: 0 } });
    }
  }
  return out;
}

// Accounts looking for a drop channel right after Start queue.
function twitchSearching() {
  if (state.settings?.twitch_drops_paused) return [];
  const busy = new Set(twitchWatching().map((w) => w.login));
  return twitchDrops.filter((a) => a.searching && !busy.has(a.login)).map((a) => a.login);
}

// ---- Dashboard ---------------------------------------------------------------

// The settings that count for each account that's set up (its own ones, and the global ones for the rest).
const eachAccount = (site) => Object.entries(state.account_settings || {})
  .filter(([id, row]) => id.startsWith("twitch:") === (site === "twitch") && !row.to_set_up).map(([, row]) => row.values);
const twitchDropsOn = () => !state.settings?.twitch_drops_paused && eachAccount("twitch").some((v) => v.twitch_drops_mode !== "off");
const casesOn = () => eachAccount("kick").some((v) => v.auto_claim_rewards && v.kick_goal !== "drops");
const kickDropsOn = () => eachAccount("kick").some((v) => v.kick_goal !== "cases");
// "Campaign | Game | rewards | account" is for the log; here the campaign's name is enough.
const kickName = (item) => item.is_manual_link ? (item.url || "").replace(/^https?:\/\/(www\.)?kick\.com\//, "") || "Link"
  : item.title || String(item.drop || "Drop").split(" | ")[0];
const isFarm = (item) => String(item.id || "").startsWith("farm:");

// Is there something Kick could be watching? Then a stopped queue means the drops are stopped.
function kickHasWork() {
  if (!(state.accounts || []).length) return false;
  return casesOn() || (kickDropsOn() && (state.items || []).some((i) => !isFarm(i) && !["Finished", "Expired"].includes(i.status)));
}
const dropsRunning = () => !!state.queue_running || (twitchDropsOn() && !kickHasWork());

function renderMain() {
  document.querySelectorAll(".account-select").forEach(accountOptions);
  const running = dropsRunning();
  const button = $("toggle-drops");
  button.textContent = running ? "Stop drops" : "Start drops";
  button.classList.toggle("primary", !running);
  $("sync").disabled = refreshing || !(state.accounts || []).length && !(state.twitch_accounts || []).length;
  const points = eachAccount("twitch").some((v) => v.twitch_points);
  $("stopped-note").classList.toggle("hidden", running);
  $("stopped-note").textContent = (twitchDropsOn() ? "Kick drops are stopped." : "Drops are stopped.") + (points ? " Twitch channel points keep running." : "");
  $("now").replaceChildren(...kickCards(), ...twitchCards());
  renderKickQueue();
  renderTwitchQueue();
}

// ---- today's numbers ----

let pointsNow = { today: 0, channels: {} };  // "account|channel" -> points today
// Kick keeps only the day of a reward case; a drop has the time too.
function isToday(value) {
  if (!value) return false;
  const now = new Date();
  const day = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  if (/^\d{4}-\d\d-\d\d(T00:00:00(\.0+)?(Z|\+00:00)?)?$/.test(value)) return value.slice(0, 10) === day;
  return new Date(value).toDateString() === now.toDateString();
}

function renderToday() {
  const twitch = (state.twitch_accounts || []).length > 0;
  $("today-points-card").classList.toggle("hidden", !twitch);
  $("today").classList.toggle("two", !twitch);
  $("today-points").textContent = signed(pointsNow.today);
  $("today-drops").textContent = fmt(dropHistory.filter((d) => isToday(d.claimed_at)).length);
  $("today-cases").textContent = fmt(rewardHistory.filter((e) => isToday(e.claimed_at)).length);
}

async function loadPointsToday() {
  if (!(state.twitch_accounts || []).length) return;
  const result = await command("points_overview", { days: 1 });
  if (!result.channels) return;
  pointsNow = { today: result.today || 0, channels: {} };
  for (const c of result.channels) pointsNow.channels[`${c.account}|${c.channel}`.toLowerCase()] = c.today;
  renderToday();
  renderMain();
}
// Points come in per channel; adding up all of them once in a while is enough.
function pointsTodaySoon() {
  if (currentPage !== "main" || pointsTodaySoon.timer) return;
  pointsTodaySoon.timer = setTimeout(() => { pointsTodaySoon.timer = 0; loadPointsToday(); }, 5000);
}
async function loadToday() {
  await Promise.all([loadHistory(), loadDrops(), loadPointsToday()]);
  renderToday();
}
setInterval(() => { if (currentPage === "main" && !document.hidden) loadPointsToday(); renderToday(); }, 300_000);

// ---- what is being watched now: one card per stream ----

const SKIP_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 5l10 7-10 7zM19 5v14"/></svg>';
function skipButton(name, payload) {
  const button = h("button", { class: "icon-button", title: "Skip this channel", "aria-label": `Skip ${name}`, onclick: async () => {
    button.disabled = true;
    await command("skip_creator", payload);
  } });
  button.innerHTML = SKIP_ICON;
  return button;
}

function nowCard({ site, goal, name, busy, badge, lines, skip }) {
  return h("div", { class: "card now-card" },
    h("div", { class: "now-head" }, h("span", { class: `${site}-chip` }, site === "kick" ? "Kick" : "Twitch"),
      h("span", { class: "muted small" }, goal), busy ? h("span", { class: "spinner", style: `border-top-color:${cssVar(site === "kick" ? "--drop" : "--twitch")}` }) : null, skip || null),
    h("div", { class: "now-name" }, h("b", { title: name }, name), badge || null),
    ...lines.filter(Boolean).map((line) => typeof line === "string" ? h("div", { class: "sub", title: line }, line) : line));
}

function goalText(site, key, names) {
  const goals = [...new Set(eachAccount(site).map((v) => v[key]))];
  return goals.length > 1 ? "Set per account" : names[goals[0] || state.global_settings?.[site]?.[key]] || "";
}
const kickGoalText = () => goalText("kick", "kick_goal", { both: "Drops and cases", drops: "Drops", cases: "Cases" });
const twitchGoalText = () => goalText("twitch", "twitch_drops_mode",
  { followed: "Points", auto: "Points and drops", all: "Drops", games: "Drops of your games", off: "Points, no drops" });

function kickCards() {
  const goal = kickGoalText();
  const signedIn = (state.accounts || []).length > 0;
  if (!signedIn && (state.twitch_accounts || []).length) return [];
  const active = (state.items || []).filter((i) => i.status === "Watching");
  if (!active.length) {
    const [name, what] = !signedIn ? ["No account yet", "Add one under Accounts"]
      : state.queue_running ? [state.status || "Waiting", "Starts by itself when something can run"]
      : kickHasWork() ? ["Stopped", "Your progress is kept"] : ["Nothing to watch", "Add drops from Browse drops"];
    return [nowCard({ site: "kick", goal, name, busy: signedIn && state.queue_running, lines: [what] })];
  }
  const many = (state.accounts || []).length > 1;
  return active.map((item) => {
    const cases = item.is_reward_case ? item.cases || [] : [];
    const color = cssVar(item.is_reward_case ? "--case" : "--drop");
    const left = Math.max(0, item.target_seconds - item.watched_seconds);
    const lines = cases.length
      ? [`${plural(cases.length, "open reward case")}${many ? ` · ${item.account}` : ""}`, ...cases.map((c) => caseRow(c, color))]
      : [[kickName(item), item.game, many ? item.account : ""].filter(Boolean).join(" · "),
        item.target_seconds ? bar(item.watched_seconds * 100 / item.target_seconds, color) : null,
        item.target_seconds ? `${clock(item.watched_seconds)} of ${clock(item.target_seconds)} · ${clock(left)} left` : `Watching for ${clock(item.watched_seconds)}`];
    return nowCard({ site: "kick", goal, name: item.creator || "Starting…", busy: !item.live, lines, skip: item.creator ? skipButton(item.creator, { item_id: item.id }) : null });
  });
}

function twitchCards() {
  const accounts = state.twitch_accounts || [];
  const goal = twitchGoalText();
  const drops = twitchWatching(), finding = twitchSearching();
  const cards = [];
  for (const a of accounts) {
    const who = accounts.length > 1 ? ` · ${a.login}` : "";
    const forDrop = drops.filter((w) => w.login === a.login);
    for (const w of forDrop) {
      const d = w.drop;
      cards.push(nowCard({ site: "twitch", goal, name: w.channel, badge: autoBadge(w.campaign), skip: skipButton(w.channel, { twitch_account: a.login }),
        lines: [`${d.name}, ${w.campaign.game}${who}`, d.required ? bar(d.current * 100 / d.required, cssVar("--twitch")) : null,
          d.required ? `${clock(d.current * 60)} of ${clock(d.required * 60)} · ${clock(Math.max(0, d.required - d.current) * 60)} left` : ""] }));
    }
    if (finding.includes(a.login)) cards.push(nowCard({ site: "twitch", goal, name: "Starting…", busy: true, lines: [`Finding the best channel for your drops${who}`] }));
    const taken = new Set(forDrop.map((w) => w.channel.toLowerCase()));
    const rest = a.state === "running" ? (a.watching || []).filter((name) => !taken.has(name.toLowerCase())) : [];
    for (const name of rest) {
      const added = (state.settings?.twitch_manual || []).some((e) => e.account === a.login && e.channel === name.toLowerCase());
      const today = pointsNow.channels[`${a.login}|${name}`.toLowerCase()] || 0;
      cards.push(nowCard({ site: "twitch", goal, name, lines: [`${added ? "Added with Add link" : "Channel points"}${today > 0 ? `, ${signed(today)} today` : ""}${who}`] }));
    }
    if (!forDrop.length && !rest.length && !finding.includes(a.login)) {
      const live = a.state === "running";
      cards.push(nowCard({ site: "twitch", goal, name: live ? "Nothing to watch" : a.error ? "Not running" : "Starting…", busy: !live && !a.error,
        lines: [(live ? "No live channel for this right now" : a.error || "Connecting to Twitch") + who] }));
    }
  }
  return cards;
}

// ---- the Kick queue ----

function renderKickQueue() {
  const items = (state.items || []).filter((i) => !isFarm(i));
  const farming = (state.items || []).filter(isFarm);
  const many = (state.accounts || []).length > 1;
  const rows = items.map((item, position) => {
    const done = (item.rewards || []).filter((r) => r.done).length;
    const time = item.target_seconds ? `${clock(item.watched_seconds)} / ${clock(item.target_seconds)}` : `watched ${clock(item.watched_seconds)}`;
    const notes = dropNotes(item);
    return queueRow({ position, count: items.length, title: kickName(item), active: item.status === "Watching",
      detail: [item.game, item.status === "Watching" ? `Watching ${item.creator}` : item.status, time,
        item.rewards?.length ? `${done} of ${item.rewards.length} rewards` : "", many ? item.account : ""],
      tip: (item.rewards || []).map((r) => `${r.name}: ${r.done ? "done" : `${clock(r.watched_seconds)} / ${clock(r.target_seconds)}`}`).join("\n"),
      percent: item.target_seconds ? item.watched_seconds * 100 / item.target_seconds : null, color: cssVar("--drop"), notes,
      move: (direction) => command("move_item", { item_id: item.id, direction }), remove: () => command("remove", { item_id: item.id }) });
  });
  // reward cases fill up when no drop needs the account, so they come after the drops
  if (casesOn() && (state.accounts || []).length) {
    const open = state.reward_cases || [];
    rows.push(queueRow({ title: "Reward cases", active: farming.length > 0, percent: null,
      detail: [farming.length ? `Watching ${farming.map((f) => f.creator).filter(Boolean).join(", ")}` : state.queue_running ? "After the drops" : "Stopped",
        open.length ? plural(open.length, "open case") : "No open cases"],
      remove: farming.length ? () => farming.forEach((f) => command("remove", { item_id: f.id })) : null, removeTip: "Stop until the next Start drops" }));
  }
  $("queue").replaceChildren(...rows);
  $("queue-empty").classList.toggle("hidden", rows.length > 0);
}

// One row of a queue: its number, the drop with what it's doing, a progress bar, and the buttons.
function queueRow({ position = -1, count = 0, title, badge, detail, tip, percent, color, notes = [], active, move, remove, removeTip, action }) {
  return h("div", { class: `qrow${active ? " active" : ""}` },
    h("span", { class: "qn muted" }, position < 0 ? "" : String(position + 1)),
    h("div", { class: "qbody", title: tip || null },
      h("div", { class: "drop-title" }, title, badge || null),
      h("div", { class: "qmeta" }, detail.filter(Boolean).join(" · ")),
      percent === null || percent === undefined ? null : bar(percent, color),
      ...notes),
    h("div", { class: "qbuttons" }, action || null,
      move ? h("button", { class: "link arrow", title: "Move up", "aria-label": `Move ${title} up`, disabled: position === 0 ? "" : null, onclick: () => move("up") }, "↑") : null,
      move ? h("button", { class: "link arrow", title: "Move down", "aria-label": `Move ${title} down`, disabled: position === count - 1 ? "" : null, onclick: () => move("down") }, "↓") : null,
      remove ? h("button", { class: "link arrow", title: removeTip || "Remove", "aria-label": `Remove ${title}`, onclick: remove }, "✕") : null));
}

function dropNotes(item) {
  const notes = [];
  if (item.starts_note) notes.push(h("div", { class: "note upcoming" }, item.starts_note));
  if (item.wont_finish) notes.push(h("div", { class: "note warn" }, item.finish_note));
  if (item.status === "Watching" && item.kick_counted_minutes !== null && item.kick_counted_minutes !== undefined) {
    notes.push(h("div", { class: "note" }, `Kick counted ${item.kick_counted_minutes}m in the last hour`));
  }
  return notes;
}

// "Auto" next to a Twitch campaign that is farmed without being added (as on Browse drops).
function autoBadge(c) {
  return c.priority > 0 && !c.added ? h("span", { class: "badge auto", title: "Farmed without adding it: it can run on a channel you follow" + (c.anywhere ? ", or the top stream" : "") + ". Add it to put it first." }, "Auto") : null;
}

function caseText(c) {
  const left = Math.max(0, c.target_seconds - c.watched_seconds);
  const minutes = `${Math.floor(c.watched_seconds / 60)} / ${Math.floor(c.target_seconds / 60)} min`;
  return left ? `${minutes} · ${clock(left)} left` : `${minutes} · ready to claim`;
}

function caseRow(c, color) {
  return h("div", {},
    h("div", { class: "case-row" }, h("b", {}, c.name), h("span", {}, caseText(c))),
    bar(c.target_seconds ? c.watched_seconds * 100 / c.target_seconds : 0, color));
}

// ---- queue controls ------------------------------------------------------------

// Twitch reacts on the page at once, like Kick; the backend's answer follows within a second or two.
function twitchQueueNow(running) {
  if (!(state.twitch_accounts || []).length) return;
  state.settings = { ...state.settings, twitch_drops_paused: !running };
  for (const account of twitchDrops) {
    account.searching = running && !!account.campaigns?.length;
    if (!running) for (const c of account.campaigns || []) c.watching = "";
  }
  renderMain();
  renderTwitchCampaigns();
}
$("toggle-drops").onclick = () => {
  const start = !dropsRunning();
  state.queue_running = start && (state.accounts || []).length > 0;
  twitchQueueNow(start);
  renderMain();
  command(start ? "start_queue" : "stop_queue");
};
// Refresh reads both sites: Kick's drop progress, and Twitch's campaigns.
let refreshing = false;
$("sync").onclick = async () => {
  refreshing = true;
  renderMain();
  const kick = (state.accounts || []).length > 0, twitch = (state.twitch_accounts || []).length > 0;
  toast("Refreshing", `Reading your progress from ${[kick && "Kick", twitch && "Twitch"].filter(Boolean).join(" and ")}…`);
  const [result] = await Promise.all([kick ? command("sync_progress") : { ok: true }, twitch ? loadTwitchDrops(true) : null, loadToday()]);
  refreshing = false;
  renderMain();
  if (kick && result.ok) toast("Refreshed", result.updated ? `${plural(result.updated, "drop")} updated from Kick.` : "Everything already matches Kick.");
};
$("add-link-open").onclick = () => { $("add-link").classList.remove("hidden"); addLinkSite(); };
// A twitch.tv address picks a Twitch account, anything else a Kick account.
function addLinkSite() {
  const twitch = /(^|\/\/|\.)twitch\.tv\//i.test($("add-link-url").value) || /^twitch\.tv/i.test($("add-link-url").value);
  const logins = (state.twitch_accounts || []).map((a) => a.login);
  const pick = $("add-link-twitch");
  if ([...pick.options].map((o) => o.value).join() !== logins.join()) pick.replaceChildren(...logins.map((l) => h("option", { value: l }, l)));
  pick.classList.toggle("hidden", !twitch || logins.length < 2);
  $("add-link-kick").classList.toggle("hidden", twitch);
}
$("add-link-url").addEventListener("input", addLinkSite);
$("add-link-close").onclick = () => $("add-link").classList.add("hidden");
$("add-link").onsubmit = async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const result = await command("add_manual", {
    url: form.get("url"), minutes: Number(form.get("minutes") || 0), account_id: form.get("account_id") || null,
    twitch_account: form.get("twitch_account") || null,
  });
  if (result.ok) { event.target.reset(); $("add-link").classList.add("hidden"); }
};

// ---- browse drops ------------------------------------------------------------

async function loadCachedDrops() {
  const result = await command("cached_drops");
  if (result.campaigns?.length) { campaigns = result.campaigns; renderCampaigns(); }
  kickStatus(campaigns.length ? `${campaigns.length} campaigns (saved list). Refresh to load the latest from Kick.` : "No saved list yet. Refresh to load drops from Kick.");
}

// Opening Browse drops shows the saved list at once and fetches the latest from Kick
// (a direct API call), unless that was done less than a minute ago.
let lastDropsFetch = 0;
let fetchingDrops = false;

async function refreshDrops() {
  if (fetchingDrops) return;
  fetchingDrops = true;
  $("drops-refresh").disabled = true;
  kickStatus(campaigns.length ? `${campaigns.length} campaigns. Updating from Kick…` : "Loading Kick drops…");
  try {
    const result = await command("fetch_drops");
    lastDropsFetch = Date.now();
    if (result.ok) {
      campaigns = result.campaigns || [];
      renderCampaigns();
      kickStatus(`${campaigns.length} campaigns · checked ${new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}.`);
    }
  } finally {
    fetchingDrops = false;
    $("drops-refresh").disabled = false;
  }
}

async function openDrops() {
  loadDrops();
  if (dropsTab === "overview") loadTwitchDrops(Date.now() - lastTwitchFetch > 60_000);
  if (!campaigns.length) await loadCachedDrops();
  if (Date.now() - lastDropsFetch > 60_000) refreshDrops();
}

$("drops-refresh").onclick = refreshDrops;
$("overview-refresh").onclick = () => { refreshDrops(); loadTwitchDrops(true); loadDrops(); };

// Kick gives some images as a path on its image server.
const imageUrl = (url) => (!url ? "" : /^https?:/.test(url) ? url : `https://ext.cdn.kick.com/${url.replace(/^\/+/, "")}`);

// Work the status out from the dates, so a list saved days ago is still right.
function campaignKind(c) {
  const now = Date.now();
  const ends = Date.parse(c.ends_at), starts = Date.parse(c.starts_at);
  if (c.is_expired || ends <= now) return "ended";
  if (!c.has_started && !(starts <= now)) return "soon";
  return "active";
}

const shortDate = (when) => {
  const at = new Date(when);
  return when && !isNaN(at) ? at.toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
};
const openRows = new Set();    // which campaigns the user opened, to keep them open when the list redraws
const openGroups = new Set();  // which folded groups the user opened

// Both tabs of Browse drops use the same line: picture, name, a short note, progress and one button.
// Clicking it opens the rewards and channels.
function dropRow({ key, image, title, meta, percent = null, color = "--drop", action = null, more = [], dim = false }) {
  const row = h("details", { class: `drop-row${dim ? " dim" : ""}` },
    h("summary", {},
      image ? h("img", { class: "drop-art", src: image, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : h("span", { class: "drop-art" }),
      h("div", { class: "drop-text" }, h("b", {}, title), h("small", {}, meta.filter(Boolean).join(" · "))),
      percent === null ? null : bar(percent, cssVar(color)),
      action),
    h("div", { class: "drop-more-info" }, ...more));
  row.open = openRows.has(key);
  row.addEventListener("toggle", () => { if (row.open) openRows.add(key); else openRows.delete(key); });
  return row;
}

function rewardLine({ image, name, note, done = false, percent = null, color = "--drop" }) {
  return h("div", { class: "tw-drop" },
    image ? h("img", { src: image, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : h("span", { class: "tile-img" }),
    h("div", {}, h("div", {}, name, " ", h("span", { class: `muted small${done ? " done" : ""}` }, note)),
      percent === null ? null : bar(percent, cssVar(color))));
}

// groups: [key, title, rows, folded, note]
function dropGroups(groups) {
  const nodes = [];
  for (const [key, title, rows, folded, note] of groups) {
    if (!rows.length) continue;
    const head = [`${title} (${rows.length})`, note ? h("span", { class: "muted small" }, ` · ${note}`) : null];
    if (!folded) { nodes.push(h("h2", { class: "group-title" }, ...head), h("div", { class: "drop-list" }, ...rows)); continue; }
    const details = h("details", { class: "group" }, h("summary", { class: "group-title" }, ...head), h("div", { class: "drop-list" }, ...rows));
    details.open = openGroups.has(key);
    details.addEventListener("toggle", () => { if (details.open) openGroups.add(key); else openGroups.delete(key); });
    nodes.push(details);
  }
  return nodes;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function kickRewards(c) {
  return Array.isArray(c.raw?.rewards) && c.raw.rewards.length
    ? c.raw.rewards.map((r) => ({ name: r.name || c.name, minutes: r.required_units || c.minutes, image: r.image_url, claimed: !!r.claimed }))
    : String(c.rewards || c.name).split(", ").filter(Boolean).map((name) => ({ name, minutes: c.minutes, claimed: false }));
}
const queueItems = (c) => (state.items || []).filter((i) => i.drop && c.name && i.drop.startsWith(c.name));

function kickRewardLines(c) {
  return kickRewards(c).map((r) => rewardLine({ image: imageUrl(r.image || c.reward_image || c.game_image), name: r.name,
    note: r.claimed ? "Claimed" : `${r.minutes} min`, done: r.claimed }));
}

const kickAddButton = (c) => h("button", {
  onclick: async (event) => {
    event.preventDefault();
    event.target.disabled = true;
    const result = await command("add_campaign", { campaign: c.raw || c, account_id: $("drops-account").value || null });
    if (result.ok) toast("Added", c.name); else event.target.disabled = false;
  },
}, "Add");

function kickRow(c) {
  const kind = campaignKind(c);
  const rewards = kickRewards(c), claimed = rewards.filter((r) => r.claimed).length;
  const queued = queueItems(c);
  const watching = queued.find((i) => i.status === "Watching");
  return dropRow({
    key: `kick:${c.id || c.name}`, image: imageUrl(c.reward_image || c.game_image), title: c.name, dim: kind === "ended",
    meta: [c.game, claimed && c.status !== "claimed" ? `${claimed} of ${plural(rewards.length, "reward")} claimed` : plural(rewards.length, "reward"),
      watching?.creator ? `on ${watching.creator}` : "", kind === "ended" ? `ended ${shortDate(c.ends_at)}` : c.ends_at ? `ends ${shortDate(c.ends_at)}` : ""],
    action: kind === "ended" || c.status === "claimed" || queued.length ? null : kickAddButton(c),
    more: [...kickRewardLines(c), h("p", { class: "muted small" }, `Channels: ${c.channels || "any stream in the category"}`)],
  });
}

const startsLabel = (when) => (!isNaN(new Date(when))
  ? new Date(when).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  : "soon");

// Upcoming Kick drops: one line per game, whose button adds all of them.
function kickUpcomingRows(list) {
  const games = new Map();
  for (const c of list) {
    const game = c.game || c.name;
    games.set(game, [...(games.get(game) || []), c]);
  }
  return [...games].map(([game, items]) => {
    const queued = items.every((c) => queueItems(c).length);
    return dropRow({
      key: `kick-soon:${game}`, image: imageUrl(items[0].reward_image || items[0].game_image), title: game,
      meta: [plural(items.reduce((n, c) => n + kickRewards(c).length, 0), "reward"), `starts ${startsLabel(items[0].starts_at)}`, queued ? "in your queue" : ""],
      action: queued ? null : h("button", {
        onclick: async (event) => {
          event.preventDefault();
          event.target.disabled = true;
          const result = await command("add_campaigns", { campaigns: items.map((c) => c.raw || c), account_id: $("drops-account").value || null });
          if (result.ok) toast("Added", `All ${game} drops — farming starts when the drop begins`); else event.target.disabled = false;
        },
      }, "Add for later"),
      more: items.flatMap((c) => [h("p", { class: "small" }, h("b", {}, c.name)), ...kickRewardLines(c),
        h("p", { class: "muted small" }, `Channels: ${c.channels || "any stream in the category"}`)]),
    });
  });
}

// The groups follow the queue, so redraw when what's queued or watched changes.
let campaignsDrawnFor = "";
const queueMark = () => (state.items || []).map((i) => `${i.drop}|${i.status === "Watching" ? i.creator || "on" : ""}`).join("\n");
function followQueue() {
  if (currentPage === "drops" && campaigns.length && queueMark() !== campaignsDrawnFor) renderCampaigns();
  else renderOverview();
}

function renderCampaigns() {
  campaignsDrawnFor = queueMark();
  const byStart = (a, b) => (Date.parse(a.starts_at) || 0) - (Date.parse(b.starts_at) || 0);
  const claimed = (c) => c.status === "claimed";
  const open = campaigns.filter((c) => campaignKind(c) === "active" && !claimed(c));
  const watching = (c) => queueItems(c).some((i) => i.status === "Watching");
  const queued = (c) => queueItems(c).length > 0;
  $("campaigns").replaceChildren(...dropGroups([
    ["now", "Farming now", open.filter(watching).map(kickRow), false],
    ["next", "In your queue", open.filter((c) => queued(c) && !watching(c)).map(kickRow), false],
    ["free", "Available", open.filter((c) => !queued(c)).map(kickRow), false],
    ["upcoming", "Upcoming", kickUpcomingRows(campaigns.filter((c) => campaignKind(c) === "soon").sort(byStart)), true, "add one now; it starts when the drop begins"],
    ["claimed", "Claimed", campaigns.filter((c) => campaignKind(c) === "active" && claimed(c)).map(kickRow), true],
    ["ended", "Ended", campaigns.filter((c) => campaignKind(c) === "ended").map(kickRow), true],
  ]));
  renderOverview();
}

// ---- Twitch drops ---------------------------------------------------------------

// Kick's loading messages only show while the Kick tab is open.
function kickStatus(text) {
  if (dropsTab === "kick") $("drops-status").textContent = text;
}

let dropImports = [];  // how reading your claimed drops from Twitch goes, per account
let twitchDrops = [];  // [{login, target, campaigns: [...]}] per signed-in Twitch account

let twitchRefreshing = false;
let lastTwitchFetch = 0;

async function loadTwitchDrops(refresh = false) {
  const result = await command("twitch_drops", refresh ? { refresh: true } : {});
  if (!result.ok) return;
  twitchDrops = result.accounts || [];
  dropImports = result.imports || [];
  if (refresh && result.refreshing) {
    // the answer is the saved list; the fresh one comes with the next twitch_drops event
    twitchRefreshing = true;
    lastTwitchFetch = Date.now();
    $("twitch-drops-refresh").disabled = true;
    clearTimeout(loadTwitchDrops.timer);
    loadTwitchDrops.timer = setTimeout(() => { twitchRefreshing = false; $("twitch-drops-refresh").disabled = false; renderTwitchCampaigns(); }, 45_000);
  } else if (!refresh && twitchRefreshing && twitchDrops.some((a) => a.error || (a.synced && Date.parse(a.synced) >= lastTwitchFetch - 1000))) {
    twitchRefreshing = false;
    $("twitch-drops-refresh").disabled = false;
    clearTimeout(loadTwitchDrops.timer);
  }
  renderTwitchCampaigns();
  renderMain();
}
$("twitch-drops-refresh").onclick = () => loadTwitchDrops(true);
$("twitch-drops-account").onchange = () => renderTwitchCampaigns();

function twitchAccountOptions() {
  const select = $("twitch-drops-account");
  const current = select.value;
  const logins = (state.twitch_accounts || []).map((a) => [a.login, a.name || a.login]).filter(([l]) => l);
  select.replaceChildren(...(logins.length > 1 ? [h("option", { value: "" }, "All accounts")] : []),
    ...logins.map(([login, name]) => h("option", { value: login }, name)));
  if (!logins.length) select.append(h("option", { value: "" }, "No Twitch account"));
  if ([...select.options].some((o) => o.value === current)) select.value = current;
}

function twitchStatus(text) {
  if (dropsTab === "twitch") $("drops-status").textContent = text;
}

function showDropsTab(tab) {
  if (!document.querySelector(`#drops-tabs [data-dtab="${tab}"]`)) tab = "overview";
  dropsTab = tab;
  document.querySelectorAll("#drops-tabs [data-dtab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.dtab === tab);
    b.setAttribute("aria-selected", b.dataset.dtab === tab ? "true" : "false");
  });
  document.querySelectorAll("[data-dpanel]").forEach((p) => p.classList.toggle("hidden", p.dataset.dpanel !== tab));
  $("drops-overview-tools").classList.toggle("hidden", tab !== "overview");
  $("drops-kick-tools").classList.toggle("hidden", tab !== "kick");
  $("drops-twitch-tools").classList.toggle("hidden", tab !== "twitch");
  $("drops-status").textContent = tab === "kick" ? (campaigns.length ? `${campaigns.length} campaigns.` : "Kick drop campaigns.") : tab === "overview" ? "What matters now on Kick and Twitch." : "";
  renderOverview();
  if (tab === "twitch") {
    twitchAccountOptions();
    // like Kick: show the saved list at once, and check Twitch when that's over a minute ago
    loadTwitchDrops(Date.now() - lastTwitchFetch > 60_000);
  }
  syncHash();
}
document.querySelectorAll("#drops-tabs [data-dtab]").forEach((b) => b.addEventListener("click", () => showDropsTab(b.dataset.dtab)));
showDropsTab("overview");
setTimeout(loadTwitchDrops, 500);

const boxArt = (url) => String(url || "").replace("{width}", "144").replace("{height}", "192");
const isOpen = (d) => !d.claimed && !d.subs && d.required > 0;

// What a Twitch campaign is doing for one account, as a short status.
function twitchCampaignStatus(c) {
  if (c.upcoming || Date.parse(c.starts_at) > Date.now()) {
    const at = new Date(c.starts_at);
    return [isNaN(at) ? "Starts soon" : `Starts ${at.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`, ""];
  }
  if (!c.drops.length) return ["Twitch shares no details yet", ""];
  if (c.drops.length && c.drops.every((d) => d.claimed)) return ["Done", "claimed"];
  // sub drops come from subscribing, not watching: say so instead of a button that can't do anything
  if (!c.drops.some(isOpen) && c.drops.some((d) => !d.claimed && d.subs)) return ["Needs a sub", ""];
  if (!c.connected && !(state.settings?.twitch_added_drops || []).includes(c.id)) return ["Not linked", "warn"];
  const open = c.drops.filter(isOpen);
  if (open.length && open.every((d) => d.current >= d.required)) return ["Claiming…", "active"];
  if (c.watching) return [`Watching ${c.watching}`, "active"];
  if (!c.drops.some(isOpen)) return ["Nothing to watch", ""];
  if (c.drops.some((d) => d.current > 0 && !d.claimed)) return ["In progress", "active"];
  return ["Waiting for a channel", ""];
}

function twitchDropRow(c, account) {
  const [status, kind] = twitchCampaignStatus(c);
  const claimed = c.drops.filter((d) => d.claimed).length;
  const open = c.drops.filter(isOpen);
  const next = open.find((d) => d.current < d.required) || open[0];
  const channels = c.allowed ? c.allowed.map((a) => a.name).slice(0, 6).join(", ") + (c.allowed.length > 6 ? ` +${c.allowed.length - 6}` : "") : "any channel with drops";
  const upcoming = c.upcoming || Date.parse(c.starts_at) > Date.now();
  const link = !c.connected && c.link_url && kind !== "claimed"
    ? h("a", { class: "button", href: c.link_url, target: "_blank", rel: "noopener" }, "Link account") : null;
  return dropRow({
    key: `tw:${account}:${c.id}`, image: c.game_image ? boxArt(c.game_image) : "", title: c.name, color: "--twitch", dim: kind === "claimed",
    meta: [c.game, claimed && kind !== "claimed" ? `${claimed} of ${plural(c.drops.length, "reward")} claimed` : c.drops.length ? plural(c.drops.length, "reward") : "",
      c.watching ? `on ${c.watching}` : kind === "claimed" || kind === "warn" || status === "In progress" || (upcoming && c.starts_at) || (c.drops.some(isOpen) && !c.priority) ? "" : status,
      upcoming && c.starts_at ? `starts ${startsLabel(c.starts_at)}` : c.ends_at ? `ends ${shortDate(c.ends_at)}` : "", account],
    percent: next && next.current > 0 ? next.current * 100 / next.required : null,
    action: link ? h("span", { class: "drop-actions" }, link, twitchAddButton(c, kind)) : twitchAddButton(c, kind),
    more: [...c.drops.map((d) => rewardLine({
      image: d.benefits?.[0]?.image, name: d.name, color: "--twitch", done: d.claimed || (d.required > 0 && d.current >= d.required),
      note: d.claimed ? "Claimed" : d.subs ? `needs ${plural(d.subs, "sub")}` : `${d.current} / ${d.required} min`,
      percent: d.subs || d.claimed ? null : d.required ? d.current * 100 / d.required : 0,
    })), h("p", { class: "muted small" }, `Channels: ${channels}`),
      ...(webLink(c.details_url) ? [h("p", { class: "small" }, h("a", { href: c.details_url, target: "_blank", rel: "noopener" }, "About this drop"))] : [])],
  });
}

// Add: farm this campaign first, on a channel you follow or else the biggest stream with drops on.
function twitchAddButton(c, kind) {
  if (kind === "claimed") return null;
  // Sub drops come from subscribing, not watching: adding them can't help.
  if (!c.drops.some((d) => !d.claimed && !d.subs && d.required > 0)) {
    return null;
  }
  const added = (state.settings?.twitch_added_drops || []).includes(c.id);
  if (c.priority === 1 && !added) return null;  // already first
  const upcoming = c.upcoming || Date.parse(c.starts_at) > Date.now();
  return h("button", {
    title: added ? "Stop putting this campaign first" : "Farm this one first: on a channel you follow, otherwise the biggest stream with drops",
    onclick: async (event) => {
      event.preventDefault();
      event.target.disabled = true;
      const list = (state.settings?.twitch_added_drops || []).filter((id) => id !== c.id);
      if (!added) list.push(c.id);
      // your own order goes before everything else, so that's where "first" is
      let order = (state.settings?.twitch_drop_order || []).filter((id) => id !== c.id);
      if (!added && c.priority > 0) order = [c.id, ...order];
      const result = await command("update_settings", { twitch_added_drops: list, twitch_drop_order: order });
      if (result.ok) {
        state.settings = { ...(state.settings || {}), twitch_added_drops: list, twitch_drop_order: order };
        toast(added ? "Removed" : "Added", added ? c.name : upcoming ? `${c.name} — farming starts when the drop begins` : c.name);
        setTimeout(() => loadTwitchDrops(), 4000);
      }
      renderTwitchCampaigns();
    },
  }, added ? "Remove" : upcoming ? "Add for later" : c.priority > 0 ? "Put first" : "Add");
}

const twitchEnded = (c) => Date.parse(c.ends_at) <= Date.now();
const readyRewards = (c) => c.drops.filter((d) => isOpen(d) && d.current >= d.required).length;

// Each Twitch campaign lands in the first group that fits.
function twitchPlace(c) {
  if (!c.drops.length) return "other";  // Twitch shared no details
  if (c.upcoming || Date.parse(c.starts_at) > Date.now()) return "upcoming";
  const [status, kind] = twitchCampaignStatus(c);
  // what's left needs a sub: nothing more to do by watching
  if (kind === "claimed" || (!c.drops.some(isOpen) && c.drops.some((d) => d.claimed))) return "claimed";
  if (c.watching || status === "Claiming…") return "now";
  if (kind === "warn") return "link";
  if (!c.drops.some(isOpen)) return "other";
  return c.priority > 0 && c.wanted !== false ? "next" : "free";
}

// ---- Browse drops, Overview: only what matters now; everything else is on the Kick and Twitch tabs.

const WEEK = 7 * 864e5;
const endsLabel = (when) => {
  const days = Math.round((new Date(when).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 864e5);
  return days <= 0 ? "ends today" : days === 1 ? "ends tomorrow" : `ends ${shortDate(when)}`;
};

function overviewRow({ site, title, note, percent = null, action = null, go }) {
  return h("div", { class: "ov-row" }, h("span", { class: `ov-dot ${site}`, role: "img", "aria-label": site === "twitch" ? "Twitch" : "Kick" }),
    h("a", { class: "ov-text", href: `#${go}`, "data-go": go }, h("b", {}, title), " ", h("small", {}, note)),
    percent === null ? null : bar(percent, cssVar(site === "twitch" ? "--twitch" : "--drop")), action);
}

function renderOverview() {
  if (currentPage !== "drops" || dropsTab !== "overview") return;
  const now = [], waiting = [], ending = [];
  for (const i of state.items || []) {
    if (i.status !== "Watching" || i.is_reward_case || isFarm(i)) continue;
    const left = Math.max(0, i.target_seconds - i.watched_seconds);
    now.push(overviewRow({ site: "kick", title: i.game || kickName(i), go: "drops/kick",
      note: [i.creator ? `on ${i.creator}` : "", i.target_seconds ? `${clock(left)} left` : ""].filter(Boolean).join(", "),
      percent: i.target_seconds ? i.watched_seconds * 100 / i.target_seconds : null }));
  }
  const soon = (c) => Date.parse(c.ends_at) > Date.now() && Date.parse(c.ends_at) - Date.now() < WEEK;
  for (const c of campaigns) {
    if (campaignKind(c) !== "active" || c.status === "claimed" || !soon(c)) continue;
    if (queueItems(c).some((i) => i.status === "Watching")) continue;
    const queued = queueItems(c).length > 0;
    ending.push([c.ends_at, overviewRow({ site: "kick", title: c.name, go: "drops/kick",
      note: [c.game, endsLabel(c.ends_at), queued ? "in your queue" : ""].filter(Boolean).join(" · "), action: queued ? null : kickAddButton(c) })]);
  }
  const many = twitchDrops.length > 1;
  for (const account of twitchDrops) {
    for (const c of account.campaigns || []) {
      if (twitchEnded(c)) continue;
      const place = twitchPlace(c), who = many ? account.login : "", ready = readyRewards(c);
      if (place === "now") {
        const next = c.drops.filter(isOpen).find((d) => d.current < d.required);
        now.push(overviewRow({ site: "twitch", title: c.game || c.name, go: "drops/twitch",
          note: [c.watching ? `on ${c.watching}` : "", next ? `${clock((next.required - next.current) * 60)} left` : "claiming", who].filter(Boolean).join(", "),
          percent: next ? next.current * 100 / next.required : 100 }));
      } else if (place === "link" && ready) {
        waiting.push(overviewRow({ site: "twitch", title: c.name, go: "drops/twitch",
          note: [c.game, `${plural(ready, "reward")} ready, link your account`, who].filter(Boolean).join(" · "),
          action: c.link_url ? h("a", { class: "button", href: c.link_url, target: "_blank", rel: "noopener" }, "Link account") : null }));
      } else if ((place === "next" || place === "free") && soon(c)) {
        ending.push([c.ends_at, overviewRow({ site: "twitch", title: c.name, go: "drops/twitch",
          note: [c.game, endsLabel(c.ends_at), place === "next" ? "up next" : "", who].filter(Boolean).join(" · "),
          action: place === "free" ? twitchAddButton(c, "") : null })]);
      }
    }
  }
  ending.sort((a, b) => Date.parse(a[0]) - Date.parse(b[0]));
  const month = new Date(new Date().getFullYear(), new Date().getMonth(), 1).getTime();
  const claimed = dropHistory.filter((d) => d.claimed_at).sort((a, b) => Date.parse(b.claimed_at) - Date.parse(a.claimed_at));
  $("ov-now").textContent = now.length;
  $("ov-ending").textContent = ending.length;
  $("ov-waiting").textContent = waiting.length;
  $("ov-claimed").textContent = claimed.filter((d) => Date.parse(d.claimed_at) >= month).length;
  const block = (title, rows, more = null) => (rows.length ? [h("h2", { class: "group-title" }, title), h("div", {}, ...rows), more] : []);
  const link = (go, text) => h("p", {}, h("a", { href: `#${go}`, "data-go": go }, text));
  const nodes = [
    ...block("Farming now", now),
    ...block("Waiting for you", waiting),
    ...block("Ending soon", ending.slice(0, 5).map(([, row]) => row),
      ending.length > 5 ? h("p", { class: "muted small" }, `${ending.length - 5} more on the Kick and Twitch tabs.`) : null),
    ...block("Latest claimed", claimed.slice(0, 5).map((d) => overviewRow({ site: d.platform === "twitch" ? "twitch" : "kick", title: d.reward || "Reward",
      note: [d.game, dropTime(d.claimed_at, d)].filter(Boolean).join(" · "), go: "rewards/drops" })),
      link("rewards/drops", `All ${dropHistory.length} claimed drops`)),
  ].filter(Boolean);
  $("overview").replaceChildren(...(nodes.length ? nodes : [h("p", { class: "empty muted" }, "Nothing going on right now. The Kick and Twitch tabs have every campaign.")]));
}

// Twitch tab: the first import of your claimed drops, as it happens. Gone at the next check.
function renderDropImport() {
  const pick = $("twitch-drops-account").value;
  const shown = dropImports.filter((i) => i.state !== "hidden" && (!pick || i.login === pick));
  $("drop-import").classList.toggle("hidden", !shown.length);
  $("drop-import").replaceChildren(...shown.map((i) => {
    const who = shown.length > 1 ? `${i.login}: ` : "";
    if (i.state === "reading") return h("div", {}, h("span", { class: "spinner", "aria-hidden": "true" }), `${who}Reading your claimed drops from Twitch…`);
    if (i.state === "failed") return h("div", {}, `${who}Couldn't read your claimed drops from Twitch. Trying again at the next check.`);
    return h("div", {}, `${who}Imported ${i.added} claimed drops from Twitch.`);
  }));
}

// A drop's name: with a link to its own page when Twitch gave one, and how many times you got it.
const webLink = (url) => (/^https?:\/\//i.test(url || "") ? url : "");
const dropName = (d) => h("span", {}, webLink(d.link) ? h("a", { href: d.link, target: "_blank", rel: "noopener", title: "About this drop" }, d.reward || "Reward") : d.reward || "Reward",
  d.count > 1 ? h("span", { class: "drop-count", title: `You got this ${d.count} times` }, `${d.count}×`) : null);

// Twitch tab: everything you ever claimed there, newest first.
let showAllClaimed = false;
function renderClaimedList() {
  if (currentPage !== "drops" || dropsTab !== "twitch") return;
  const pick = $("twitch-drops-account").value;
  const list = dropHistory.filter((d) => d.platform === "twitch" && (!pick || d.account === pick))
    .sort((a, b) => (Date.parse(b.claimed_at) || 0) - (Date.parse(a.claimed_at) || 0));
  const shown = showAllClaimed ? list : list.slice(0, 24);
  $("twitch-claimed").replaceChildren(...(!list.length ? [] : [
    h("h2", { class: "group-title" }, `Claimed (${list.length})`),
    h("div", { class: "claimed-grid" }, ...shown.map((d) => rewardLine({ image: imageUrl(d.image || d.game_image), name: dropName(d),
      note: [d.game, dropTime(d.claimed_at, d)].filter(Boolean).join(" · ") }))),
    list.length > 24 ? h("button", { onclick: () => { showAllClaimed = !showAllClaimed; renderClaimedList(); } }, showAllClaimed ? "Show fewer" : `Show all ${list.length}`) : null,
  ].filter(Boolean)));
}

function renderTwitchCampaigns() {
  renderOverview();
  renderDropImport();
  renderClaimedList();
  const signedIn = (state.twitch_accounts || []).length;
  const pick = $("twitch-drops-account").value;
  const shown = twitchDrops.filter((a) => !pick || a.login === pick);
  const list = [];
  for (const account of shown) for (const c of account.campaigns || []) list.push([c, shown.length > 1 ? account.login : ""]);
  $("twitch-drops-note").textContent = !signedIn
    ? "Add a Twitch account on the Accounts page to see its drops."
    : "Farmed and claimed by themselves. Put first moves a campaign to the front; the full order is on the Dashboard.";
  const ended = twitchEnded;
  const byEnd = (a, b) => String(a[0].ends_at || "9999").localeCompare(String(b[0].ends_at || "9999"));
  const byStart = (a, b) => String(a[0].starts_at).localeCompare(String(b[0].starts_at));
  const byOrder = (a, b) => a[0].priority - b[0].priority || byEnd(a, b);
  const placed = { now: [], next: [], free: [], link: [], upcoming: [], claimed: [], other: [] };
  for (const entry of list) if (!ended(entry[0])) placed[twitchPlace(entry[0])].push(entry);
  placed.upcoming.sort(byStart);
  for (const key of ["now", "next"]) placed[key].sort(byOrder);
  for (const key of ["free", "link", "other"]) placed[key].sort(byEnd);
  const rows = (key) => placed[key].map(([c, account]) => twitchDropRow(c, account));
  // watched to the end, but Twitch only hands it out once the account is linked
  const waiting = placed.link.filter(([c]) => readyRewards(c)).length;
  const groups = [
    ["tw-now", "Farming now", rows("now"), false],
    ["tw-next", "Up next", rows("next"), false],
    ["tw-free", "Available", rows("free"), false, "only farmed when you add them"],
    ["tw-link", "Link your account first", rows("link"), true, waiting ? `${waiting} fully watched, link to claim` : ""],
    ["tw-upcoming", "Upcoming", rows("upcoming"), true],
    ["tw-other", "Other", rows("other"), true, "nothing to watch, or Twitch shares no details"],
  ];
  const nodes = dropGroups(groups);
  const count = groups.reduce((n, g) => n + g[2].length, 0) + placed.claimed.length;
  const errors = shown.filter((a) => a.error).map((a) => (shown.length > 1 ? `${a.login}: ` : "") + a.error);
  if (errors.length) {
    twitchRefreshing = false;
    $("twitch-drops-refresh").disabled = false;
    nodes.unshift(h("p", { class: "notice warn" }, `Couldn't update the Twitch drops. ${errors.join(" · ")}`));
  }
  const synced = shown.map((a) => Date.parse(a.synced)).filter((t) => t > 0).sort().pop();
  const when = synced ? new Date(synced).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";
  twitchStatus(!signedIn ? "" : twitchRefreshing ? (count ? `${count} campaigns. Updating from Twitch…` : "Loading Twitch drops…")
    : count ? `${count} campaigns${when ? ` · checked ${when}` : ""}.` : "");
  $("twitch-campaigns").replaceChildren(...(nodes.length ? nodes
    : [h("p", { class: "empty muted" }, !signedIn ? "" : twitchRefreshing || (!synced && !errors.length) ? "Loading Twitch drops…" : errors.length ? "" : "No Twitch drop campaigns right now.")]));
}

// Dashboard, Twitch column: the campaigns in the order they're farmed. The arrows set your own order;
// campaigns you didn't ask for (only on channels you follow) fold away under "show".
let showAllTwitch = false;

function renderTwitchQueue() {
  const signedIn = (state.twitch_accounts || []).length > 0;
  $("twitch-col").classList.toggle("hidden", !signedIn);
  $("queues").classList.toggle("single", !signedIn);
  if (!signedIn) return;
  const ranked = [];
  const linking = [];
  for (const account of twitchDrops) {
    for (const c of account.campaigns || []) {
      if (c.priority > 0) ranked.push([c, account.login]);
      else if (!c.connected && c.cares && c.drops.some(isOpen) && !c.upcoming) linking.push([c, account.login]);
    }
  }
  ranked.sort((a, b) => a[0].priority - b[0].priority);
  const paused = !!state.settings?.twitch_drops_paused;
  const ids = [...new Set(ranked.map(([c]) => c.id))];
  const started = (c) => c.drops.some((d) => d.current > 0 && !d.claimed);
  const important = ([c]) => c.watching || c.cares || c.added || started(c);
  const foldable = ranked.filter((r) => !important(r)).length;
  const shown = ranked.filter((r) => showAllTwitch || important(r));
  const hidden = ranked.length - shown.length;
  const move = async (id, direction) => {
    const list = [...ids];
    const at = list.indexOf(id), to = direction === "up" ? at - 1 : at + 1;
    if (at < 0 || to < 0 || to >= list.length) return;
    [list[at], list[to]] = [list[to], list[at]];
    const result = await command("update_settings", { twitch_drop_order: list });
    if (result.ok) { state.settings = { ...(state.settings || {}), twitch_drop_order: list }; setTimeout(() => loadTwitchDrops(), 1500); }
  };
  const many = new Set(ranked.map(([, login]) => login)).size > 1;
  const finding = new Set(twitchSearching());
  const rows = shown.map(([c, login]) => {
    const open = c.drops.filter(isOpen);
    const d = open.find((x) => x.current < x.required) || open[0] || c.drops[0] || { name: c.name, current: 0, required: 0 };
    const fallback = (state.account_settings?.[`twitch:${login}`]?.values || state.settings || {}).twitch_drops_mode === "auto";
    const claiming = !d.claimed && d.required > 0 && d.current >= d.required;
    const status = paused ? "Stopped" : claiming ? "Claiming…" : c.watching ? `Watching ${c.watching}` : finding.has(login) ? "Starting…" : c.anywhere ? "No channel live" : "In line";
    const tip = claiming ? "Fully watched. Twitch hands it out shortly and it gets claimed then." : c.watching ? "" : c.anywhere ? "No live stream with drops for this game right now."
      : fallback ? "Runs on a channel you follow when one streams the game, or on the top stream when a watch slot is free."
      : "Runs when it costs no channel points. Add it to give it a watch slot, also on the top stream.";
    const claimed = c.drops.filter((x) => x.claimed).length;
    return queueRow({ position: ids.indexOf(c.id), count: ids.length, title: c.name, badge: autoBadge(c), active: !!c.watching && !paused, tip,
      detail: [c.game, status, d.required ? `${clock(d.current * 60)} / ${clock(d.required * 60)}` : "", c.drops.length > 1 ? `${claimed} of ${c.drops.length} claimed` : "",
        many ? login : "", c.connected ? "" : "link your account to claim"],
      percent: d.required ? d.current * 100 / d.required : 0, color: cssVar("--twitch"), move: (direction) => move(c.id, direction),
      remove: c.added ? async () => {
        const added = (state.settings?.twitch_added_drops || []).filter((x) => x !== c.id);
        const order = (state.settings?.twitch_drop_order || []).filter((x) => x !== c.id);
        const result = await command("update_settings", { twitch_added_drops: added, twitch_drop_order: order });
        if (result.ok) { state.settings = { ...(state.settings || {}), twitch_added_drops: added, twitch_drop_order: order }; setTimeout(() => loadTwitchDrops(), 1500); }
      } : null });
  });
  if (foldable) {
    rows.push(h("div", { class: "qrow" }, h("span", { class: "qn" }),
      h("div", { class: "qbody muted small" }, showAllTwitch
        ? "Showing every campaign that can run on a channel you follow. "
        : `${hidden} more campaign${hidden === 1 ? "" : "s"} can run on channels you follow. `,
        h("button", { class: "link", onclick: () => { showAllTwitch = !showAllTwitch; renderTwitchQueue(); } }, showAllTwitch ? "Show fewer" : "Show them"))));
  }
  for (const [c, login] of linking) {
    rows.push(queueRow({ title: c.name, detail: [c.game, many ? login : "", "link your game account to Twitch, or it won't count"],
      action: c.link_url ? h("a", { class: "button small-button", href: c.link_url, target: "_blank", rel: "noopener" }, "Link account") : null }));
  }
  const live = new Set((state.twitch_accounts || []).flatMap((a) => (a.watching || []).map((n) => `${a.login}|${n.toLowerCase()}`)));
  const manual = (state.settings?.twitch_manual || []).map((e) => {
    const on = live.has(`${e.account}|${e.channel}`);
    const watched = Number(e.watched || 0), target = Number(e.minutes || 0) * 60;
    return queueRow({ title: e.channel, active: on && !paused, percent: target ? watched * 100 / target : null, color: cssVar("--twitch"),
      detail: [on ? "Watching" : "Waiting for live", target ? `${clock(watched)} / ${clock(target)}` : `watched ${clock(watched)}`, many ? e.account : ""],
      remove: () => command("remove_twitch_link", { id: e.id }) });
  });
  rows.unshift(...manual);
  $("twitch-queue").replaceChildren(...rows);
  $("twitch-queue-empty").classList.toggle("hidden", rows.length > 0);
}

// ---- rewards -------------------------------------------------------------------

const RARITY = ["common", "uncommon", "rare", "epic", "legendary", "mythic"];
const RARITY_COLOR = { common: "#888780", uncommon: "#639922", rare: "#378add", epic: "#7f77dd", legendary: "#ba7517", mythic: "#e24b4a" };

async function loadHistory() {
  const result = await command("reward_history");
  if (result.history) { rewardHistory = result.history; renderHistory(); renderToday(); }
}
$("rewards-refresh").onclick = () => { loadHistory(); loadDrops(); command("state"); };

// Rewards has two tabs: Drops (claimed drops, the default) and Reward cases.
let rewardsTab = "drops";
function showRewardsTab(tab) {
  if (!document.querySelector(`#rewards-tabs [data-rtab="${tab}"]`)) tab = "drops";
  document.querySelectorAll("#rewards-tabs [data-rtab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.rtab === tab);
    b.setAttribute("aria-selected", b.dataset.rtab === tab ? "true" : "false");
  });
  rewardsTab = tab;
  document.querySelectorAll("[data-rpanel]").forEach((p) => p.classList.toggle("hidden", p.dataset.rpanel !== tab));
  syncHash();
}
document.querySelectorAll("#rewards-tabs [data-rtab]").forEach((b) => b.addEventListener("click", () => showRewardsTab(b.dataset.rtab)));
showRewardsTab("drops");

async function loadDrops() {
  const result = await command("drop_history");
  if (result.history) { dropHistory = result.history; renderDrops(); renderToday(); renderOverview(); renderClaimedList(); }
}
["df-platform", "df-game", "df-account"].forEach((id) => $(id).addEventListener("change", renderDropRows));
$("df-search").addEventListener("input", renderDropRows);

// Fills a filter with "All …" plus every value in the history, keeping the current choice.
function fillFilter(id, all, values) {
  const current = $(id).value;
  const options = [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b));
  $(id).replaceChildren(h("option", { value: "" }, all), ...options.map((v) => h("option", { value: v }, v)));
  $(id).value = options.includes(current) ? current : "";
}

function renderDrops() {
  const weekAgo = Date.now() - 7 * 864e5;
  $("st-drops").textContent = dropHistory.length;
  $("st-week").textContent = dropHistory.filter((d) => d.claimed_at && new Date(d.claimed_at).getTime() >= weekAgo).length;
  $("st-games").textContent = new Set(dropHistory.map((d) => d.game).filter(Boolean)).size;
  $("st-accounts").textContent = new Set(dropHistory.map((d) => d.account).filter(Boolean)).size;
  fillFilter("df-game", "All games", dropHistory.map((d) => d.game));
  fillFilter("df-account", "All accounts", dropHistory.map((d) => d.account));
  renderDropRows();
}

// Kick keeps no claim time: older drops show the end of their campaign (or today while it runs).
function dropTime(value, d = {}) {
  if (!value) {
    if (!d.campaign_ends_at) return "Earlier";
    const by = new Date(Math.min(Date.now(), new Date(d.campaign_ends_at).getTime()));
    return isNaN(by) ? "Earlier" : `~${by.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
  }
  const when = new Date(value);
  if (isNaN(when)) return "";
  const time = when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(when).setHours(0, 0, 0, 0)) / 864e5);
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Yesterday, ${time}`;
  return `${when.toLocaleDateString(undefined, { day: "numeric", month: "short", ...(when.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) })}, ${time}`;
}

function dropTip(d) {
  if (d.claimed_at) return new Date(d.claimed_at).toLocaleString();
  if (!d.campaign_ends_at) return "Claimed before StreamDrop Miner kept this list";
  const day = (v, year) => new Date(v).toLocaleDateString(undefined, { day: "numeric", month: "short", ...(year ? { year: "numeric" } : {}) });
  const from = d.campaign_starts_at ? `${day(d.campaign_starts_at)} to ` : "before ";
  return `Kick doesn't keep the claim date. It was claimed during the campaign, ${from}${day(d.campaign_ends_at, true)}.`;
}

function renderDropRows() {
  const platform = $("df-platform").value, game = $("df-game").value, account = $("df-account").value;
  const search = $("df-search").value.trim().toLowerCase();
  const shown = dropHistory.filter((d) => (!platform || (d.platform || "kick") === platform) && (!game || d.game === game)
    && (!account || d.account === account)
    && (!search || [d.reward, d.campaign, d.game, d.account].join(" ").toLowerCase().includes(search)))
    // newest first; a Kick drop without a claim time counts from its campaign's start, the earliest it can be
    .map((d) => [Date.parse(d.claimed_at || d.campaign_starts_at || d.campaign_ends_at || "") || 0, d])
    .sort((a, b) => b[0] - a[0]).map(([, d]) => d);
  $("drops-empty").textContent = dropHistory.length
    ? "No drops match. Try another platform, game or account, or clear the search."
    : "No drops claimed yet. Drops are claimed automatically when they finish and show up here, together with the ones your accounts already had.";
  $("drops-empty").classList.toggle("hidden", shown.length > 0);
  $("drop-history").replaceChildren(...shown.map((d) => {
    const image = imageUrl(d.image || d.game_image);
    const platformName = d.platform === "twitch" ? "Twitch" : "Kick";
    return h("tr", {},
      h("td", { style: "width:52px" }, image ? h("img", { class: "thumb drop-thumb", src: image, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : h("div", { class: "thumb drop-thumb" })),
      h("td", {}, h("b", {}, dropName(d)), h("div", { class: "url" }, d.campaign || ""),
        h("div", { class: "url drop-more" }, [d.game, d.account].filter(Boolean).join(" · "))),
      h("td", { class: "wide-only" }, d.game || ""),
      h("td", { class: "wide-only" }, d.account || ""),
      h("td", { class: "muted", title: dropTip(d) }, dropTime(d.claimed_at, d)),
      h("td", {}, h("span", { class: `rarity platform-${d.platform === "twitch" ? "twitch" : "kick"}` }, platformName)));
  }));
}

// ---- Check logins: a pop-up with one line per account; its tests show on click, or by themselves on a problem.

let loginCheck = { id: "", accounts: [], done: true };
const checkOpen = new Map();  // account id -> opened or closed by the user
const CHECK_ICONS = { ok: ["\u2713", "Works"], bad: ["!", "Problem"], wait: ["\u00b7", "Waiting"], skip: ["\u2013", "Not tested"] };

function checkIcon(kind) {
  if (kind === "run") return h("span", { class: "check-icon" }, h("span", { class: "spinner", role: "img", "aria-label": "Checking" }));
  const [sign, label] = CHECK_ICONS[kind] || CHECK_ICONS.wait;
  return h("span", { class: `check-icon ${kind}`, role: "img", "aria-label": label }, sign);
}

function checkAccountRow(a) {
  const count = (...kinds) => a.tests.filter((t) => kinds.includes(t.state)).length;
  const bad = count("bad"), busy = count("run", "wait"), ok = count("ok"), total = a.tests.length;
  const kind = bad ? "bad" : busy ? "run" : ok ? "ok" : "skip";
  const text = busy ? `${total - busy} of ${total} done` : ok === total ? `All ${total} work` : `${ok} of ${total} work`;
  const row = h("details", { class: "check-account" },
    h("summary", {}, checkIcon(kind), h("b", {}, a.name),
      h("span", { class: `rarity platform-${a.platform}` }, a.platform === "twitch" ? "Twitch" : "Kick"), h("span", { class: "muted small check-count" }, text)),
    ...a.tests.map((t) => h("div", { class: "check-test" }, checkIcon(t.state), h("div", {}, t.label,
      t.note ? h(t.state === "bad" ? "div" : "span", { class: t.state === "bad" ? "check-problem" : "muted small" }, t.state === "bad" ? t.note : ` · ${t.note}`) : null))));
  row.open = checkOpen.has(a.id) ? checkOpen.get(a.id) : bad > 0;
  row.querySelector("summary").addEventListener("click", () => checkOpen.set(a.id, !row.open));
  return row;
}

// After adding an account: its data coming in, line by line. Lines are kept, so the loading circle turns on undisturbed.
const importLines = new Map();
function drawImport() {
  const a = loginCheck.accounts[0], list = $("login-check-list");
  $("login-check").querySelector(".modal").classList.toggle("importing", !!a);
  if (!a) { $("login-check-title").textContent = loginCheck.done ? "Couldn't check this account" : "Signing in…"; list.replaceChildren(); importLines.clear(); return; }
  const busy = (t) => t.state === "run" || t.state === "wait";
  const bad = a.tests.filter((t) => t.state === "bad"), left = a.tests.filter(busy).length;
  const lines = [{ key: "login", label: bad.length ? "Sign-in has a problem" : left ? "Checking the sign-in" : "Sign-in works", state: bad.length ? "bad" : left ? "run" : "ok",
    note: bad.length ? bad.map((t) => `${t.label}: ${t.note}`).join("\n") : left ? `${a.tests.length - left} of ${a.tests.length}` : "" }, ...a.imports];
  const all = [...a.tests, ...a.imports], ready = all.filter((t) => !busy(t)).length;
  const problems = lines.filter((l) => l.state === "bad").length, site = a.platform === "twitch" ? "Twitch" : "Kick";
  if (!importLines.size) {
    list.replaceChildren(
      h("div", { class: "import-who" }, h("span", { class: `import-avatar ${a.platform}`, "aria-hidden": "true" }, a.name.slice(0, 1).toUpperCase()), h("span", { class: "muted", id: "import-sub" })),
      h("div", { class: "bar import-bar" }, h("span", { id: "import-done", class: a.platform })),
      ...lines.map((l) => { const row = h("div", { class: "import-row" }); importLines.set(l.key, { row, shown: "" }); return row; }));
  }
  for (const l of lines) {
    const line = importLines.get(l.key), look = `${l.state}|${l.label}|${l.note}`;
    if (!line || line.shown === look) continue;
    const same = line.shown.split("|")[0] === l.state;
    const icon = same ? line.row.firstChild : checkIcon(l.state);
    line.shown = look;
    line.row.className = `import-row ${l.state}`;
    const parts = [h("span", { class: "import-label" }, l.label),
      l.state === "bad" ? h("div", { class: "check-problem" }, l.note) : h("span", { class: l.state === "ok" && l.key !== "login" ? "" : "muted" }, l.state === "run" && l.key !== "login" ? "Reading…" : l.note)];
    if (same) { while (line.row.children.length > 1) line.row.lastChild.remove(); line.row.append(...parts); } else line.row.replaceChildren(icon, ...parts);
  }
  $("import-done").style.width = `${Math.round(ready * 100 / all.length)}%`;
  const title = problems && loginCheck.done ? `${plural(problems, "problem")} found` : loginCheck.done ? `${a.name} is ready` : `Welcome, ${a.name}`;
  if ($("login-check-title").textContent !== title) $("login-check-title").textContent = title;
  const later = a.imports.some((t) => t.note === "Still coming in");
  $("import-sub").textContent = !loginCheck.done ? `Getting your ${site} account ready. You can close this, it goes on by itself.`
    : later ? "The rest comes in by itself." : bad.length ? "Have a look at the sign-in below." : problems ? "The app keeps trying." : `Your ${site} account is all set.`;
  $("login-check-again").classList.toggle("hidden", !loginCheck.done || !problems);
  $("login-check-settings").classList.remove("hidden");
}

function drawLoginCheck() {
  if (loginCheck.importing) { drawImport(); return; }
  $("login-check-settings").classList.add("hidden");
  $("login-check").querySelector(".modal").classList.remove("importing");
  const problems = loginCheck.accounts.reduce((n, a) => n + a.tests.filter((t) => t.state === "bad").length, 0);
  const title = loginCheck.error ? "Couldn't check your accounts" : !loginCheck.done ? "Checking your accounts…"
    : !loginCheck.accounts.length ? "No accounts yet" : problems ? `${plural(problems, "problem")} found` : "Everything works";
  if ($("login-check-title").textContent !== title) $("login-check-title").textContent = title;
  const focused = [...$("login-check-list").querySelectorAll("summary")].indexOf(document.activeElement);
  $("login-check-list").replaceChildren(...loginCheck.accounts.map(checkAccountRow));
  if (focused >= 0) $("login-check-list").querySelectorAll("summary")[focused]?.focus();
  $("login-check-again").classList.toggle("hidden", !loginCheck.done || (!loginCheck.accounts.length && !loginCheck.error));
}

// only: one account's id (after adding it); without it every account.
async function openLoginCheck(only = "", importing = !!only) {
  const id = Math.random().toString(36).slice(2);
  loginCheck = { id, only, importing, accounts: [], done: false };
  importLines.clear();
  checkOpen.clear();
  drawLoginCheck();
  $("login-check").classList.remove("hidden");
  $("login-check-close").focus();
  const result = await command("check_accounts", { check_id: id, only, import: importing });
  if (loginCheck.id !== id) return;
  // the answer has everything too, in case the live connection to this page missed a step
  loginCheck = { ...loginCheck, accounts: result.checks || loginCheck.accounts, done: true, error: !result.ok };
  drawLoginCheck();
}
function loginCheckStep(event) {
  if (event.check_id !== loginCheck.id || loginCheck.done) return;
  loginCheck.accounts = event.accounts || [];
  drawLoginCheck();
}
const closeLoginCheck = () => { $("login-check").classList.add("hidden"); loginCheck = { id: "", accounts: [], done: true }; };
$("accounts-check").onclick = () => openLoginCheck();
$("login-check-again").onclick = () => openLoginCheck(loginCheck.only);
$("login-check-close").onclick = closeLoginCheck;
$("login-check-settings").onclick = () => { const id = loginCheck.accounts[0]?.id || loginCheck.only; closeLoginCheck(); openAccountSettings(id); };
$("login-check").addEventListener("click", (e) => { if (e.target.id === "login-check") closeLoginCheck(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("login-check").classList.contains("hidden")) closeLoginCheck(); });

// Kick watch streak and level per account, read from Kick's API.
// Level and streak of one account, in the menu above Settings; a picker when there are several.
function renderProfiles() {
  const accounts = (state.accounts || []).filter((a) => a.level != null || a.streak != null);
  const box = $("nav-profile");
  if (!accounts.length) { box.replaceChildren(); return; }
  const chosen = accounts.find((a) => a.id === state.settings?.profile_account) || accounts[0];
  const a = chosen;
  const picker = accounts.length > 1
    ? h("select", { class: "profile-pick", title: "Account shown here",
        onchange: (e) => command("update_settings", { profile_account: e.target.value }) },
      ...accounts.map((x) => h("option", { value: x.id, selected: x.id === a.id ? "" : null }, x.name || x.id)))
    : h("b", { class: "profile-name" }, a.name || a.id);
  box.replaceChildren(h("div", { class: "profile" },
    a.level_badge ? h("img", { src: a.level_badge, alt: "", referrerpolicy: "no-referrer" }) : null,
    h("div", { class: "profile-main" },
      picker,
      a.level != null ? h("div", { class: "meta" }, h("span", { class: "kick-chip" }, "Kick"), `Level ${a.level}`) : null,
      a.level_progress != null ? h("div", { class: "bar", title: `${Math.round(a.level_progress * 100)}% to level ${a.level + 1}` },
        h("span", { style: `width:${Math.round(a.level_progress * 100)}%` })) : null),
    a.streak != null ? h("div", { class: "streak" }, h("b", {}, String(a.streak)), h("span", { class: "muted small" }, "day streak")) : null));
}

function renderCases() {
  const cases = state.reward_cases || [];
  $("cases-title").classList.toggle("hidden", !cases.length);
  const color = cssVar("--case");
  $("cases").replaceChildren(...cases.map((c) => {
    let detail = c.account;
    if (c.ends_at) {
      const ends = new Date(new Date(c.ends_at).getTime() - 1000);
      if (!isNaN(ends)) detail += ` · event until ${ends.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
    }
    return h("div", { class: "card" }, h("b", {}, c.name), h("div", { class: "sub" }, detail),
      bar(c.target_seconds ? c.watched_seconds * 100 / c.target_seconds : 0, color), h("div", { class: "sub" }, caseText(c)));
  }));
}

function renderHistory() {
  const duplicates = rewardHistory.filter((e) => e.duplicate);
  const minutes = duplicates.reduce((sum, e) => sum + (e.watch_minutes || 0), 0);
  const best = rewardHistory.filter((e) => !e.duplicate).sort((a, b) => RARITY.indexOf(b.rarity) - RARITY.indexOf(a.rarity))[0];
  $("st-opened").textContent = rewardHistory.length;
  $("st-new").textContent = rewardHistory.length - duplicates.length;
  $("st-dup").textContent = minutes ? `${duplicates.length} · +${minutes} min` : duplicates.length;
  $("st-best").textContent = best ? cap(best.rarity || "item") : "-";
  $("history-empty").classList.toggle("hidden", rewardHistory.length > 0);
  $("history").replaceChildren(...rewardHistory.map((e) => {
    const color = e.duplicate ? RARITY_COLOR.common : RARITY_COLOR[e.rarity] || RARITY_COLOR.common;
    const title = e.duplicate ? (e.watch_minutes ? `Duplicate · +${e.watch_minutes} min watch time` : "Duplicate") : [caseItemName(e.item), e.type].filter(Boolean).join(" ");
    const when = new Date(e.claimed_at);
    // Kick gives some cases a date only (midnight UTC): no made-up time then
    const dateOnly = !isNaN(when) && when.getUTCHours() === 0 && when.getUTCMinutes() === 0 && when.getUTCSeconds() === 0;
    return h("tr", {},
      h("td", { style: "width:56px" }, e.image ? h("img", { class: "thumb", src: e.image, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : h("div", { class: "thumb" })),
      h("td", {}, h("b", {}, title), h("div", { class: "url" }, e.case || "")),
      h("td", {}, h("span", { class: "rarity", style: `color:${color};border-color:${color}` }, e.duplicate ? "Duplicate" : cap(e.rarity || "item"))),
      h("td", {}, e.account || ""),
      h("td", { class: "muted" }, isNaN(when) ? "" : when.toLocaleString(undefined, dateOnly
        ? { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }
        : { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })));
  }));
}
// Kick's internal names for some items ("placeholderxp") as people read them ("XP").
function caseItemName(item) {
  const m = /^placeholder[ _-]?([a-z0-9]+)$/i.exec(String(item || ""));
  if (!m) return item;
  return m[1].length <= 3 ? m[1].toUpperCase() : cap(m[1].toLowerCase());
}
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

// ---- logs ----------------------------------------------------------------------

function addLog(log) {
  logs.push(log);
  if (logs.length > 2000) logs.shift();
  const box = $("logs");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const site = log.platform === "twitch" ? h("span", { class: "twitch-chip log-site" }, "Twitch")
    : log.platform === "kick" ? h("span", { class: "kick-chip log-site" }, "Kick") : null;
  const line = h("div", { "data-platform": log.platform || "" }, `[${log.time || ""}] `, site, log.message,
    log.mention ? h("button", { class: "link", onclick: () => openReply(log.mention) }, "Reply") : null,
    log.mention ? h("button", { class: "link", "aria-expanded": "false", onclick: (e) => toggleAround(e.currentTarget, log.mention) }, "Show chat") : null);
  line.hidden = !!logTab && log.platform !== logTab;
  box.append(line);
  while (box.childNodes.length > 2000) box.firstChild.remove();
  if (atBottom) box.scrollTop = box.scrollHeight;
}
// All, Kick or Twitch; general lines (settings, backups) show under All only.
let logTab = "";
function showLogTab(tab) {
  if (!document.querySelector(`#log-tabs [data-ltab="${tab}"]`)) tab = "";
  logTab = tab;
  $("logs").classList.toggle("one-site", !!tab);
  document.querySelectorAll("#log-tabs [data-ltab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.ltab === tab);
    b.setAttribute("aria-selected", b.dataset.ltab === tab ? "true" : "false");
  });
  for (const line of $("logs").children) line.hidden = !!tab && line.dataset.platform !== tab;
  $("logs").scrollTop = $("logs").scrollHeight;
  syncHash();
}
document.querySelectorAll("#log-tabs [data-ltab]").forEach((b) => b.addEventListener("click", () => showLogTab(b.dataset.ltab)));
showLogTab("");
// On (re)connecting, the container sends its latest lines; lines cleared here stay hidden.
let logsClearedAt = "";
function showLogHistory(history) {
  logs.length = 0;
  $("logs").replaceChildren();
  const start = logsClearedAt ? history.findIndex((l) => logKey(l) === logsClearedAt) + 1 : 0;
  history.slice(Math.max(0, start)).forEach(addLog);
  $("logs").scrollTop = $("logs").scrollHeight;
}
const logKey = (log) => `${log.time}|${log.message}`;
$("logs-clear").onclick = () => {
  if (logs.length) logsClearedAt = logKey(logs[logs.length - 1]);
  logs.length = 0;
  $("logs").replaceChildren();
};

// ---- accounts ------------------------------------------------------------------

// Kick and Twitch accounts share one row layout: name, site, status with a detail line, and the same buttons.
function accountRow({ id, name, handle, site, badge, badgeClass, detail, signIn, rename, remove }) {
  const mine = state.account_settings?.[id];
  if (mine?.to_set_up) { badge = "Choose how it should work"; badgeClass = "expired"; detail = "It waits until then"; }
  else if (mine?.own.length) detail = [detail, plural(mine.own.length, "own setting")].filter(Boolean).join(" · ");
  return h("tr", {},
    h("td", {}, h("b", {}, name), handle ? h("div", { class: "meta" }, `@${handle}`) : null),
    h("td", {}, h("span", { class: `rarity platform-${site}` }, site === "twitch" ? "Twitch" : "Kick")),
    h("td", {}, h("span", { class: `badge ${badgeClass || ""}` }, badge), detail ? h("div", { class: "meta" }, detail) : null),
    h("td", { style: "text-align:right" },
      mine?.to_set_up ? h("button", { class: "primary", onclick: () => openSetUp(id) }, "Set up")
        : h("button", { class: "link", onclick: () => openAccountSettings(id) }, "Settings"),
      h("button", { class: "link", onclick: signIn }, "Sign in again"),
      h("button", { class: "link", onclick: rename }, "Rename"),
      h("button", { class: "link danger", onclick: remove }, "Remove")));
}

const TWITCH_STATES = { running: "Signed in · earning points", sign_in: "Sign in again", error: "Paused, retrying", off: "Signed in · points off" };

function twitchRow(a) {
  const watching = twitchWatching().filter((w) => w.login === a.login).map((w) => w.channel);
  const detail = a.state === "running"
    ? [`${a.online} of ${a.channels} followed channels live`, a.watching.length ? `watching ${a.watching.join(", ")}` : ""].filter(Boolean).join(" · ")
    : a.error || "";
  return accountRow({
    id: a.id, name: a.name, handle: a.login, site: "twitch",
    badge: a.state === "running" && !a.points ? "Signed in · drops only" : TWITCH_STATES[a.state] || "Starting", badgeClass: a.state === "running" ? "active" : a.state === "sign_in" ? "expired" : "",
    detail: [detail, watching.length ? `drops on ${watching.join(", ")}` : ""].filter(Boolean).join(" · "),
    signIn: startTwitchLogin,
    rename: () => { const name = prompt(`Name shown here (the Twitch account stays @${a.login})`, a.name); if (name) command("twitch_rename_account", { login: a.login, name }); },
    remove: () => { if (confirm(`Remove ${a.name}? This signs it out of Twitch here; its points history stays.`)) command("twitch_remove_account", { login: a.login }); },
  });
}

let twitchLoginId = "";
async function startTwitchLogin() {
  const result = await command("twitch_login_start");
  if (!result.ok) { toast("Twitch sign-in", result.error || "Didn't work"); return; }
  twitchLoginId = result.login_id;
  $("twitch-login-code").textContent = result.user_code;
  $("twitch-login-link").href = result.verification_uri;
  $("twitch-login-status").textContent = "Waiting for you to enter the code...";
  $("twitch-login").classList.remove("hidden");
  $("twitch-login").scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function twitchLoginDone(event) {
  if (event.login_id !== twitchLoginId) return;
  if (event.ok) { $("twitch-login").classList.add("hidden"); twitchLoginId = ""; afterSignIn(`twitch:${event.login}`); }
  else $("twitch-login-status").textContent = event.error || "Sign-in failed.";
}
$("twitch-login-start").onclick = startTwitchLogin;
$("twitch-login-cancel").onclick = () => { command("twitch_login_cancel", { login_id: twitchLoginId }); twitchLoginId = ""; $("twitch-login").classList.add("hidden"); };
// navigator.clipboard only works on https or localhost; the Docker page is often plain http on the LAN
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* fall back below */ }
  const area = h("textarea", { style: "position:fixed;opacity:0" }, text);
  document.body.append(area);
  area.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  area.remove();
  return ok;
}
for (const id of ["twitch-login-copy"]) {
  $(id).onclick = async () => {
    const ok = await copyText($("twitch-login-code").textContent);
    const button = $(id), label = button.textContent;
    button.textContent = ok ? "Copied" : "Select the code and copy it";
    setTimeout(() => { button.textContent = label; }, 1800);
  };
}

function renderAccounts() {
  const accounts = state.accounts || [], twitch = state.twitch_accounts || [];
  $("accounts-empty").classList.toggle("hidden", accounts.length + twitch.length > 0);
  $("accounts").replaceChildren(...accounts.map((a) => {
    const items = (state.items || []).filter((i) => i.account === a.name && !String(i.id || "").startsWith("farm:"));
    const watching = items.filter((i) => i.status === "Watching").map((i) => i.creator).filter(Boolean);
    return accountRow({
      id: a.id, name: a.name || a.id, handle: a.kick_username || "", site: "kick",
      badge: a.login_status === "expired" ? "Sign in again" : a.login_status === "ok" || a.cookies_valid ? "Signed in · checked with Kick" : "Sign in again",
      badgeClass: a.login_status === "expired" ? "expired" : a.login_status === "ok" ? "active" : "",
      detail: [`${items.length} drop${items.length === 1 ? "" : "s"} in the queue`, watching.length ? `watching ${watching.join(", ")}` : ""].filter(Boolean).join(" · "),
      signIn: () => startLogin(a.id),
      rename: () => { const name = prompt(`Name shown here${a.kick_username ? ` (the Kick account stays @${a.kick_username})` : ""}`, a.name); if (name) command("rename_account", { account_id: a.id, name }); },
      remove: () => { if (confirm(`Remove ${a.name}? Its saved Kick login is deleted.`)) command("remove_account", { account_id: a.id }); },
    });
  }), ...twitch.map(twitchRow));
}

let info = { vnc: true, vnc_url: "", vnc_token: "" };
fetch("api/info").then((r) => r.json()).then((data) => {
  info = data;
  $("nav-version").textContent = info.version ? (info.version.startsWith("dev") ? info.version : `v${info.version}`) : "";
  $("kick-player").classList.toggle("hidden", !!info.lite);
  $("quality").disabled = !!info.low_bandwidth;
  $("quality-note").textContent = info.low_bandwidth
    ? "Fixed at 160p. Set KDM_LOW_BANDWIDTH=0 on the container to choose."
    : "";
  renderVersion();
  showWhatsNew();
}).catch(() => {});

function vncUrl() {
  if (info.vnc_url) return info.vnc_url;
  // Through this page's own address and port, so a changed port mapping just works.
  const socket = encodeURIComponent(`vnc/websockify?token=${info.vnc_token}`);
  return `/vnc/vnc.html?autoconnect=1&resize=scale&path=${socket}`;
}

function loginStep(step, message = "") {
  for (const id of ["login-form", "login-paste-form", "login-code-form", "login-busy", "login-viewer"]) $(id).classList.toggle("hidden", id !== step);
  if (step === "login-viewer") {
    $("login-viewer-message").textContent = message;
    $("login-vnc").href = vncUrl();
    $("login-vnc").classList.toggle("hidden", !info.vnc);
    $("login-vnc-note").textContent = info.vnc ? "" : "The browser viewer is turned off (KDM_VNC=0); turn it on to finish here.";
  }
  if (step === "login-code-form") { $("login-code-message").textContent = message || "Enter the code Kick asks for: from your authenticator app, or the one Kick emailed you."; $("login-code").value = ""; $("login-code").focus(); }
  if (step === "login-busy") $("login-busy-text").textContent = message || "Signing in…";
}

function loginError(message) {
  $("login-error").textContent = message || "";
  $("login-error").classList.toggle("hidden", !message);
}

function closeLogin() {
  login = null;
  $("login").classList.add("hidden");
  $("login-password").value = "";
  $("login-paste").value = "";
  loginError("");
}

async function startLogin(accountId = null) {
  loginError("");
  $("login").classList.remove("hidden");
  const again = (state.accounts || []).find((a) => a.id === accountId);
  $("login-title").textContent = again ? `Sign in to Kick again: ${again.name}` : "Sign in to Kick";
  if (info.lite) { login = { account_id: accountId }; showPasteForm(); return; }
  loginStep("login-busy", "Opening Kick in the container…");
  const result = await command("start_login", accountId ? { account_id: accountId } : {});
  if (!result.ok) { closeLogin(); return; }
  login = { login_id: result.login_id, account_id: result.account_id || accountId };
  loginStep("login-form");
  $("login-user").focus();
}

async function askName() {
  const name = prompt("Kick did not report the user name. Which account is this?");
  if (!name) return null;
  return command("finish_login", { ...login, account_name: name });
}

async function handleLoginResult(result, retryStep) {
  if (!result.ok && !result.needs_name) { loginStep(retryStep); loginError(result.error); return; }
  if (result.needs_name || result.step === "name") result = (await askName()) || { ok: false };
  if (result.step === "done" || (result.ok && result.account_id && !result.step)) {
    closeLogin();
    afterSignIn(result.account_id);
    return;
  }
  if (result.step === "code") { loginError(""); loginStep("login-code-form", result.message); return; }
  if (result.step === "error") { loginStep(retryStep); loginError(result.message); return; }
  loginError("");
  loginStep("login-viewer", `${result.message || "Kick needs one more step."} Finish it in the container's browser:`);
}

$("login-start").onclick = () => startLogin();
$("login-form").onsubmit = async (event) => {
  event.preventDefault();
  if (!login) return;
  loginError("");
  loginStep("login-busy", "Signing in to Kick… this takes up to half a minute.");
  const result = await command("login_password", { ...login, user: $("login-user").value.trim(), password: $("login-password").value });
  $("login-password").value = "";
  handleLoginResult(result, "login-form");
};
$("login-code-form").onsubmit = async (event) => {
  event.preventDefault();
  if (!login) return;
  loginError("");
  loginStep("login-busy", "Checking the code…");
  handleLoginResult(await command("login_code", { ...login, code: $("login-code").value }), "login-code-form");
};
// Signing in with a login code: pick what you have, and see only the steps for that.
let loginWay = "windows";
function showLoginWay(way) {
  loginWay = way;
  document.querySelectorAll("[data-way]").forEach((b) => {
    b.classList.toggle("active", b.dataset.way === way);
    b.setAttribute("aria-pressed", b.dataset.way === way ? "true" : "false");
  });
  document.querySelectorAll("[data-waypanel]").forEach((p) => p.classList.toggle("hidden", p.dataset.waypanel !== way));
  for (const id of ["login-paste-box", "login-paste-add"]) $(id).classList.toggle("hidden", way === "docker");
}
document.querySelectorAll("[data-way]").forEach((b) => b.addEventListener("click", () => { loginError(""); showLoginWay(b.dataset.way); }));
function showPasteForm() {
  loginError("");
  $("way-docker").classList.toggle("hidden", !info.lite);  // the normal image signs in by itself
  showLoginWay(loginWay);
  loginStep("login-paste-form");
}
$("login-use-paste").onclick = showPasteForm;
$("login-paste-form").onsubmit = async (event) => {
  event.preventDefault();
  if (!login) return;
  if (loginWay === "docker") return;
  if (!$("login-paste").value.trim()) { loginError("Paste the login code first."); return; }
  const opened = login;
  loginError("");
  loginStep("login-busy", "Checking the login with Kick…");
  const result = await command("login_with_code", { code: $("login-paste").value, account_id: login.account_id || null });
  $("login-paste").value = "";
  if (!result.ok) { loginStep("login-paste-form"); loginError(result.error); return; }
  if (opened.login_id) command("cancel_login", opened);  // the container's own sign-in browser isn't needed anymore
  closeLogin();
  afterSignIn(result.account_id);
};
$("login-enter-code").onclick = () => loginStep("login-code-form");
$("login-use-viewer").onclick = () => loginStep("login-viewer", "Sign in to Kick in the container's browser:");
for (const button of document.querySelectorAll(".login-cancel")) {
  button.onclick = async () => {
    if (login?.login_id) await command("cancel_login", login);
    closeLogin();
  };
}
$("login-finish").onclick = async () => {
  if (!login) return;
  loginError("");
  let result = await command("finish_login", login);
  if (result.needs_name) result = (await askName()) || { ok: false };
  if (result.ok) { closeLogin(); afterSignIn(result.account_id); }
  else if (result.error) loginError(`${result.error} Finish signing in first, then press Done.`);
};

// ---- settings --------------------------------------------------------------------

function renderSettings() {
  const settings = state.settings || {};
  // "Your games" are the ones on the games list (Settings, Twitch); campaigns you Add always may use any channel.
$("notify-batch").onchange = async () => {
  const result = await command("update_settings", { notify_batch_seconds: Number($("notify-batch").value) });
  if (result.ok) toast("Saved", "Notifications");
};
document.querySelectorAll("[data-setting]").forEach((input) => { input.checked = !!settings[input.dataset.setting]; });
  $("quiet-more").classList.toggle("hidden", !settings.quiet_hours);
  for (const key of ["quiet_from", "quiet_until", "quiet_emergency"]) {
    const input = $(key.replace("_", "-"));
    if (document.activeElement !== input) input.value = settings[key] || "";
  }
  const offset = settings.clock_offset;  // the container's, in minutes; the browser counts the other way around
  $("quiet-clock").textContent = offset !== undefined && offset !== -new Date().getTimezoneOffset()
    ? `It's ${new Date(Date.now() + offset * 60000).toISOString().slice(11, 16)} in the container. Set TZ on it to your time zone.` : "";
  if (document.activeElement !== $("notify-batch")) $("notify-batch").value = String(settings.notify_batch_seconds ?? 60);
  const set = [settings.discord_set && "Discord", settings.pushover_set && "Pushover"].filter(Boolean);
  // Saved keys show as their first three characters, e.g. "uQi***".
  $("discord-webhook").placeholder = settings.discord_hint ? `Saved: …/webhooks/${settings.discord_hint}` : "https://discord.com/api/webhooks/...";
  $("pushover-user").placeholder = settings.pushover_user_hint ? `Saved: ${settings.pushover_user_hint}` : "Your user key from pushover.net";
  $("pushover-token").placeholder = settings.pushover_token_hint ? `Saved: ${settings.pushover_token_hint}` : "Create an application on pushover.net";
  renderViewerSetting();
  renderNotifyTable(settings);
  renderAutoAdd(settings);
  renderKickGoal(settings);
  renderOwnPick();
  renderGoal(settings);
  $("notify-state").textContent = set.length ? `Saved: ${set.join(" and ")}. Enter a new key to replace one.` : "Nothing set yet";
  if (document.activeElement !== $("farm-channel")) {
    $("farm-channel").value = (settings.farm_channel || "").replace(/^https?:\/\/(www\.)?kick\.com\//, "");
  }
  $("quality").value = settings.stream_quality || "160";
  if (document.activeElement !== $("auto-backup")) $("auto-backup").value = settings.auto_backup || "off";
}
document.querySelectorAll("[data-setting]").forEach((input) =>
  input.addEventListener("change", () => command("update_settings", { [input.dataset.setting]: input.checked })));
for (const key of ["quiet_from", "quiet_until", "quiet_emergency"]) {
  const input = $(key.replace("_", "-"));
  input.addEventListener("change", () => {
    if (input.value && input.value !== state.settings?.[key]) command("update_settings", { [key]: input.value });
  });
}
$("quality").onchange = () => command("update_settings", { stream_quality: $("quality").value });
$("farm-channel").onchange = () => command("update_settings", { farm_channel: $("farm-channel").value.trim() });
$("delete-finished").onclick = () => command("delete_finished");

// ---- live events -------------------------------------------------------------------


// ---- Points (Twitch channel points) ------------------------------------------

const RANGES = [["1 day", 1], ["3 days", 3], ["7 days", 7], ["30 days", 30], ["90 days", 90], ["1 year", 365], ["All time", 0]];
const STRATEGIES = [
  ["SMART", "Smart", "Bets on the side most people pick, unless it's close: then on the side that pays out the most."],
  ["MOST_VOTED", "Most voted", "Bets on the side most people picked."],
  ["HIGH_ODDS", "High odds", "Bets on the side that pays out the most."],
  ["PERCENTAGE", "Best odds %", "Bets on the side with the best chance by odds."],
  ["SMART_MONEY", "Smart money", "Follows the side with the biggest single bet."],
  ["NUMBER_1", "Always side 1", "Always bets on the first side."],
  ["NUMBER_2", "Always side 2", "Always bets on the second side."],
];
const MARKER_COLORS = { streak: "#45c1ff", prediction: "#ffe045", win: "#36b535", lose: "#ff4545" };
let pointsChannels = [];
const openPoints = new Set();  // channels opened on the Points page, to show their rewards
const pointsRewards = {};  // "account|channel" -> twitch_rewards answer (or {loading} / {error})
let pointsTab = "channels";

for (const id of ["pt-range", "ph-range"]) {
  $(id).replaceChildren(...RANGES.map(([label, days]) => h("option", { value: days }, label)));
  $(id).value = "30";
}
const BET_FILTERS = [["NONE", "Always"], ["TOTAL_USERS", "Voters in total"], ["TOTAL_POINTS", "Points in total"],
  ["DECISION_USERS", "Voters on my side"], ["DECISION_POINTS", "Points on my side"], ["PERCENTAGE_USERS", "Share of voters on my side (%)"],
  ["ODDS", "Payout of my side (x)"], ["ODDS_PERCENTAGE", "Chance by odds (%)"], ["TOP_POINTS", "Top bet on my side"]];
$("bet-filter").replaceChildren(...BET_FILTERS.map(([value, label]) => h("option", { value }, label)));
$("bet-strategy").replaceChildren(...STRATEGIES.map(([value, label]) => h("option", { value }, label)));

const fmt = (n) => Number(n || 0).toLocaleString();
function shortNum(n) {
  if (n >= 1e6) return `${(n / 1e6).toLocaleString(undefined, { maximumFractionDigits: 2 })}M`;
  if (n >= 1e4) return `${(n / 1e3).toLocaleString(undefined, { maximumFractionDigits: 1 })}k`;
  return fmt(n);
}
const signed = (n) => `${n >= 0 ? "+" : ""}${fmt(n)}`;

function showPointsTab(tab) {
  if (!document.querySelector(`#points-tabs [data-ptab="${tab}"]`)) tab = "channels";
  pointsTab = tab;
  document.querySelectorAll("#points-tabs [data-ptab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.ptab === tab);
    b.setAttribute("aria-selected", b.dataset.ptab === tab ? "true" : "false");
  });
  document.querySelectorAll("[data-ppanel]").forEach((p) => p.classList.toggle("hidden", p.dataset.ppanel !== tab));
  if (tab === "history") loadPointsHistory();
  if (tab === "predictions") { loadPredictions(); fillBetSettings(); }
  syncHash();
}
document.querySelectorAll("#points-tabs [data-ptab]").forEach((b) => b.addEventListener("click", () => showPointsTab(b.dataset.ptab)));

// A filled line with coloured markers, as SVG; labels get enough digits to differ.
function lineChart(el, points, markers = []) {
  el.replaceChildren();
  if (!points.length) { el.append(h("p", { class: "muted empty" }, "No points yet")); return; }
  const W = el.clientWidth || 800, H = el.clientHeight || 160, L = 64, B = 22, T = 8, R = 8;
  const pw = W - L - R, ph = H - T - B;
  const minX = points[0][0];
  let maxX = points[points.length - 1][0];
  let minY = Math.min(...points.map((p) => p[1])), maxY = Math.max(...points.map((p) => p[1]));
  if (maxX === minX) maxX = minX + 1;
  if (maxY - minY < 1) { maxY += 1; minY = Math.max(0, minY - 1); }
  const pad = (maxY - minY) * 0.08; minY = Math.max(0, minY - pad); maxY += pad;
  const X = (x) => L + (x - minX) / (maxX - minX) * pw, Y = (y) => T + ph - (y - minY) / (maxY - minY) * ph;
  const step = (maxY - minY) / 3;
  const label = (v) => v >= 1e6 && step >= 1e3 ? `${(v / 1e6).toFixed(step >= 1e5 ? 1 : step >= 1e4 ? 2 : 3)}M`
    : v >= 1e4 && v < 1e6 && step >= 100 ? `${(v / 1e3).toFixed(step >= 1e3 ? 0 : 1)}k` : fmt(Math.round(v));
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("width", W); svg.setAttribute("height", H);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (text) n.textContent = text;
    svg.append(n);
    return n;
  };
  for (let i = 0; i <= 3; i++) {
    const v = minY + step * i, y = Y(v);
    add("line", { x1: L, x2: W - R, y1: y, y2: y, class: "grid-line" });
    add("text", { x: 0, y: y + 4, class: "axis" }, label(v));
  }
  const time = maxX - minX <= 4 * 864e5 ? { hour: "2-digit", minute: "2-digit" } : {};
  const day = (x) => new Date(x).toLocaleString(undefined, { day: "numeric", month: "short", ...time });
  add("text", { x: X(minX), y: H - 4, class: "axis" }, day(minX));
  add("text", { x: X(maxX), y: H - 4, class: "axis", "text-anchor": "end" }, day(maxX));
  const line = points.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ");
  add("polygon", { points: `${X(minX)},${T + ph} ${line} ${X(maxX)},${T + ph}`, class: "area" });
  add("polyline", { points: line, class: "line" });
  for (const [x, kind, text] of markers) {
    if (x < minX || x > maxX) continue;
    let value = points[0][1];
    for (const p of points) { if (p[0] > x) break; value = p[1]; }
    const dot = add("circle", { cx: X(x), cy: Y(value), r: 4.5, fill: MARKER_COLORS[kind] || "#999", class: "marker" });
    const title = document.createElementNS(ns, "title");
    title.textContent = `${new Date(x).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}  ${text}`;
    dot.append(title);
  }
  el.append(svg);
}

const channelKey = (c) => new Set(pointsChannels.map((x) => x.account)).size > 1 ? `${c.channel} (${c.account})` : c.channel;

function avatarColor(name) {
  const colors = ["#7c3aed", "#be185d", "#0e7490", "#a16207", "#4d7c0f", "#c2410c", "#2563eb", "#0f766e"];
  let hash = 17;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) | 0;
  return colors[(hash & 0x7fffffff) % colors.length];
}

async function loadPoints() {
  const result = await command("points_overview", { days: Number($("pt-range").value) });
  if (!result.channels) return;
  pointsChannels = result.channels;
  $("pt-total").textContent = shortNum(result.total);
  $("pt-total").title = `${fmt(result.total)} points`;
  $("pt-total-label").textContent = `Points on ${pointsChannels.length} channel${pointsChannels.length === 1 ? "" : "s"}`;
  $("pt-today").textContent = signed(result.today);
  $("pt-streaks").textContent = fmt(result.streaks_month);
  $("pt-accounts").textContent = new Set(pointsChannels.map((c) => c.account).filter(Boolean)).size;
  lineChart($("pt-chart"), result.chart || []);
  fillFilter("pf-account", "All accounts", pointsChannels.map((c) => c.account));
  const before = $("ph-channel").value;
  fillHistoryChannels();
  // History opened before the channels were known (a link to #points/history): draw it now
  if (pointsTab === "history" && $("ph-channel").value !== before) loadPointsHistory();
  renderPointRows();
}

function renderPointRows() {
  const account = $("pf-account").value, search = $("pf-search").value.trim().toLowerCase();
  const shown = pointsChannels.filter((c) => (!account || c.account === account) && (!search || c.channel.includes(search)));
  $("points-empty").textContent = pointsChannels.length
    ? "No channel matches. Try another account or clear the search."
    : "No channel points yet. Import your old Twitch miner under Settings.";
  $("points-empty").classList.toggle("hidden", shown.length > 0);
  $("points-rows").replaceChildren(...shown.flatMap((c) => {
    const key = `${c.account}|${c.channel}`;
    const open = openPoints.has(key);
    const alerts = rewardAlerts(c).length;
    const row = h("tr", {
      class: `clickable${open ? " open" : ""}`, title: `Last change ${new Date(c.last_seen).toLocaleString()}. Click to see what you can buy.`,
      onclick: () => { if (open) openPoints.delete(key); else { openPoints.add(key); loadRewards(c); } renderPointRows(); },
    },
    h("td", {}, h("span", { class: "chev", "aria-hidden": "true" }, open ? "▾" : "▸"),
      h("span", { class: "avatar", style: `background:${avatarColor(c.channel)}` }, c.channel.slice(0, 1).toUpperCase()), h("b", {}, c.channel),
      alerts ? h("span", { class: "alert-count", title: `${alerts} points alert${alerts === 1 ? "" : "s"} on` }, `🔔 ${alerts}`) : null),
    h("td", { title: `${fmt(c.points)} points` }, h("b", {}, shortNum(c.points))),
    h("td", { class: c.today > 0 ? "gain" : c.today < 0 ? "loss" : "muted" }, signed(c.today)),
    h("td", { class: "wide-only muted" }, c.streak ? "Streak kept today" : ""),
    h("td", { class: "wide-only muted" }, c.account));
    return open ? [row, h("tr", { class: "rewards-row" }, h("td", { colspan: "5" }, rewardsPanel(c)))] : [row];
  }));
}

// The alerts set for a channel: reward ids.
function rewardAlerts(c) {
  return (state.settings?.twitch_reward_alerts || []).filter((a) => a.account === c.account && a.channel === c.channel).map((a) => a.reward_id);
}

async function loadRewards(c, refresh = false) {
  const key = `${c.account}|${c.channel}`;
  if (pointsRewards[key] && !pointsRewards[key].error && !refresh) return;
  pointsRewards[key] = { loading: true };
  const result = await command("twitch_rewards", { account: c.account, channel: c.channel, refresh });
  pointsRewards[key] = result.ok ? result : { error: result.error || "Couldn't load the rewards." };
  renderPointRows();
}

// What a channel sells for its points, each with a bar to its price and a bell for "tell me when I have enough".
function rewardsPanel(c) {
  const data = pointsRewards[`${c.account}|${c.channel}`] || { loading: true };
  const history = h("button", { class: "link", onclick: (e) => { e.stopPropagation(); $("ph-channel").value = channelKey(c); showPointsTab("history"); } }, "Points history");
  if (data.loading || data.error) {
    return h("div", { class: "rewards" }, h("div", { class: "rewards-head" }, h("span", { class: "muted" }, data.error || "Loading rewards…"), history));
  }
  const balance = typeof data.balance === "number" ? data.balance : c.points || 0;
  const alerts = new Set(rewardAlerts(c));
  const toggle = async (r, on) => {
    const result = await command("twitch_reward_alert", { account: c.account, channel: c.channel, reward_id: r.id, title: r.title, cost: r.cost, balance, on });
    if (!result.ok) return;
    const others = (state.settings?.twitch_reward_alerts || []).filter((a) => !(a.account === c.account && a.channel === c.channel && a.reward_id === r.id));
    state.settings = { ...(state.settings || {}), twitch_reward_alerts: on ? [...others, { account: c.account, channel: c.channel, reward_id: r.id, title: r.title, cost: r.cost }] : others };
    renderPointRows();
  };
  const rows = data.rewards.map((r) => {
    const on = alerts.has(r.id), enough = balance >= r.cost;
    const tags = [r.paused ? "paused" : "", r.sold_out ? "sold out" : "", r.sub_only ? "subs only" : ""].filter(Boolean);
    return h("div", { class: `reward${r.available ? "" : " unavailable"}`, title: r.prompt || "" },
      r.image ? h("img", { src: r.image, alt: "", loading: "lazy", style: r.color ? `background:${r.color}` : "" })
        : h("span", { class: "reward-icon", style: r.color ? `background:${r.color}` : "" }, "★"),
      h("div", { class: "reward-body" },
        h("div", {}, r.title, ...tags.map((t) => h("span", { class: "badge small-tag" }, t))),
        h("div", { class: "muted small" }, enough ? "You can buy this" : `${fmt(r.cost - balance)} to go`, on ? " · alert on" : "")),
      bar(Math.min(100, r.cost ? balance * 100 / r.cost : 100), cssVar("--twitch")),
      h("span", { class: `reward-cost${enough ? " gain" : ""}` }, fmt(r.cost)),
      h("button", { class: `bell${on ? " on" : ""}`, "aria-pressed": on ? "true" : "false",
        title: on ? "Alert on: you get a notification when you have enough points. Click to turn it off." : "Tell me when I have enough points for this",
        onclick: (e) => { e.stopPropagation(); toggle(r, !on); } }, on ? "🔔" : "🔕"));
  });
  return h("div", { class: "rewards" },
    h("div", { class: "rewards-head" },
      h("span", { class: "muted" }, !data.enabled ? "This channel has channel points switched off."
        : data.rewards.length ? "" : "This channel sells nothing for points right now."),
      history),
    ...rows);
}

async function loadPointsHistory() {
  const c = pointsChannels.find((x) => channelKey(x) === $("ph-channel").value);
  if (!c) { lineChart($("ph-chart"), []); $("ph-summary").textContent = ""; return; }
  const result = await command("points_channel", { account: c.account, channel: c.channel, days: Number($("ph-range").value) });
  const series = result.series || [];
  lineChart($("ph-chart"), series, result.events || []);
  const gained = series.length > 1 ? series[series.length - 1][1] - series[0][1] : 0;
  $("ph-summary").textContent = series.length ? `${signed(gained)} points in this period` : "Nothing in this period";
}

async function loadPredictions() {
  const result = await command("points_predictions");
  if (!result.predictions) return;
  $("bet-made").textContent = fmt(result.made); $("bet-won").textContent = fmt(result.won); $("bet-lost").textContent = fmt(result.lost);
  $("bet-region").textContent = result.region_note || "";
  $("bet-region").classList.toggle("hidden", !result.region_note);
  $("bet-empty").classList.toggle("hidden", result.predictions.length > 0);
  $("bet-rows").replaceChildren(...result.predictions.slice(0, 100).map((p) => h("tr", {},
    h("td", { style: "width:20px" }, h("span", { class: "dot", style: `background:${MARKER_COLORS[p.kind] || "#999"}` })),
    h("td", {}, h("b", {}, p.channel)), h("td", {}, p.text),
    h("td", { class: "muted wide-only" }, new Date(p.x).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })))));
}

let fillingBet = false;
function fillBetSettings() {
  const s = state.settings || {}, bet = s.twitch_bet || {};
  fillingBet = true;
  $("bet-on").checked = s.twitch_predictions !== false;
  $("bet-strategy").value = bet.strategy || "SMART";
  $("bet-percentage").value = bet.percentage ?? 5;
  $("bet-max").value = bet.max_points ?? 50000;
  $("bet-gap").value = bet.percentage_gap ?? 20;
  $("bet-delay").value = bet.delay ?? 6;
  $("bet-stealth").checked = !!bet.stealth_mode;
  $("bet-min").value = bet.minimum_points ?? 0;
  $("bet-filter").value = bet.filter_by || "NONE";
  $("bet-where").value = String(bet.filter_where || "GTE").startsWith("L") ? "LTE" : "GTE";
  $("bet-value").value = bet.filter_value ?? 0;
  fillingBet = false;
  updateBetControls();
}
function updateBetControls() {
  const strategy = STRATEGIES.find((x) => x[0] === $("bet-strategy").value) || STRATEGIES[0];
  $("bet-help").textContent = strategy[2];
  const on = $("bet-on").checked;
  $("bet-filter-box").classList.toggle("hidden", $("bet-filter").value === "NONE");
  for (const id of ["bet-strategy", "bet-percentage", "bet-max", "bet-delay", "bet-stealth", "bet-min", "bet-filter", "bet-where", "bet-value"]) $(id).disabled = !on;
  $("bet-gap").disabled = !on || strategy[0] !== "SMART";
}
async function saveBet() {
  if (fillingBet) return;
  updateBetControls();
  const whole = (id) => Math.max(0, Math.round(Number($(id).value) || 0));
  const result = await command("update_settings", {
    twitch_predictions: $("bet-on").checked,
    twitch_bet: {
      strategy: $("bet-strategy").value, percentage: whole("bet-percentage"), max_points: whole("bet-max"),
      percentage_gap: whole("bet-gap"), delay: whole("bet-delay"), stealth_mode: $("bet-stealth").checked,
      minimum_points: whole("bet-min"), filter_by: $("bet-filter").value, filter_where: $("bet-where").value,
      filter_value: Math.max(0, Number($("bet-value").value) || 0),
    },
  });
  if (result.ok === false) toast("Not saved", result.error || "");
}
for (const id of ["bet-on", "bet-strategy", "bet-percentage", "bet-max", "bet-gap", "bet-delay", "bet-stealth", "bet-min", "bet-filter", "bet-where", "bet-value"]) $(id).addEventListener("change", saveBet);

$("pt-range").addEventListener("change", loadPoints);
$("pf-account").addEventListener("change", renderPointRows);
$("pf-search").addEventListener("input", renderPointRows);
$("ph-channel").addEventListener("change", loadPointsHistory);
$("ph-search").addEventListener("input", () => {
  const before = $("ph-channel").value;
  fillHistoryChannels();
  if ($("ph-channel").value !== before) loadPointsHistory();
});

// History's channel list, narrowed by the search box (channel or account name); keeps the choice when it still fits.
function fillHistoryChannels() {
  const search = $("ph-search").value.trim().toLowerCase();
  const picked = $("ph-channel").value;
  const keys = pointsChannels.filter((c) => !search || `${c.channel} ${c.account}`.toLowerCase().includes(search)).map(channelKey);
  $("ph-channel").replaceChildren(...(keys.length ? keys.map((k) => h("option", { value: k }, k)) : [h("option", { value: "" }, "No channel matches")]));
  $("ph-channel").value = keys.includes(picked) ? picked : (keys[0] || "");
}
$("ph-range").addEventListener("change", loadPointsHistory);
$("points-refresh").onclick = () => { loadPoints(); if (pointsTab === "history") loadPointsHistory(); if (pointsTab === "predictions") loadPredictions(); };
let resizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if ($("page-points").classList.contains("hidden")) return;
    loadPoints();
    if (pointsTab === "history") loadPointsHistory();
  }, 250);
});

$("import-zip").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (file.size > 220 * 1024 * 1024) {
    $("import-status").textContent = "That zip is too big (max about 220 MB). Leave out the cookies and old log backups.";
    return;
  }
  $("import-status").textContent = `Uploading ${file.name}...`;
  const data = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  }).catch(() => "");
  const result = await command("twitch_import", { zip_b64: data });
  $("import-status").textContent = result.ok ? "Importing... this can take a minute for a big history." : `Import failed: ${result.error || "unknown error"}`;
});

function importDone(event) {
  $("import-status").textContent = event.ok ? `${event.text}` : `Import failed: ${event.error}`;
  if (event.ok) { toast("Twitch import done", event.text); loadPoints(); loadPredictions(); loadDrops(); loadSubs(); }
}

// ---- Subscriptions ---------------------------------------------------------------

let subs = [];
let subHistory = [];
const openSubs = new Set();  // rows showing their channel's history

const subChannel = (s) => `${s.platform || "twitch"}|${s.account}|${s.channel}`.toLowerCase();

// Every gift, Prime and paid sub this account had for the channel, newest first.
function subHistoryRow(s) {
  const day = (at) => new Date(at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const rows = subHistory.filter((e) => subChannel(e) === subChannel(s));
  return h("tr", { class: "sub-history" }, h("td", { colspan: "8" }, ...rows.map((e) => {
    const what = e.kind === "gift" ? `Gift from ${e.gifter || "Anonymous"}`
      : e.kind === "ended" ? "Earlier sub" : e.kind === "prime" ? (e.renewal ? "Prime sub renewed" : "Prime sub") : e.renewal ? "Your sub renewed" : "Bought by you";
    return h("div", {}, h("span", {}, e.at ? day(e.at) : "Unknown date"), h("span", {}, e.tier ? `${what}, ${e.tier}` : what),
      h("span", { class: "muted" }, e.ends_at ? `until ${day(e.ends_at)}` : ""));
  })));
}
async function loadSubs() {
  const result = await command("subscriptions");
  if (!result.subscriptions) return;
  subs = result.subscriptions;
  subHistory = result.history || [];
  const now = Date.now(), gifts = subs.filter((s) => (s.kind || "gift") === "gift");
  const monthStart = new Date(new Date().getFullYear(), new Date().getMonth(), 1).getTime();
  const daysLeft = (s) => (new Date(s.ends_at).getTime() - now) / 864e5;
  $("ss-active").textContent = gifts.filter((s) => s.active).length;
  $("ss-month").textContent = gifts.filter((s) => s.received_at && new Date(s.received_at).getTime() >= monthStart).length;
  $("ss-total").textContent = gifts.length;
  $("ss-ending").textContent = gifts.filter((s) => s.active && daysLeft(s) < 7).length;
  fillFilter("sf-account", "All accounts", subs.map((s) => s.account));
  renderSubRows();
}

function renderSubRows() {
  const platform = $("sf-platform").value, account = $("sf-account").value, search = $("sf-search").value.trim().toLowerCase();
  const now = Date.now(), gifters = {};
  for (const e of subHistory) gifters[subChannel(e)] = `${gifters[subChannel(e)] || ""} ${e.gifter || ""}`;
  // active subs first, then the channels without one: each once, with its last sub
  const last = (s) => Date.parse(s.ends_at || s.received_at) || 0;
  const byEnd = [...subs].sort((a, b) => last(a) - last(b));
  const active = byEnd.filter((s) => s.active), listed = new Set(active.map(subChannel));
  const ended = byEnd.reverse().filter((s) => !s.active && !listed.has(subChannel(s)) && listed.add(subChannel(s)));
  const shown = [...active, ...ended].filter((s) => (!platform || (s.platform || "twitch") === platform)
    && (!account || s.account === account) && (!search || `${s.channel} ${s.gifter} ${gifters[subChannel(s)] || ""}`.toLowerCase().includes(search)));
  $("subs-empty").textContent = !subs.length
    ? "No subs yet. Your Twitch and Kick subs show up here, gifted, Prime and your own; new gift subs get a notification. Import your old Twitch miner under Settings to bring in older gift subs from its logs."
    : "Nothing here. Try another platform or account, or clear the search.";
  $("subs-empty").classList.toggle("hidden", shown.length > 0);
  $("subs-rows").replaceChildren(...shown.flatMap((s) => {
    const left = (new Date(s.ends_at).getTime() - now) / 864e5, days = Math.floor(left);
    const ends = new Date(s.ends_at);
    const leftText = !s.ends_at ? "Ended" : !s.active ? `Ended ${ends.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`
      : days <= 0 ? (s.renews ? "Renews today" : "Ends today")
      : `${s.renews ? "renews " : ""}in ${days} day${days === 1 ? "" : "s"}`;
    const kick = s.platform === "kick";
    const open = openSubs.has(s.key);
    const toggle = () => {
      if (open) openSubs.delete(s.key); else openSubs.add(s.key);
      renderSubRows();
      document.querySelector(`#subs-rows button[data-key="${CSS.escape(s.key)}"]`)?.focus({ preventScroll: true });
    };
    const row = h("tr", { class: "sub-row", onclick: toggle },
      h("td", {}, h("span", { class: "avatar", style: `background:${avatarColor(s.channel.toLowerCase())}` }, s.channel.slice(0, 1).toUpperCase()), h("b", {}, s.channel)),
      h("td", { class: "wide-only", style: "white-space:nowrap" }, s.tier || "Sub"),
      h("td", {}, (s.kind || "gift") === "gift" ? (s.gifter || "Anonymous") : s.kind === "ended" ? "" : s.kind === "prime" ? "Prime" : "You"),
      h("td", { class: "wide-only muted", title: s.received_at ? new Date(s.received_at).toLocaleString() : "Unknown" },
        s.received_at ? new Date(s.received_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: new Date(s.received_at).getFullYear() === new Date().getFullYear() ? undefined : "numeric" }) : ""),
      h("td", { title: s.ends_at ? `Ends ${ends.toLocaleString()}` : "" },
        s.active ? h("span", { class: "left-bar" }, h("i", { style: `width:${Math.max(3, Math.min(100, left / 30 * 100))}%;background:var(--${kick ? "kick" : "twitch"})` })) : null,
        h("span", { class: s.active && left < 7 ? "soon" : "muted" }, leftText)),
      h("td", { class: "wide-only" }, h("span", { class: `rarity platform-${kick ? "kick" : "twitch"}` }, kick ? "Kick" : "Twitch")),
      h("td", { class: "wide-only muted" }, s.account),
      h("td", { class: "sub-open" }, h("button", { class: "sub-toggle", "data-key": s.key, "aria-expanded": open ? "true" : "false", "aria-label": `History of ${s.channel}` })));
    return open ? [row, subHistoryRow(s)] : [row];
  }));
}
["sf-platform", "sf-account"].forEach((id) => $(id).addEventListener("change", renderSubRows));
$("sf-search").addEventListener("input", renderSubRows);
$("subs-refresh").onclick = loadSubs;
showPointsTab("channels");

// After an update of the container an open page (or installed app, which stays in memory) is still the old
// one: reload it, once no window is open and nothing is being typed.
let outdated = false;
let buildChecked = Date.now();
function reloadWhenIdle() {
  const busy = document.querySelector(".modal-back:not(.hidden)")
    || document.activeElement?.matches?.("input:not([type=checkbox]):not([type=radio]), textarea, select");
  if (outdated && !busy) location.reload();
}
async function checkBuild(now) {
  if (outdated) { reloadWhenIdle(); return; }
  if (!info.build || (!now && Date.now() - buildChecked < 30000)) return;
  buildChecked = Date.now();
  try {
    const found = await (await fetch("api/info", { cache: "no-store" })).json();
    outdated = !!found.build && found.build !== info.build;
    reloadWhenIdle();
  } catch { /* offline or restarting: checked again later */ }
}
document.addEventListener("visibilitychange", () => (document.hidden ? reloadWhenIdle() : checkBuild()));
window.addEventListener("pageshow", (event) => { if (event.persisted) checkBuild(); });
window.addEventListener("focus", () => checkBuild());
setInterval(() => { if (!document.hidden) checkBuild(); }, 15000);

function connect() {
  const source = new EventSource("api/events");
  source.onopen = () => { $("conn").textContent = "Connected"; $("conn").className = "conn ok"; checkBuild(true); };
  source.onerror = () => { $("conn").textContent = "Reconnecting…"; $("conn").className = "conn bad"; };
  source.onmessage = (message) => {
    let event;
    try { event = JSON.parse(message.data); } catch { return; }
    switch (event.type) {
      case "state": applyState(event.state); break;
      case "log": addLog(event.log); break;
      case "log_history": showLogHistory(event.logs || []); break;
      case "notify": if (state.settings?.notifications !== false) toast(event.title, event.message, event.mention, event.critical); break;
      case "reward_history": rewardHistory = event.history || []; renderHistory(); renderToday(); break;
      case "drop_history": dropHistory = event.history || []; renderDrops(); renderToday(); renderOverview(); renderClaimedList(); break;
      case "twitch_drops": loadTwitchDrops(); break;
      case "drop_import": dropImports = [...dropImports.filter((i) => i.login !== event.import.login), event.import]; renderDropImport(); break;
      case "points": pointsTodaySoon(); if (!$("page-points").classList.contains("hidden")) loadPoints(); break;
      case "subscriptions": if (!$("page-subs").classList.contains("hidden")) loadSubs(); break;
      case "following": if (currentPage === "following") loadFollowing(event.site); break;
      case "following_job": followingJob(event.job); break;
      case "twitch_import": importDone(event); break;
      case "twitch_login": twitchLoginDone(event); break;
      case "login_check": loginCheckStep(event); break;
      case "drops_campaign":
        // The shown list stays until the new one is complete (refreshDrops replaces it).
        kickStatus(`Loading Kick drops… ${event.loaded} of ${event.total}`);
        break;
      case "drops_error": toast("Could not load drops", event.message); break;
    }
  };
}

window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyState({}));
connect();

// ---- notifications (Discord, Pushover) and the session viewer ----------------------

$("notify-save").addEventListener("click", async () => {
  const payload = {};
  const webhook = $("discord-webhook").value.trim();
  const user = $("pushover-user").value.trim();
  const token = $("pushover-token").value.trim();
  if (webhook) payload.discord_webhook = webhook;
  if (user || token) {
    if (!user || !token) { toast("Pushover", "Enter both the user key and the application token."); return; }
    payload.pushover_user = user; payload.pushover_token = token;
  }
  if (!Object.keys(payload).length) { toast("Notifications", "Enter a Discord webhook or Pushover keys first."); return; }
  const result = await command("update_settings", payload);
  if (result?.ok) {
    for (const id of ["discord-webhook", "pushover-user", "pushover-token"]) $(id).value = "";
    toast("Notifications", "Saved. Use Send test to check it.");
  }
});
$("notify-test").addEventListener("click", async () => {
  const result = await command("test_notification", {});
  if (result?.ok) toast("Notifications", result.message || "Sent");
});
$("notify-clear").addEventListener("click", async () => {
  if (!confirm("Remove the Discord webhook and Pushover keys?")) return;
  const result = await command("update_settings", { discord_webhook: "", pushover_user: "", pushover_token: "" });
  if (result?.ok) toast("Notifications", "Cleared");
});
$("view-session").addEventListener("click", async () => {
  if (!info.vnc) { toast("View session", "The browser viewer is turned off (KDM_VNC=0)."); return; }
  const viewer = window.open(vncUrl(), "_blank");
  const result = await command("view_session", { show: true });
  if (result?.message) toast("View session", result.message);
  if (!viewer) toast("View session", "Allow pop-ups for this page to open the viewer.");
});
$("hide-session").addEventListener("click", () => command("view_session", { show: false }));

function renderViewerSetting() {
  const visible = state.settings?.show_in_viewer !== false;
  $("hide-session").classList.toggle("hidden", visible);
}

// ---- what's new ---------------------------------------------------------------------
// Shown once after each update (per browser); the newest version and all you haven't seen yet open, older ones folded.

// Is this note newer than the version seen last? After a test build, that version's own notes count as new too.
function unseenNote(version, seen) {
  const parts = (v) => {
    const m = /^(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?/.exec(v || "");
    return m && [Number(m[1]), Number(m[2]), Number(m[3]), m[4] ? Number(m[4]) : Infinity];
  };
  const a = parts(version), b = parts(seen);
  if (!a || !b) return false;
  const i = a.findIndex((n, k) => n !== b[k]);
  return i >= 0 && a[i] > b[i];
}

function markdownBlock(text) {
  const box = h("div", { class: "notes" });
  let list = null;
  const inline = (line) => {
    const span = h("span");
    for (const part of line.split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
      if (/^\*\*.+\*\*$/.test(part)) span.append(h("b", {}, part.slice(2, -2)));
      else if (/^`.+`$/.test(part)) span.append(h("code", {}, part.slice(1, -1)));
      else if (part) span.append(part);
    }
    return span;
  };
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trimEnd();
    if (/^#{1,3} /.test(line)) { list = null; box.append(h("h4", {}, line.replace(/^#+ /, ""))); }
    else if (/^\s*- /.test(line)) { if (!list) { list = h("ul"); box.append(list); } list.append(h("li", {}, inline(line.replace(/^\s*- /, "")))); }
    else if (line.trim()) { list = null; box.append(h("p", {}, inline(line))); }
  }
  return box;
}

async function showWhatsNew(force = false) {
  // a test build (3.0.0-beta.N) shows its changes every time the beta number goes up
  const full = String(info.version || "");
  const current = full.includes("-beta.") ? full : full.split("-")[0];
  if (!force && (!current || current === "dev" || localStorage.getItem("kdm-whats-new") === current)) return;
  const seen = localStorage.getItem("kdm-whats-new") || "";
  let notes = [];
  try { notes = (await (await fetch("api/release-notes")).json()).notes || []; } catch { return; }
  if (!notes.length) return;
  $("whats-new-body").replaceChildren(...notes.map((note, i) => h("details", { open: i === 0 || unseenNote(note.version, seen) ? "" : null },
    h("summary", {}, `Version ${note.version}${note.version === current ? " (this version)" : ""}`),
    markdownBlock(note.text))));
  $("whats-new").classList.remove("hidden");
  localStorage.setItem("kdm-whats-new", current);
  // shown by itself after an update: closes after 60 seconds unless you start reading it
  if (!force) whatsNewCountdown(60);
}
function whatsNewCountdown(seconds) {
  clearInterval(whatsNewCountdown.timer);
  const button = $("whats-new-close");
  const tick = () => {
    if (seconds <= 0) return closeWhatsNew();
    button.textContent = `Got it (${seconds--})`;
  };
  tick();
  whatsNewCountdown.timer = setInterval(tick, 1000);
}
function stopWhatsNewCountdown() {
  clearInterval(whatsNewCountdown.timer);
  $("whats-new-close").textContent = "Got it";
}
function closeWhatsNew() {
  stopWhatsNewCountdown();
  $("whats-new").classList.add("hidden");
}
$("whats-new-close").addEventListener("click", closeWhatsNew);
$("whats-new").addEventListener("click", (e) => { if (e.target.id === "whats-new") closeWhatsNew(); });
// reading (a click, scroll or key in the list) keeps it open
for (const type of ["pointerdown", "wheel", "keydown", "touchstart"]) {
  $("whats-new-body").addEventListener(type, stopWhatsNewCountdown, { passive: true });
}
$("nav-version").title = "What's new";
$("nav-version").addEventListener("click", (e) => { e.stopPropagation(); showWhatsNew(true); });

// ---- notifications: what goes where -------------------------------------------------

function renderNotifyTable(settings) {
  const names = settings.notify_event_names || {};
  const routes = settings.notify_events || {};
  const channels = [["app", "In app"], ["pwa", "Browser or app"], ["discord", "Discord"], ["pushover", "Pushover"]];
  const configured = { app: true, pwa: (pushState?.devices || []).length > 0, discord: !!settings.discord_set, pushover: !!settings.pushover_set };
  const head = h("tr", {}, h("th", {}, "Event"), ...channels.map(([key, label]) =>
    h("th", { title: configured[key] ? "" : "Not set up yet" }, label, configured[key] ? "" : " (not set)")));
  const rows = Object.entries(names).map(([event, label]) => h("tr", {}, h("td", {}, label),
    ...channels.map(([channel]) => h("td", {}, h("input", {
      type: "checkbox", "aria-label": `${label}: ${channel}`, checked: routes[event]?.[channel] !== false,
      onchange: (e) => command("update_settings", { notify_events: { [event]: { [channel]: e.target.checked } } }),
    })))));
  $("notify-table").replaceChildren(h("thead", {}, head), h("tbody", {}, rows));
}

// ---- the installed app (PWA): push notifications to this device ----------------------

var pushState = { available: false, devices: [], public_key: "" };  // var: the Settings table may draw before this line runs

async function loadPush() {
  const result = await command("push_info");
  if (result.ok) pushState = { ...pushState, ...result };
  renderPush();
  renderNotifyTable(state.settings || {});
}

function pushKey(text) {
  const padded = (text + "=".repeat((4 - text.length % 4) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
}

// Which device and browser this is, for the device list and the help with allowing notifications.
function thisBrowser(ua = navigator.userAgent, nav = navigator) {
  const ipad = /iPad/.test(ua) || (/Macintosh/.test(ua) && nav.maxTouchPoints > 1);  // an iPad calls itself a Mac
  const os = /iPhone/.test(ua) ? "iPhone" : ipad ? "iPad" : /Android/.test(ua) ? "Android"
    : /Windows/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "Mac" : /Linux|CrOS/.test(ua) ? "Linux" : "";
  const name = /SamsungBrowser\//.test(ua) ? "Samsung Internet" : /OPR\//.test(ua) ? "Opera" : /Edg(A|iOS)?\//.test(ua) ? "Edge"
    : /Firefox\/|FxiOS\//.test(ua) ? "Firefox" : nav.brave ? "Brave" : /Chrome\/|CriOS\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
  return { os, name, ios: os === "iPhone" || os === "iPad", installed: matchMedia("(display-mode: standalone)").matches || !!nav.standalone };
}

// A name for this device in the list: "iPhone · app", "Windows · Edge" and so on.
function deviceName() {
  const { os, name, installed } = thisBrowser();
  return [os || "Device", installed ? "app" : name].filter(Boolean).join(" · ");
}

// Where to click to allow notifications, per browser: { title, steps, picture }. The picture's marks carry the step numbers.
function notificationHelp(b, asking) {
  const browser = b.name || "your browser", back = "Come back here and press Turn on";
  if (b.ios && !b.installed) {
    return { title: `On ${b.os} this works from the Home Screen`, picture: { bar: "share", row: "Add to Home Screen", control: "plus" },
      steps: ["Tap the Share button (it can be under ⋯)", "Tap Add to Home Screen", "Open StreamDrop Miner from there and turn it on here"] };
  }
  if (asking) {
    return { title: `${b.name || "Your browser"} is asking now`, picture: { bar: "", row: "Show notifications?", control: "allow" },
      steps: ["Press Allow in the question", ...(b.ios || b.os === "Android" || b.name === "Safari" ? [] : ["No question? Click the bell in the address bar"])] };
  }
  const blocked = (steps, picture) => ({ title: `Notifications are blocked ${b.installed ? "for this app" : `in ${browser}`}`, steps: [...steps, back], picture });
  if (b.ios) return blocked([`Open the ${b.os}'s Settings and tap Notifications`, "Tap StreamDrop Miner and allow notifications"], { head: "Settings › Notifications", row: "Allow Notifications", control: "toggle" });
  if (b.os === "Android" && b.installed) return blocked(["Hold the app's icon on your Home Screen and tap App info", "Tap Notifications and switch them on"], { head: "App info", row: "Notifications", control: "toggle" });
  if (b.name === "Samsung Internet") return blocked(["Open the menu at the bottom and tap Settings", "Find Notifications and allow this site"], { head: "Settings › Notifications", row: location.host, control: "toggle" });
  if (b.os === "Android") return blocked(["Tap the icon left of the address", "Tap Permissions, then switch Notifications on"], { bar: b.name === "Firefox" ? "lock" : "tune", row: "Notifications", control: "toggle" });
  if (b.name === "Safari") return blocked(["In the menu bar, open Safari › Settings › Websites", "Choose Notifications and set this site to Allow"], { head: "Settings › Websites", row: location.host, control: "select" });
  if (b.name === "Firefox") return blocked(["Click the crossed-out icon left of the address", "Click the × next to Blocked"], { bar: "blocked", row: "Notifications: Blocked", control: "x" });
  if (b.installed) return blocked(["Open the ⋯ menu at the top of this window and choose the app or site info", "Switch Notifications on"], { bar: "menu", row: "Notifications", control: "toggle" });
  if (b.name === "Edge") return blocked(["Click the lock left of the address and open Permissions for this site", "Set Notifications to Allow"], { bar: "lock", row: "Notifications", control: "select" });
  return blocked(["Click the icon left of the address", "Switch Notifications on"], { bar: "tune", row: "Notifications", control: "toggle" });
}

const HELP_ICONS = {
  tune: '<path d="M4 8h9M19 8h1M4 16h1M11 16h9"/><circle cx="16" cy="8" r="3"/><circle cx="8" cy="16" r="3"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  blocked: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4M3 3l18 18"/>',
  menu: '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>',
  share: '<path d="M12 3v12M8 7l4-4 4 4M7 11H5v10h14V11h-2"/>',
  plus: '<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M12 8v8M8 12h8"/>',
  toggle: '<rect x="1" y="6" width="22" height="12" rx="6"/><circle cx="17" cy="12" r="3.5"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
};
function helpIcon(name) {
  const icon = h("span", { class: "nh-icon" });
  icon.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${HELP_ICONS[name]}</svg>`;
  return icon;
}
// The browser drawn small, with the spots to click marked; the steps beside it say the same.
function notificationHelpBox(help) {
  const { bar, head, row, control } = help.picture;
  let n = 0;
  const number = () => h("span", { class: "nh-n" }, String(++n));
  const mark = (content) => h("span", { class: "nh-hit" }, content);
  const address = h("span", { class: "nh-address" }, location.host);
  const spot = bar ? [number(), mark(helpIcon(bar))] : [];
  if (head) n = 1;  // step 1 is getting to this screen
  const top = head ? h("div", { class: "nh-bar" }, h("b", {}, head))
    : h("div", { class: "nh-bar" }, ...(bar === "menu" || bar === "share" ? [address, ...spot] : [...spot, address]));
  const end = control === "allow" ? h("b", {}, "Allow") : control === "select" ? h("b", {}, "Allow ▾") : helpIcon(control);
  return h("div", { class: "nh" }, h("b", {}, help.title), h("div", { class: "nh-cols" },
    h("div", { class: "nh-pic", "aria-hidden": "true" }, top, h("div", { class: "nh-row" }, h("span", {}, row), number(), mark(end))),
    h("ol", {}, ...help.steps.map((step) => h("li", {}, step)))));
}

// Where the browser's own button is, as far as a page can know: { side, x }. Null when an arrow can't point at it.
function helpArrow(b, help, asking) {
  const phone = b.ios || b.os === "Android";
  if (asking) return phone || b.name === "Safari" ? null : innerWidth > 820 ? { side: "left" } : null;
  if (help.picture.bar === "share") return b.os === "iPhone" && b.name === "Safari" ? { side: "down", x: "50%" } : { side: "up", x: "calc(100% - 60px)" };
  if (help.picture.bar === "menu") return { side: "up", x: "calc(100% - 170px)" };
  if (!help.picture.bar) return null;
  return { side: "up", x: phone ? "52px" : b.name === "Firefox" ? "17%" : "128px" };
}

// Darkens the page and points at the spot to click in the browser.
let closeHelp = () => {};
function showNotificationHelp(b, asking = false) {
  closeHelp();
  const help = notificationHelp(b, asking);
  const arrow = helpArrow(b, help, asking);
  const before = document.activeElement;
  const close = h("button", { onclick: () => closeHelp() }, "Close");
  const look = arrow && HELP_ICONS[help.picture.bar] ? h("p", { class: "nh-look" }, "Look for", helpIcon(help.picture.bar)) : null;
  const text = arrow ? h("div", { class: "nh-text" }, h("h2", { id: "nh-title" }, help.title), look, h("ol", {}, ...help.steps.map((step) => h("li", {}, step))), close)
    : asking ? h("div", { class: "nh-text" }, h("h2", { id: "nh-title" }, help.title), h("p", {}, help.steps[0]), close)
    : h("div", { class: "nh-card" }, notificationHelpBox(help), close);
  const over = h("div", { class: `nh-over ${arrow ? `nh-${arrow.side}` : asking ? "nh-low" : "nh-center"}`, role: "dialog", "aria-modal": "true", "aria-label": help.title,
    onclick: (e) => { if (e.target === over) closeHelp(); } });
  if (arrow) {
    const pointer = h("span", { class: "nh-arrow" });
    pointer.innerHTML = '<svg viewBox="0 0 24 48" aria-hidden="true"><path d="M12 46V3M3 13l9-10 9 10"/></svg>';
    if (arrow.x) over.style.setProperty("--x", arrow.x);
    over.append(pointer);
  }
  over.append(text);
  const onKey = (e) => { if (e.key === "Escape") closeHelp(); };
  document.addEventListener("keydown", onKey);
  closeHelp = () => { over.remove(); document.removeEventListener("keydown", onKey); closeHelp = () => {}; before?.focus?.(); };
  document.body.append(over);
  close.focus();
}

async function thisSubscription() {
  if (!window.isSecureContext || !("serviceWorker" in navigator) || !("PushManager" in window)) return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return reg ? reg.pushManager.getSubscription() : null;
}

async function renderPush() {
  const say = (text, ...buttons) => { $("push-text").textContent = text; $("push-this").replaceChildren(...buttons); };
  const browser = thisBrowser();
  const show = (label) => h("button", { class: "primary", onclick: () => showNotificationHelp(browser) }, label);
  if (!window.isSecureContext) {
    say("Browsers only allow notifications over HTTPS. Open this page through a reverse proxy with HTTPS to turn them on.");
  } else if (!pushState.available) {
    say("This container can't send push notifications");
  } else if (!("PushManager" in window) || !("serviceWorker" in navigator) || !("Notification" in window)) {
    if (browser.ios && !browser.installed) say(`On ${browser.os} this works from the Home Screen`, show("Show me how"));
    else say("This browser can't get push notifications.");
  } else {
    const sub = await thisSubscription();
    const known = sub && pushState.devices.some((d) => d.endpoint === sub.endpoint);
    if (Notification.permission === "denied") {
      say("Blocked on this device", show("Show me where"), h("button", { onclick: () => location.reload() }, "Check again"));
    } else if (known) {
      say("On for this device",
        h("button", { onclick: async () => { const r = await command("push_test", { endpoint: sub.endpoint }); if (r.ok) toast("Test sent", `Nothing to see? Check that ${browser.os || "this device"} itself allows notifications${browser.installed || !browser.name ? "" : ` from ${browser.name}`}.`); } }, "Send test"),
        h("button", { onclick: async () => { await command("push_unsubscribe", { endpoint: sub.endpoint }); await sub.unsubscribe().catch(() => {}); loadPush(); } }, "Turn off"));
    } else {
      say("Off for this device", h("button", { class: "primary", onclick: turnOnPush }, "Turn on"));
    }
  }
  $("push-devices").replaceChildren(...(pushState.devices.length ? [
    h("p", { class: "muted small sub-head" }, "Devices that get them"),
    ...pushState.devices.map((d) => h("div", { class: "device-row" },
      h("span", {}, d.name, d.added ? h("span", { class: "muted small" }, ` · since ${new Date(d.added * 1000).toLocaleDateString()}`) : null),
      h("button", { class: "link danger", onclick: async () => { await command("push_unsubscribe", { endpoint: d.endpoint }); loadPush(); } }, "Remove")))] : []));
}

async function turnOnPush() {
  try {
    const browser = thisBrowser();
    if (Notification.permission === "default") showNotificationHelp(browser, true);  // points at Allow while the browser asks
    const answer = await Notification.requestPermission();
    // Closed without an answer, or asked quietly: the arrow stays. Blocked: show where to undo it.
    if (answer !== "default") closeHelp();
    if (answer === "denied") showNotificationHelp(browser);
    if (answer !== "granted") { renderPush(); return; }
    const reg = await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: pushKey(pushState.public_key) });
    const result = await command("push_subscribe", { subscription: sub.toJSON(), name: deviceName() });
    if (!result.ok) toast("Couldn't turn it on", result.error || "");
  } catch (exc) {
    closeHelp();
    toast("Couldn't turn it on", String(exc.message || exc));
  }
  loadPush();
}
loadPush();
// allowed or blocked in the browser's own settings: show it right away
navigator.permissions?.query({ name: "notifications" }).then((status) => { status.onchange = () => { closeHelp(); renderPush(); }; }).catch(() => {});

// ---- add drops automatically --------------------------------------------------------

// Each site has its own list of games to farm by themselves.
var GAME_LISTS = [["auto_add_games", "auto-game"], ["twitch_games", "twitch-game"]];
function renderAutoAdd(settings) {
  for (const [key, id] of GAME_LISTS) {
    const games = settings[key] || [];
    $(`${id}s`).replaceChildren(...games.map((game) => h("span", { class: "chip" }, game,
      h("button", { class: "chip-x", "aria-label": `Stop farming ${game}`, title: "Remove",
        onclick: () => command("update_settings", { [key]: games.filter((g) => g !== game) }) }, "×"))));
  }
  const accounts = state.accounts || [];
  const select = $("auto-account");
  if (document.activeElement !== select) {
    select.replaceChildren(h("option", { value: "" }, "First account"),
      ...accounts.map((a) => h("option", { value: a.id }, a.name || a.id)));
    select.value = settings.auto_add_account || "";
  }
}

let gameSuggestionsLoaded = false;
async function fillGameSuggestions() {
  if (gameSuggestionsLoaded) return;
  gameSuggestionsLoaded = true;
  const list = campaigns.length ? campaigns : ((await command("cached_drops")).campaigns || []);
  const games = [...new Set(list.map((c) => c.game).filter(Boolean))].sort();
  $("auto-game-list").replaceChildren(...games.map((g) => h("option", { value: g })));
}

async function addAutoGame(key, id) {
  const input = $(`${id}-input`);
  const game = input.value.trim();
  if (!game) { toast("Games to farm by themselves", "Type a game's name first, like Rust."); return; }
  const games = state.settings?.[key] || [];
  if (!games.some((g) => g.toLowerCase() === game.toLowerCase())) {
    await command("update_settings", { [key]: [...games, game] });
    toast("Games to farm by themselves", key === "twitch_games" ? `${game}: its Twitch campaigns are farmed.` : `${game}: its drops are added now and whenever new ones appear.`);
  }
  input.value = "";
}
for (const [key, id] of GAME_LISTS) {
  $(`${id}-add`).addEventListener("click", () => addAutoGame(key, id));
  $(`${id}-input`).addEventListener("keydown", (e) => { if (e.key === "Enter") addAutoGame(key, id); });
}
$("auto-account").addEventListener("change", (e) => command("update_settings", { auto_add_account: e.target.value }));

// ---- version, backups --------------------------------------------------------------

function renderVersion() {
  const version = info.version ? (String(info.version).startsWith("dev") ? info.version : `v${info.version}`) : "unknown";
  $("version-text").textContent = info.latest
    ? `This is ${version}. Version ${info.latest.version} is available: pull the :latest image to update.`
    : `This is ${version}.`;
  const banner = $("update-banner");
  if (info.latest) {
    banner.replaceChildren(h("span", {}, `Version ${info.latest.version} is available. Pull the :latest image and restart the container to update.`),
      info.latest.url ? h("a", { href: info.latest.url, target: "_blank", rel: "noopener" }, "What's in it") : null,
      h("button", { class: "link", onclick: () => { banner.classList.add("hidden"); sessionStorage.setItem("kdm-update-hidden", info.latest.version); } }, "Hide"));
    banner.classList.toggle("hidden", sessionStorage.getItem("kdm-update-hidden") === info.latest.version);
  }
}
$("whats-new-open").addEventListener("click", () => showWhatsNew(true));

$("export-data").addEventListener("click", async () => {
  const result = await command("export_data");
  if (!result.ok) return;
  const blob = new Blob([JSON.stringify(result.data, null, 2)], { type: "application/json" });
  const link = h("a", { href: URL.createObjectURL(blob), download: `kick-drop-miner-export-${new Date().toISOString().slice(0, 10)}.json` });
  document.body.append(link);
  link.click();
  link.remove();
  toast("Exported", `${result.summary}. Keep the file private: it holds your Kick sign-in.`);
});

$("import-file").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  e.target.value = "";
  if (!file) return;
  if (!confirm(`Import ${file.name}? Accounts and drops you already have here stay; new ones are added, and the file's saved Kick logins replace older ones for the same account.`)) return;
  const result = await command("import_data", { data: await file.text() });
  if (result.ok) toast("Imported", `${result.imported_accounts} account(s), ${result.imported_items} drop(s), ${result.imported_settings} setting(s).`);
});

// ---- Twitch: what matters most ----------------------------------------------------------

function renderGoal(settings) {
  const goal = settings.twitch_drops_mode || "auto";
  document.querySelectorAll("[data-goal]").forEach((b) => {
    b.classList.toggle("active", b.dataset.goal === goal);
    b.setAttribute("aria-pressed", b.dataset.goal === goal ? "true" : "false");
  });
  const favourites = settings.twitch_favourites || [];
  const points = settings.twitch_points !== false;
  const channels = points ? ["Your channels", favourites.length ? "Streaks, then favourites" : "Streaks, then the most points"] : ["Not used", "Collecting points is off"];
  const first = {
    off: channels,
    followed: points ? ["Your channels", "Or a drop you added"] : ["A drop you added", "Others only on channels you follow"],
    auto: ["Drops", "Ones you added, your games, or on a channel you follow"],
    all: ["Drops", "Every campaign, also on the top stream"],
    games: ["Drops of your games", "On any channel, and nothing else"],
  }[goal];
  [["slot1", first[0]], ["slot1-note", first[1]], ["slot2", channels[0]], ["slot2-note", channels[1]]].forEach(([id, text]) => { $(id).textContent = text; });
  $("favourites").replaceChildren(...favourites.map((name) => h("span", { class: "chip" }, name,
    h("button", { class: "chip-x", "aria-label": `Remove ${name}`, title: "Remove",
      onclick: () => command("update_settings", { twitch_favourites: favourites.filter((f) => f !== name) }) }, "×"))));
  for (const [key, , list] of TEXT_LISTS) {
    const texts = settings[key] || [];
    $(list).replaceChildren(...texts.map((text) => h("span", { class: "chip" }, text,
      h("button", { class: "chip-x", "aria-label": `Remove ${text}`, title: "Remove",
        onclick: () => command("update_settings", { [key]: texts.filter((t) => t !== text) }) }, "×"))));
  }
}
document.querySelectorAll("[data-goal]").forEach((b) => b.addEventListener("click", () =>
  command("update_settings", { twitch_drops_mode: b.dataset.goal })));

async function fillFavouriteSuggestions() {
  const result = pointsChannels.length ? { channels: pointsChannels } : await command("points_overview", { days: 7 });
  const names = [...new Set((result.channels || []).map((c) => c.channel).filter(Boolean))].sort();
  $("favourite-list").replaceChildren(...names.map((n) => h("option", { value: n })));
}
async function addFavourite() {
  const name = $("favourite-input").value.trim().replace(/^@|^(https?:\/\/)?(www\.)?twitch\.tv\//gi, "").toLowerCase();
  if (!name) return;
  if (!/^\w{1,25}$/.test(name)) { toast("Favourite channels", "That isn't a Twitch channel name."); return; }
  const favourites = state.settings?.twitch_favourites || [];
  if (!favourites.includes(name)) await command("update_settings", { twitch_favourites: [...favourites, name] });
  $("favourite-input").value = "";
}
$("favourite-add").addEventListener("click", addFavourite);
$("favourite-input").addEventListener("keydown", (e) => { if (e.key === "Enter") addFavourite(); });

// ---- an account's own settings ---------------------------------------------------------------

// The backend says what an account can set for itself (state.account_options); this page and the questions
// after a first sign-in are drawn from that list.
const siteOf = (id) => String(id).startsWith("twitch:") ? "twitch" : "kick";
const accountName = (id) => siteOf(id) === "twitch"
  ? (state.twitch_accounts || []).find((a) => a.id === id)?.name || String(id).slice(7)
  : (state.accounts || []).find((a) => a.id === id)?.name || id;

function openAccountSettings(id) {
  ownPicked[siteOf(id)] = id;
  showPage(`settings/${siteOf(id)}`);
}

function renderOwnPick() {
  const all = state.account_settings || {}, onSite = settingsTab === "kick" || settingsTab === "twitch";
  const ids = Object.keys(all).filter((id) => siteOf(id) === settingsTab);
  if (onSite && !ids.includes(ownPicked[settingsTab])) ownPicked[settingsTab] = "";
  const picked = onSite ? ownPicked[settingsTab] : "";
  // with one account that follows everything, global is all there is to choose
  const show = onSite && (ids.length > 1 || !!picked || ids.some((id) => all[id].own.length));
  $("own-pick").classList.toggle("hidden", !show);
  document.querySelectorAll("[data-panel]").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== settingsTab || !!picked));
  $("own-panel").classList.toggle("hidden", !picked);
  const rows = picked ? all[picked] : null;
  const look = JSON.stringify([settingsTab, picked, ids.map((id) => [accountName(id), all[id].own.length]), rows, state.settings?.auto_add_account]);
  if (!show || look === ownDrawn) { if (!show) ownDrawn = ""; return; }  // the same: leave it, someone may be typing
  ownDrawn = look;
  const focused = [...$("own-accounts").children].indexOf(document.activeElement);
  $("own-accounts").replaceChildren(...["", ...ids].map((id) => h("button", {
    class: id === picked ? "active" : "", "aria-pressed": String(id === picked),
    onclick: () => { ownPicked[settingsTab] = id; renderOwnPick(); } },
    id ? accountName(id) : "All accounts", id && all[id].own.length ? h("span", { class: "muted small" }, ` ${all[id].own.length} own`) : null)));
  if (focused >= 0) $("own-accounts").children[focused]?.focus();
  const name = picked ? accountName(picked) : "", site = settingsTab === "twitch" ? "Twitch" : "Kick";
  $("own-hint").textContent = !picked ? `For every ${site} account, unless it has its own setting.`
    : rows.to_set_up ? `${name} waits until you choose how it should work.`
    : rows.own.length ? `${name} has ${plural(rows.own.length, "own setting")}. The rest follows All accounts.`
    : `${name} follows All accounts. What you change here only counts for ${name}.`;
  if (!picked) { $("own-panel").replaceChildren(); return; }
  const save = (change) => command("set_account_settings", { id: picked, ...change });
  $("own-panel").replaceChildren(
    ...(rows.to_set_up ? [h("div", { class: "row-buttons" }, h("button", { class: "primary", onclick: () => openSetUp(picked) }, "Set up"))] : []),
    ...(state.account_options?.[settingsTab] || []).map((option) => {
      const own = rows.own.includes(option.key);
      return optionRow(option, rows.values[option.key], (value) => save({ values: { [option.key]: value } }),
        { own, reset: () => save({ reset: [option.key] }) });
    }),
    ...(rows.own.length ? [h("div", { class: "row-buttons own-reset" }, h("button", { onclick: () => {
      if (confirm(`Let ${name} follow All accounts again? Its own settings are removed.`)) save({ reset: "all" });
    } }, "Use global for everything"))] : []));
}

// One setting: its label, whose it is, and what you change it with. source is left out in the questions.
function optionRow(option, value, set, source = null) {
  const id = `own-${source ? "set" : "ask"}-${option.key}`;
  const from = source ? h("small", { class: "own-source" }, source.own ? "Own setting" : "Same as all accounts",
    source.own ? h("button", { class: "link", "aria-label": `${option.label}: use global`, onclick: (e) => { e.preventDefault(); source.reset(); } }, "Use global") : null) : null;
  const own = source?.own ? " own" : "";
  const label = (target) => h("div", { class: "set-label" }, target ? h("label", { for: id }, option.label) : option.label, h("small", {}, option.hint), from);
  if (option.type === "goal") {
    return h("div", { class: `own-goal${own}` }, h("div", { class: "set-label" }, h("b", {}, option.label), from),
      h("div", { class: "goals" }, ...option.choices.map((c) => h("button", { type: "button", class: `step${c.key === value ? " active" : ""}`,
        "aria-pressed": String(c.key === value), onclick: () => set(c.key) }, h("b", {}, c.label), h("span", {}, c.note)))));
  }
  if (option.type === "switch") {
    const box = h("input", { type: "checkbox", id, onchange: (e) => set(e.target.checked) });
    box.checked = !!value;
    return h("div", { class: `set-row switch${own}` }, label(true), box);
  }
  if (option.type === "channel") {
    const input = h("input", { id, placeholder: "Top live stream", onchange: (e) => set(e.target.value.trim()) });
    input.value = String(value || "").replace(/^https?:\/\/(www\.)?kick\.com\//, "");
    return h("div", { class: `set-row${own}` }, label(true), input);
  }
  const list = value || [];
  const add = () => {
    let text = input.value.trim();
    if (option.type === "channels") text = text.replace(/^@|^(https?:\/\/)?(www\.)?twitch\.tv\//gi, "").toLowerCase();
    if (!text) return;
    if (option.type === "channels" && !/^\w{1,25}$/.test(text)) { toast(option.label, "That isn't a Twitch channel name."); return; }
    input.value = "";
    if (!list.some((x) => x.toLowerCase() === text.toLowerCase())) set([...list, text]);
  };
  const input = h("input", { id, maxlength: 200, list: option.type === "games" ? "auto-game-list" : option.type === "channels" ? "favourite-list" : null,
    placeholder: { games: "Overwatch 2", channels: "Channel name", texts: "giveaway" }[option.type],
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } } });
  return h("div", { class: `own-list${own}` },
    h("div", { class: "set-row" }, label(true), h("div", { class: "set-add" }, input, h("button", { type: "button", onclick: add }, "Add"))),
    h("div", { class: "chips" }, ...list.map((text) => h("span", { class: "chip" }, text,
      h("button", { type: "button", class: "chip-x", "aria-label": `Remove ${text}`, title: "Remove", onclick: () => set(list.filter((x) => x !== text)) }, "×")))));
}

// ---- after a first sign-in: global settings, or its own? The account waits for the answer. -----------------

let setUp = null;
async function afterSignIn(id) {
  await command("state");
  if (state.account_settings?.[id]?.to_set_up) openSetUp(id); else openLoginCheck(id);
}
function openSetUp(id) {
  const site = siteOf(id);
  setUp = { id, site, step: 0, own: false, values: structuredClone(state.global_settings?.[site] || {}), gamesTouched: false };
  fillGameSuggestions();
  $("set-up").classList.remove("hidden");
  drawSetUp();
  $("set-up-title").focus();
}
const closeSetUp = () => { setUp = null; $("set-up").classList.add("hidden"); };

function globalSummary(site) {
  const v = state.global_settings?.[site] || {}, goal = (state.account_options?.[site] || []).find((o) => o.type === "goal");
  const games = (site === "twitch" ? v.twitch_games : v.auto_add_games) || [];
  return [goal?.choices.find((c) => c.key === v[goal.key])?.label, games.length ? plural(games.length, "game") : "no games",
    site === "twitch" ? `points ${v.twitch_points ? "on" : "off"}` : `cases ${v.auto_claim_rewards ? "on" : "off"}`].filter(Boolean).join(" · ");
}

function setUpValue(option, value) {
  const { site, values } = setUp, games = site === "twitch" ? "twitch_games" : "auto_add_games";
  setUp.values = { ...values, [option.key]: value };
  if (option.key === games) setUp.gamesTouched = true;
  if (option.type === "goal") {
    const globals = state.global_settings?.[site] || {}, only = value === "games";
    if (!setUp.gamesTouched) setUp.values[games] = only ? [] : [...(globals[games] || [])];
    // the extras are filled in to fit: an account that's only here for drops does nothing else
    for (const o of state.account_options[site]) if (o.type === "switch" && site === "twitch") setUp.values[o.key] = only ? false : globals[o.key];
    if (site === "kick") setUp.values.auto_claim_rewards = value === "drops" ? globals.auto_claim_rewards : true;
  }
  $("set-up-error").classList.add("hidden");
  drawSetUp();
}

function drawSetUp() {
  const { id, site, step, own, values } = setUp, name = accountName(id);
  const options = state.account_options?.[site] || [];
  $("set-up-title").textContent = step === 0 ? `How should ${name} work?` : step === 1 ? `What should ${name} do?` : "And these?";
  $("set-up-sub").textContent = step === 0 ? "It waits until you choose. You can change it later in Settings."
    : step === 1 ? "Only for this account" : "Filled in to fit your choice";
  const choice = (mine, label, note) => h("button", { type: "button", class: `step${own === mine ? " active" : ""}`, "aria-pressed": String(own === mine),
    onclick: () => { setUp.own = mine; drawSetUp(); } }, h("b", {}, label), h("span", {}, note));
  const body = $("set-up-body"), active = body.contains(document.activeElement) ? document.activeElement : null;
  const at = active ? [...body.querySelectorAll("button, input")].indexOf(active) : -1;
  body.replaceChildren(...(step === 0
    ? [h("div", { class: "goals one" }, choice(false, "Use the global settings", globalSummary(site)), choice(true, "Set it up myself", "Only for this account"))]
    : options.filter((o) => o.step === step).map((o) => optionRow(o, values[o.key], (value) => setUpValue(o, value)))));
  if (at >= 0) (active.id ? $(active.id) : body.querySelectorAll("button, input")[at])?.focus();
  $("set-up-back").textContent = step === 0 ? "Later" : "Back";
  $("set-up-next").textContent = step === 2 || !own ? "Done" : "Next";
}

$("set-up-back").onclick = () => { if (!setUp.step) { closeSetUp(); return; } setUp.step -= 1; $("set-up-error").classList.add("hidden"); drawSetUp(); };
$("set-up-next").onclick = async () => {
  const { id, site, step, own, values } = setUp;
  if (step === 1 && values.twitch_drops_mode === "games" && !values.twitch_games.length) {
    $("set-up-error").textContent = "Add a game first.";
    $("set-up-error").classList.remove("hidden");
    $("own-ask-twitch_games").focus();
    return;
  }
  if (own && step < 2) { setUp.step += 1; drawSetUp(); $("set-up-title").focus(); return; }
  // only what differs is its own; the rest keeps following the global settings
  const globals = state.global_settings?.[site] || {};
  const mine = own ? Object.fromEntries(Object.entries(values).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(globals[key]))) : {};
  $("set-up-next").disabled = true;
  const result = await command("set_account_settings", { id, values: mine, set_up: true });
  $("set-up-next").disabled = false;
  if (!result.ok) return;
  closeSetUp();
  openLoginCheck(id);
};
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && setUp) closeSetUp(); });

// ---- following ---------------------------------------------------------------------------

// Kick and Twitch side by side: what the server gave, and the ticked channels of each.
const following = { site: "kick", show: "", account: {}, data: {}, picked: { kick: new Set(), twitch: new Set() },
  open: [], opened: false };  // Kick channels to follow on kick.com yourself
const siteName = (site) => (site === "twitch" ? "Twitch" : "Kick");
const channels = (n) => `${n} channel${n === 1 ? "" : "s"}`;

function openFollowing(tab) {
  if (tab === "kick" || tab === "twitch") following.site = tab;
  $("fw-problem").classList.add("hidden");
  renderFollowing();
  loadFollowing(following.site);
  loadFollowing(following.site === "kick" ? "twitch" : "kick");  // for its count
}
async function loadFollowing(site, refresh) {
  const asked = following.account[site] || "";
  const result = await command("following", { site, account: asked, refresh: !!refresh });
  if (!result.ok || (following.account[site] || "") !== asked) return;
  following.data[site] = result;
  following.account[site] = result.account;
  const there = new Set(result.channels.map((c) => c.slug));
  if (!result.problem) for (const slug of following.picked[site]) if (!there.has(slug)) following.picked[site].delete(slug);
  renderFollowing();
}

const MONTH = 30 * 864e5;
const isQuiet = (c) => !c.live && !!c.last_live && Date.now() - new Date(c.last_live).getTime() > MONTH;
function lastLive(c) {
  if (c.last_live === null) return "Checking last stream…";
  if (!c.last_live) return "Last stream unknown";
  const days = Math.floor((Date.now() - new Date(c.last_live).getTime()) / 864e5);
  if (days < 1) return "Last live today";
  if (days < 60) return `Last live ${days} day${days === 1 ? "" : "s"} ago`;
  if (days < 730) return `Last live ${Math.floor(days / 30)} months ago`;
  return `Last live ${Math.floor(days / 365)} years ago`;
}
function shownFollowing() {
  const search = $("fw-search").value.trim().toLowerCase();
  return (following.data[following.site]?.channels || []).filter((c) =>
    (following.show !== "live" || c.live) && (following.show !== "quiet" || isQuiet(c))
    && (!search || `${c.slug} ${c.name}`.toLowerCase().includes(search)))
    .sort((a, b) => b.live - a.live || String(a.name).localeCompare(String(b.name)));
}
function renderFollowing() {
  const { site, show } = following, data = following.data[site], picked = following.picked[site], all = data?.channels || [];
  document.querySelectorAll("#fw-tabs [data-ftab]").forEach((b) => {
    const own = following.data[b.dataset.ftab];
    b.textContent = siteName(b.dataset.ftab) + (own?.account && !own.problem ? ` ${own.channels.length}` : "");
    b.classList.toggle("active", b.dataset.ftab === site);
    b.setAttribute("aria-selected", b.dataset.ftab === site ? "true" : "false");
  });
  const accounts = data?.accounts || [];
  $("fw-account").classList.toggle("hidden", accounts.length < 2);
  $("fw-account").replaceChildren(...accounts.map((a) => h("option", { value: a.id, selected: a.id === data.account }, a.name)));
  const counts = { "": all.length, live: all.filter((c) => c.live).length, quiet: all.filter(isQuiet).length };
  document.querySelectorAll("#fw-show button").forEach((b) => {
    b.textContent = { "": "All", live: "Live", quiet: "Offline over 30 days" }[b.dataset.show] + (b.dataset.show ? ` ${counts[b.dataset.show]}` : "");
    b.classList.toggle("active", b.dataset.show === show);
    b.setAttribute("aria-pressed", b.dataset.show === show ? "true" : "false");
  });
  const rows = shownFollowing();
  renderPicked(rows);
  $("fw-empty").classList.toggle("hidden", rows.length > 0);
  $("fw-empty").textContent = !data ? "Loading…" : !data.account ? `Add a ${siteName(site)} account first, under Accounts.`
    : data.problem || (all.length ? "Nothing here with this filter." : `This account doesn't follow anyone on ${siteName(site)}.`);
  $("fw-rows").replaceChildren(...rows.map((c) => h("div", { class: "fw-row" },
    h("input", { type: "checkbox", checked: picked.has(c.slug), "aria-label": `Select ${c.name}`,
      onchange: (e) => { picked[e.target.checked ? "add" : "delete"](c.slug); renderPicked(); } }),
    c.image ? h("img", { src: c.image, alt: "", loading: "lazy", onerror: (e) => { e.target.style.visibility = "hidden"; } }) : h("span", { class: "fw-letter" }, String(c.name)[0]?.toUpperCase()),
    h("div", { class: "fw-who" },
      h("a", { href: `https://${site === "twitch" ? "www.twitch.tv" : "kick.com"}/${encodeURIComponent(c.slug)}`, target: "_blank", rel: "noopener" }, c.name),
      c.live ? h("span", { class: "fw-live" }, "Live") : null,
      h("div", { class: "meta" }, [c.live ? [c.game, c.viewers != null ? `${Number(c.viewers).toLocaleString()} watching` : ""].filter(Boolean).join(", ") : lastLive(c),
        c.points != null ? `${Number(c.points).toLocaleString()} points` : "", c.favourite ? "Favourite" : ""].filter(Boolean).join(" · "))),
    h("button", { class: "link", "aria-label": `Unfollow ${c.name}`, onclick: () => unfollow([c.slug]) }, "Unfollow"))));
  renderFollowingJob();
  renderToOpen();
}
// Kick only takes a follow from its own site: a button per channel, gone once you follow it.
function renderToOpen() {
  const known = new Set((following.data.kick?.channels || []).map((c) => c.slug));
  following.open = following.open.filter((slug) => !known.has(slug));
  const show = following.site === "kick" && following.open.length > 0;
  $("fw-open").classList.toggle("hidden", !show);
  if (show) $("fw-open").replaceChildren(
    h("div", { class: "fw-job-head" }, h("b", {}, `Press Follow on Kick for ${following.open.length === 1 ? "this channel" : "these channels"}`),
      h("button", { class: "link", onclick: () => { following.open = []; renderToOpen(); } }, "Close")),
    h("div", { class: "note" }, "Kick only allows following on its own site."),
    ...following.open.map((slug) => h("div", { class: "fw-open-row" }, h("span", {}, slug),
      h("a", { class: "btn", href: `https://kick.com/${encodeURIComponent(slug)}`, target: "_blank", rel: "noopener", onclick: () => { following.opened = true; } }, "Open on Kick"))));
}
// back from Kick: see which ones you follow now
document.addEventListener("visibilitychange", () => {
  if (document.hidden || !following.opened || !following.open.length) return;
  following.opened = false;
  loadFollowing("kick", true);
});
function renderPicked(rows = shownFollowing()) {
  const picked = following.picked[following.site], ticked = rows.filter((c) => picked.has(c.slug)).length;
  $("fw-all").checked = rows.length > 0 && ticked === rows.length;
  $("fw-all").indeterminate = ticked > 0 && ticked < rows.length;
  $("fw-count").textContent = picked.size ? `${picked.size} selected` : `Select all ${rows.length}`;
  document.querySelector(".fw-picked").classList.toggle("hidden", !picked.size);
  document.querySelector(".fw-bar").classList.toggle("hidden", !rows.length && !picked.size);
  $("fw-unfollow").textContent = `Unfollow ${picked.size}`;
}
function renderFollowingJob() {
  const box = $("fw-job"), job = following.data[following.site]?.job;
  box.classList.toggle("hidden", !job);
  if (!job) return;
  const did = job.follow ? "Followed" : "Unfollowed", tried = job.done + job.failed.length;
  const failed = job.failed.length ? h("div", { class: "note warn" }, `Didn't work: ${job.failed.map((f) => `${f.channel} (${f.error})`).join(", ")}`) : null;
  box.replaceChildren(...[
    h("div", { class: "fw-job-head" }, h("b", {}, job.finished ? `${did} ${channels(job.done)}` : `${job.follow ? "Following" : "Unfollowing"} ${Math.min(tried + 1, job.total)} of ${job.total}: ${job.current}`),
      job.finished ? h("button", { class: "link", onclick: () => { following.data[job.site].job = null; renderFollowingJob(); } }, "Close")
        : h("button", { onclick: () => command("following_stop", { site: job.site }) }, "Stop")),
    job.finished ? null : bar((tried / job.total) * 100, "var(--accent)"),
    job.stopped ? h("div", { class: "note" }, `Stopped after ${job.done} of ${job.total}. ${job.stopped}`) : null, failed].filter(Boolean));
}
function followingJob(job) {
  const data = following.data[job.site];
  if (!data || data.account !== job.account) return;
  data.job = job;
  if (currentPage !== "following") return;
  if (following.site === job.site) renderFollowingJob();
  if (job.finished && job.done) loadFollowing(job.site);
}
async function changeFollowing(payload) {
  const site = following.site;
  const result = await command("following_change", { site, account: following.account[site] || "", ...payload });
  $("fw-problem").textContent = result.problem || "";
  $("fw-problem").classList.toggle("hidden", !result.problem);
  if (result.open) { following.open = [...new Set([...following.open, ...result.open])]; renderToOpen(); return true; }
  if (result.started) {
    // a quick one can already be further, or done, by the time this answer is here
    const job = following.data[site].job;
    if (!job || job.finished) following.data[site].job = result.job;
    renderFollowingJob();
    loadFollowing(site);
  }
  return !!result.started;
}
async function unfollow(slugs) {
  const site = following.site, max = following.data[site]?.max || 50, now = slugs.slice(0, max);
  const own = following.data[site].channels.filter((c) => now.includes(c.slug)), favourites = own.filter((c) => c.favourite).length;
  const what = now.length === 1 ? own[0]?.name || now[0] : channels(now.length);
  const extra = [slugs.length > max ? `That's the most per go; the other ${slugs.length - max} stay selected.` : "",
    favourites ? (now.length === 1 ? "It's one of your favourites." : `${favourites} of them ${favourites === 1 ? "is a favourite" : "are favourites"}.`) : "",
    site === "kick" ? "Following again has to be done on Kick itself." : ""].filter(Boolean).join(" ");
  if (!confirm(`Unfollow ${what} on ${siteName(site)}?${extra ? ` ${extra}` : ""}`)) return;
  if (await changeFollowing({ follow: false, channels: now })) { now.forEach((slug) => following.picked[site].delete(slug)); renderFollowing(); }
}
document.querySelectorAll("#fw-tabs [data-ftab]").forEach((b) => b.addEventListener("click", () => { openFollowing(b.dataset.ftab); syncHash(); }));
document.querySelectorAll("#fw-show button").forEach((b) => b.addEventListener("click", () => { following.show = b.dataset.show; renderFollowing(); }));
$("fw-search").addEventListener("input", renderFollowing);
$("fw-refresh").onclick = () => loadFollowing(following.site, true);
$("fw-account").onchange = (e) => {
  const site = following.site;
  following.account[site] = e.target.value;
  following.picked[site].clear();
  delete following.data[site];
  renderFollowing();
  loadFollowing(site);
};
$("fw-all").onchange = (e) => {
  for (const c of shownFollowing()) following.picked[following.site][e.target.checked ? "add" : "delete"](c.slug);
  renderFollowing();
};
$("fw-clear").onclick = () => { following.picked[following.site].clear(); renderFollowing(); };
$("fw-unfollow").onclick = () => unfollow([...following.picked[following.site]]);
$("fw-names").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("fw-add").requestSubmit(); } });
$("fw-add").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (await changeFollowing({ follow: true, text: $("fw-names").value })) $("fw-names").value = "";
});

// ---- replying to a chat mention -------------------------------------------------------

// The chat just before and after a mention, with the mention itself in between.
function chatAround(m) {
  const row = (line, own) => h("div", { class: own ? "own" : "" },
    h("time", {}, new Date(line.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })), h("b", {}, line.who), line.text);
  const before = m.before || [], after = m.after || [];
  return h("div", { class: "around" }, ...before.map((line) => row(line)), row(m, true), ...after.map((line) => row(line)),
    before.length + after.length ? null : h("div", { class: "muted" }, "No other chat kept for this one."));
}
async function toggleAround(button, id) {
  const open = button.nextElementSibling;
  if (open) open.remove();
  else {
    const result = await command("twitch_mention", { id });
    if (!result.ok || button.nextElementSibling) return;
    button.after(chatAround(result.mention));
  }
  button.textContent = open ? "Show chat" : "Hide chat";
  button.setAttribute("aria-expanded", open ? "false" : "true");
}

let replyTo = "";
async function openReply(id) {
  const result = await command("twitch_mention", { id });
  if (!result.ok) return;
  const m = result.mention;
  replyTo = id;
  $("reply-title").textContent = `${m.who} at ${m.channel}`;
  $("reply-message").textContent = m.text;
  $("reply-around").open = false;
  $("reply-around").replaceChildren($("reply-around").firstElementChild, chatAround(m));
  $("reply-text").value = "";
  $("reply-send").disabled = false;
  $("reply-ready").replaceChildren(...(result.can_send ? result.replies : []).map((text) =>
    h("button", { type: "button", class: "ready", onclick: () => { $("reply-text").value = text; $("reply-send").focus(); } }, text)));
  $("reply-send-row").classList.toggle("hidden", !result.can_send);
  $("reply-sign-in").classList.toggle("hidden", result.can_send);
  $("reply-note").className = "reply-note";
  $("reply-note").textContent = !result.can_send ? "To reply from here, sign in to Twitch once more. That lets the app type in chat."
    : m.answer ? `You answered: ${m.answer}` : "";
  $("reply-chat").href = `https://www.twitch.tv/${encodeURIComponent(m.channel)}`;
  $("reply").classList.remove("hidden");
  (result.can_send ? $("reply-ready").firstChild || $("reply-text") : $("reply-sign-in")).focus();
}
const closeReply = () => { $("reply").classList.add("hidden"); replyTo = ""; };
$("reply-close").onclick = closeReply;
$("reply").addEventListener("click", (e) => { if (e.target.id === "reply") closeReply(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && replyTo) closeReply(); });
$("reply-sign-in").onclick = () => { closeReply(); showPage("accounts"); startTwitchLogin(); };
$("reply-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = replyTo, text = $("reply-text").value.trim();
  if (!text || $("reply-send").disabled) return;
  $("reply-send").disabled = true;
  $("reply-note").className = "reply-note";
  $("reply-note").textContent = "Sending…";
  const result = await command("twitch_reply", { id, text });
  if (result.sent) toast("Reply sent", text);
  if (replyTo !== id) return;
  $("reply-send").disabled = false;
  if (result.sent) { closeReply(); return; }
  $("reply-note").className = "reply-note bad";
  $("reply-note").textContent = result.error || "That didn't work.";
});
navigator.serviceWorker?.addEventListener("message", (e) => { if (e.data?.mention) openReply(e.data.mention); });

// Settings that are a list of short texts: [setting, id of the input and button, id of the list].
var TEXT_LISTS = [["twitch_replies", "reply", "replies"], ["twitch_words", "word", "words"], ["twitch_danger_words", "danger", "danger-words"]];
async function addText(key, id) {
  const text = $(`${id}-input`).value.trim();
  if (text) await command("update_settings", { [key]: [...(state.settings?.[key] || []), text] });
  $(`${id}-input`).value = "";
}
for (const [key, id] of TEXT_LISTS) {
  $(`${id}-add`).addEventListener("click", () => addText(key, id));
  $(`${id}-input`).addEventListener("keydown", (e) => { if (e.key === "Enter") addText(key, id); });
}
$("danger-test").addEventListener("click", async () => {
  const result = await command("test_notification", { critical: true });
  if (result.ok) toast("Emergency test", result.message);
});

// ---- backup ---------------------------------------------------------------------------

const fileSize = (bytes) => bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

function renderBackups(result) {
  $("backup-folder").textContent = `Goes to ${result.folder}`;
  $("backup-warning").classList.toggle("hidden", result.on_host);
  $("backup-warning").textContent = `${result.folder} isn't mapped to a folder on the host, so backups vanish when the container is recreated. Add a volume for it, or download them.`;
  $("backup-list").replaceChildren(...result.backups.map((b) => {
    const made = new Date(b.created_at);
    const label = isNaN(made) ? b.name : made.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
    const kind = { auto: "automatic", "before-restore": "before a restore" }[b.kind] || "";
    return h("div", { class: "set-row" },
      h("div", { class: "set-label", title: b.name }, label, h("small", {}, [kind, fileSize(b.size), b.app_version && `version ${b.app_version}`].filter(Boolean).join(" · "))),
      h("div", { class: "row-buttons" },
        h("button", { class: "link danger", onclick: async () => {
          if (!confirm(`Delete the backup of ${label}?`)) return;
          const r = await command("backup_delete", { name: b.name });
          if (r.ok) renderBackups(r); else loadBackups();
        } }, "Delete"),
        h("a", { class: "button", href: `api/backups/${encodeURIComponent(b.name)}`, download: b.name }, "Download"),
        h("button", { onclick: () => restoreBackup({ name: b.name }, `the backup of ${label}`) }, "Restore")));
  }));
}

async function loadBackups() {
  const result = await command("backup_list");
  if (result.ok) renderBackups(result);
}

async function restoreBackup(payload, label) {
  if (!confirm(`Restore ${label}? It replaces all accounts, settings, queue and history here, and restarts the miner. What's here now is saved as a backup first.`)) return;
  const result = await command("backup_restore", payload);
  if (!result.ok) return;
  toast("Restoring", "The miner restarts; this page reloads by itself.");
  const before = info.vnc_token;  // new on every start
  for (let i = 0; i < 90; i++) {
    await new Promise((r) => setTimeout(r, 2000));
    try {
      const now = await (await fetch("api/info", { cache: "no-store" })).json();
      const health = await (await fetch("healthz", { cache: "no-store" })).json();
      if (now.vnc_token !== before && health.ok) { location.reload(); return; }
    } catch { /* still restarting */ }
  }
  toast("Still restarting", "Check the container's log if this takes much longer.");
}

$("backup-create").onclick = async () => {
  $("backup-create").disabled = true;
  const result = await command("backup_create");
  $("backup-create").disabled = false;
  if (result.ok) { renderBackups(result); toast("Backup made", result.name); }
};
$("auto-backup").onchange = async () => {
  const result = await command("update_settings", { auto_backup: $("auto-backup").value });
  if (result.ok) toast("Saved", "Automatic backup");
};
$("backup-file").onchange = async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (file.size > 220 * 1024 * 1024) { toast("Too big to upload", "Put the file in the backup folder instead."); return; }
  const data = await new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.onerror = () => resolve("");
    reader.readAsDataURL(file);
  });
  if (data) restoreBackup({ zip_b64: data }, file.name);
};

// Last, once everything above is defined.
route(location.hash);
routeReady = true;
// Installable on a phone's home screen (the service worker caches nothing).
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
