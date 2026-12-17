const CURRENCY = "₸";

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[c]);
const money = (v) => `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ${CURRENCY}`;
const dateTime = (v) => new Date(v).toLocaleString("ru-RU", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
const fullDate = (v) => new Date(v).toLocaleString("ru-RU", { day: "2-digit", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

class ApiError extends Error {
    constructor(message, status) { super(message); this.status = status; }
}

async function api(path, { method = "GET", body, form } = {}) {
    const opts = { method, credentials: "same-origin", headers: {} };
    if (form) opts.body = form;
    else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(path, opts); }
    catch { throw new ApiError("Нет связи с сервером", 0); }
    let data = null;
    try { data = await res.json(); } catch {  }
    if (!res.ok) {
        let msg = data && data.detail;
        if (Array.isArray(msg)) msg = msg.map((m) => m.msg).join("; ");
        throw new ApiError(msg || `Ошибка ${res.status}`, res.status);
    }
    return data;
}

function toast(message, type = "info") {
    let box = $(".toasts");
    if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.appendChild(box); }
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    box.appendChild(el);
    setTimeout(() => el.remove(), 4200);
}

function confirmDialog(text, okLabel = "Подтвердить") {
    return new Promise((resolve) => {
        const back = document.createElement("div");
        back.className = "modal-back";
        back.innerHTML = `<div class="modal" role="dialog" aria-modal="true"><h2>${esc(text)}</h2>
            <div class="modal-actions"><button class="btn" data-no>Отмена</button><button class="btn btn-danger" data-yes>${esc(okLabel)}</button></div></div>`;
        document.body.appendChild(back);
        const close = (v) => { back.remove(); resolve(v); };
        back.addEventListener("click", (e) => { if (e.target === back || e.target.dataset.no !== undefined) close(false); if (e.target.dataset.yes !== undefined) close(true); });
    });
}

function avatarHTML(id, name, hasAvatar, size = 28, v = "") {
    const style = `width:${size}px;height:${size}px;font-size:${Math.round(size * 0.42)}px`;
    const inner = hasAvatar
        ? `<img src="/api/users/${id}/avatar${v ? "?v=" + v : ""}" alt="" loading="lazy">`
        : esc((name || "?")[0].toUpperCase());
    return `<span class="avatar" style="${style}">${inner}</span>`;
}

const State = { user: null, cartCount: 0, unread: 0, avatarV: Date.now() };

async function loadSession() {
    try {
        const d = await api("/api/me");
        State.user = d.user; State.cartCount = d.cart_count; State.unread = d.unread_messages;
    } catch { State.user = null; }
    return State.user;
}

function renderHeader() {
    const u = State.user;
    const path = location.pathname;
    const link = (href, label, match) => `<a href="${href}" class="${match && path.startsWith(match) ? "active" : ""}">${label}</a>`;
    let nav = link("/catalog", "Каталог", "/catalog");
    if (u && u.role === "producer") nav += link("/producer", "Мои биты", "/producer");
    if (u && u.role === "admin") nav += link("/admin", "Админ-панель", "/admin");
    if (u && u.role !== "admin") nav += link("/purchases", "Покупки", "/purchases");
    if (u) nav += link("/messages", `Сообщения<span class="badge ${State.unread ? "" : "hidden"}" id="unread-badge">${State.unread}</span>`, "/messages");

    let right;
    if (u) {
        right = `${u.role !== "admin" ? `<a class="icon-link" href="/cart">Корзина<span class="badge ${State.cartCount ? "" : "hidden"}" id="cart-badge">${State.cartCount}</span></a>` : ""}
            <a class="user-chip" href="/profile">${avatarHTML(u.id, u.username, u.has_avatar, 28, State.avatarV)}<span class="uname">${esc(u.username)}</span></a>
            <button class="header-button" id="logout-btn" style="background:none;color:inherit;cursor:pointer">Выйти</button>`;
    } else {
        right = `<a class="icon-link" href="/login">Войти</a><a class="header-button" href="/register">Регистрация</a>`;
    }
    const header = $("#site-header");
    header.className = "header";
    header.innerHTML = `<a class="logo" href="/">BEAT<span>MARKET</span></a>
        <nav class="nav" id="main-nav">${nav}</nav>
        <div class="header-right">${right}<button class="burger" id="burger" aria-label="Меню">☰</button></div>`;
    $("#burger").onclick = () => $("#main-nav").classList.toggle("open");
    const lo = $("#logout-btn");
    if (lo) lo.onclick = async () => { await api("/api/logout", { method: "POST" }).catch(() => {}); location.href = "/"; };
}

function setBadge(id, n) {
    const el = $(id);
    if (!el) return;
    el.textContent = n; el.classList.toggle("hidden", !n);
}
const setCartCount = (n) => { State.cartCount = n; setBadge("#cart-badge", n); };
const setUnread = (n) => { State.unread = n; setBadge("#unread-badge", n); };

function renderFooter() {
    const f = $("#site-footer");
    if (!f) return;
    f.className = "footer";
    f.innerHTML = `<a class="logo" href="/">BEAT<span>MARKET</span></a><p>© 2026 BeatMarket. Демо-маркетплейс битов. Оплата — имитация.</p>`;
}

const Player = (() => {
    const audio = new Audio();
    audio.preload = "metadata";
    let bar, current = null;
    const fmt = (s) => (isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "0:00");
    const fill = (el) => el.style.setProperty("--fill", `${(el.value / el.max) * 100}%`);

    function build() {
        bar = document.createElement("div");
        bar.className = "player";
        bar.setAttribute("role", "region");
        bar.setAttribute("aria-label", "Аудиоплеер");
        bar.innerHTML = `
            <div class="player-title"><strong id="pl-title">—</strong><span id="pl-sub"></span></div>
            <div class="player-main">
                <button class="player-btn" id="pl-toggle" aria-label="Play/Pause">▶</button>
                <span class="player-time" id="pl-cur">0:00</span>
                <input type="range" id="pl-seek" min="0" max="1000" value="0" aria-label="Перемотка">
                <span class="player-time" id="pl-dur">0:00</span>
            </div>
            <div class="player-vol"><span>🔊</span><input type="range" id="pl-vol" min="0" max="100" value="80" aria-label="Громкость">
                <button class="player-close" id="pl-close" aria-label="Закрыть">✕</button></div>`;
        document.body.appendChild(bar);
        const seek = $("#pl-seek", bar), vol = $("#pl-vol", bar);
        $("#pl-toggle", bar).onclick = toggle;
        $("#pl-close", bar).onclick = () => { audio.pause(); bar.classList.remove("show"); document.body.classList.remove("has-player"); current = null; sync(); };
        seek.oninput = () => { if (audio.duration) audio.currentTime = (seek.value / 1000) * audio.duration; fill(seek); };
        vol.oninput = () => { audio.volume = vol.value / 100; localStorage.setItem("bm_vol", vol.value); fill(vol); };
        const saved = localStorage.getItem("bm_vol");
        if (saved !== null) vol.value = saved;
        audio.volume = vol.value / 100; fill(vol);
        audio.addEventListener("timeupdate", () => {
            $("#pl-cur", bar).textContent = fmt(audio.currentTime);
            if (audio.duration) { seek.value = (audio.currentTime / audio.duration) * 1000; fill(seek); }
        });
        audio.addEventListener("loadedmetadata", () => { $("#pl-dur", bar).textContent = fmt(audio.duration); });
        audio.addEventListener("play", sync);
        audio.addEventListener("pause", sync);
        audio.addEventListener("ended", () => { audio.currentTime = 0; sync(); });
        audio.addEventListener("error", () => { if (current) { toast("Не удалось воспроизвести превью", "error"); current = null; sync(); } });
    }

    function sync() {
        const playing = !audio.paused && current;
        if (bar) $("#pl-toggle", bar).textContent = playing ? "❚❚" : "▶";
        $$("[data-play]").forEach((b) => {
            const on = current && Number(b.dataset.play) === current.id && playing;
            b.classList.toggle("playing", !!on);
            b.textContent = on ? "❚❚" : "▶";
        });
    }

    function toggle() {
        if (!current) return;
        audio.paused ? audio.play().catch(() => {}) : audio.pause();
    }

    function play(beat) {
        if (!bar) build();
        if (current && current.id === beat.id) return toggle();
        current = beat;
        audio.src = `/api/beats/${beat.id}/preview`;
        $("#pl-title", bar).textContent = beat.title;
        $("#pl-sub", bar).textContent = beat.producer || "";
        $("#pl-seek", bar).value = 0; fill($("#pl-seek", bar));
        $("#pl-cur", bar).textContent = "0:00"; $("#pl-dur", bar).textContent = "0:00";
        bar.classList.add("show");
        document.body.classList.add("has-player");
        audio.play().catch(() => {});
        sync();
    }
    return { play, sync };
})();

const beatRegistry = new Map();
document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-play]");
    if (!btn) return;
    e.preventDefault(); e.stopPropagation();
    const beat = beatRegistry.get(Number(btn.dataset.play));
    if (beat) Player.play(beat);
});

