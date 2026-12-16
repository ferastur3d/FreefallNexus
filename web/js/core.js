/* ═══════════════════════════════════════════════════════════════════════
   core.js · Núcleo de la interfaz de Freefall Nexus
   - NX.api        → llamadas a la API con gestión de errores y sesión
   - NX.modal/confirm/toast → diálogos (toda acción delicada pasa por confirm)
   - Router por hash (#/zona, #/zona/id, #/ide/id?file=...)
   - NX.list       → patrón LISTA: título + botón Nuevo + DataTable; clic en
                     cualquier parte de la fila abre la FICHA; borrar controlado
   - NX.ficha      → patrón FICHA: formulario + acciones + secciones extra
   Por qué este patrón: la versión anterior mezclaba fichas y listas en la
   misma pantalla. Aquí cada zona tiene una lista limpia y cada registro su
   propia ficha (con URL propia, así se puede enlazar desde cualquier sitio).
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const NX = (window.NX = { routes: [], leave: [], cache: {} });

  // ── Utilidades ─────────────────────────────────────────────────────────
  NX.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  NX.$ = (sel, root = document) => root.querySelector(sel);
  NX.$$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  NX.fmtDate = (s) => {
    if (!s) return "";
    const d = new Date(String(s).replace(" ", "T") + (String(s).length <= 19 && !String(s).endsWith("Z") ? "Z" : ""));
    return isNaN(d) ? NX.esc(s) : d.toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" });
  };
  NX.fmtSize = (n) => (n == null ? "" : n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB");
  NX.json = (s) => { try { return typeof s === "string" ? JSON.parse(s) : s; } catch { return s; } };
  NX.pretty = (o) => { const v = NX.json(o); return typeof v === "string" ? v : JSON.stringify(v, null, 2); };
  NX.debounce = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

  // Insignias de estado coherentes en toda la app
  const BADGE = {
    pendiente: "warn", "en curso": "info", completada: "ok", hecho: "ok", error: "bad", rechazado: "bad", bloqueado: "bad",
    ejecutando: "info", terminado: "ok", detenido: "warn", fallido: "bad", interrumpido: "warn",
    abierto: "warn", resuelto: "ok", ignorado: "",
    critical: "bad", high: "bad", medium: "warn", low: "info", alta: "bad", media: "warn", baja: "info",
    lectura: "info", bajo: "warn", alto: "bad", activo: "ok", pausado: "warn", archivado: "",
    sistema: "info", externo: "vio", propio: "ok", real: "bad", simulacion: "info", completado: "ok",
  };
  const LABEL = { critical: "crítico", high: "alto", medium: "medio", low: "bajo", simulacion: "simulación", alto: "alto riesgo", bajo: "riesgo bajo" };
  NX.badge = (v, cls) => (v == null || v === "" ? "" : `<span class="badge ${cls ?? BADGE[v] ?? ""}">${NX.esc(LABEL[v] ?? v)}</span>`);
  NX.score = (s) => (s == null ? '<span class="muted">—</span>' : `<span class="score" style="color:${s >= 80 ? "var(--green)" : s >= 50 ? "var(--amber)" : "var(--red)"}">${s}</span>`);

  // ── API ────────────────────────────────────────────────────────────────
  NX.token = () => localStorage.getItem("nx_token") || "";
  NX.api = async (method, url, body) => {
    // X-Nexus: cabecera propia que una web ajena no puede enviar (ver SECURITY.md, H1).
    const opt = { method, headers: { Accept: "application/json", "X-Nexus": "1" } };
    if (NX.token()) opt.headers.Authorization = "Bearer " + NX.token();
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    const ct = r.headers.get("content-type") || "";
    const data = ct.includes("json") ? await r.json() : await r.text();
    if (r.status === 401) { NX.loginDialog(); }
    if (!r.ok) throw new Error((data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : "Error " + r.status);
    return data;
  };
  NX.get = (u) => NX.api("GET", u);
  NX.post = (u, b = {}) => NX.api("POST", u, b);
  NX.put = (u, b = {}) => NX.api("PUT", u, b);
  NX.del = (u) => NX.api("DELETE", u);
  NX.qs = (o) => { const p = new URLSearchParams(); Object.entries(o).forEach(([k, v]) => v !== undefined && v !== null && v !== "" && p.set(k, v)); const s = p.toString(); return s ? "?" + s : ""; };

  // Envuelve una acción de botón: lo deshabilita, muestra cargando y avisa del error
  NX.busy = async (btn, fn) => {
    const old = btn ? btn.innerHTML : "";
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="loader"></span> ' + old; }
    try { return await fn(); } catch (e) { NX.toast(e.message, "err"); throw e; } finally { if (btn) { btn.disabled = false; btn.innerHTML = old; } }
  };

  // ── Avisos y diálogos ──────────────────────────────────────────────────
  NX.toast = (msg, kind = "ok", ms = 4200) => {
    const t = document.createElement("div");
    t.className = "toast " + kind; t.textContent = msg;
    NX.$("#toastRoot").appendChild(t);
    setTimeout(() => t.remove(), kind === "err" ? ms * 1.6 : ms);
  };
  /** Modal genérico. buttons: [{label, cls, value, action(modalEl) → false para no cerrar}] → Promise(value|null) */
  NX.modal = ({ title, body = "", buttons = [{ label: "Cerrar", value: null }], wide = false, onOpen }) => new Promise((resolve) => {
    const back = document.createElement("div");
    back.className = "modal-back";
    back.innerHTML = `<div class="modal ${wide ? "wide" : ""}" role="dialog"><div class="modal-head"><h2>${title}</h2>
      <button class="btn ghost sm" data-x>✕</button></div><div class="modal-body"></div><div class="modal-foot"></div></div>`;
    const bodyEl = NX.$(".modal-body", back);
    if (typeof body === "string") bodyEl.innerHTML = body; else bodyEl.appendChild(body);
    const close = (v) => { back.remove(); document.removeEventListener("keydown", esc); resolve(v); };
    const esc = (e) => { if (e.key === "Escape") close(null); };
    document.addEventListener("keydown", esc);
    NX.$("[data-x]", back).onclick = () => close(null);
    buttons.forEach((b) => {
      const el = document.createElement("button");
      el.className = "btn " + (b.cls || ""); el.innerHTML = b.label;
      el.onclick = async () => {
        if (b.action) {
          let r;
          try { r = await NX.busy(el, () => b.action(back)); } catch { return; }
          if (r === false) return;
          close(r === undefined ? b.value ?? true : r);
        } else close(b.value === undefined ? null : b.value);
      };
      NX.$(".modal-foot", back).appendChild(el);
    });
    NX.$("#modalRoot").appendChild(back);
    if (onOpen) onOpen(back);
    const f = NX.$("input,textarea,select", bodyEl); if (f) f.focus();
  });
  /** Confirmación explícita. Todas las acciones que borran o tocan el PC pasan por aquí. */
  NX.confirm = ({ title = "Confirmar", html = "", ok = "Confirmar", danger = false }) =>
    NX.modal({ title, body: html, buttons: [{ label: "Cancelar", value: false, cls: "ghost" }, { label: ok, value: true, cls: danger ? "danger" : "primary" }] })
      .then((v) => v === true);
  NX.prompt = async ({ title, label, value = "", ok = "Aceptar" }) => {
    const v = await NX.modal({
      title, body: `<div class="field"><label>${label}</label><input type="text" id="nxPrompt" value="${NX.esc(value)}"></div>`,
      buttons: [{ label: "Cancelar", value: null, cls: "ghost" }, { label: ok, cls: "primary", action: (m) => NX.$("#nxPrompt", m).value.trim() || false }],
    });
    return v || null;
  };

  // ── Opciones compartidas para selects (con caché corta) ───────────────
  NX.options = async (key, force = false) => {
    const now = Date.now();
    if (!force && NX.cache[key] && now - NX.cache[key].t < 15000) return NX.cache[key].v;
    const loaders = {
      projects: async () => (await NX.get("/api/projects")).map((p) => [p.id, p.name]),
      models: async () => (await NX.get("/api/models")).map((m) => [m.id, `${m.display_name} · ${m.provider}`]),
      agents: async () => (await NX.get("/api/agents")).map((a) => [a.id, a.name]),
      skills: async () => (await NX.get("/api/skills")).map((s) => [s.id, `${s.name} (${s.category})`]),
      scopes: async () => Object.entries(await NX.get("/api/agent-scopes")),
      chains: async () => (await NX.get("/api/chains")).map((c) => [c.id, c.name]),
    };
    const v = await loaders[key]();
    NX.cache[key] = { t: now, v };
    return v;
  };
  NX.invalidate = (...keys) => keys.forEach((k) => delete NX.cache[k]);

  // ── Formularios declarativos ──────────────────────────────────────────
  // field: {name, label, type: text|textarea|code|select|checkbox|date|number|password|checklist|static, options, wide, hint, readonly, placeholder}
  NX.renderForm = async (fields, values = {}) => {
    const parts = [];
    for (const f of fields) {
      const v = values[f.name] ?? f.default ?? "";
      const ro = f.readonly ? "readonly disabled" : "";
      const id = "f_" + f.name;
      let input = "";
      let opts = f.options;
      if (typeof opts === "string") opts = await NX.options(opts);
      if (typeof opts === "function") opts = await opts();
      switch (f.type) {
        case "textarea": case "code":
          input = `<textarea id="${id}" name="${f.name}" class="${f.type === "code" ? "code" : ""}" ${ro} placeholder="${NX.esc(f.placeholder || "")}" style="${f.type === "code" ? "min-height:220px" : ""}">${NX.esc(v)}</textarea>`; break;
        case "select":
          input = `<select id="${id}" name="${f.name}" ${ro}>${f.empty !== undefined ? `<option value="">${NX.esc(f.empty)}</option>` : ""}${(opts || [])
            .map(([k, l]) => `<option value="${NX.esc(k)}" ${String(k) === String(v) ? "selected" : ""}>${NX.esc(l)}</option>`).join("")}</select>`; break;
        case "checkbox":
          input = `<label class="check"><input type="checkbox" id="${id}" name="${f.name}" ${v && v !== "0" ? "checked" : ""} ${ro}> ${NX.esc(f.text || "Sí")}</label>`; break;
        case "checklist": {
          const sel = new Set((v || []).map(String));
          input = `<div class="checklist" data-checklist="${f.name}">${(opts || []).map(([k, l]) => `<label class="check"><input type="checkbox" value="${NX.esc(k)}" ${sel.has(String(k)) ? "checked" : ""}> ${NX.esc(l)}</label>`).join("") || '<span class="muted">No hay elementos.</span>'}</div>`; break;
        }
        case "static": input = `<div>${f.render ? f.render(v, values) : NX.esc(v)}</div>`; break;
        default:
          input = `<input type="${f.type || "text"}" id="${id}" name="${f.name}" value="${NX.esc(v)}" ${ro} placeholder="${NX.esc(f.placeholder || "")}">`;
      }
      parts.push(`<div class="field ${f.wide || ["textarea", "code", "checklist"].includes(f.type) ? "wide" : ""}"><label for="${id}">${NX.esc(f.label)}</label>${input}${f.hint ? `<span class="hint">${f.hint}</span>` : ""}</div>`);
    }
    return `<div class="form">${parts.join("")}</div>`;
  };
  NX.readForm = (root, fields) => {
    const out = {};
    for (const f of fields) {
      if (f.readonly || f.type === "static") continue;
      if (f.type === "checklist") { out[f.name] = NX.$$(`[data-checklist="${f.name}"] input:checked`, root).map((i) => i.value); continue; }
      const el = NX.$(`[name="${f.name}"]`, root);
      if (!el) continue;
      out[f.name] = f.type === "checkbox" ? el.checked : f.type === "number" ? (el.value === "" ? null : Number(el.value)) : el.value;
    }
    return out;
  };

  // ── Router ─────────────────────────────────────────────────────────────
  NX.route = (pattern, handler) => NX.routes.push({ rx: new RegExp("^" + pattern + "$"), handler });
  NX.go = (hash) => { if (location.hash === hash) NX.render(); else location.hash = hash; };
  NX.onLeave = (fn) => NX.leave.push(fn);
  NX.parseHash = () => {
    const raw = location.hash.replace(/^#\/?/, "");
    const [path, q = ""] = raw.split("?");
    return { path: path.replace(/\/$/, ""), query: new URLSearchParams(q) };
  };
  NX.setQuery = (changes) => {  // cambia la query sin volver a renderizar
    const { path, query } = NX.parseHash();
    Object.entries(changes).forEach(([k, v]) => (v === null || v === "" ? query.delete(k) : query.set(k, v)));
    const s = query.toString();
    history.replaceState(null, "", "#/" + path + (s ? "?" + s : ""));
  };
  NX.view = (html, { full = false } = {}) => {
    const v = NX.$("#view");
    v.className = "view" + (full ? " full" : "");
    v.innerHTML = html;
    v.scrollTop = 0;
    return v;
  };
  NX.render = async () => {
    NX.leave.splice(0).forEach((fn) => { try { fn(); } catch { /* nada */ } });
    NX.$$(".modal-back").forEach((m) => m.remove());
    const { path, query } = NX.parseHash();
    const zone = path.split("/")[0];
    NX.$$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.zone === zone || (zone === "ide" && a.dataset.zone === "projects")));
    for (const r of NX.routes) {
      const m = path.match(r.rx);
      if (m) {
        try { await r.handler(...m.slice(1), query); } catch (e) {
          NX.view(`<div class="panel"><h2>No se pudo cargar esta zona</h2><p class="muted">${NX.esc(e.message)}</p><a class="btn" href="#/">Volver al panel</a></div>`);
        }
        return;
      }
    }
    NX.view(`<div class="empty">Zona no encontrada. <a href="#/">Ir al panel</a></div>`);
  };
  window.addEventListener("hashchange", NX.render);

  // ── Patrón LISTA ──────────────────────────────────────────────────────
  /**
   * NX.list({ zone, title, icon, load: async (filter) => rows, columns: [{data,title,render,className,width}],
   *           newLabel, onNew, href: row => '#/...', del: {url: row => '/api/...', name: row => '...', warn: row => html},
   *           filters: [[valor, etiqueta]], filter, intro, headButtons: html, after: async (el) => {} })
   */
  NX.list = async (o) => {
    const filters = o.filters || [];
    let filter = o.filter ?? (filters[0] ? filters[0][0] : "");
    const el = NX.view(`
      <div class="page-head">
        <div><div class="crumb"><a href="#/">Panel</a> / ${NX.esc(o.title)}</div>
        <h1><span style="color:var(--cyan)">${o.icon || "◇"}</span> ${NX.esc(o.title)} <span class="badge info" id="lstCount">…</span></h1></div>
        <div class="spacer"></div>
        ${o.headButtons || ""}
        ${o.newLabel !== null ? `<button class="btn primary" id="lstNew">＋ ${NX.esc(o.newLabel || "Nuevo")}</button>` : ""}
      </div>
      ${o.intro ? `<p class="muted" style="margin-top:-8px">${o.intro}</p>` : ""}
      ${filters.length ? `<div class="filters" id="lstFilters" style="margin-bottom:12px">${filters.map(([k, l]) => `<button class="chip ${k === filter ? "active" : ""}" data-f="${NX.esc(k)}">${NX.esc(l)}</button>`).join("")}</div>` : ""}
      <div class="panel list-wrap"><table id="lstTable" class="display ${o.href ? "" : "no-click"}"></table></div>
      <div id="lstAfter"></div>`);
    let dt = null;
    const load = async () => {
      const data = await o.load(filter);
      NX.$("#lstCount").textContent = data.length;
      const cols = o.columns.map((c) => ({ data: c.data, title: c.title, className: c.className || "", width: c.width,
        render: c.render ? (d, t, row) => (t === "display" ? c.render(d, row) : d ?? "") : (d, t) => (t === "display" ? NX.esc(d ?? "") : d ?? ""),
        orderable: c.orderable !== false, defaultContent: "" }));
      if (o.del || o.rowButtons) {
        cols.push({ data: null, title: "", orderable: false, className: "dt-right", width: "1%",
          render: (d, t, row) => `<div class="row-actions">${o.rowButtons ? o.rowButtons(row) : ""}${o.del && (!o.del.can || o.del.can(row)) ? '<button class="btn danger sm" data-del title="Borrar">🗑</button>' : ""}</div>` });
      }
      if (dt) { dt.destroy(); NX.$("#lstTable").innerHTML = ""; }
      dt = new DataTable("#lstTable", {
        data, columns: cols, order: o.order || [], pageLength: o.pageLength || 25, lengthMenu: [10, 25, 50, 100, 500],
        language: NX.dtLang, autoWidth: false,
      });
      NX.$("#lstTable tbody").onclick = async (ev) => {
        const tr = ev.target.closest("tr"); if (!tr) return;
        const row = dt.row(tr).data(); if (!row) return;
        const btn = ev.target.closest("button");
        if (btn && btn.hasAttribute("data-del")) {
          ev.stopPropagation();
          const name = o.del.name ? o.del.name(row) : row.name || row.title || "#" + row.id;
          const ok = await NX.confirm({ title: "Borrar", danger: true, ok: "Borrar definitivamente",
            html: `<p>¿Borrar <b>${NX.esc(name)}</b>?</p>${o.del.warn ? o.del.warn(row) : '<p class="muted">Esta acción no se puede deshacer.</p>'}` });
          if (!ok) return;
          try { await NX.del(o.del.url(row)); NX.toast("Borrado."); await load(); } catch (e) { NX.toast(e.message, "err"); }
          return;
        }
        if (btn && o.onRowButton) { ev.stopPropagation(); await o.onRowButton(btn.dataset.act, row, load); return; }
        if (btn || ev.target.closest("a")) return;
        if (o.href) NX.go(o.href(row));
      };
    };
    NX.onLeave(() => dt && dt.destroy());
    const nb = NX.$("#lstNew");
    if (nb) nb.onclick = () => (o.onNew ? o.onNew(load) : NX.go(`#/${o.zone}/new`));
    NX.$$("#lstFilters .chip").forEach((c) => (c.onclick = async () => {
      filter = c.dataset.f; NX.$$("#lstFilters .chip").forEach((x) => x.classList.toggle("active", x === c));
      NX.setQuery({ f: filter }); await load();
    }));
    await load();
    if (o.after) await o.after(el, load);
    return { reload: load };
  };
  NX.dtLang = {
    search: "Buscar:", lengthMenu: "_MENU_ por página", info: "_START_–_END_ de _TOTAL_", infoEmpty: "Sin registros",
    infoFiltered: "(de _MAX_)", zeroRecords: "No hay coincidencias", emptyTable: "Todavía no hay registros. Usa el botón de crear.",
    paginate: { first: "«", last: "»", next: "›", previous: "‹" },
  };

  // ── Patrón FICHA ──────────────────────────────────────────────────────
  /**
   * NX.ficha({ zone, listTitle, id, endpoint, fields, load?: id => data, title: data => str, canDelete?: data => bool,
   *            delWarn?: data => html, buttons?: data => html, extra?: async (data, el, reload) => {}, transform?: values => body,
   *            readonly?: bool, afterSave?: data => {} })
   */
  NX.ficha = async (o) => {
    const isNew = o.id === "new";
    const data = isNew ? { ...(o.defaults || {}) } : await (o.load ? o.load(o.id) : NX.get(`${o.endpoint}/${o.id}`));
    const title = isNew ? (o.newTitle || "Nuevo") : o.title(data);
    const el = NX.view(`
      <div class="page-head">
        <div><div class="crumb"><a href="#/">Panel</a> / <a href="#/${o.zone}">${NX.esc(o.listTitle)}</a> / ficha</div>
        <h1>${NX.esc(title)} ${!isNew && o.badges ? o.badges(data) : ""}</h1></div>
        <div class="spacer"></div>
        <a class="btn ghost" href="#/${o.zone}">← Volver a la lista</a>
        ${!isNew && o.buttons ? o.buttons(data) : ""}
        ${!o.readonly ? `<button class="btn primary" id="fSave">${isNew ? "Crear" : "Guardar"}</button>` : ""}
        ${!isNew && (!o.canDelete || o.canDelete(data)) && o.deletable !== false ? '<button class="btn danger" id="fDel">Borrar</button>' : ""}
      </div>
      ${o.intro && o.intro(data, isNew) ? `<div class="infobox" style="margin-bottom:14px">${o.intro(data, isNew)}</div>` : ""}
      ${o.fields && o.fields.length ? `<div class="panel" id="fForm">${await NX.renderForm(o.fields, data)}</div>` : ""}
      <div id="fExtra" style="margin-top:16px"></div>`);
    const save = NX.$("#fSave");
    if (save) save.onclick = () => NX.busy(save, async () => {
      let body = NX.readForm(NX.$("#fForm"), o.fields);
      if (o.transform) body = o.transform(body, data);
      const res = isNew ? await NX.post(o.endpoint, body) : await NX.put(`${o.endpoint}/${o.id}`, body);
      NX.toast(isNew ? "Creado." : "Guardado.");
      if (o.afterSave) o.afterSave(res);
      if (isNew) NX.go(`#/${o.zone}/${(o.newId ? o.newId(res) : res.id)}`); else NX.render();
    });
    const del = NX.$("#fDel");
    if (del) del.onclick = async () => {
      const ok = await NX.confirm({ title: "Borrar", danger: true, ok: "Borrar definitivamente",
        html: `<p>¿Borrar <b>${NX.esc(title)}</b>?</p>${o.delWarn ? o.delWarn(data) : '<p class="muted">Esta acción no se puede deshacer.</p>'}` });
      if (!ok) return;
      try { await NX.del(`${o.endpoint}/${o.id}`); NX.toast("Borrado."); NX.go(`#/${o.zone}`); } catch (e) { NX.toast(e.message, "err"); }
    };
    if (o.extra && !isNew) await o.extra(data, NX.$("#fExtra"), () => NX.render());
    if (o.extraNew && isNew) await o.extraNew(NX.$("#fExtra"));
    return { data, el };
  };

  // ── Sesión (solo si el modo equipo está activo) ───────────────────────
  NX.loginDialog = async () => {
    if (NX._loginOpen) return; NX._loginOpen = true;
    await NX.modal({
      title: "Iniciar sesión",
      body: `<div class="form"><div class="field"><label>Usuario</label><input type="text" id="lgU"></div>
             <div class="field"><label>Contraseña</label><input type="password" id="lgP"></div></div>`,
      buttons: [{ label: "Entrar", cls: "primary", action: async (m) => {
        const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json", "X-Nexus": "1" },
          body: JSON.stringify({ username: NX.$("#lgU", m).value, password: NX.$("#lgP", m).value }) });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || "No se pudo entrar");
        localStorage.setItem("nx_token", d.token);
        return true;
      } }],
    });
    NX._loginOpen = false;
    NX.render();
  };

  // ── Barra de estado superior (enlaces, no información de proyectos) ───
  NX.refreshStatus = async () => {
    try {
      const d = await NX.get("/api/dashboard");
      NX.$("#topStatus").innerHTML = `
        ${d.actions_pending ? `<a class="badge warn" href="#/operations?f=pendiente" title="Acciones esperando tu aprobación">⚠ ${d.actions_pending} por aprobar</a>` : ""}
        <a class="badge ${d.freefall_running ? "info" : ""}" href="#/freefall" title="Motor Freefall"><span class="dot ${d.freefall_installed ? "on" : "off"}"></span> Freefall${d.freefall_running ? " · en marcha" : ""}</a>
        <a class="badge ${d.autonomy === "asistido" ? "vio" : ""}" href="#/settings" title="Autonomía del copiloto">${d.autonomy === "asistido" ? "Asistido" : "Manual"}</a>`;
      NX.lastDash = d;
    } catch { /* sin conexión: se reintenta en el siguiente ciclo */ }
  };
})();
