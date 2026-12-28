"use strict";

const MODE_LABELS = {
    idle: "未啟動", follow: "跟隨中", detour: "繞路中", rejoin: "回到 A 中", hold: "原地停留",
};
const PHONE_LABELS = { ok: "正常", unreachable: "連不到", standby: "未設定 IP", waiting: "等待中" };

const $ = (id) => document.getElementById(id);
const map = L.map("map", { zoomControl: true }).setView([25.0478, 121.517], 15);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
}).addTo(map);

const pin = (cls, text) => L.divIcon({ className: "", html: `<div class="pin ${cls}">${text}</div>`, iconSize: [18, 18] });
const markerA = L.marker([0, 0], { icon: pin("pin-a", "A"), opacity: 0 }).addTo(map);
const markerB = L.marker([0, 0], { icon: pin("pin-b", "B"), opacity: 0, zIndexOffset: 500 }).addTo(map);
const trailA = L.polyline([], { color: "#4f8fe8", weight: 3, opacity: .55 }).addTo(map);
const trailB = L.polyline([], { color: "#e0793c", weight: 3, opacity: .8 }).addTo(map);
const detourLine = L.polyline([], { color: "#e0793c", weight: 4, dashArray: "6 8" }).addTo(map);
const rejoinLine = L.polyline([], { color: "#4f8fe8", weight: 4, dashArray: "4 6" }).addTo(map);
const draftLayer = L.layerGroup().addTo(map);

let draft = [];        // waypoints being composed: {label, value}
let centred = false;
let settingsLoaded = false;

function toast(message, isError = false) {
    const el = $("toast");
    el.textContent = message;
    el.className = isError ? "error" : "";
    el.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { el.hidden = true; }, 3500);
}

async function api(path, options = {}) {
    const response = await fetch(path, { credentials: "same-origin", ...options });
    if (response.status === 401) {
        window.location.href = "/login";
        throw new Error("Unauthorized");
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
}

const postJson = (path, body) => api(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}),
});

function fmtAge(seconds) {
    if (seconds == null) return "—";
    if (seconds < 60) return `${seconds.toFixed(0)} 秒前`;
    return `${Math.floor(seconds / 60)} 分 ${Math.round(seconds % 60)} 秒前`;
}

function renderDraft() {
    const list = $("waypoints");
    list.replaceChildren();
    draftLayer.clearLayers();
    draft.forEach((wp, index) => {
        const li = document.createElement("li");
        const label = document.createElement("span");
        label.textContent = wp.label;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "ghost";
        remove.textContent = "移除";
        remove.addEventListener("click", () => { draft.splice(index, 1); renderDraft(); });
        li.append(label, remove);
        list.append(li);
        if (wp.latlng) {
            L.marker(wp.latlng, { icon: pin("pin-wp", String(index + 1)) }).addTo(draftLayer);
        }
    });
}

map.on("click", (event) => {
    const { lat, lng } = event.latlng;
    const value = `${lat.toFixed(6)},${lng.toFixed(6)}`;
    draft.push({ label: value, value, latlng: [lat, lng] });
    renderDraft();
});

$("waypoint-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("waypoint-input");
    const value = input.value.trim();
    if (!value) return;
    const match = value.match(/^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/);
    draft.push({ label: value, value, latlng: match ? [Number(match[1]), Number(match[2])] : null });
    input.value = "";
    renderDraft();
});

$("detour-clear").addEventListener("click", () => { draft = []; renderDraft(); });

$("detour-start").addEventListener("click", async () => {
    if (!draft.length) { toast("請先加入至少一個航點", true); return; }
    try {
        await postJson("/api/control/detour", {
            waypoints: draft.map((wp) => wp.value),
            preset: $("detour-preset").value,
            dwell_s: $("detour-dwell").value,
            after: $("detour-after").value,
        });
        draft = [];
        renderDraft();
        toast("正在規劃繞路…");
        refresh();
    } catch (error) { toast(error.message, true); }
});

