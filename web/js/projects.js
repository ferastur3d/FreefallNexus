/* ═══════════════════════════════════════════════════════════════════════
   projects.js · Zona Proyectos
   - Lista (DataTable): clic en la fila → ficha; borrar = dar de baja (no toca el disco)
   - Nuevo: elige carpeta → se inspecciona → si tiene subcarpetas PREGUNTA si
     registrar un solo proyecto o uno por subcarpeta (fallo de la versión anterior)
   - Ficha con pestañas: Resumen · Carpetas · Explorador · Tareas · Notas ·
     Hallazgos · Informes · Cambios · Borradores IA  + botón «Abrir IDE»
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $, $$ } = NX;

  // ── Lista ──────────────────────────────────────────────────────────────
  NX.route("projects", async () => {
    await NX.list({
      zone: "projects", title: "Proyectos", icon: "▣", newLabel: "Nuevo proyecto",
      intro: "Cada proyecto es una o varias carpetas del PC. Clic en una fila para abrir su ficha.",
      load: () => NX.get("/api/projects"),
      columns: [
        { data: "name", title: "Proyecto", render: (v) => `<b>${esc(v)}</b>` },
        { data: "path", title: "Carpeta", render: (v, r) => `<span class="mono small muted">${esc(v)}</span>${r.root_count > 1 ? ` <span class="badge info">+${r.root_count - 1}</span>` : ""}` },
        { data: "status", title: "Estado", render: (v) => NX.badge(v) },
        { data: "file_count", title: "Archivos", className: "dt-right" },
        { data: "task_count", title: "Tareas abiertas", className: "dt-right" },
        { data: "risk_count", title: "Riesgos", className: "dt-right", render: (v) => (v ? `<span class="badge bad">${v}</span>` : "0") },
        { data: "score", title: "Salud", className: "dt-right", render: (v) => NX.score(v) },
        { data: "read_only", title: "Edición", render: (v) => (v ? '<span class="badge">solo lectura</span>' : '<span class="badge ok">editable</span>') },
      ],
      order: [[0, "asc"]],
      href: (r) => `#/projects/${r.id}`,
      rowButtons: (r) => `<a class="btn sm" href="#/ide/${r.id}" title="Abrir en el IDE">IDE</a>`,
      del: { url: (r) => `/api/projects/${r.id}`, warn: () => '<div class="infobox">Solo se da de baja en Nexus (tareas, notas, índice, hallazgos). <b>No se borra ningún archivo del disco.</b></div>' },
    });
  });

  // ── Alta de proyecto: nombre + carpeta opcional ────────────────────────
  // - Sin carpeta → se crea una con el nombre del proyecto en la carpeta base (Ajustes).
  // - Carpeta que existe → se asocia; si tiene varias subcarpetas se PREGUNTA si repartir.
  // - Carpeta que no existe → se crea al guardar (se avisa antes).
  NX.route("projects/new", async (q) => {
    NX.view(`
      <div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / <a href="#/projects">Proyectos</a> / nuevo</div>
      <h1>Nuevo proyecto</h1></div><div class="spacer"></div><a class="btn ghost" href="#/projects">← Volver a la lista</a>
      <button class="btn primary" id="npSave">Guardar proyecto</button></div>
      <div class="panel">
        <div class="form">
          <div class="field"><label>Nombre del proyecto</label><input type="text" id="npTitle" placeholder="Mi aplicación" autofocus></div>
          <div class="field"><label>Edición</label><label class="check"><input type="checkbox" id="npEdit" checked> Permitir editar archivos desde el IDE (con copia de seguridad)</label></div>
          <div class="field wide"><label>Descripción (opcional)</label><textarea id="npDesc" rows="3" placeholder="Para qué es, quién lo usa, tecnología…"></textarea></div>
          <div class="field wide"><label>Carpeta del PC (opcional)</label>
            <div class="btn-row" style="flex-wrap:nowrap"><input type="text" id="npPath" placeholder="Vacío = se crea una carpeta nueva con el nombre del proyecto">
            <button class="btn" id="npPick">Examinar…</button></div>
            <span class="hint">Si la carpeta existe se asocia al proyecto. Si no existe, se crea al guardar. «Examinar…» abre el selector de Windows.</span></div>
        </div>
      </div>
      <div id="npResult" style="margin-top:16px"></div>`);
    if (q && q.get("path")) $("#npPath").value = q.get("path");
    $("#npPick").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const r = await NX.post("/api/system/pick-folder");
      if (!r.cancelled) {
        $("#npPath").value = r.path;
        if (!$("#npTitle").value.trim()) $("#npTitle").value = r.path.split(/[\\/]/).filter(Boolean).pop() || "";
      }
    });
    $("#npSave").onclick = (e) => NX.busy(e.currentTarget, saveNew);
  });

  async function saveNew() {
    const name = $("#npTitle").value.trim(), path = $("#npPath").value.trim(), description = $("#npDesc").value.trim();
    const read_only = !$("#npEdit").checked;
    if (!name && !path) return NX.toast("Escribe un nombre o elige una carpeta.", "err");
    if (path) {
      const info = await NX.post("/api/projects/inspect", { path });
      if (info.exists === false) {
        const ok = await NX.confirm({ title: "Carpeta nueva", html: `<p>La carpeta <b class="mono">${esc(info.path)}</b> no existe.</p><p>¿La creo al guardar el proyecto?</p>`, ok: "Crear carpeta y proyecto" });
        if (!ok) return;
      } else {
        if (info.already_registered) {
          NX.toast("Esa carpeta ya está registrada como proyecto.");
          return NX.go(`#/projects/${info.already_registered.id}`);
        }
        if (info.subfolders.length >= 2) {
          // Carpeta con varias subcarpetas: se ofrece repartir en proyectos (tabla + pregunta).
          renderInspect(info);
          $("#npName").value = name || info.name;
          return askSplit(info);
        }
      }
    }
    const r = await NX.post("/api/projects", { mode: "new", name, path, description, read_only });
    NX.invalidate("projects");
    NX.toast(r.already_registered ? "Esa carpeta ya estaba registrada." : r.folder_created ? `Proyecto creado con su carpeta nueva.` : `Proyecto creado e indexado (${r.scan.files} archivos).`);
    NX.go(`#/projects/${r.project.id}`);
  }

  function renderInspect(info) {
    $("#npResult").innerHTML = `
      <div class="panel">
        <div class="panel-title"><h2>${esc(info.name)}</h2><span class="muted mono small">${esc(info.path)}</span><span class="spacer"></span>
          ${info.already_registered ? `<a class="badge warn" href="#/projects/${info.already_registered.id}">ya registrada: ${esc(info.already_registered.name)}</a>` : ""}</div>
        <p class="muted">Archivos en la raíz: ${info.root_files} ${info.root_markers.length ? "· marcadores: " + info.root_markers.map(esc).join(", ") : ""}</p>
        ${info.subfolders.length ? `<table class="display no-click" id="npSubs"><thead><tr><th></th><th>Subcarpeta</th><th>Archivos</th><th>Tamaño</th><th>Parece proyecto</th></tr></thead><tbody>
          ${info.subfolders.map((s) => `<tr><td><input type="checkbox" value="${esc(s.path)}" ${s.looks_like_project ? "checked" : ""} ${s.already_registered ? "disabled" : ""}></td>
            <td><b>${esc(s.name)}</b> ${s.already_registered ? '<span class="badge warn">ya registrada</span>' : ""}</td><td>${s.files}</td><td>${NX.fmtSize(s.bytes)}</td>
            <td>${s.looks_like_project ? '<span class="badge ok">sí</span> ' + (s.markers || []).map((m) => `<span class="badge">${esc(m)}</span>`).join(" ") : '<span class="muted">—</span>'}</td></tr>`).join("")}
          </tbody></table>` : '<p class="muted">Sin subcarpetas.</p>'}
        <hr class="sep">
        <div class="form">
          <div class="field"><label>Nombre (si es un solo proyecto)</label><input type="text" id="npName" value="${esc(info.name)}"></div>
          <div class="field"><label>Edición</label><label class="check"><input type="checkbox" id="npEdit" checked> Permitir editar archivos desde el IDE (con copia de seguridad)</label></div>
        </div>
        <div class="btn-row" style="margin-top:14px">
          <button class="btn primary" id="npSingle" ${info.already_registered ? "disabled" : ""}>Registrar como UN proyecto</button>
          ${info.subfolders.length ? `<button class="btn" id="npSplit">Registrar un proyecto por cada subcarpeta marcada</button>` : ""}
        </div>
      </div>`;
    $("#npSingle").onclick = (e) => createSingle(info, e.currentTarget);
    const sp = $("#npSplit");
    if (sp) sp.onclick = (e) => createSplit(info, $$("#npSubs input:checked").map((i) => i.value), e.currentTarget);
  }

  async function askSplit(info) {
    const looks = info.subfolders.filter((s) => s.looks_like_project && !s.already_registered);
    const choice = await NX.modal({
      title: "¿Cómo quieres registrar esta carpeta?",
      body: `<p><b>${esc(info.name)}</b> contiene ${info.subfolders.length} subcarpetas${looks.length ? `, y ${looks.length} parecen proyectos independientes` : ""}.</p>
             <div class="infobox">Puedes registrar <b>un proyecto por cada subcarpeta</b> (recomendado cuando son trabajos distintos, como en htdocs)
             o <b>todo como un único proyecto</b>.</div>
             <p class="muted small">Podrás ajustar qué subcarpetas se incluyen en la tabla de debajo.</p>`,
      buttons: [{ label: "Elegir yo en la tabla", value: "manual", cls: "ghost" }, { label: "Un único proyecto", value: "single" },
        { label: `Un proyecto por subcarpeta${looks.length ? ` (${looks.length})` : ""}`, value: "split", cls: "primary" }],
    });
    if (choice === "single") $("#npSingle").click();
    if (choice === "split") $("#npSplit").click();
  }

  async function createSingle(info, btn) {
    await NX.busy(btn, async () => {
      const r = await NX.post("/api/projects", { path: info.path, name: $("#npName").value, read_only: !$("#npEdit").checked, mode: "single" });
      NX.invalidate("projects");
      NX.toast(r.already_registered ? "Esa carpeta ya estaba registrada." : `Proyecto creado e indexado (${r.scan.files} archivos).`);
      NX.go(`#/projects/${r.project.id}`);
    });
  }
  async function createSplit(info, subs, btn) {
    if (!subs.length) return NX.toast("Marca al menos una subcarpeta.", "err");
    await NX.busy(btn, async () => {
      const r = await NX.post("/api/projects", { path: info.path, mode: "split", subfolders: subs, read_only: !$("#npEdit").checked });
      NX.invalidate("projects");
      const nuevos = r.created.filter((c) => !c.already_registered).length;
      NX.toast(`${nuevos} proyectos creados${r.count - nuevos ? `, ${r.count - nuevos} ya existían` : ""}.`);
      NX.go("#/projects");
    });
  }

  // ── Ficha del proyecto ─────────────────────────────────────────────────
  const TABS = [["resumen", "Resumen"], ["carpetas", "Carpetas"], ["explorador", "Explorador"], ["tareas", "Tareas", "tasks"], ["notas", "Notas", "notes"],
    ["hallazgos", "Hallazgos", "findings"], ["informes", "Informes", "runs"], ["cambios", "Cambios", "changes"], ["borradores", "Borradores IA", "ghosts"]];

  NX.route("projects/(\\d+)", async (id, q) => {
    const tab = q.get("tab") || "resumen";
    const d = await NX.get(`/api/projects/${id}`);
    const p = d.project;
    NX.view(`
      <div class="page-head">
        <div><div class="crumb"><a href="#/">Panel</a> / <a href="#/projects">Proyectos</a> / ficha</div>
        <h1>${esc(p.name)} ${NX.badge(p.status)} ${p.read_only ? '<span class="badge">solo lectura</span>' : '<span class="badge ok">editable</span>'}</h1>
        <div class="muted mono small">${esc(p.path)}</div></div>
        <div class="spacer"></div>
        <a class="btn ghost" href="#/projects">← Lista</a>
        <a class="btn primary" href="#/ide/${id}">⌨ Abrir IDE</a>
        <button class="btn" id="pjScan" title="Volver a leer las carpetas">⟳ Actualizar índice</button>
        <button class="btn" id="pjAudit" title="Auditoría estática (seguridad y calidad)">⚠ Auditar</button>
        <button class="btn" id="pjAgents" title="Equipo de agentes IA">✦ Agentes</button>
        <button class="btn danger" id="pjDel">Dar de baja</button>
      </div>
      <nav class="tabs">${TABS.map(([k, l, c]) => `<a href="#/projects/${id}?tab=${k}" class="${k === tab ? "active" : ""}">${l}${c && d.counts[c] ? ` <span class="badge">${d.counts[c]}</span>` : ""}</a>`).join("")}</nav>
      <div id="pjTab"></div>`);

    $("#pjScan").onclick = (e) => NX.busy(e.currentTarget, async () => { const r = await NX.post(`/api/projects/${id}/scan`); NX.toast(`Índice actualizado: ${r.files} archivos${r.skipped ? `, ${r.skipped} carpetas sin permiso omitidas` : ""}.`); NX.render(); });
    $("#pjAudit").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const r = await NX.post(`/api/projects/${id}/audit`);
      NX.toast(`Auditoría: salud ${r.score}/100 · ${r.findings} hallazgos · ${r.tasks_created} tareas nuevas.`);
      NX.go(`#/reports/${r.run_id}`);
    });
    $("#pjAgents").onclick = () => runAgents(id);
    $("#pjDel").onclick = async () => {
      if (!(await NX.confirm({ title: "Dar de baja el proyecto", danger: true, ok: "Dar de baja", html: `<p>¿Dar de baja <b>${esc(p.name)}</b>?</p><div class="infobox">Se borran sus tareas, notas, índice e informes en Nexus. <b>No se toca ningún archivo del disco.</b></div>` }))) return;
      await NX.del(`/api/projects/${id}`); NX.invalidate("projects"); NX.toast("Proyecto dado de baja."); NX.go("#/projects");
    };

    const box = $("#pjTab");
    await (TAB_RENDER[tab] || TAB_RENDER.resumen)(id, d, box, q);
  });

  async function runAgents(id) {
    const agents = await NX.get("/api/agents");
    const v = await NX.modal({
      title: "Equipo de agentes sobre el proyecto",
      body: `<div class="form"><div class="field wide"><label>Objetivo</label><input type="text" id="agGoal" value="Análisis general del proyecto: arquitectura, riesgos y próximos pasos"></div>
             <div class="field wide"><label>Agentes</label><div class="checklist">${agents.filter((a) => a.enabled).map((a) => `<label class="check"><input type="checkbox" value="${a.id}" checked> ${esc(a.name)}</label>`).join("")}</div></div></div>
             <p class="muted small">Cada agente analiza el proyecto con su papel. Las tareas que propongan se crean en la zona Tareas y el informe queda en Informes.</p>`,
      buttons: [{ label: "Cancelar", value: null, cls: "ghost" }, { label: "Lanzar agentes", cls: "primary", action: async (m) =>
        NX.post(`/api/projects/${id}/agents/run`, { goal: $("#agGoal", m).value, agent_ids: $$(".checklist input:checked", m).map((i) => +i.value) }) }],
    });
    if (v && v.run_id) { NX.toast(`${v.agents} agentes trabajaron · ${v.tasks_created} tareas nuevas.`); NX.go(`#/reports/${v.run_id}`); }
  }

  // Mini-lista dentro de una pestaña (DataTable + clic a ficha + nuevo)
  async function tabList(box, { rows, columns, href, newBtn, empty }) {
    box.innerHTML = `<div class="panel list-wrap">${newBtn ? `<div class="btn-row" style="justify-content:flex-end;margin:6px 0 8px">${newBtn}</div>` : ""}<table class="display"></table></div>`;
    const dt = new DataTable($("table", box), { data: rows, columns: columns.map((c) => ({ ...c, defaultContent: "", render: c.render ? (v, t, r) => (t === "display" ? c.render(v, r) : v) : (v, t) => (t === "display" ? esc(v ?? "") : v) })),
      order: [], pageLength: 25, language: { ...NX.dtLang, emptyTable: empty || NX.dtLang.emptyTable } });
    NX.onLeave(() => dt.destroy());
    if (href) $("tbody", box).onclick = (e) => { if (e.target.closest("a,button")) return; const r = dt.row(e.target.closest("tr")).data(); if (r) NX.go(href(r)); };
  }

  const TAB_RENDER = {
    async resumen(id, d, box) {
      const p = d.project, m = d.map || {};
      const link = (tab, n, l) => `<a class="kpi" href="#/projects/${id}?tab=${tab}"><div class="n">${n}</div><div class="l">${l}</div></a>`;
      box.innerHTML = `
        <div class="kpis" style="margin-bottom:16px">
          ${link("explorador", d.counts.files, "Archivos indexados")}${link("tareas", d.counts.tasks, "Tareas abiertas")}
          ${link("hallazgos", d.counts.findings, "Hallazgos abiertos")}${link("notas", d.counts.notes, "Notas")}
          ${link("informes", d.counts.runs, "Informes")}${link("borradores", d.counts.ghosts, "Borradores IA")}
          <a class="kpi" href="#/reports?project=${id}"><div class="n">${p.score ?? "—"}</div><div class="l">Salud (última auditoría)</div></a>
        </div>
        <div class="grid two">
          <div class="panel" id="pjForm"></div>
          <div class="panel"><div class="panel-title"><h3>Composición</h3></div>
            <dl class="kv"><dt>Tamaño</dt><dd>${NX.fmtSize(m.bytes || 0)}</dd><dt>Último escaneo</dt><dd>${NX.fmtDate(p.last_scan)}</dd>
            <dt>Carpetas</dt><dd>${d.roots.length} <a href="#/projects/${id}?tab=carpetas">gestionar</a></dd></dl>
            <hr class="sep"><h3 style="margin-bottom:8px">Tipos de archivo</h3>
            <div class="btn-row">${(m.extensions || []).slice(0, 18).map((e) => `<span class="badge">${esc(e.ext || "sin ext.")} · ${e.n}</span>`).join("") || '<span class="muted">—</span>'}</div>
            ${(m.largest || []).length ? `<hr class="sep"><h3 style="margin-bottom:8px">Más grandes</h3>${m.largest.slice(0, 6).map((f) => `<div class="small"><a href="#/ide/${id}?file=${encodeURIComponent(f.rel_path)}" class="mono">${esc(f.rel_path)}</a> <span class="muted">${NX.fmtSize(f.size)}</span></div>`).join("")}` : ""}
          </div>
        </div>`;
      const fields = [
        { name: "name", label: "Nombre" },
        { name: "status", label: "Estado", type: "select", options: [["activo", "Activo"], ["pausado", "Pausado"], ["archivado", "Archivado"]] },
        { name: "read_only", label: "Edición", type: "checkbox", text: "Solo lectura (el IDE no podrá guardar)" },
        { name: "description", label: "Descripción", type: "textarea" },
        { name: "project_text", label: "Contexto para los agentes IA (objetivos, normas, stack…)", type: "textarea" },
      ];
      $("#pjForm").innerHTML = `<div class="panel-title"><h3>Datos del proyecto</h3><span class="spacer"></span><button class="btn primary sm" id="pjSave">Guardar</button></div>` + (await NX.renderForm(fields, p));
      $("#pjSave").onclick = (e) => NX.busy(e.currentTarget, async () => { await NX.put(`/api/projects/${id}`, NX.readForm($("#pjForm"), fields)); NX.invalidate("projects"); NX.toast("Guardado."); NX.render(); });
    },

    async carpetas(id, d, box) {
      box.innerHTML = `<div class="panel"><div class="panel-title"><h3>Carpetas del proyecto</h3><span class="spacer"></span><button class="btn primary sm" id="rtAdd">＋ Añadir carpeta</button></div>
        <p class="muted small">Un proyecto puede reunir varias carpetas (por ejemplo, la web y su API). En el explorador y el IDE aparecen como raíces.</p>
        <table class="display no-click"><thead><tr><th>Etiqueta</th><th>Ruta</th><th>Añadida</th><th></th></tr></thead><tbody>
        ${d.roots.map((r) => `<tr><td><b>${esc(r.label)}</b></td><td class="mono small">${esc(r.path)}</td><td>${NX.fmtDate(r.created_at)}</td>
          <td class="dt-right"><a class="btn sm" href="#/projects/${id}?tab=explorador&path=${encodeURIComponent(d.roots.length > 1 ? r.label : "")}">Explorar</a>
          ${d.roots.length > 1 ? `<button class="btn sm danger" data-rid="${r.id}">Quitar</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
      $$("[data-rid]", box).forEach((b) => (b.onclick = async () => {
        if (!(await NX.confirm({ title: "Quitar carpeta", danger: true, ok: "Quitar", html: "Se quita del proyecto (no se borra del disco)." }))) return;
        await NX.del(`/api/projects/${id}/roots/${b.dataset.rid}`); NX.render();
      }));
      $("#rtAdd").onclick = async () => {
        const path = await NX.prompt({ title: "Añadir carpeta", label: "Ruta de la carpeta", ok: "Añadir" });
        if (!path) return;
        try { await NX.post(`/api/projects/${id}/roots`, { path }); NX.toast("Carpeta añadida e indexada."); NX.render(); } catch (e) { NX.toast(e.message, "err"); }
      };
    },

    async explorador(id, d, box, q) {
      box.innerHTML = `<div class="explorer"><div class="panel"><div class="panel-title"><h3>Árbol</h3><span class="spacer"></span><span class="muted small mono" id="exCur"></span></div><div class="tree" id="exTree"></div></div>
        <div class="panel preview" id="exPrev"><div class="empty">Elige un archivo para previsualizarlo. Doble clic lo abre en el IDE.</div></div></div>`;
      NX.mountTree($("#exTree"), id, {
        start: q.get("path") || "",
        onFolder: (path) => { $("#exCur").textContent = path || "/"; NX.setQuery({ path }); },
        onFile: (f) => preview(id, f.path),
        onOpen: (f) => NX.go(`#/ide/${id}?file=${encodeURIComponent(f.path)}`),
      });
    },

    async tareas(id, d, box) {
      await tabList(box, { rows: await NX.get(`/api/tasks?project_id=${id}`), href: (r) => `#/tasks/${r.id}`,
        newBtn: `<a class="btn primary sm" href="#/tasks/new?project=${id}">＋ Nueva tarea</a>`,
        columns: [{ data: "title", title: "Tarea" }, { data: "priority", title: "Prioridad", render: (v) => NX.badge(v) }, { data: "status", title: "Estado", render: (v) => NX.badge(v) },
          { data: "due_date", title: "Vence" }, { data: "source", title: "Origen", render: (v) => NX.badge(v, "") }] });
    },
    async notas(id, d, box) {
      await tabList(box, { rows: await NX.get(`/api/notes?project_id=${id}`), href: (r) => `#/notes/${r.id}`,
        newBtn: `<a class="btn primary sm" href="#/notes/new?project=${id}">＋ Nueva nota</a>`,
        columns: [{ data: "title", title: "Título", render: (v, r) => esc(v || r.content.slice(0, 60)) }, { data: "kind", title: "Tipo", render: (v) => NX.badge(v, "") },
          { data: "pinned", title: "Fijada", render: (v) => (v ? "📌" : "") }, { data: "updated_at", title: "Actualizada", render: (v) => NX.fmtDate(v) }] });
    },
    async hallazgos(id, d, box) {
      await tabList(box, { rows: await NX.get(`/api/findings?project_id=${id}&status=`), href: (r) => `#/findings/${r.id}`,
        newBtn: `<button class="btn sm" onclick="document.getElementById('pjAudit').click()">⚠ Auditar ahora</button>`,
        empty: "Sin hallazgos. Pulsa «Auditar» para revisar el proyecto.",
        columns: [{ data: "severity", title: "Gravedad", render: (v) => NX.badge(v) }, { data: "title", title: "Hallazgo" },
          { data: "file_path", title: "Archivo", render: (v, r) => `<a class="mono small" href="#/ide/${id}?file=${encodeURIComponent(v)}&line=${r.line_number}">${esc(v)}:${r.line_number}</a>` },
          { data: "status", title: "Estado", render: (v) => NX.badge(v) }] });
    },
    async informes(id, d, box) {
      await tabList(box, { rows: await NX.get(`/api/runs?project_id=${id}`), href: (r) => `#/reports/${r.id}`,
        columns: [{ data: "kind", title: "Tipo", render: (v) => NX.badge(v, "info") }, { data: "goal", title: "Objetivo" }, { data: "score", title: "Salud", render: (v) => NX.score(v) },
          { data: "created_at", title: "Fecha", render: (v) => NX.fmtDate(v) }] });
    },
    async cambios(id, d, box) {
      const rows = await NX.get(`/api/projects/${id}/changelog`);
      box.innerHTML = `<div class="panel list-wrap"><p class="muted small">Cada guardado, creación, renombrado o borrado desde el IDE deja aquí una copia de seguridad restaurable.</p><table class="display no-click"></table></div>`;
      const dt = new DataTable($("table", box), { data: rows, order: [], language: NX.dtLang, columns: [
        { data: "created_at", title: "Fecha", render: (v) => NX.fmtDate(v) }, { data: "action", title: "Acción", render: (v) => NX.badge(v, "info") },
        { data: "file_path", title: "Archivo", render: (v) => `<a class="mono small" href="#/ide/${id}?file=${encodeURIComponent(v)}">${esc(v)}</a>` },
        { data: "description", title: "Detalle" }, { data: "author", title: "Autor" },
        { data: null, title: "", orderable: false, render: (v, t, r) => (r.backup_path ? `<button class="btn sm" data-restore="${r.id}">Restaurar</button>` : "") }] });
      NX.onLeave(() => dt.destroy());
      $("tbody", box).onclick = async (e) => {
        const b = e.target.closest("[data-restore]"); if (!b) return;
        if (!(await NX.confirm({ title: "Restaurar copia", ok: "Restaurar", html: "El archivo actual se guardará antes como copia y se sustituirá por esta versión." }))) return;
        try { const r = await NX.post(`/api/changelog/${b.dataset.restore}/restore`); NX.toast("Restaurado: " + r.path); NX.render(); } catch (err) { NX.toast(err.message, "err"); }
      };
    },
    async borradores(id, d, box) {
      const rows = await NX.get(`/api/projects/${id}/ghosts`);
      box.innerHTML = `<div class="panel"><p class="muted small">Los agentes del IDE no tocan el disco: proponen «borradores». Revisa el diff y aplica o descarta.</p><div id="ghList"></div></div>`;
      NX.renderGhosts($("#ghList"), id, rows, () => NX.render());
    },
  };

  // ── Componentes compartidos con el IDE ─────────────────────────────────
  async function preview(id, path) {
    const box = $("#exPrev");
    box.innerHTML = '<span class="loader"></span>';
    try {
      const f = await NX.get(`/api/projects/${id}/file?path=${encodeURIComponent(path)}`);
      const head = `<div class="panel-title"><span class="mono">${esc(f.path)}</span><span class="badge">${NX.fmtSize(f.size)}</span><span class="spacer"></span>
        ${f.kind === "text" ? `<a class="btn sm primary" href="#/ide/${id}?file=${encodeURIComponent(f.path)}">Abrir en el IDE</a>` : ""}
        <button class="btn sm" id="exNative" title="Abrir con la aplicación de Windows">Abrir en Windows</button></div>`;
      const body = f.kind === "text" ? `<pre>${esc(f.content.slice(0, 60000))}</pre>`
        : f.kind === "image" ? `<img src="/api/projects/${id}/raw?path=${encodeURIComponent(f.path)}" alt="">`
          : `<div class="empty">${esc(f.message || "No se puede previsualizar.")}</div>`;
      box.innerHTML = head + body;
      $("#exNative").onclick = async () => {
        if (!(await NX.confirm({ title: "Abrir en Windows", ok: "Abrir", html: `Se abrirá <b class="mono">${esc(f.path)}</b> con su aplicación predeterminada en este PC.` }))) return;
        try { await NX.post(`/api/projects/${id}/open-native`, { path: f.path }); NX.toast("Abierto en Windows."); } catch (e) { NX.toast(e.message, "err"); }
      };
    } catch (e) { box.innerHTML = `<div class="dangerbox">${esc(e.message)}</div>`; }
  }

  /** Árbol perezoso: solo carga una carpeta cuando se abre (antes se recorría todo y fallaba con carpetas sin permiso). */
  NX.mountTree = (root, pid, { start = "", onFile, onOpen, onFolder, selected } = {}) => {
    const icon = (e) => (e.type === "dir" ? "▸" : e.type === "error" ? "!" : "·");
    const load = async (container, path) => {
      container.innerHTML = '<div class="node muted"><span class="loader"></span></div>';
      let d;
      try { d = await NX.get(`/api/projects/${pid}/tree?path=${encodeURIComponent(path)}`); } catch (e) { container.innerHTML = `<div class="node err">${esc(e.message)}</div>`; return; }
      container.innerHTML = "";
      if (!d.entries.length) container.innerHTML = '<div class="node muted">(vacía)</div>';
      for (const e of d.entries) {
        const n = document.createElement("div");
        n.className = `node ${e.type}`; n.dataset.path = e.path;
        n.innerHTML = `<span class="ic">${icon(e)}</span><span>${esc(e.name)}</span>${e.sensitive ? ' <span class="badge warn" title="Archivo sensible: no se envía a la IA">🔒</span>' : ""}`;
        if (e.type === "error") { n.title = e.message || "Sin acceso"; container.appendChild(n); continue; }
        container.appendChild(n);
        if (e.type === "dir") {
          const kids = document.createElement("div"); kids.className = "kids"; kids.hidden = true;
          container.appendChild(kids);
          n.onclick = async () => {
            kids.hidden = !kids.hidden; $(".ic", n).textContent = kids.hidden ? "▸" : "▾";
            if (!kids.hidden && !kids.dataset.loaded) { kids.dataset.loaded = 1; await load(kids, e.path); }
            if (onFolder) onFolder(e.path);
          };
        } else {
          n.onclick = () => { $$(".node.sel", root).forEach((x) => x.classList.remove("sel")); n.classList.add("sel"); if (onFile) onFile(e); };
          n.ondblclick = () => onOpen && onOpen(e);
          if (selected && selected === e.path) n.classList.add("sel");
        }
      }
    };
    // Abre automáticamente la ruta inicial (p. ej. al volver desde el IDE)
    const openPath = async () => {
      await load(root, "");
      if (!start) return;
      const parts = start.split("/");
      let cur = "";
      for (const part of parts) {
        cur = cur ? cur + "/" + part : part;
        const n = $$(".node.dir", root).find((x) => x.dataset.path === cur);
        if (!n) break;
        const kids = n.nextElementSibling;
        if (kids.hidden) { kids.hidden = false; $(".ic", n).textContent = "▾"; }
        if (!kids.dataset.loaded) { kids.dataset.loaded = 1; await load(kids, cur); }
      }
      if (onFolder) onFolder(start);
    };
    openPath();
    return { reload: () => load(root, "") };
  };

  /** Lista de borradores IA con diff, aplicar y descartar (se usa en la ficha y en el IDE). */
  NX.renderGhosts = (box, pid, rows, onChange) => {
    if (!rows.length) { box.innerHTML = '<div class="empty">No hay borradores pendientes.</div>'; return; }
    box.innerHTML = rows.map((g) => `<div class="gfile" style="margin-bottom:6px"><span class="p" title="${esc(g.origin)}">${esc(g.file_path)}</span>
      <button class="btn sm" data-g="${g.id}" data-act="diff">Diff</button><button class="btn sm primary" data-g="${g.id}" data-act="apply">Aplicar</button>
      <button class="btn sm danger" data-g="${g.id}" data-act="drop">✕</button></div>`).join("");
    box.onclick = async (e) => {
      const b = e.target.closest("[data-g]"); if (!b) return;
      const gid = b.dataset.g;
      if (b.dataset.act === "diff" || b.dataset.act === "apply") {
        const g = await NX.get(`/api/ghosts/${gid}`);
        const diff = esc(g.diff).split("\n").map((l) => (l.startsWith("+") && !l.startsWith("+++") ? `<span class="add">${l}</span>` : l.startsWith("-") && !l.startsWith("---") ? `<span class="del">${l}</span>` : l.startsWith("@@") ? `<span class="hunk">${l}</span>` : l + "\n")).join("");
        const ok = await NX.modal({ title: `Borrador · ${esc(g.file_path)}`, wide: true,
          body: `<p class="muted small">Propuesto por ${esc(g.origin)} · ${NX.fmtDate(g.created_at)} ${g.is_new ? '<span class="badge info">archivo nuevo</span>' : ""}</p><div class="diff">${diff}</div>`,
          buttons: [{ label: "Cerrar", value: false, cls: "ghost" }, { label: "Aplicar al archivo (con copia de seguridad)", value: true, cls: "primary" }] });
        if (ok) { try { await NX.post(`/api/ghosts/${gid}/apply`); NX.toast("Aplicado. Hay copia en Cambios."); onChange && onChange("apply", g); } catch (err) { NX.toast(err.message, "err"); } }
      }
      if (b.dataset.act === "drop") {
        if (!(await NX.confirm({ title: "Descartar borrador", danger: true, ok: "Descartar", html: "El borrador se elimina; el archivo real no cambia." }))) return;
        await NX.del(`/api/ghosts/${gid}`); onChange && onChange("drop");
      }
    };
  };
})();