function beatCard(b) {
    beatRegistry.set(b.id, b);
    return `<article class="beat-card fade-in">
        <div class="cover cover-${b.id % 4}">
            ${b.sold_exclusive ? '<span class="sold-tag">SOLD · EXCLUSIVE</span>' : ""}
            <span class="cover-number">BM / ${String(b.id).padStart(3, "0")}</span>
            <button class="play-mark" data-play="${b.id}" ${b.has_preview ? "" : "disabled"} aria-label="Слушать превью" title="${b.has_preview ? "Слушать превью" : "Превью не загружено"}">▶</button>
            <span class="cover-label">${b.bpm ? b.bpm + " BPM" : "BEATMARKET"}</span>
        </div>
        <div class="beat-info">
            <div class="beat-main">
                <a href="/beats/${b.id}"><h3>${esc(b.title)}</h3></a>
                <p><a class="producer-link" href="/users/${b.producer_id}">${esc(b.producer)}</a> · ${esc(b.genre || "Без жанра")}</p>
                ${tagsHTML(b.tags, 3)}
            </div>
            <strong>${b.starting_price != null ? `<span class="from">от</span>${money(b.starting_price)}` : "—"}</strong>
        </div>
    </article>`;
}

function tagsHTML(tags, limit = 99) {
    if (!tags || !tags.length) return "";
    return `<div class="tags">${tags.slice(0, limit).map((t) => `<a class="tag" href="/catalog?tag=${encodeURIComponent(t)}">#${esc(t)}</a>`).join("")}</div>`;
}

