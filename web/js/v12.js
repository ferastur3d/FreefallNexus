/* ═══════════════════════════════════════════════════════════════════════
   v12.js · Zonas nuevas de la versión 1.2
   - IA (#/ai): proveedores al estilo DevonMux (clave ACTIVADA, editar, borrar,
     conseguir clave) y cascadas por tipo de resultado (chat, imagen, vídeo,
     sonido, 3D, embeddings) eligiendo modelos con un clic.
   - Carpetas del sistema (#/folders): carpetas raíz de las que salen proyectos.
   - Resultados (#/results): lo que ha producido el trabajo agéntico.
   - Invitaciones (#/team/invitations) y página pública de alta (#/invite/<token>).
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $, $$ } = NX;

  const TYPE_ICON = { chat: "💬", image: "🖼", video: "🎬", audio: "🔊", "3d": "🧊", embedding: "🧬" };
  const TYPE_NAME = { chat: "Chat", image: "Imagen", video: "Vídeo", audio: "Sonido", "3d": "Objetos 3D", embedding: "Embeddings" };
  const typeBadges = (counts) => Object.entries(counts || {}).map(([t, n]) => `<span class="badge">${TYPE_ICON[t] || ""} ${esc(TYPE_NAME[t] || t)} ${n}</span>`).join(" ");

  // ═════════════════════════ IA ═════════════════════════
  NX.route("ai", async (q) => {
    const tab = q.get("tab") || "proveedores";
    NX.view(`
      <div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / IA</div>
        <h1><span style="color:var(--cyan)">◎</span> Inteligencia artificial</h1></div><div class="spacer"></div>
        <a class="btn" href="#/models">Todos los modelos</a><a class="btn" href="#/providers/new">＋ Proveedor a medida</a></div>
      <div class="tabs">${[["proveedores", "Proveedores y claves"], ["cascadas", "Cascadas por tipo"]]
        .map(([k, l]) => `<a href="#/ai?tab=${k}" class="${k === tab ? "active" : ""}">${l}</a>`).join("")}</div>
      <div id="aiBody" style="margin-top:14px"><span class="loader"></span></div>`);
    if (tab === "cascadas") return renderCascades($("#aiBody"), q.get("t") || "chat");
    return renderProviders($("#aiBody"));
  });

  async function renderProviders(host) {
    const { providers } = await NX.get("/api/ai/catalog");
    const catalog = providers.filter((p) => !p.custom), custom = providers.filter((p) => p.custom);
    host.innerHTML = `
      <p class="muted">Los proveedores conocidos ya traen su dirección: solo pega la clave. Una vez guardada se muestra como <b>ACTIVADA</b> y
        nunca vuelve a la pantalla. Los modelos se detectan solos y se clasifican por tipo para las cascadas.</p>
      <div class="prov-grid">${catalog.map(card).join("")}</div>
      <h3 style="margin:22px 0 8px">Proveedores a medida</h3>
      ${custom.length ? `<div class="prov-grid">${custom.map((c) => `<a class="prov-card" href="#/providers/${c.id}"><div class="prov-head"><b>${esc(c.name)}</b>
        ${c.key_active ? '<span class="pill-on">ACTIVADA</span>' : ""}</div><div class="mono small muted">${esc(c.endpoint)}</div>
        <div class="small muted">${c.total_models} modelos</div></a>`).join("")}</div>`
        : '<p class="muted">Ninguno. Usa «＋ Proveedor a medida» para cualquier servicio compatible con OpenAI que no esté en el catálogo.</p>'}`;
    catalog.forEach((p) => wire(host, p));
  }

  function card(p) {
    const keyBlock = p.key_active
      ? `<div class="key-state" data-state><span class="pill-on">● ACTIVADA</span><span class="spacer"></span>
           <button class="btn sm" data-edit title="Cambiar la clave">✎ Editar ficha</button>
           <button class="btn sm danger" data-delkey title="Borrar la clave">🗑</button>
           <a class="btn sm" href="${esc(p.key_url)}" target="_blank" rel="noopener" title="Conseguir una clave en la web del proveedor">↗ Clave</a></div>
         <div class="key-edit" data-editbox hidden>`
      : `<div class="key-edit" data-editbox>`;
    return `
      <div class="prov-card ${p.configured ? "on" : ""}" data-key="${esc(p.key)}">
        <div class="prov-head"><b>${esc(p.name)}</b> ${p.local ? '<span class="badge info">local</span>' : ""}<span class="spacer"></span>
          ${p.configured ? `<button class="btn sm" data-sync title="Volver a leer la lista de modelos">⟳ Modelos</button>` : ""}</div>
        <div class="small muted">${esc(p.note || "")}</div>
        ${p.local ? `<div class="field" style="margin-top:8px"><label>Dirección del servidor local</label><input type="text" data-ep value="${esc(p.endpoint)}"></div>` : ""}
        ${keyBlock}
          <input type="password" data-keyin autocomplete="new-password" style="margin-top:8px" placeholder="${p.local ? "Clave (opcional)" : "Pega aquí la clave API"}">
          <div class="btn-row" style="margin-top:6px">
            <button class="btn primary sm" data-save>Guardar</button>
            ${p.key_active ? '<button class="btn ghost sm" data-cancel>Cancelar</button>' : ""}
            <a class="btn sm" href="${esc(p.key_url)}" target="_blank" rel="noopener" title="Conseguir una clave en la web del proveedor">↗ Conseguir clave</a>
          </div>
        </div>
        <div class="small" style="margin-top:8px">${p.total_models ? typeBadges(p.models) : '<span class="muted">sin modelos detectados</span>'}</div>
      </div>`;
  }

  function wire(host, p) {
    const c = host.querySelector(`.prov-card[data-key="${p.key}"]`);
    const q = (s) => c.querySelector(s);
    const done = (r) => {
      NX.toast(r.warning ? r.warning : `Guardado. ${r.models} modelos detectados${r.by_type ? " (" + Object.entries(r.by_type).map(([t, n]) => `${t}: ${n}`).join(", ") + ")" : ""}.`, r.warning ? "err" : "ok");
      NX.invalidate("models"); NX.render();
    };
    if (q("[data-edit]")) q("[data-edit]").onclick = () => { q("[data-state]").hidden = true; q("[data-editbox]").hidden = false; q("[data-keyin]").value = ""; q("[data-keyin]").focus(); };
    if (q("[data-cancel]")) q("[data-cancel]").onclick = () => { q("[data-state]").hidden = false; q("[data-editbox]").hidden = true; };
    q("[data-save]").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const body = { api_key: q("[data-keyin]").value.trim() };
      if (q("[data-ep]")) body.endpoint = q("[data-ep]").value.trim();
      done(await NX.post(`/api/ai/providers/${p.key}/key`, body));
    });
    q("[data-keyin]").addEventListener("keydown", (e) => e.key === "Enter" && q("[data-save]").click());
    if (q("[data-delkey]")) q("[data-delkey]").onclick = async () => {
      const ok = await NX.confirm({ title: `Borrar la clave de ${p.name}`, danger: true, ok: "Borrar clave",
        html: "<p>Se borra la clave guardada. Sus modelos dejan de usarse en las cascadas hasta que pongas otra.</p>" });
      if (!ok) return;
      await NX.del(`/api/ai/providers/${p.key}/key`); NX.toast("Clave borrada."); NX.render();
    };
    if (q("[data-sync]")) q("[data-sync]").onclick = (e) => NX.busy(e.currentTarget, async () => done(await NX.post(`/api/ai/providers/${p.key}/sync`)));
  }

  // ── Cascadas por tipo: pinchas en «disponibles» y pasa a la cascada en ese orden ──
  async function renderCascades(host, current) {
    const data = await NX.get("/api/ai/cascades");
    const c = data[current] || data.chat;
    const status = (m) => {
      const now = new Date().toISOString().slice(0, 19);
      if (m.cooldown_until && m.cooldown_until > now) return `<span class="badge warn" title="Error de cuota: se reintentará después">⏸ hasta ${esc(m.cooldown_until.slice(11, 16))}</span>`;
      if (m.fail_count) return `<span class="badge bad" title="${esc(m.last_error || "")}">✕ ${m.fail_count} fallos</span>`;
      if (m.last_ok) return '<span class="badge ok">✓ funciona</span>';
      return "";
    };
    host.innerHTML = `
      <div class="filters" style="margin-bottom:12px">${Object.entries(data).map(([t, v]) =>
        `<a class="chip ${t === current ? "active" : ""}" href="#/ai?tab=cascadas&t=${t}">${TYPE_ICON[t] || ""} ${esc(v.label)} <b>${v.items.length}</b></a>`).join("")}</div>
      <p class="muted">Cada tipo de resultado tiene su cascada. Se prueba el primero; si falla pasa al <b>final</b> y se usa el siguiente.
        Si el fallo es por <b>cuota</b> (demasiadas peticiones), el modelo solo descansa un rato y conserva su puesto.</p>
      <div class="grid two casc">
        <div class="panel"><div class="panel-title"><h3><span>Disponibles</span> · <span>${esc(c.label)}</span></h3><span class="spacer"></span>
          <input type="search" id="caFind" placeholder="Filtrar…" style="max-width:180px"></div>
          <div class="casc-list" id="caAvail">${c.available.length ? c.available.map((m) => `
            <div class="casc-item pick" data-id="${m.id}" title="Clic para añadir a la cascada">
              <span class="badge">${esc(m.provider)}</span> <b>${esc(m.display_name)}</b> <span class="mono small muted">${esc(m.model_key)}</span>
              <span class="spacer"></span>
              <select data-type title="Corregir el tipo">${Object.keys(data).map((t) => `<option value="${t}" ${t === m.mtype ? "selected" : ""}>${t}</option>`).join("")}</select>
              <span class="add">＋</span></div>`).join("") : '<p class="muted">No hay más modelos de este tipo. Añade claves en «Proveedores y claves» o pulsa ⟳ Modelos.</p>'}</div></div>
        <div class="panel"><div class="panel-title"><h3>Cascada de ${esc(c.label.toLowerCase())} (en orden)</h3></div>
          <div class="casc-list" id="caChain">${c.items.length ? c.items.map((m, i) => `
            <div class="casc-item" data-id="${m.id}"><span class="pos">${i + 1}</span>
              <span class="badge">${esc(m.provider)}</span> <b>${esc(m.display_name)}</b> ${status(m)}
              <span class="spacer"></span>
              <button class="btn sm ghost" data-up ${i === 0 ? "disabled" : ""} title="Subir">▲</button>
              <button class="btn sm ghost" data-down ${i === c.items.length - 1 ? "disabled" : ""} title="Bajar">▼</button>
              ${m.fail_count || m.cooldown_until ? '<button class="btn sm ghost" data-reset title="Olvidar fallos y pausa">↺</button>' : ""}
              <button class="btn sm danger" data-rm title="Quitar de la cascada">✕</button></div>`).join("") : '<p class="muted">Vacía. Pincha modelos a la izquierda en el orden en que quieras usarlos.</p>'}</div></div>
      </div>`;
    const t = current in data ? current : "chat";
    const again = () => renderCascades(host, t);
    $$("#caAvail .casc-item").forEach((el) => {
      el.onclick = async (e) => {
        if (e.target.closest("select")) return;
        await NX.post(`/api/ai/cascades/${t}/add`, { model_id: +el.dataset.id }); again();
      };
      const sel = el.querySelector("[data-type]");
      sel.onchange = async () => { await NX.post(`/api/ai/models/${el.dataset.id}/type`, { mtype: sel.value }); NX.toast(`Movido a ${sel.value}.`); again(); };
    });
    const ids = c.items.map((m) => m.id);
    $$("#caChain .casc-item").forEach((el, i) => {
      const id = +el.dataset.id;
      const move = async (d) => { const o = [...ids]; [o[i], o[i + d]] = [o[i + d], o[i]]; await NX.post(`/api/ai/cascades/${t}/order`, { model_ids: o }); again(); };
      el.querySelector("[data-up]").onclick = () => move(-1);
      el.querySelector("[data-down]").onclick = () => move(1);
      el.querySelector("[data-rm]").onclick = async () => { await NX.post(`/api/ai/cascades/${t}/remove`, { model_id: id }); again(); };
      const rs = el.querySelector("[data-reset]"); if (rs) rs.onclick = async () => { await NX.post(`/api/ai/models/${id}/reset`); again(); };
    });
    $("#caFind").oninput = (e) => {
      const v = e.target.value.toLowerCase();
      $$("#caAvail .casc-item").forEach((el) => (el.hidden = !el.textContent.toLowerCase().includes(v)));
    };
  }

  // ═════════════════════════ CARPETAS DEL SISTEMA ═════════════════════════
  NX.route("folders", async () => {
    await NX.list({
      zone: "folders", title: "Carpetas del sistema", icon: "🗀", newLabel: "Añadir carpeta",
      intro: "Carpetas raíz del PC (por ejemplo <span class=\"mono\">C:\\xampp\\htdocs</span>). Desde cada una puedes crear proyectos a partir de su contenido y dar acceso a la carpeta completa en el modo equipo.",
      load: () => NX.get("/api/folders"),
      columns: [
        { data: "label", title: "Nombre", render: (v) => `<b>${esc(v)}</b>` },
        { data: "path", title: "Ruta", render: (v, r) => `<span class="mono small">${esc(v)}</span> ${r.exists ? "" : '<span class="badge bad">no existe</span>'}` },
        { data: "project_count", title: "Proyectos", className: "dt-right" },
        { data: "created_at", title: "Añadida", render: (v) => NX.fmtDate(v) },
      ],
      href: (r) => `#/folders/${r.id}`,
      del: { url: (r) => `/api/folders/${r.id}`, name: (r) => r.label, warn: () => '<div class="infobox">Solo se quita de la lista. <b>Los proyectos y los archivos se conservan.</b></div>' },
    });
  });

  NX.route("folders/new", async () => {
    NX.view(`<div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / <a href="#/folders">Carpetas del sistema</a> / nueva</div>
      <h1>Añadir carpeta del sistema</h1></div><div class="spacer"></div><a class="btn ghost" href="#/folders">← Volver a la lista</a>
      <button class="btn primary" id="fdSave">Añadir</button></div>
      <div class="panel"><div class="form">
        <div class="field wide"><label>Carpeta</label><div class="btn-row" style="flex-wrap:nowrap"><input type="text" id="fdPath" placeholder="C:\\xampp\\htdocs">
          <button class="btn" id="fdPick">Examinar…</button></div></div>
        <div class="field"><label>Nombre</label><input type="text" id="fdLabel" placeholder="Servidor web local"></div>
        <div class="field"><label>Notas</label><input type="text" id="fdNotes"></div></div></div>`);
    $("#fdPick").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const r = await NX.post("/api/system/pick-folder");
      if (!r.cancelled) $("#fdPath").value = r.path;
    });
    $("#fdSave").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const f = await NX.post("/api/folders", { path: $("#fdPath").value.trim(), label: $("#fdLabel").value.trim(), notes: $("#fdNotes").value });
      const subs = (f.inspect?.subfolders || []).filter((s) => s.looks_like_project && !s.already_registered);
      if (subs.length) {
        // Se PREGUNTA si crear ya los proyectos a partir del contenido.
        const ch = await NX.modal({ title: "¿Crear proyectos a partir del contenido?",
          body: `<p><b>${esc(f.label)}</b> tiene ${subs.length} subcarpetas que parecen proyectos:</p><p class="small">${subs.slice(0, 20).map((s) => `<span class="badge">${esc(s.name)}</span>`).join(" ")}${subs.length > 20 ? " …" : ""}</p>`,
          buttons: [{ label: "Más tarde", value: "no", cls: "ghost" }, { label: "Elegir en la ficha", value: "pick" }, { label: `Crear ${subs.length} proyectos`, value: "all", cls: "primary" }] });
        if (ch === "all") {
          const r = await NX.post(`/api/folders/${f.id}/projects`, { all: true, read_only: false });
          NX.invalidate("projects"); NX.toast(`${r.count} proyectos creados.`);
        }
      }
      NX.go(`#/folders/${f.id}`);
    });
  });

  NX.route("folders/(\\d+)", async (id) => {
    await NX.ficha({
      zone: "folders", listTitle: "Carpetas del sistema", id, endpoint: "/api/folders",
      title: (d) => d.label, badges: (d) => (d.exists ? "" : '<span class="badge bad">no existe</span>'),
      fields: [{ name: "label", label: "Nombre" }, { name: "notes", label: "Notas" }, { name: "path", label: "Ruta", readonly: true, wide: true }],
      delWarn: () => '<div class="infobox">Solo se quita de la lista. <b>Los proyectos y los archivos se conservan.</b></div>',
      extra: async (d, el, reload) => {
        const subs = d.inspect?.subfolders || [];
        el.innerHTML = `
          <div class="grid two">
            <div class="panel"><div class="panel-title"><h3>Subcarpetas</h3><span class="spacer"></span>
              <button class="btn sm" id="fdMk">Crear proyectos de las marcadas</button></div>
              ${d.inspect_error ? `<div class="warnbox">${esc(d.inspect_error)}</div>` : ""}
              ${subs.length ? `<table class="display no-click"><thead><tr><th></th><th>Subcarpeta</th><th>Archivos</th><th>Estado</th></tr></thead><tbody>
                ${subs.map((s) => `<tr><td><input type="checkbox" value="${esc(s.path)}" ${s.looks_like_project && !s.already_registered ? "checked" : ""} ${s.already_registered ? "disabled" : ""}></td>
                  <td><b>${esc(s.name)}</b></td><td>${s.files}</td>
                  <td>${s.already_registered ? `<a class="badge ok" href="#/projects/${s.already_registered.id}">proyecto</a>` : s.looks_like_project ? '<span class="badge info">parece proyecto</span>' : ""}</td></tr>`).join("")}
                </tbody></table>` : '<p class="muted">Sin subcarpetas.</p>'}
              <label class="check" style="margin-top:8px"><input type="checkbox" id="fdEdit" checked> Proyectos editables desde el IDE</label></div>
            <div class="panel"><div class="panel-title"><h3>Proyectos de esta carpeta</h3><span class="spacer"></span>
              <a class="btn sm" href="#/projects/new?path=${encodeURIComponent(d.path)}">＋ Proyecto aquí</a></div>
              ${d.projects.length ? `<ul class="clean">${d.projects.map((p) => `<li><a href="#/projects/${p.id}">${esc(p.name)}</a> <span class="mono small muted">${esc(p.path)}</span></li>`).join("")}</ul>` : '<p class="muted">Ninguno todavía.</p>'}</div>
          </div>`;
        const mk = $("#fdMk", el);
        if (mk) mk.onclick = () => NX.busy(mk, async () => {
          const chosen = $$("tbody input:checked", el).map((i) => i.value);
          if (!chosen.length) return NX.toast("Marca al menos una subcarpeta.", "err");
          const r = await NX.post(`/api/folders/${id}/projects`, { subfolders: chosen, read_only: !$("#fdEdit", el).checked });
          NX.invalidate("projects"); NX.toast(`${r.count} proyectos creados.`); reload();
        });
      },
    });
  });

  // ═════════════════════════ RESULTADOS ═════════════════════════
  const KINDS = [["", "Todos"], ["archivo", "Archivos"], ["registro", "Registros"], ["agente", "Agentes"], ["informe", "Informes"],
    ["imagen", "Imágenes"], ["comando", "Comandos"], ["freefall", "Freefall"]];
  NX.route("results", async (q) => {
    await NX.list({
      zone: "results", title: "Resultados", icon: "◆", newLabel: null, filters: KINDS, filter: q.get("f") || "",
      intro: "Todo lo que ha producido el trabajo agéntico (copiloto, agentes, Control PC): archivos creados o modificados, registros, informes, imágenes y comandos. Clic para ver el detalle.",
      headButtons: '<a class="btn" href="#/reports">Informes de agentes</a><a class="btn" href="#/operations">Operaciones</a>',
      load: (f) => NX.get("/api/results" + (f ? `?kind=${f}` : "")),
      columns: [
        { data: "created_at", title: "Fecha", render: (v) => NX.fmtDate(v) },
        { data: "kind", title: "Tipo", render: (v) => NX.badge(v, "info") },
        { data: "title", title: "Resultado", render: (v) => `<b>${esc(v)}</b>` },
        { data: "project_name", title: "Proyecto", render: (v, r) => (v ? `<a href="#/projects/${r.project_id}">${esc(v)}</a>` : '<span class="muted">—</span>') },
        { data: "tool", title: "Herramienta", render: (v) => `<span class="mono small">${esc(v || "")}</span>` },
      ],
      order: [[0, "desc"]], href: (r) => `#/results/${r.id}`,
      del: { url: (r) => `/api/results/${r.id}`, name: (r) => r.title, warn: () => '<p class="muted">Se quita de la lista; el archivo o registro que produjo no se toca.</p>' },
    });
  });

  NX.route("results/(\\d+)", async (id) => {
    await NX.ficha({
      zone: "results", listTitle: "Resultados", id, endpoint: "/api/results", readonly: true,
      title: (d) => d.title, badges: (d) => NX.badge(d.kind, "info"),
      buttons: (d) => [
        d.action_id ? `<a class="btn" href="#/operations/${d.action_id}">Operación #${d.action_id}</a>` : "",
        d.run ? `<a class="btn primary" href="#/reports/${d.run.id}">Ver informe</a>` : "",
        d.project_id ? `<a class="btn" href="#/projects/${d.project_id}">Proyecto</a>` : "",
      ].join(""),
      extra: async (d, el) => {
        el.innerHTML = `<div class="panel"><dl class="kv"><dt>Fecha</dt><dd>${NX.fmtDate(d.created_at)}</dd><dt>Tipo</dt><dd>${esc(d.kind)}</dd>
          <dt>Referencia</dt><dd class="mono">${esc(d.ref || "—")}</dd><dt>Conversación</dt><dd class="mono">${esc(d.session_id || "—")}</dd></dl>
          <h3 style="margin:14px 0 6px">Detalle</h3><pre class="log">${esc(NX.pretty(d.summary))}</pre></div>`;
      },
    });
  });

  // ═════════════════════════ INVITACIONES ═════════════════════════
  NX.route("team/invitations", async () => {
    const team = await (await fetch("/api/team/status")).json();
    await NX.list({
      zone: "team/invitations", title: "Invitaciones", icon: "✉", newLabel: "Nueva invitación",
      intro: "Un enlace por persona con el <b>rango</b> y los <b>accesos</b> ya fijados. Quien lo abre solo elige su usuario y contraseña. El enlace caduca y se puede anular."
        + (team.enabled ? "" : '<span class="warnbox" style="display:block;margin-top:8px">Las invitaciones necesitan el <a href="#/team">modo equipo</a> activado.</span>'),
      headButtons: '<a class="btn ghost" href="#/team">← Equipo</a>',
      load: () => NX.get("/api/team/invitations"),
      columns: [
        { data: "created_at", title: "Creada", render: (v) => NX.fmtDate(v) },
        { data: "role", title: "Rango", render: (v) => NX.badge(v, "info") },
        { data: "permission", title: "Permiso", render: (v) => (v === "write" ? "escritura" : "lectura") },
        { data: "project_ids", title: "Proyectos", render: (v) => String(v.length) },
        { data: "folder_ids", title: "Carpetas", render: (v) => String(v.length) },
        { data: "uses", title: "Usos", render: (v, r) => `${v}/${r.max_uses}` },
        { data: "expires_at", title: "Caduca", render: (v) => NX.fmtDate(v) },
        { data: "state", title: "Estado", render: (v) => NX.badge(v, v === "activa" ? "ok" : "") },
        { data: "note", title: "Nota" },
      ],
      order: [[0, "desc"]],
      del: { url: (r) => `/api/team/invitations/${r.id}`, name: (r) => `la invitación #${r.id}`, can: (r) => r.state === "activa",
        warn: () => '<p>El enlace dejará de funcionar. Las cuentas ya creadas con él se mantienen.</p>' },
      onNew: newInvitation,
    });
  });

  async function newInvitation(reload) {
    const [projects, folders] = await Promise.all([NX.options("projects"), NX.get("/api/folders")]);
    const r = await NX.modal({
      title: "Nueva invitación",
      body: `<div class="form">
        <div class="field"><label>Rango</label><select id="ivRole"><option value="developer">Desarrollo</option><option value="viewer">Solo lectura</option>
          <option value="manager">Responsable (ve todo)</option><option value="admin">Administración (control del PC)</option></select></div>
        <div class="field"><label>Permiso en lo asignado</label><select id="ivPerm"><option value="read">Lectura</option><option value="write">Escritura</option></select></div>
        <div class="field"><label>Caduca en (días)</label><input type="number" id="ivDays" value="7" min="1" max="90"></div>
        <div class="field"><label>Usos</label><input type="number" id="ivUses" value="1" min="1" max="50"></div>
        <div class="field wide"><label>Nota (para quién es)</label><input type="text" id="ivNote" placeholder="Ana, técnica del laboratorio"></div>
        <div class="field"><label>Proyectos</label><div class="checklist">${projects.map(([id, n]) => `<label class="check"><input type="checkbox" data-p="${id}"> ${esc(n)}</label>`).join("") || '<span class="muted">—</span>'}</div></div>
        <div class="field"><label>Carpetas completas</label><div class="checklist">${folders.map((f) => `<label class="check"><input type="checkbox" data-f="${f.id}"> ${esc(f.label)}</label>`).join("") || '<span class="muted">Añade carpetas en Sistema › Carpetas</span>'}</div></div>
        </div><p class="muted small">Responsable y Administración ven todos los proyectos; para ellos la selección no limita nada.</p>`,
      buttons: [{ label: "Cancelar", value: null, cls: "ghost" }, { label: "Crear enlace", cls: "primary", action: async (m) => NX.post("/api/team/invitations", {
        role: $("#ivRole", m).value, permission: $("#ivPerm", m).value, days: +$("#ivDays", m).value, max_uses: +$("#ivUses", m).value,
        note: $("#ivNote", m).value, project_ids: $$("[data-p]:checked", m).map((i) => +i.dataset.p), folder_ids: $$("[data-f]:checked", m).map((i) => +i.dataset.f) }) }],
    });
    if (!r) return;
    const links = [location.origin + r.path, ...r.lan.map((ip) => `${location.protocol}//${ip}:${location.port || 80}${r.path}`)];
    await NX.modal({ title: "Enlace de invitación",
      body: `<div class="warnbox">Copia el enlace ahora: por seguridad <b>no se vuelve a mostrar</b>.</div>
        ${links.map((l, i) => `<div class="field" style="margin-top:10px"><label>${i === 0 ? "Desde este PC" : "Desde la red local"}</label>
          <div class="btn-row" style="flex-wrap:nowrap"><input type="text" readonly value="${esc(l)}"><button class="btn sm" data-copy="${esc(l)}">Copiar</button></div></div>`).join("")}
        <p class="muted small">Para entrar desde otros equipos arranca Nexus con <span class="mono">start_network.bat</span>.</p>`,
      buttons: [{ label: "Hecho", value: true, cls: "primary" }],
      onOpen: (m) => $$("[data-copy]", m).forEach((b) => (b.onclick = async () => { await navigator.clipboard.writeText(b.dataset.copy); NX.toast("Copiado."); })) });
    reload();
  }

  // Página pública: alta con un enlace de invitación (no necesita sesión).
  NX.route("invite/([\\w-]+)", async (token) => {
    let info;
    try { info = await NX.get(`/api/invite/${token}`); } catch (e) {
      return NX.view(`<div class="panel" style="max-width:560px;margin:40px auto"><h2>Invitación no válida</h2><p class="muted">${esc(e.message)}</p></div>`);
    }
    NX.view(`<div class="panel" style="max-width:620px;margin:30px auto">
      <h1>Bienvenida a Freefall Nexus</h1>
      <p>Te han invitado con el rango <b>${esc(info.role)}</b>${info.projects.length || info.folders.length ? ` y acceso de <b>${info.permission === "write" ? "escritura" : "lectura"}</b> a:` : "."}</p>
      ${info.projects.length ? `<p>${info.projects.map((n) => `<span class="badge">${esc(n)}</span>`).join(" ")}</p>` : ""}
      ${info.folders.length ? `<p>${info.folders.map((n) => `<span class="badge info">🗀 ${esc(n)}</span>`).join(" ")}</p>` : ""}
      <div class="form" style="margin-top:12px">
        <div class="field"><label>Usuario</label><input type="text" id="inU" placeholder="nombre.apellido"></div>
        <div class="field"><label>Nombre visible</label><input type="text" id="inN"></div>
        <div class="field"><label>Correo (opcional)</label><input type="email" id="inE"></div>
        <div class="field"><label>Contraseña (mín. 12)</label><input type="password" id="inP" autocomplete="new-password"></div></div>
      <button class="btn primary" id="inGo" style="margin-top:14px">Crear mi cuenta</button>
      <p class="muted small">El enlace caduca el ${NX.fmtDate(info.expires_at)}.</p></div>`);
    $("#inGo").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const r = await NX.post(`/api/invite/${token}/accept`, { username: $("#inU").value.trim(), display_name: $("#inN").value.trim(), email: $("#inE").value.trim(), password: $("#inP").value });
      localStorage.setItem("nx_token", r.token);
      NX.toast(`Cuenta creada. Hola, ${r.user.display_name || r.user.username}.`);
      NX.go("#/projects");
    });
  });

  // ═════════════════════ 🩺 Analizar error (1.2.1) ═════════════════════
  /** Pide el diagnóstico de una ejecución de Freefall o de una operación y lo muestra en un diálogo. */
  NX.diagnose = async (kind, id, btn) => {
    const url = kind === "freefall" ? `/api/freefall/runs/${id}/diagnose` : `/api/actions/${id}/diagnose`;
    let d;
    try { d = await NX.busy(btn, () => NX.post(url)); } catch { return; }   // el error ya se mostró como aviso
    if (!d) return;
    const ai = d.ai || {};
    const steps = (arr) => (arr && arr.length ? `<ol>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>` : "");
    const body = `
      ${d.hints.map((h) => `<div class="infobox" style="margin-bottom:10px"><b>Error conocido:</b> ${esc(h.cause)}${steps(h.steps)}</div>`).join("")}
      ${d.ai ? `<div class="panel" style="margin-bottom:10px"><h3 style="margin-bottom:6px">Análisis de la IA <span class="muted small">${esc(d.model || "")}</span></h3>
          ${ai.cause ? `<p><b>Causa:</b> ${esc(ai.cause)}</p>` : ""}<div class="msg-body">${NX.safeHtml(ai.html || "")}</div>${steps(ai.steps)}
          ${ai.retry ? '<p class="muted small">La IA cree que, tras el arreglo, conviene repetir la tarea.</p>' : ""}</div>`
        : `<div class="warnbox">No se pudo usar ningún modelo de IA${d.ai_error ? ` (${esc(d.ai_error)})` : ""}. ${d.hints.length ? "Arriba tienes la explicación del error conocido." : "Conecta un modelo en IA › proveedores y claves."}</div>`}
      <p class="muted small">El diagnóstico queda guardado en <a href="#/results?f=informe">Resultados</a>. A la IA solo se envía el final de la consola, con las claves ocultas.</p>`;
    await NX.modal({ title: `🩺 ${esc(d.title)}`, body, wide: true, buttons: [{ label: "Cerrar", value: null, cls: "primary" }] });
  };
})();
