/* BeatMarket — логика отдельных страниц (выбор по <body data-page="...">). */
window.PAGES = {};
const P = window.PAGES;

const safeNext = () => {
    const n = new URLSearchParams(location.search).get("next");
    return n && n.startsWith("/") && !n.startsWith("//") ? n : "/";
};

/* ------------------------------------------------------------ главная */
P.home = async () => {
    const grid = $("#beat-list");
    grid.innerHTML = skeletons(6);
    const beats = await api("/api/beats?limit=6");
    grid.innerHTML = beats.length ? beats.map(beatCard).join("") : '<div class="empty">Пока нет опубликованных битов.</div>';
    Player.sync();
};

/* ------------------------------------------------------------ каталог */
P.catalog = async () => {
    const grid = $("#beat-list"), q = $("#q"), sort = $("#sort"), chips = $("#genre-chips");
    let genre = "";
    const genres = await api("/api/genres");
    chips.innerHTML = `<button class="chip active" data-g="">Все жанры</button>` +
        genres.map((g) => `<button class="chip" data-g="${g.id}">${esc(g.name)}</button>`).join("");
    chips.onclick = (e) => {
        const c = e.target.closest(".chip"); if (!c) return;
        genre = c.dataset.g;
        $$(".chip", chips).forEach((x) => x.classList.toggle("active", x === c));
        load();
    };
    let seq = 0;
    async function load() {
        const my = ++seq;
        grid.innerHTML = skeletons(8);
        const p = new URLSearchParams({ sort: sort.value });
        if (q.value.trim()) p.set("q", q.value.trim());
        if (genre) p.set("genre_id", genre);
        try {
            const beats = await api(`/api/beats?${p}`);
            if (my !== seq) return;
            grid.innerHTML = beats.length ? beats.map(beatCard).join("") : '<div class="empty">Ничего не найдено. Попробуйте изменить запрос или жанр.</div>';
            Player.sync();
        } catch (e) { grid.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
    }
    let t; q.oninput = () => { clearTimeout(t); t = setTimeout(load, 300); };
    sort.onchange = load;
    load();
};

/* ------------------------------------------------------------ страница бита */
P.beat = async () => {
    const id = Number(location.pathname.split("/").pop());
    let b;
    try { b = await api(`/api/beats/${id}`); }
    catch (e) { $("#beat-root").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    beatRegistry.set(b.id, b);
    document.title = `${b.title} — BeatMarket`;
    const u = State.user;
    const isOwner = u && u.id === b.producer_id;

    let purchased = [];
    if (u) purchased = (await api("/api/purchases").catch(() => [])).filter((p) => p.beat_id === b.id);
    const canDownload = isOwner || (u && u.role === "admin") || purchased.length;
    const formats = isOwner || (u && u.role === "admin") ? ["mp3", "wav"] : [...new Set(purchased.flatMap((p) => p.formats))];

    const licHtml = b.licenses.map((l) => `
        <div class="license">
            <div>
                <h3>${esc(l.name)} <span class="formats"><span class="fmt">MP3</span>${l.includes_wav ? '<span class="fmt">WAV</span>' : ""}${l.is_exclusive ? '<span class="fmt excl">EXCLUSIVE</span>' : ""}</span></h3>
                <p>${esc(l.description || "")}</p>
            </div>
            <div class="price">${money(l.price)}</div>
            <div class="actions">
                ${l.available
                    ? `<button class="btn btn-primary btn-sm" data-buy="${l.id}">Купить сейчас</button><button class="btn btn-sm" data-cart="${l.id}">В корзину</button>`
                    : `<span class="note">${esc(l.reason)}</span>`}
            </div>
        </div>`).join("") || '<div class="empty">Лицензии не добавлены.</div>';

    $("#beat-root").innerHTML = `
        <div class="beat-layout fade-in">
            <div>
                <div class="cover cover-${b.id % 4}">
                    ${b.sold_exclusive ? '<span class="sold-tag">SOLD · EXCLUSIVE</span>' : ""}
                    <span class="cover-number">BM / ${String(b.id).padStart(3, "0")}</span>
                    <button class="play-mark" data-play="${b.id}" ${b.has_preview ? "" : "disabled"} aria-label="Слушать превью">▶</button>
                    <span class="cover-label">BEATMARKET</span>
                </div>
                ${b.has_preview ? "" : '<p class="note" style="margin-top:12px">Продюсер ещё не загрузил превью.</p>'}
            </div>
            <div>
                <div class="eyebrow"><span></span> ${esc(b.genre || "BEAT")}</div>
                <h1 style="font-size:clamp(30px,4vw,46px);letter-spacing:-2px;line-height:1.05">${esc(b.title)}</h1>
                <div class="beat-meta">
                    <span class="meta-pill">Продюсер: <b>${esc(b.producer)}</b></span>
                    ${b.bpm ? `<span class="meta-pill"><b>${b.bpm}</b> BPM</span>` : ""}
                    <span class="meta-pill">${new Date(b.created_at).toLocaleDateString("ru-RU")}</span>
                </div>
                ${b.description ? `<p class="muted" style="font-size:14px;line-height:1.8;white-space:pre-wrap">${esc(b.description)}</p>` : ""}
                <h2 style="margin-top:28px;font-size:13px;letter-spacing:2px;text-transform:uppercase;color:var(--muted)">Лицензии</h2>
                <div class="licenses">${licHtml}</div>
                <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:22px">
                    ${u && !isOwner ? `<button class="btn btn-sm" id="msg-producer">✉ Написать продюсеру</button>` : ""}
                    ${canDownload ? formats.map((f) => `<a class="btn btn-sm" href="/api/beats/${b.id}/download/${f}">⬇ Скачать ${f.toUpperCase()}</a>`).join("") : ""}
                </div>
            </div>
        </div>`;
    Player.sync();

    async function addToCart(licId, goCart) {
        if (!u) return (location.href = `/login?next=${encodeURIComponent(location.pathname)}`);
        try {
            const d = await api("/api/cart", { method: "POST", body: { license_id: licId } });
            setCartCount(d.cart_count);
            if (goCart) location.href = "/cart"; else toast("Добавлено в корзину", "ok");
        } catch (e) { toast(e.message, "error"); }
    }
    $("#beat-root").addEventListener("click", (e) => {
        const buy = e.target.closest("[data-buy]"), cart = e.target.closest("[data-cart]");
        if (buy) addToCart(Number(buy.dataset.buy), true);
        if (cart) addToCart(Number(cart.dataset.cart), false);
        if (e.target.id === "msg-producer") startConversation(b.producer_id).catch((er) => toast(er.message, "error"));
    });
};

/* ------------------------------------------------------------ вход / регистрация */
P.login = async () => {
    if (State.user) return (location.href = safeNext());
    const form = $("#login-form"), err = $("#form-error");
    form.onsubmit = async (e) => {
        e.preventDefault(); err.textContent = "";
        const btn = $("button[type=submit]", form); btn.disabled = true;
        try {
            await api("/api/login", { method: "POST", body: { email: form.email.value, password: form.password.value } });
            location.href = safeNext();
        } catch (ex) { err.textContent = ex.message; btn.disabled = false; }
    };
};

P.register = async () => {
    if (State.user) return (location.href = "/");
    const form = $("#register-form"), err = $("#form-error");
    form.onsubmit = async (e) => {
        e.preventDefault(); err.textContent = "";
        if (form.password.value !== form.password2.value) { err.textContent = "Пароли не совпадают"; return; }
        const btn = $("button[type=submit]", form); btn.disabled = true;
        try {
            await api("/api/register", { method: "POST", body: {
                username: form.username.value, email: form.email.value, password: form.password.value, role: form.role.value } });
            await api("/api/login", { method: "POST", body: { email: form.email.value, password: form.password.value } });
            location.href = form.role.value === "producer" ? "/producer" : "/catalog";
        } catch (ex) { err.textContent = ex.message; btn.disabled = false; }
    };
};

/* ------------------------------------------------------------ личный кабинет */
P.profile = async () => {
    const u = State.user, root = $("#profile-root");
    const roleName = { artist: "Artist", producer: "Producer", admin: "Admin" }[u.role];
    let extra = "";
    if (u.role === "producer") {
        const s = await api("/api/producer/stats");
        extra = `<div class="stats">
            <div class="stat"><span>Битов</span><strong>${s.beats}</strong></div>
            <div class="stat"><span>Продаж</span><strong>${s.sales}</strong></div>
            <div class="stat"><span>Доход</span><strong>${money(s.revenue)}</strong></div></div>
            <div style="display:flex;gap:10px;flex-wrap:wrap"><a class="btn btn-primary" href="/producer">Управление битами</a><a class="btn" href="/producer/upload">Загрузить бит</a></div>`;
    } else if (u.role === "artist") {
        const [purchases, orders] = await Promise.all([api("/api/purchases"), api("/api/orders")]);
        const spent = orders.filter((o) => o.status === "paid").reduce((a, o) => a + o.total, 0);
        extra = `<div class="stats">
            <div class="stat"><span>Куплено лицензий</span><strong>${purchases.length}</strong></div>
            <div class="stat"><span>Заказов</span><strong>${orders.length}</strong></div>
            <div class="stat"><span>Потрачено</span><strong>${money(spent)}</strong></div></div>
            <div style="display:flex;gap:10px;flex-wrap:wrap"><a class="btn btn-primary" href="/purchases">Мои покупки и скачивание</a><a class="btn" href="/catalog">Каталог</a></div>`;
    } else {
        extra = `<a class="btn btn-primary" href="/admin">Открыть админ-панель</a>`;
    }
    root.innerHTML = `<div class="panel fade-in" style="display:flex;gap:20px;align-items:center;margin-bottom:22px">
            <span class="avatar" style="width:68px;height:68px;font-size:28px">${esc(u.username[0].toUpperCase())}</span>
            <div><h2 style="font-size:24px;margin:0">${esc(u.username)}</h2><p class="muted" style="margin-top:6px;font-size:13px">${esc(u.email)}</p>
            <span class="role-tag">${roleName}</span></div></div>${extra}`;
};

/* ------------------------------------------------------------ корзина */
P.cart = async () => {
    const root = $("#cart-root");
    async function render() {
        const c = await api("/api/cart");
        setCartCount(c.items.length);
        if (!c.items.length) {
            root.innerHTML = '<div class="empty" style="grid-column:1/-1">Корзина пуста. <a href="/catalog" style="color:var(--blue)">Перейти в каталог</a></div>';
            return;
        }
        root.innerHTML = `<div class="panel fade-in">${c.items.map((i) => `
            <div class="cart-item">
                <div><h3><a href="/beats/${i.beat_id}">${esc(i.title)}</a></h3>
                    <p>${esc(i.producer)} · лицензия ${esc(i.name)} · MP3${i.includes_wav ? " + WAV" : ""}${i.is_exclusive ? " · эксклюзив" : ""}</p>
                    ${i.problem ? `<div class="problem">⚠ ${esc(i.problem)}</div>` : ""}</div>
                <strong>${money(i.price)}</strong>
                <button class="btn btn-sm btn-danger" data-remove="${i.id}">Удалить</button>
            </div>`).join("")}</div>
            <aside class="panel fade-in"><h2>Итого</h2>
                <div class="summary-row"><span>Позиций</span><span>${c.items.length}</span></div>
                <div class="summary-row total"><span>К оплате</span><span>${money(c.total)}</span></div>
                <button class="btn btn-primary btn-block" id="checkout" style="margin-top:18px" ${c.can_checkout ? "" : "disabled"}>Оформить заказ</button>
                <p class="hint" style="margin-top:14px">Демо-режим: оплата имитируется, деньги не списываются. Итоговая сумма пересчитывается на сервере.</p>
            </aside>`;
    }
    root.onclick = async (e) => {
        const rm = e.target.closest("[data-remove]");
        if (rm) { await api(`/api/cart/${rm.dataset.remove}`, { method: "DELETE" }); render(); }
        if (e.target.id === "checkout") {
            e.target.disabled = true;
            try {
                const d = await api("/api/checkout", { method: "POST" });
                setCartCount(0);
                location.href = `/purchases?order=${d.order_id}`;
            } catch (ex) { toast(ex.message, "error"); e.target.disabled = false; render(); }
        }
    };
    render();
};

/* ------------------------------------------------------------ покупки */
const STATUS = { pending: "В обработке", paid: "Оплачен", canceled: "Отменён", refunded: "Возврат" };
P.purchases = async () => {
    const [purchases, orders] = await Promise.all([api("/api/purchases"), api("/api/orders")]);
    const justPaid = new URLSearchParams(location.search).get("order");
    if (justPaid) toast(`Заказ №${justPaid} оплачен (демо). Файлы доступны ниже.`, "ok");
    $("#library").innerHTML = purchases.length ? purchases.map((p) => `
        <div class="license fade-in">
            <div><h3><a href="/beats/${p.beat_id}">${esc(p.title)}</a> <span class="fmt ${p.is_exclusive ? "excl" : ""}">${esc(p.license)}</span></h3>
                <p>${esc(p.producer)} · заказ №${p.order_id} · ${dateTime(p.created_at)}</p></div>
            <div class="price">${money(p.price)}</div>
            <div class="actions">${p.formats.length
                ? p.formats.map((f) => `<a class="btn btn-sm btn-primary" href="/api/beats/${p.beat_id}/download/${f}">⬇ ${f.toUpperCase()}</a>`).join("")
                : '<span class="note">Продюсер ещё не загрузил файлы</span>'}</div>
        </div>`).join("") : '<div class="empty">Вы пока ничего не купили. <a href="/catalog" style="color:var(--blue)">Каталог</a></div>';
    $("#orders").innerHTML = orders.length ? orders.map((o) => `
        <div class="panel order fade-in">
            <div class="order-head"><strong>Заказ №${o.id}</strong><span class="muted" style="font-size:12px">${fullDate(o.created_at)}</span>
                <span class="status ${o.status}">${STATUS[o.status] || o.status}</span></div>
            ${o.items.map((i) => `<div class="order-line"><span>${esc(i.title)} · ${esc(i.license)}</span><span>${money(i.price)}</span></div>`).join("")}
            <div class="order-line" style="font-weight:800"><span>Итого</span><span>${money(o.total)}</span></div>
        </div>`).join("") : '<div class="empty">Заказов пока нет.</div>';
};

/* ------------------------------------------------------------ мессенджер */
P.messages = async () => {
    const list = $("#conv-items"), msgs = $("#thread-msgs"), head = $("#thread-head"), form = $("#thread-form"), input = $("#msg-input");
    let convs = [], active = null, lastId = 0;
    const hhmm = (v) => new Date(v).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

    async function loadConvs() {
        convs = await api("/api/conversations");
        setUnread(convs.reduce((a, c) => a + (active === c.id ? 0 : Number(c.unread)), 0));
        list.innerHTML = convs.length ? convs.map((c) => `
            <button class="conv-item ${c.id === active ? "active" : ""}" data-conv="${c.id}">
                <span class="avatar">${esc(c.username[0].toUpperCase())}</span>
                <span class="meta"><strong>${esc(c.username)} <span class="role-tag">${esc(c.role)}</span></strong>
                <span class="last">${c.last_message ? (c.last_sender_id === State.user.id ? "Вы: " : "") + esc(c.last_message) : "Нет сообщений"}</span></span>
                ${Number(c.unread) && c.id !== active ? `<span class="badge">${c.unread}</span>` : ""}
            </button>`).join("") : '<div class="thread-empty">Диалогов пока нет.<br>Введите username выше, чтобы начать.</div>';
    }
    function bubble(m) {
        return `<div class="msg ${m.sender_id === State.user.id ? "mine" : ""}">${esc(m.content)}<time>${hhmm(m.created_at)}${m.sender_id === State.user.id ? (m.is_read ? " ✓✓" : " ✓") : ""}</time></div>`;
    }
    async function open(id) {
        active = id; lastId = 0;
        const c = convs.find((x) => x.id === id);
        head.textContent = c ? c.username : "Диалог";
        form.classList.remove("hidden");
        const data = await api(`/api/conversations/${id}/messages`);
        msgs.innerHTML = data.length ? data.map(bubble).join("") : '<div class="thread-empty">Напишите первое сообщение</div>';
        lastId = data.length ? data[data.length - 1].id : 0;
        msgs.scrollTop = msgs.scrollHeight;
        history.replaceState(null, "", `/messages?c=${id}`);
        await loadConvs();
    }
    async function refresh() {
        if (!active) return;
        const data = await api(`/api/conversations/${active}/messages?after_id=${lastId}`);
        if (data.length) {
            if (!lastId) msgs.innerHTML = "";
            msgs.insertAdjacentHTML("beforeend", data.map(bubble).join(""));
            lastId = data[data.length - 1].id;
            msgs.scrollTop = msgs.scrollHeight;
        }
        await loadConvs();
    }
    list.onclick = (e) => { const b = e.target.closest("[data-conv]"); if (b) open(Number(b.dataset.conv)).catch((x) => toast(x.message, "error")); };
    form.onsubmit = async (e) => {
        e.preventDefault();
        const text = input.value.trim(); if (!text || !active) return;
        input.value = "";
        try { await api(`/api/conversations/${active}/messages`, { method: "POST", body: { content: text } }); await refresh(); }
        catch (ex) { toast(ex.message, "error"); input.value = text; }
    };
    $("#new-conv").onsubmit = async (e) => {
        e.preventDefault();
        const name = e.target.username.value.trim(); if (!name) return;
        try {
            const d = await api("/api/conversations", { method: "POST", body: { username: name } });
            e.target.reset(); await loadConvs(); await open(d.id);
        } catch (ex) { toast(ex.message, "error"); }
    };
    Live.handlers.push((d) => { if (d.type === "message") refresh().catch(() => {}); });
    setInterval(() => refresh().catch(() => {}), 15000);   // запасной опрос, если WebSocket недоступен
    form.classList.add("hidden");
    await loadConvs();
    const c = Number(new URLSearchParams(location.search).get("c"));
    if (c && convs.some((x) => x.id === c)) open(c);
};

/* ------------------------------------------------------------ Producer Dashboard */
P.producer = async () => {
    const stats = $("#prod-stats"), tbody = $("#prod-beats");
    const genres = await api("/api/genres");
    async function load() {
        const [s, beats] = await Promise.all([api("/api/producer/stats"), api("/api/producer/beats")]);
        stats.innerHTML = `<div class="stat"><span>Опубликовано битов</span><strong>${s.beats}</strong></div>
            <div class="stat"><span>Продано лицензий</span><strong>${s.sales}</strong></div>
            <div class="stat"><span>Доход</span><strong>${money(s.revenue)}</strong></div>`;
        tbody.innerHTML = beats.length ? beats.map((b) => `<tr>
            <td><a href="/beats/${b.id}"><strong>${esc(b.title)}</strong></a><br><span class="muted" style="font-size:11px">${esc(b.genre || "—")}${b.bpm ? " · " + b.bpm + " BPM" : ""}</span></td>
            <td>${b.licenses.map((l) => `<div style="font-size:12px">${esc(l.name)}: ${money(l.price)}</div>`).join("")}</td>
            <td>${b.has_preview ? "✔" : '<span style="color:var(--danger)">нет</span>'} / ${b.has_mp3 ? "✔" : '<span style="color:var(--danger)">нет</span>'} / ${b.has_wav ? "✔" : "—"}</td>
            <td>${b.sales}</td><td>${money(b.revenue)}</td>
            <td><div class="td-actions"><button class="btn btn-sm" data-edit='${esc(JSON.stringify(b))}'>Изменить</button>
                <button class="btn btn-sm btn-danger" data-del="${b.id}">Удалить</button></div></td></tr>`).join("")
            : '<tr><td colspan="6" class="muted" style="text-align:center;padding:40px">Вы ещё не загрузили ни одного бита. <a href="/producer/upload" style="color:var(--blue)">Загрузить</a></td></tr>';
    }
    tbody.onclick = async (e) => {
        const del = e.target.closest("[data-del]"), ed = e.target.closest("[data-edit]");
        if (del && (await confirmDialog("Удалить этот бит?", "Удалить"))) {
            try { const d = await api(`/api/producer/beats/${del.dataset.del}`, { method: "DELETE" }); toast(d.message, "ok"); load(); }
            catch (ex) { toast(ex.message, "error"); }
        }
        if (ed) editModal(JSON.parse(ed.dataset.edit));
    };
    function editModal(b) {
        const price = (n) => (b.licenses.find((l) => l.name === n) || {}).price ?? "";
        const back = document.createElement("div");
        back.className = "modal-back";
        back.innerHTML = `<form class="modal" id="edit-form"><h2>Редактировать бит</h2>
            <div class="field"><label>Название</label><input type="text" name="title" maxlength="100" required value="${esc(b.title)}"></div>
            <div class="row"><div class="field"><label>Жанр</label><select name="genre_id">${genres.map((g) => `<option value="${g.id}" ${g.id === b.genre_id ? "selected" : ""}>${esc(g.name)}</option>`).join("")}</select></div>
                <div class="field"><label>BPM</label><input type="number" name="bpm" min="30" max="400" value="${b.bpm ?? ""}"></div></div>
            <div class="field"><label>Описание</label><textarea name="description" maxlength="2000">${esc(b.description || "")}</textarea></div>
            <div class="row"><div class="field"><label>Basic</label><input type="number" step="0.01" min="0.01" name="price_basic" value="${price("Basic")}"></div>
                <div class="field"><label>Premium</label><input type="number" step="0.01" min="0.01" name="price_premium" value="${price("Premium")}"></div>
                <div class="field"><label>Exclusive</label><input type="number" step="0.01" min="0.01" name="price_exclusive" value="${price("Exclusive")}"></div></div>
            <p class="hint" style="margin-bottom:14px">Новые цены не влияют на уже оформленные заказы.</p>
            <div class="field"><label>Заменить аудио (необязательно)</label>
                <input type="file" name="preview" accept=".mp3" title="Превью"><span class="hint">Превью (.mp3)</span>
                <input type="file" name="mp3" accept=".mp3"><span class="hint">Полный MP3</span>
                <input type="file" name="wav" accept=".wav"><span class="hint">Полный WAV</span></div>
            <div class="form-error" id="edit-error"></div>
            <div class="modal-actions"><button type="button" class="btn" data-cancel>Отмена</button><button class="btn btn-primary" type="submit">Сохранить</button></div></form>`;
        document.body.appendChild(back);
        back.addEventListener("click", (e) => { if (e.target === back || e.target.dataset.cancel !== undefined) back.remove(); });
        $("#edit-form", back).onsubmit = async (e) => {
            e.preventDefault();
            const f = e.target, err = $("#edit-error", back);
            const body = { title: f.title.value, genre_id: Number(f.genre_id.value), description: f.description.value,
                bpm: f.bpm.value ? Number(f.bpm.value) : null };
            for (const k of ["price_basic", "price_premium", "price_exclusive"]) if (f[k].value) body[k] = f[k].value;
            try {
                await api(`/api/producer/beats/${b.id}`, { method: "PATCH", body });
                const files = new FormData();
                for (const k of ["preview", "mp3", "wav"]) if (f[k].files[0]) files.append(k, f[k].files[0]);
                if ([...files.keys()].length) await api(`/api/producer/beats/${b.id}/files`, { method: "POST", form: files });
                back.remove(); toast("Сохранено", "ok"); load();
            } catch (ex) { err.textContent = ex.message; }
        };
    }
    load();
};

/* ------------------------------------------------------------ загрузка бита */
P.upload = async () => {
    const form = $("#upload-form"), err = $("#form-error"), bar = $(".progress i", form), btn = $("button[type=submit]", form);
    const genres = await api("/api/genres");
    form.genre_id.innerHTML = genres.map((g) => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
    form.onsubmit = (e) => {
        e.preventDefault(); err.textContent = "";
        const fd = new FormData(form);
        if (!fd.get("bpm")) fd.delete("bpm");
        if (!fd.get("description")) fd.delete("description");
        btn.disabled = true; btn.textContent = "Загрузка…";
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/producer/beats");
        xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) bar.style.width = `${(ev.loaded / ev.total) * 100}%`; };
        xhr.onload = () => {
            let d = {}; try { d = JSON.parse(xhr.responseText); } catch { /* */ }
            if (xhr.status === 201) { toast("Бит опубликован", "ok"); location.href = "/producer"; return; }
            err.textContent = (Array.isArray(d.detail) ? d.detail.map((m) => m.msg).join("; ") : d.detail) || `Ошибка ${xhr.status}`;
            btn.disabled = false; btn.textContent = "Опубликовать бит"; bar.style.width = "0";
        };
        xhr.onerror = () => { err.textContent = "Нет связи с сервером"; btn.disabled = false; btn.textContent = "Опубликовать бит"; };
        xhr.send(fd);
    };
};

/* ------------------------------------------------------------ админ-панель */
P.admin = async () => {
    const view = $("#admin-view");
    const tabs = {
        async stats() {
            const s = await api("/api/admin/stats");
            return `<div class="stats">
                <div class="stat"><span>Пользователей</span><strong>${s.users}</strong></div>
                <div class="stat"><span>Продюсеров</span><strong>${s.producers}</strong></div>
                <div class="stat"><span>Артистов</span><strong>${s.artists}</strong></div>
                <div class="stat"><span>Битов</span><strong>${s.beats}</strong></div>
                <div class="stat"><span>Оплаченных заказов</span><strong>${s.paid_orders} / ${s.orders}</strong></div>
                <div class="stat"><span>Оборот</span><strong>${money(s.revenue)}</strong></div></div>`;
        },
        async users() {
            const r = await api("/api/admin/users");
            return `<div class="table-wrap"><table><thead><tr><th>ID</th><th>Username</th><th>Email</th><th>Роль</th><th>Битов</th><th>Заказов</th></tr></thead><tbody>
                ${r.map((u) => `<tr><td>${u.id}</td><td>${esc(u.username)}</td><td>${esc(u.email)}</td><td><span class="status">${esc(u.role)}</span></td><td>${u.beats}</td><td>${u.orders}</td></tr>`).join("")}</tbody></table></div>`;
        },
        async beats() {
            const r = await api("/api/admin/beats");
            return `<div class="table-wrap"><table><thead><tr><th>ID</th><th>Название</th><th>Продюсер</th><th>Жанр</th><th>От</th><th>Дата</th><th></th></tr></thead><tbody>
                ${r.map((b) => `<tr><td>${b.id}</td><td><a href="/beats/${b.id}">${esc(b.title)}</a></td><td>${esc(b.producer)}</td><td>${esc(b.genre || "—")}</td>
                <td>${b.starting_price != null ? money(b.starting_price) : "—"}</td><td>${dateTime(b.created_at)}</td>
                <td><div class="td-actions"><button class="btn btn-sm btn-danger" data-del="${b.id}">Удалить</button></div></td></tr>`).join("")
                || '<tr><td colspan="7" class="muted" style="text-align:center;padding:30px">Нет битов</td></tr>'}</tbody></table></div>`;
        },
        async orders() {
            const r = await api("/api/admin/orders");
            return `<div class="table-wrap"><table><thead><tr><th>№</th><th>Покупатель</th><th>Позиций</th><th>Сумма</th><th>Статус</th><th>Дата</th></tr></thead><tbody>
                ${r.map((o) => `<tr><td>${o.id}</td><td>${esc(o.buyer)}</td><td>${o.items}</td><td>${money(o.total_amount)}</td>
                <td><span class="status ${o.status}">${STATUS[o.status] || o.status}</span></td><td>${dateTime(o.created_at)}</td></tr>`).join("")
                || '<tr><td colspan="6" class="muted" style="text-align:center;padding:30px">Заказов нет</td></tr>'}</tbody></table></div>`;
        },
    };
    let current = "stats";
    async function show(name) {
        current = name;
        $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
        view.innerHTML = '<div class="loading">Загрузка…</div>';
        try { view.innerHTML = await tabs[name](); } catch (e) { view.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
    }
    $(".tabs").onclick = (e) => { const t = e.target.closest("[data-tab]"); if (t) show(t.dataset.tab); };
    view.onclick = async (e) => {
        const del = e.target.closest("[data-del]");
        if (del && (await confirmDialog("Удалить публикацию?", "Удалить"))) {
            try { const d = await api(`/api/admin/beats/${del.dataset.del}`, { method: "DELETE" }); toast(d.message, "ok"); show(current); }
            catch (ex) { toast(ex.message, "error"); }
        }
    };
    show("stats");
};