function skeletons(n = 8) { return Array.from({ length: n }, () => '<div class="skeleton"></div>').join(""); }

async function startConversation(userId) {
    const d = await api("/api/conversations", { method: "POST", body: { user_id: userId } });
    location.href = `/messages?c=${d.id}`;
}

const Live = { handlers: [], ws: null };
function connectLive() {
    if (!State.user) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/api/ws`);
    Live.ws = ws;
    ws.onmessage = (e) => { let d; try { d = JSON.parse(e.data); } catch { return; } Live.handlers.forEach((h) => h(d)); };
    ws.onopen = () => { ws._ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000); };
    ws.onclose = (ev) => { clearInterval(ws._ping); if (ev.code !== 4401) setTimeout(connectLive, 3000); };
}
Live.handlers.push((d) => {
    if (d.type === "message" && !location.pathname.startsWith("/messages")) {
        setUnread(State.unread + 1);
        toast("Новое сообщение");
    }
});

document.addEventListener("DOMContentLoaded", async () => {
    await loadSession();
    renderHeader();
    renderFooter();
    connectLive();
    const init = window.PAGES && window.PAGES[document.body.dataset.page];
    if (init) {
        try { await init(); }
        catch (err) { if (err.status === 401) location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`; else toast(err.message, "error"); }
    }
});
