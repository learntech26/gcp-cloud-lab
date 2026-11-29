const $ = id => document.getElementById(id);
let current = null;
let lastSearch = "";
const mins = v => (v == null ? "–" : `${Math.round(v)} min`);

async function search(params = "") {
  lastSearch = params;
  const rows = await App.api("/places" + params);
  $("places").innerHTML = rows.map(p => `<tr>
    <td><b>${App.esc(p.name)}</b> <span class="pill">${App.esc(p.category)}</span><br>
      <span class="muted">${App.esc(p.address || "")}${p.distanceKm != null ? " · " + p.distanceKm + " km" : ""}</span></td>
    <td>${mins(p.live.medianWaitMinutes)}</td><td>${p.live.latestPeopleInLine ?? "–"}</td>
    <td>${p.live.reportsLast2h}</td><td><button class="ghost" data-open="${p.id}">Open</button></td></tr>`).join("")
    || `<tr><td colspan="5" class="muted">No places yet. Add one below.</td></tr>`;
}

async function openPlace(id) {
  const [p, f] = await Promise.all([App.api(`/places/${id}`), App.api(`/places/${id}/forecast`)]);
  current = p;
  $("detail").hidden = false;
  $("placeName").textContent = p.name;
  const l = p.live;
  $("liveStats").innerHTML = [
    ["Median wait (2h)", mins(l.medianWaitMinutes)], ["People in line", l.latestPeopleInLine ?? "–"],
    ["Reports (2h)", l.reportsLast2h], ...(l.queueEnabled ? [["Now serving", l.nowServing], ["Waiting tickets", l.waitingTickets]] : []),
  ].map(([k, v]) => `<div><div class="stat">${App.esc(v)}</div><div class="muted">${k}</div></div>`).join("");

  const known = f.slots.filter(s => s.predictedWaitMinutes != null);
  $("forecast").innerHTML = known.length
    ? f.slots.map(s => `<span class="pill ${f.bestTime && s.hour === f.bestTime.hour ? "ok" : ""}">
        ${new Date(s.hour).toLocaleTimeString([], { hour: "numeric" })}: ${mins(s.predictedWaitMinutes)}</span>`).join(" ")
      + (f.bestTime ? `<p>Best time: <b>${new Date(f.bestTime.hour).toLocaleTimeString([], { hour: "numeric" })}</b> (${f.slots[0].source.replace("_", " ")})</p>` : "")
    : "Not enough history yet. Reports from people build the forecast.";

  let q = "";
  if (l.queueEnabled) {
    let mine = null;
    try { mine = await App.api(`/places/${id}/queue/me`); } catch (_) {}
    q = `<h3>Virtual queue</h3>` + (mine && mine.status === "waiting"
      ? `<p>Your ticket <b>${mine.number}</b> · now serving ${mine.nowServing} · ${mine.peopleAhead} ahead of you</p>`
      : `<button data-join="${id}">Take a ticket</button>`);
  }
  if (p.isOwner) {
    q += `<h3>Business controls</h3>` + (l.queueEnabled
      ? `<button data-next="${id}">Call next ticket</button>`
      : `<button data-enable="${id}">Enable virtual queue</button>`);
  }
  $("queueBox").innerHTML = q;
}

const guard = fn => async e => { e.preventDefault(); try { await fn(e); } catch (err) { App.toast(err.message, true); } };

$("search").addEventListener("submit", guard(async e => {
  const p = new URLSearchParams([...new FormData(e.target)].filter(([, v]) => v));
  await search(p.toString() ? "?" + p : "");
}));
$("nearMe").addEventListener("click", () => navigator.geolocation.getCurrentPosition(
  pos => search(`?lat=${pos.coords.latitude}&lng=${pos.coords.longitude}`).catch(err => App.toast(err.message, true)),
  () => App.toast("Location not available", true)));

$("newPlace").addEventListener("submit", guard(async e => {
  const f = Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v !== ""));
  const body = { ...f, i_am_the_business: !!f.i_am_the_business,
                 lat: f.lat ? Number(f.lat) : null, lng: f.lng ? Number(f.lng) : null };
  const p = await App.api("/places", { method: "POST", body });
  e.target.reset(); await search(lastSearch); openPlace(p.id);
}));

$("report").addEventListener("submit", guard(async e => {
  const f = new FormData(e.target), body = {};
  if (f.get("people_in_line")) body.people_in_line = Number(f.get("people_in_line"));
  if (f.get("wait_minutes")) body.wait_minutes = Number(f.get("wait_minutes"));
  await App.api(`/places/${current.id}/reports`, { method: "POST", body });
  e.target.reset(); App.toast("Thanks! Your report helps everyone."); openPlace(current.id); search(lastSearch);
}));

$("photo").addEventListener("submit", guard(async e => {
  const r = await App.api(`/places/${current.id}/photos`, { method: "POST", form: new FormData(e.target) });
  e.target.reset(); App.toast("Photo received. Reading the board...");
  const poll = async (n = 0) => {
    const s = await App.api(`/photos/${r.id}`);
    if (s.status === "done" || s.status === "failed" || n > 20) {
      App.toast(s.status === "done" ? (s.result?.notes || "Done") : (s.error || "Still processing"), s.status === "failed");
      openPlace(current.id);
    } else setTimeout(() => poll(n + 1), 2000);
  };
  poll();
}));

document.body.addEventListener("click", async e => {
  const d = e.target.dataset;
  try {
    if (d.open) return openPlace(d.open);
    if (d.join) await App.api(`/places/${d.join}/queue/join`, { method: "POST" });
    if (d.next) await App.api(`/places/${d.next}/queue/next`, { method: "POST" });
    if (d.enable) await App.api(`/places/${d.enable}/queue/enable`, { method: "POST" });
    if (d.join || d.next || d.enable) openPlace(current.id);
  } catch (err) { App.toast(err.message, true); }
});

(async () => {
  await App.init();
  try { const i = await App.api("/info"); $("env").textContent = `${i.env} · ${i.provider}`; } catch (_) {}
  search().catch(err => App.toast(err.message, true));
  setInterval(() => current && openPlace(current.id).catch(() => {}), 30000);
})();