document.querySelectorAll("[data-action]").forEach((button) => {
    button.addEventListener("click", async () => {
        try {
            await postJson(`/api/control/${button.dataset.action}`);
            refresh();
        } catch (error) { toast(error.message, true); }
    });
});

$("settings-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = {};
    for (const input of event.target.querySelectorAll("input[name]")) values[input.name] = Number(input.value);
    try {
        await postJson("/api/settings", values);
        toast("設定已儲存");
    } catch (error) { toast(error.message, true); }
});

function fillSettings(settings) {
    for (const [key, value] of Object.entries(settings)) {
        const input = document.querySelector(`#settings-form input[name="${key}"]`);
        if (input && document.activeElement !== input) input.value = value;
    }
}

function renderEvents(events) {
    const list = $("events");
    list.replaceChildren();
    for (const item of [...events].reverse()) {
        const li = document.createElement("li");
        li.className = item.level === "warning" ? "warning" : "";
        const time = document.createElement("time");
        time.textContent = new Date(item.at).toLocaleTimeString();
        li.append(time, document.createTextNode(item.message));
        list.append(li);
    }
}

function render(state) {
    const badge = $("mode-badge");
    badge.textContent = MODE_LABELS[state.mode] || state.mode;
    badge.className = `badge mode-${state.mode}`;
    $("planning").textContent = state.planning ? `規劃中（${state.planning}）…` : "";

    const source = state.source;
    if (source) {
        const stale = source.stale ? "（失聯）" : "";
        const accuracy = source.accuracy_m != null ? `，±${Math.round(source.accuracy_m)} m` : "";
        $("stat-source").textContent = `${fmtAge(source.age_s)}${accuracy}${stale}`;
        $("stat-speed").textContent = `${source.speed_mps.toFixed(1)} m/s（${(source.speed_mps * 3.6).toFixed(0)} km/h）`;
        markerA.setLatLng([source.lat, source.lng]).setOpacity(1);
    } else {
        $("stat-source").textContent = "尚未收到 A 的定位";
        $("stat-speed").textContent = "—";
    }
    $("stat-distance").textContent = state.distance_m != null ? `${state.distance_m.toFixed(0)} m` : "—";
    $("stat-phone").textContent = PHONE_LABELS[state.phone.status] || state.phone.status;
    $("stat-phone").title = state.phone.last_error || state.phone.target;
    $("stat-router").textContent = state.router === "google" ? "Google 街道路線" : "直線（未設定 Google key）";

    const errorEl = $("last-error");
    errorEl.hidden = !state.last_error;
    errorEl.textContent = state.last_error || "";

    if (state.clone) markerB.setLatLng(state.clone).setOpacity(1);
    else markerB.setOpacity(0);
    trailA.setLatLngs(state.source_trail || []);
    trailB.setLatLngs(state.clone_trail || []);
    detourLine.setLatLngs(state.detour ? state.detour.remaining_path : []);
    rejoinLine.setLatLngs(state.rejoin_path || []);

    const detour = state.detour;
    if (detour) {
        const dwell = detour.dwell_remaining_s > 0 ? `，停留中 ${detour.dwell_remaining_s.toFixed(0)} 秒` : "";
        $("detour-progress").textContent =
            `繞路進度 ${detour.progress_m.toFixed(0)} / ${detour.total_m.toFixed(0)} m，` +
            `航點 ${detour.next_index}/${detour.waypoints.length}${dwell}`;
    } else {
        $("detour-progress").textContent = "";
    }

    if (!settingsLoaded) { fillSettings(state.settings); settingsLoaded = true; }
    renderEvents(state.events || []);

    if (!centred) {
        const focus = state.clone || (source && [source.lat, source.lng]);
        if (focus) { map.setView(focus, 16); centred = true; }
    }
}

async function refresh() {
    try {
        render(await api("/api/state"));
    } catch (error) {
        if (error.message !== "Unauthorized") $("stat-phone").textContent = `連線錯誤：${error.message}`;
    }
}

refresh();
setInterval(refresh, 1000);
