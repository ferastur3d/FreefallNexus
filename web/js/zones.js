/* ═══════════════════════════════════════════════════════════════════════
   zones.js · Zonas de datos con el patrón LISTA → FICHA
   Tareas · Notas · Hallazgos · Informes · Agentes · Habilidades · Paquetes ·
   Modelos · Proveedores · Cascadas · Operaciones · Equipo · Ajustes
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $, $$ } = NX;
  const projLink = (id, name) => (id ? `<a href="#/projects/${id}">${esc(name || "#" + id)}</a>` : '<span class="muted">—</span>');
  const today = () => new Date().toISOString().slice(0, 10);

  // ── TAREAS ─────────────────────────────────────────────────────────────
  const TASK_FILTERS = [["abiertas", "Abiertas"], ["vencidas", "Vencidas"], ["pendiente", "Pendientes"], ["en curso", "En curso"], ["completada", "Completadas"], ["", "Todas"]];
  NX.route("tasks", async (q) => NX.list({
    zone: "tasks", title: "Tareas", icon: "✓", newLabel: "Nueva tarea", filters: TASK_FILTERS, filter: q.get("f") ?? "abiertas",
    intro: "Control de lo que está hecho y lo que falta: tareas manuales, de auditoría, de agentes y del copiloto.",
    load: (f) => NX.get("/api/tasks" + NX.qs({ status: f })),
    columns: [
      { data: "title", title: "Tarea", render: (v) => `<b>${esc(v)}</b>` },
      { data: "project_name", title: "Proyecto", render: (v, r) => projLink(r.project_id, v) },
      { data: "priority", title: "Prioridad", render: (v) => NX.badge(v) },
      { data: "status", title: "Estado", render: (v) => NX.badge(v) },
      { data: "due_date", title: "Vence", render: (v, r) => (v ? `<span class="${v < today() && r.status !== "completada" ? "badge bad" : ""}">${esc(v)}</span>` : "") },
      { data: "source", title: "Origen", render: (v) => NX.badge(v || "manual", "") },
    ],
    href: (r) => `#/tasks/${r.id}`,
    rowButtons: (r) => (r.status !== "completada" ? '<button class="btn sm" data-act="done" title="Marcar como completada">✓</button>' : ""),
    onRowButton: async (act, r, reload) => { if (act === "done") { await NX.put(`/api/tasks/${r.id}`, { ...r, status: "completada" }); NX.toast("Tarea completada."); reload(); } },
    del: { url: (r) => `/api/tasks/${r.id}`, name: (r) => r.title },
  }));
  const TASK_FIELDS = [
    { name: "title", label: "Título" },
    { name: "project_id", label: "Proyecto", type: "select", options: "projects", empty: "Sin proyecto (tarea general)" },
    { name: "priority", label: "Prioridad", type: "select", options: [["alta", "Alta"], ["media", "Media"], ["baja", "Baja"]] },
    { name: "status", label: "Estado", type: "select", options: [["pendiente", "Pendiente"], ["en curso", "En curso"], ["completada", "Completada"]] },
    { name: "due_date", label: "Fecha límite", type: "date" },
    { name: "assignee", label: "Responsable" },
    { name: "description", label: "Descripción", type: "textarea" },
  ];
  NX.route("tasks/(new|\\d+)", async (id, q) => NX.ficha({
    zone: "tasks", listTitle: "Tareas", id, endpoint: "/api/tasks", fields: TASK_FIELDS, newTitle: "Nueva tarea",
    defaults: { project_id: q.get("project") || "", priority: "media", status: "pendiente" },
    title: (t) => t.title, badges: (t) => NX.badge(t.status) + " " + NX.badge(t.priority),
    intro: (t, isNew) => (isNew ? "" : `Origen: <b>${esc(t.source || "manual")}</b> · creada ${NX.fmtDate(t.created_at)}${t.completed_at ? " · completada " + NX.fmtDate(t.completed_at) : ""}
      ${t.project_id ? ` · proyecto ${projLink(t.project_id, t.project_name)}` : ""}${t.finding_id ? ` · <a href="#/findings/${t.finding_id}">ver hallazgo que la originó</a> (al completarla se marca resuelto)` : ""}`),
    buttons: (t) => (t.status !== "completada" ? '<button class="btn" id="tDone">✓ Completar</button>' : ""),
    extra: async (t, el, reload) => { const b = $("#tDone"); if (b) b.onclick = async () => { await NX.put(`/api/tasks/${t.id}`, { ...t, status: "completada" }); NX.toast("Completada."); reload(); }; },
  }));

  // ── NOTAS ──────────────────────────────────────────────────────────────
  NX.route("notes", async () => NX.list({
    zone: "notes", title: "Notas", icon: "✎", newLabel: "Nueva nota", load: () => NX.get("/api/notes"),
    columns: [
      { data: "title", title: "Título", render: (v, r) => `${r.pinned ? "📌 " : ""}<b>${esc(v || r.content.slice(0, 70))}</b>` },
      { data: "project_name", title: "Proyecto", render: (v, r) => projLink(r.project_id, v) },
      { data: "kind", title: "Tipo", render: (v) => NX.badge(v, "") },
      { data: "updated_at", title: "Actualizada", render: (v) => NX.fmtDate(v) },
    ],
    href: (r) => `#/notes/${r.id}`, del: { url: (r) => `/api/notes/${r.id}`, name: (r) => r.title || "esta nota" },
  }));
  NX.route("notes/(new|\\d+)", async (id, q) => NX.ficha({
    zone: "notes", listTitle: "Notas", id, endpoint: "/api/notes", newTitle: "Nueva nota", defaults: { project_id: q.get("project") || "", kind: "nota" },
    title: (n) => n.title || "Nota", badges: (n) => NX.badge(n.kind, ""),
    fields: [
      { name: "project_id", label: "Proyecto", type: "select", options: "projects" }, { name: "title", label: "Título" },
      { name: "kind", label: "Tipo", type: "select", options: [["nota", "Nota"], ["decision", "Decisión"], ["idea", "Idea"], ["pendiente", "Pendiente"]] },
      { name: "pinned", label: "Fijar", type: "checkbox", text: "Fijada arriba" }, { name: "content", label: "Contenido", type: "textarea" },
    ],
  }));

  // ── HALLAZGOS ──────────────────────────────────────────────────────────
  const FIND_Q = { graves: { status: "abierto", severity: "graves" }, abierto: { status: "abierto" }, resuelto: { status: "resuelto" }, ignorado: { status: "ignorado" }, todos: { status: "" } };
  NX.route("findings", async (q) => NX.list({
    zone: "findings", title: "Hallazgos", icon: "⚠", newLabel: null, filter: q.get("f") || "abierto",
    filters: [["graves", "Graves abiertos"], ["abierto", "Abiertos"], ["resuelto", "Resueltos"], ["ignorado", "Ignorados"], ["todos", "Todos"]],
    intro: "Resultados de las auditorías estáticas. Los críticos y altos generan tareas automáticamente.",
    load: (f) => NX.get("/api/findings" + NX.qs({ ...FIND_Q[f] })).then((r) => r),
    columns: [
      { data: "severity", title: "Gravedad", render: (v) => NX.badge(v) },
      { data: "title", title: "Hallazgo", render: (v) => `<b>${esc(v)}</b>` },
      { data: "project_name", title: "Proyecto", render: (v, r) => projLink(r.project_id, v) },
      { data: "file_path", title: "Archivo", render: (v, r) => `<a class="mono small" href="#/ide/${r.project_id}?file=${encodeURIComponent(v)}&line=${r.line_number}">${esc(v)}:${r.line_number}</a>` },
      { data: "category", title: "Categoría", render: (v) => NX.badge(v, "") },
      { data: "status", title: "Estado", render: (v) => NX.badge(v) },
    ],
    href: (r) => `#/findings/${r.id}`, del: { url: (r) => `/api/findings/${r.id}`, name: (r) => r.title },
  }));
  NX.route("findings/(\\d+)", async (id) => NX.ficha({
    zone: "findings", listTitle: "Hallazgos", id, endpoint: "/api/findings", readonly: true, fields: [],
    title: (f) => f.title, badges: (f) => NX.badge(f.severity) + " " + NX.badge(f.status),
    buttons: (f) => `<a class="btn primary" href="#/ide/${f.project_id}?file=${encodeURIComponent(f.file_path)}&line=${f.line_number}">⌨ Abrir en el IDE</a>
      ${f.status === "abierto" ? '<button class="btn" data-st="resuelto">Marcar resuelto</button><button class="btn" data-st="ignorado">Ignorar</button>' : '<button class="btn" data-st="abierto">Reabrir</button>'}`,
    extra: async (f, el, reload) => {
      el.innerHTML = `<div class="grid two"><div class="panel"><dl class="kv">
        <dt>Proyecto</dt><dd>${projLink(f.project_id, f.project_name)}</dd><dt>Archivo</dt><dd class="mono">${esc(f.file_path)}:${f.line_number}</dd>
        <dt>Regla</dt><dd class="mono">${esc(f.rule_id)}</dd><dt>Tipo</dt><dd>${esc(f.finding_type)} · ${esc(f.category)}</dd><dt>Urgencia</dt><dd>${esc(f.urgency)}</dd>
        <dt>Detectado</dt><dd>${NX.fmtDate(f.created_at)}</dd><dt>Tarea</dt><dd>${f.task ? `<a href="#/tasks/${f.task.id}">${esc(f.task.title)}</a> ${NX.badge(f.task.status)}` : "—"}</dd></dl></div>
        <div class="panel"><h3 style="margin-bottom:8px">Qué hacer</h3><p>${esc(f.description)}</p><h3 style="margin:12px 0 8px">Código</h3><pre class="log">${esc(f.snippet)}</pre></div></div>`;
      $$("[data-st]").forEach((b) => (b.onclick = async () => { await NX.put(`/api/findings/${f.id}`, { status: b.dataset.st }); NX.toast("Actualizado."); reload(); }));
    },
  }));

  // ── INFORMES ───────────────────────────────────────────────────────────
  NX.route("reports", async (q) => NX.list({
    zone: "reports", title: "Informes", icon: "▤", newLabel: null,
    intro: "Auditorías y trabajos del equipo de agentes. Para generar uno, entra en un proyecto y pulsa «Auditar» o «Agentes».",
    load: () => NX.get("/api/runs" + NX.qs({ project_id: q.get("project") })),
    columns: [
      { data: "created_at", title: "Fecha", render: (v) => NX.fmtDate(v) },
      { data: "kind", title: "Tipo", render: (v) => NX.badge(v, "info") },
      { data: "project_name", title: "Proyecto", render: (v, r) => projLink(r.project_id, v) },
      { data: "goal", title: "Objetivo" }, { data: "score", title: "Salud", render: (v) => NX.score(v) },
    ],
    href: (r) => `#/reports/${r.id}`, del: { url: (r) => `/api/runs/${r.id}`, name: (r) => "el informe #" + r.id },
  }));
  NX.route("reports/(\\d+)", async (id) => NX.ficha({
    zone: "reports", listTitle: "Informes", id, endpoint: "/api/runs", readonly: true, fields: [],
    title: (r) => `${r.kind === "auditoria" ? "Auditoría" : "Informe de agentes"} · ${r.project_name || ""}`, badges: (r) => NX.score(r.score),
    buttons: (r) => `${r.project_id ? `<a class="btn" href="#/projects/${r.project_id}">Ficha del proyecto</a>` : ""}<a class="btn" href="/api/runs/${r.id}/markdown" download="informe-${r.id}.md">Descargar .md</a>`,
    extra: async (r, el) => { el.innerHTML = `<div class="panel"><p class="muted small">${esc(r.goal || "")} · ${NX.fmtDate(r.created_at)}${r.agent_name ? " · " + esc(r.agent_name) : ""}</p><div class="log" style="max-height:none">${esc(r.report || "(vacío)")}</div></div>`; },
  }));

  // ── AGENTES ────────────────────────────────────────────────────────────
  NX.route("agents", async () => NX.list({
    zone: "agents", title: "Agentes", icon: "✦", newLabel: "Nuevo agente",
    intro: "Especialistas IA que trabajan en el IDE y en los equipos de proyecto. El ámbito decide qué ven: el archivo actual, sus dependencias, la carpeta o el proyecto.",
    load: () => NX.get("/api/agents"),
    columns: [
      { data: "name", title: "Agente", render: (v) => `<b>${esc(v)}</b>` }, { data: "role", title: "Rol" },
      { data: "scope", title: "Ámbito", render: (v) => NX.badge(v, "info") }, { data: "model_name", title: "Modelo", render: (v) => esc(v || "automático") },
      { data: "skill_count", title: "Habilidades", className: "dt-right" }, { data: "enabled", title: "Activo", render: (v) => (v ? '<span class="dot on"></span>' : '<span class="dot off"></span>') },
    ],
    href: (r) => `#/agents/${r.id}`, del: { url: (r) => `/api/agents/${r.id}` },
  }));
  NX.route("agents/(new|\\d+)", async (id) => NX.ficha({
    zone: "agents", listTitle: "Agentes", id, endpoint: "/api/agents", newTitle: "Nuevo agente", defaults: { scope: "archivo_deps", enabled: 1 },
    title: (a) => a.name, badges: (a) => NX.badge(a.scope, "info"),
    intro: (a, isNew) => (!isNew && a.package ? `Creado por el paquete <b>${esc(a.package)}</b>: si desinstalas el paquete, este agente se borra.` : ""),
    fields: [
      { name: "name", label: "Nombre" }, { name: "role", label: "Rol" },
      { name: "scope", label: "Ámbito en el IDE", type: "select", options: "scopes" },
      { name: "model_id", label: "Modelo preferido", type: "select", options: "models", empty: "Automático (cascada)" },
      { name: "enabled", label: "Estado", type: "checkbox", text: "Activo" },
      { name: "description", label: "Descripción", type: "textarea" },
      { name: "instructions", label: "Instrucciones (cómo debe trabajar)", type: "code" },
      { name: "skill_ids", label: "Habilidades", type: "checklist", options: "skills" },
    ],
    afterSave: () => NX.invalidate("agents"),
  }));

  // ── HABILIDADES ────────────────────────────────────────────────────────
  NX.route("skills", async () => NX.list({
    zone: "skills", title: "Habilidades", icon: "◆", newLabel: "Nueva habilidad", load: () => NX.get("/api/skills"),
    intro: "Conocimiento reutilizable (normas, buenas prácticas, terminología) que se suma a las instrucciones de los agentes.",
    columns: [{ data: "name", title: "Habilidad", render: (v) => `<b>${esc(v)}</b>` }, { data: "category", title: "Categoría", render: (v) => NX.badge(v, "") },
      { data: "description", title: "Descripción" }, { data: "agent_count", title: "Agentes", className: "dt-right" }],
    href: (r) => `#/skills/${r.id}`, del: { url: (r) => `/api/skills/${r.id}`, warn: (r) => (r.agent_count ? `<div class="warnbox">La usan ${r.agent_count} agentes; dejarán de tenerla.</div>` : "") },
  }));
  NX.route("skills/(new|\\d+)", async (id) => NX.ficha({
    zone: "skills", listTitle: "Habilidades", id, endpoint: "/api/skills", newTitle: "Nueva habilidad", defaults: { category: "general" },
    title: (s) => s.name, fields: [{ name: "name", label: "Nombre" }, { name: "category", label: "Categoría" }, { name: "description", label: "Descripción", type: "textarea" },
      { name: "instructions", label: "Instrucciones", type: "code" }],
    extra: async (s, el) => { el.innerHTML = `<div class="panel"><h3 style="margin-bottom:8px">Agentes que la usan</h3>${s.agents.map((a) => `<a class="badge info" href="#/agents/${a.id}">${esc(a.name)}</a>`).join(" ") || '<span class="muted">Ninguno.</span>'}</div>`; },
  }));

  // ── PAQUETES (instalar / desinstalar con vista previa y confirmación) ──
  async function uninstall(slug) {
    const pv = await NX.get(`/api/packages/${slug}/uninstall-preview`);
    const li = (arr, f) => arr.map((x) => `<li>${f(x)}</li>`).join("") || "<li class='muted'>nada</li>";
    const ok = await NX.confirm({
      title: `Desinstalar «${esc(pv.name)}»`, danger: true, ok: "Desinstalar y borrar",
      html: `<p>Se borrará lo que creó este paquete al instalarse:</p>
        <div class="grid two"><div><h3>Agentes que se borran</h3><ul>${li(pv.delete_agents, (a) => esc(a.name))}</ul></div>
        <div><h3>Habilidades que se borran</h3><ul>${li(pv.delete_skills, (s) => esc(s.name))}</ul></div></div>
        ${(pv.delete_languages || []).length ? `<p>Idiomas que se quitan: <b>${pv.delete_languages.map(esc).join(", ")}</b></p>` : ""}
        ${pv.keep_skills.length ? `<div class="infobox">Se conservan (las usan otros agentes): ${pv.keep_skills.map((s) => `<b>${esc(s.name)}</b> (${s.used_by.map(esc).join(", ")})`).join("; ")}</div>` : ""}
        <p class="muted small">Los agentes que ya existían antes de instalar el paquete no se tocan.</p>`,
    });
    if (!ok) return false;
    const r = await NX.post(`/api/packages/${slug}/uninstall`);
    NX.invalidate("agents", "skills");
    NX.toast(`Desinstalado: ${r.agents_deleted} agentes y ${r.skills_deleted} habilidades borrados${r.skills_kept ? `, ${r.skills_kept} conservadas` : ""}.`);
    return true;
  }
  async function install(slug) {
    const r = await NX.post(`/api/packages/${slug}/install`);
    NX.invalidate("agents", "skills");
    NX.toast(`Instalado: ${r.agents_created} agentes nuevos${r.agents_reused ? `, ${r.agents_reused} reutilizados` : ""}, ${r.skills_created} habilidades.`);
  }
  NX.route("packages", async (q) => NX.list({
    zone: "packages", title: "Paquetes", icon: "⬢", newLabel: "Crear o importar", filter: q.get("f") || "todos",
    filters: [["todos", "Todos"], ["instalados", "Instalados"], ["sistema", "Del sistema"], ["externo", "Externos"], ["propio", "Propios"]],
    intro: "Un paquete instala de golpe un equipo de agentes y sus habilidades. Los instalados se pueden desinstalar: se borra exactamente lo que crearon.",
    load: async (f) => (await NX.get("/api/packages")).filter((p) => f === "todos" || (f === "instalados" ? p.installed : p.origin === f)),
    columns: [
      { data: "name", title: "Paquete", render: (v, r) => `<b>${esc(v)}</b><div class="small muted">${esc(r.description).slice(0, 120)}</div>` },
      { data: "category", title: "Categoría", render: (v) => NX.badge(v, "") }, { data: "origin", title: "Origen", render: (v) => NX.badge(v) },
      { data: "agents", title: "Agentes", className: "dt-right" }, { data: "skills", title: "Habilidades", className: "dt-right" },
      { data: "installed", title: "Estado", render: (v, r) => (v ? `<span class="badge ok" title="${NX.fmtDate(r.installed_at)}">instalado</span>` : '<span class="badge">disponible</span>') },
    ],
    href: (r) => `#/packages/${r.slug}`,
    rowButtons: (r) => (r.installed ? '<button class="btn sm danger" data-act="uninstall">Desinstalar</button>' : '<button class="btn sm primary" data-act="install">Instalar</button>'),
    onRowButton: async (act, r, reload) => { try { if (act === "install") await install(r.slug); else if (!(await uninstall(r.slug))) return; reload(); } catch (e) { NX.toast(e.message, "err"); } },
    del: { url: (r) => `/api/packages/${r.slug}`, can: (r) => r.origin !== "sistema" && !r.installed, warn: () => "Se elimina de la biblioteca (no afecta a agentes ya existentes)." },
    onNew: async (reload) => {
      const choice = await NX.modal({ title: "Nuevo paquete", body: "<p>¿Quieres crear un paquete con tus agentes y habilidades, o importar uno externo (archivo .json)?</p>",
        buttons: [{ label: "Importar .json", value: "import" }, { label: "Crear paquete propio", value: "create", cls: "primary" }] });
      if (choice === "create") NX.go("#/packages/new");
      if (choice === "import") {
        const res = await NX.modal({ title: "Importar paquete", body: `<div class="field"><label>Archivo</label><input type="file" id="pkFile" accept=".json"></div>
          <div class="field" style="margin-top:10px"><label>…o pega el JSON</label><textarea id="pkJson"></textarea></div>
          <label class="check" style="margin-top:10px"><input type="checkbox" id="pkInst" checked> Instalar al importar</label>`,
          buttons: [{ label: "Cancelar", value: null, cls: "ghost" }, { label: "Importar", cls: "primary", action: async (m) => {
            const f = $("#pkFile", m).files[0];
            const txt = f ? await f.text() : $("#pkJson", m).value;
            let pkg; try { pkg = JSON.parse(txt); } catch { throw new Error("El JSON no es válido."); }
            return NX.post("/api/packages/import", { package: pkg, install: $("#pkInst", m).checked });
          } }] });
        if (res) { NX.toast("Paquete importado" + (res.install ? " e instalado." : ".")); reload(); }
      }
    },
  }));
  NX.route("packages/new", async () => NX.ficha({
    zone: "packages", listTitle: "Paquetes", id: "new", endpoint: "/api/packages", newTitle: "Crear paquete propio", newId: (r) => r.slug,
    fields: [{ name: "name", label: "Nombre" }, { name: "category", label: "Categoría", default: "propio" }, { name: "tags", label: "Etiquetas (separadas por comas)" },
      { name: "description", label: "Descripción", type: "textarea" }, { name: "agent_ids", label: "Agentes incluidos", type: "checklist", options: "agents" },
      { name: "skill_ids", label: "Habilidades sueltas incluidas", type: "checklist", options: "skills" }],
  }));
  NX.route("packages/([a-z0-9-]+)", async (slug) => {
    if (slug === "new") return;
    const d = await NX.get(`/api/packages/${slug}`);
    const m = d.meta, p = d.payload;
    NX.view(`<div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / <a href="#/packages">Paquetes</a> / ficha</div>
      <h1>${esc(m.name)} ${NX.badge(m.origin)} ${m.installed ? '<span class="badge ok">instalado</span>' : ""}</h1></div><div class="spacer"></div>
      <a class="btn ghost" href="#/packages">← Volver a la lista</a>
      <a class="btn" href="/api/packages/${slug}/export" download="${slug}.json">Exportar .json</a>
      ${m.installed ? '<button class="btn danger" id="pkUn">Desinstalar</button>' : '<button class="btn primary" id="pkIn">Instalar</button>'}
      ${m.origin !== "sistema" && !m.installed ? '<button class="btn danger" id="pkDel">Borrar de la biblioteca</button>' : ""}</div>
      <div class="panel"><p>${esc(m.description)}</p><div class="btn-row">${(m.tags || []).map((t) => `<span class="badge">${esc(t)}</span>`).join("")}</div>
      <p class="muted small">Versión ${esc(m.version)} · ${esc(m.publisher)}${m.installed ? " · instalado " + NX.fmtDate(m.installed_at) : ""}</p></div>
      <div class="grid two" style="margin-top:16px">
        <div class="panel"><h3 style="margin-bottom:8px">Agentes (${(p.agents || []).length})</h3>${(p.agents || []).map((a) => `<div style="margin-bottom:10px"><b>${esc(a.name)}</b> ${NX.badge(a.scope || "proyecto", "info")}<div class="small muted">${esc(a.role || "")} · ${esc(a.description || "")}</div>${(a.skills || []).length ? `<div class="small">Habilidades: ${a.skills.map(esc).join(", ")}</div>` : ""}</div>`).join("")}</div>
        <div class="panel"><h3 style="margin-bottom:8px">Habilidades (${(p.skills || []).length})</h3>${(p.skills || []).map((s) => (Array.isArray(s) ? { name: s[0], category: s[1], description: s[2] } : s)).map((s) => `<div style="margin-bottom:10px"><b>${esc(s.name)}</b> ${NX.badge(s.category || "", "")}<div class="small muted">${esc(s.description || "")}</div></div>`).join("")}</div>
      </div>`);
    const un = $("#pkUn"), inn = $("#pkIn"), del = $("#pkDel");
    if (un) un.onclick = async () => { try { if (await uninstall(slug)) NX.render(); } catch (e) { NX.toast(e.message, "err"); } };
    if (inn) inn.onclick = (e) => NX.busy(e.currentTarget, async () => { await install(slug); NX.render(); });
    if (del) del.onclick = async () => { if (await NX.confirm({ title: "Borrar paquete", danger: true, ok: "Borrar", html: "Se elimina de la biblioteca." })) { await NX.del(`/api/packages/${slug}`); NX.go("#/packages"); } };
  });

  // ── MODELOS Y PROVEEDORES ──────────────────────────────────────────────
  NX.route("models", async () => NX.list({
    zone: "models", title: "Modelos IA", icon: "◎", newLabel: "Conectar proveedor", onNew: () => NX.go("#/providers/new"),
    headButtons: '<button class="btn" id="mdLocal" title="Busca Ollama y LM Studio en este PC">Detectar locales</button><a class="btn" href="#/ai?tab=cascadas">Cascadas por tipo</a>',
    intro: "Modelos detectados en tus proveedores. La prioridad decide el orden de la cascada automática (menor = primero).",
    load: () => NX.get("/api/models"),
    columns: [
      { data: "display_name", title: "Modelo", render: (v, r) => `<b>${esc(v)}</b><div class="small muted mono">${esc(r.model_key)}</div>` },
      { data: "provider", title: "Proveedor", render: (v, r) => `<a href="#/providers/${r.provider_id}">${esc(v)}</a> ${r.is_local ? '<span class="badge ok">local</span>' : ""}` },
      { data: "capabilities", title: "Capacidades", render: (v) => (v || []).map((c) => NX.badge(c, c === "vision" ? "vio" : "")).join(" ") },
      { data: "priority", title: "Prioridad", className: "dt-right" },
      { data: "enabled", title: "Activo", render: (v) => (v ? '<span class="dot on"></span>' : '<span class="dot off"></span>') },
    ],
    order: [[3, "asc"]], href: (r) => `#/models/${r.id}`,
    rowButtons: (r) => `<button class="btn sm" data-act="toggle">${r.enabled ? "Desactivar" : "Activar"}</button>`,
    onRowButton: async (act, r, reload) => { await NX.put(`/api/models/${r.id}`, { enabled: !r.enabled }); NX.invalidate("models"); reload(); },
    after: async () => { $("#mdLocal").onclick = (e) => NX.busy(e.currentTarget, async () => { const r = await NX.post("/api/system/discover-local"); NX.toast(`Búsqueda local terminada (${(r.results || []).length} proveedores revisados).`); NX.render(); }); },
  }));
  NX.route("models/(\\d+)", async (id) => NX.ficha({
    zone: "models", listTitle: "Modelos IA", id, endpoint: "/api/models", deletable: false,
    load: async (mid) => { const m = (await NX.get("/api/models")).find((x) => String(x.id) === String(mid)); if (!m) throw new Error("Modelo no encontrado."); return m; },
    title: (m) => m.display_name, badges: (m) => `<a class="badge info" href="#/providers/${m.provider_id}">${esc(m.provider)}</a>`,
    fields: [{ name: "display_name", label: "Nombre visible" }, { name: "priority", label: "Prioridad (menor = antes)", type: "number" }, { name: "enabled", label: "Estado", type: "checkbox", text: "Activo" },
      { name: "model_key", label: "Identificador", readonly: true }],
    afterSave: () => NX.invalidate("models"),
  }));

  const KINDS = [["openai-compatible", "Compatible OpenAI (OpenAI, OpenRouter, DeepSeek…)"], ["claude", "Anthropic Claude"], ["gemini", "Google Gemini"], ["ollama", "Ollama (local)"], ["lmstudio", "LM Studio (local)"]];
  // v1.2: la lista de proveedores vive en «IA · proveedores y claves» (catálogo + proveedores a medida).
  NX.route("providers", async () => { location.replace("#/ai"); });
  NX.route("providers/(new|\\d+)", async (id) => {
    const presets = await NX.get("/api/provider-presets");
    await NX.ficha({
      zone: "providers", listTitle: "Proveedores IA", id, endpoint: "/api/providers", newTitle: "Conectar proveedor", defaults: { kind: "openai-compatible", enabled: 1 },
      title: (p) => p.name, badges: (p) => NX.badge(p.kind, ""),
      fields: [{ name: "name", label: "Nombre" }, { name: "kind", label: "Tipo", type: "select", options: KINDS }, { name: "endpoint", label: "Endpoint" },
        { name: "api_key", label: "Clave API", type: "password", hint: id === "new" ? "Se guarda cifrada." : "Déjalo vacío para mantener la actual." },
        { name: "is_local", label: "Ubicación", type: "checkbox", text: "Es local (no sale de este PC)" }, { name: "enabled", label: "Estado", type: "checkbox", text: "Activo" }],
      transform: (b) => { if (!b.api_key) delete b.api_key; return b; },
      afterSave: () => NX.invalidate("models"),
      extraNew: async (el) => {
        el.innerHTML = `<div class="panel"><h3 style="margin-bottom:8px">Plantillas</h3><div class="btn-row">${presets.map((p, i) => `<button class="btn sm" data-pre="${i}">${esc(p.name)}</button>`).join("")}</div></div>`;
        $$("[data-pre]", el).forEach((b) => (b.onclick = () => {
          const p = presets[b.dataset.pre];
          $("[name=name]").value = p.name; $("[name=kind]").value = p.kind; $("[name=endpoint]").value = p.endpoint;
          $("[name=is_local]").checked = ["ollama", "lmstudio"].includes(p.kind);
        }));
      },
      extra: async (p, el, reload) => {
        el.innerHTML = `<div class="panel"><div class="panel-title"><h3>Modelos (${p.models.length})</h3><span class="spacer"></span><button class="btn primary sm" id="pvDisc">⟳ Detectar modelos</button></div>
          ${p.models.map((m) => `<div style="margin-bottom:6px"><a href="#/models/${m.id}">${esc(m.display_name)}</a> ${(m.capabilities || []).map((c) => NX.badge(c, c === "vision" ? "vio" : "")).join(" ")} ${m.enabled ? "" : '<span class="badge">inactivo</span>'}</div>`).join("") || '<div class="empty">Pulsa «Detectar modelos».</div>'}</div>`;
        $("#pvDisc").onclick = (e) => NX.busy(e.currentTarget, async () => { const r = await NX.post(`/api/providers/${p.id}/discover`); NX.invalidate("models"); NX.toast(`${r.models.length} modelos detectados.`); reload(); });
      },
    });
  });

  // ── CASCADAS ───────────────────────────────────────────────────────────
  NX.route("chains", async () => NX.list({
    zone: "chains", title: "Cascadas de modelos", icon: "⇣", newLabel: "Nueva cascada", load: () => NX.get("/api/chains"),
    intro: "Orden en que se prueban los modelos: si uno falla o no responde, se pasa al siguiente.",
    columns: [{ data: "name", title: "Cascada", render: (v) => `<b>${esc(v)}</b>` }, { data: "purpose", title: "Uso" },
      { data: "models", title: "Orden", render: (v) => (v || []).map((m, i) => `<span class="badge">${i + 1}. ${esc(m.display_name)}</span>`).join(" ") || '<span class="muted">automático por prioridad</span>' },
      { data: "enabled", title: "Activa", render: (v) => (v ? '<span class="dot on"></span>' : '<span class="dot off"></span>') }],
    href: (r) => `#/chains/${r.id}`, del: { url: (r) => `/api/chains/${r.id}` },
  }));
  NX.route("chains/(new|\\d+)", async (id) => {
    const models = await NX.get("/api/models");
    let picked = [];
    const paint = (el) => {
      el.innerHTML = `<div class="panel" id="chainPick"><h3 style="margin-bottom:8px">Orden de modelos</h3>
        ${picked.map((mid, i) => { const m = models.find((x) => x.id === mid); return `<div class="gfile" style="margin-bottom:6px"><span class="p">${i + 1}. ${esc(m ? m.display_name + " · " + m.provider : "#" + mid)}</span>
          <button class="btn sm" data-up="${i}">↑</button><button class="btn sm" data-dn="${i}">↓</button><button class="btn sm danger" data-rm="${i}">✕</button></div>`; }).join("") || '<p class="muted">Vacía: se usará el orden por prioridad.</p>'}
        <div class="btn-row" style="margin-top:8px"><select id="chAdd" style="width:auto">${models.filter((m) => !picked.includes(m.id)).map((m) => `<option value="${m.id}">${esc(m.display_name)} · ${esc(m.provider)}</option>`).join("")}</select>
        <button class="btn sm" id="chAddB">Añadir</button></div></div>`;
      $$("[data-up]", el).forEach((b) => (b.onclick = () => { const i = +b.dataset.up; if (i > 0) [picked[i - 1], picked[i]] = [picked[i], picked[i - 1]]; paint(el); }));
      $$("[data-dn]", el).forEach((b) => (b.onclick = () => { const i = +b.dataset.dn; if (i < picked.length - 1) [picked[i + 1], picked[i]] = [picked[i], picked[i + 1]]; paint(el); }));
      $$("[data-rm]", el).forEach((b) => (b.onclick = () => { picked.splice(+b.dataset.rm, 1); paint(el); }));
      $("#chAddB", el).onclick = () => { const v = +$("#chAdd", el).value; if (v) { picked.push(v); paint(el); } };
    };
    await NX.ficha({
      zone: "chains", listTitle: "Cascadas", id, endpoint: "/api/chains", newTitle: "Nueva cascada", defaults: { purpose: "chat", enabled: 1 },
      title: (c) => c.name, fields: [{ name: "name", label: "Nombre" }, { name: "purpose", label: "Uso", type: "select", options: [["chat", "Chat y agentes"]] }, { name: "enabled", label: "Estado", type: "checkbox", text: "Activa" }],
      transform: (b) => ({ ...b, model_ids: picked }),
      extra: async (c, el) => { picked = (c.models || []).map((m) => m.id); paint(el); },
      extraNew: async (el) => paint(el),
    });
  });

  // ── OPERACIONES (registro de todo lo que se hace en el PC) ─────────────
  const OP_FILTERS = [["pendiente", "Por aprobar"], ["hoy", "Hoy"], ["hecho", "Hechas"], ["error", "Con error"], ["rechazado", "Rechazadas"], ["", "Todas"]];
  NX.route("operations", async (q) => {
    const catalog = await NX.get("/api/copilot/tools");
    await NX.list({
      zone: "operations", title: "Operaciones", icon: "⚡", newLabel: "Nueva operación", filters: OP_FILTERS, filter: q.get("f") ?? "",
      intro: "Registro de cada acción sobre el PC y la base de datos: qué se propuso, quién la aprobó y su resultado.",
      load: async (f) => {
        const rows = await NX.get("/api/actions" + NX.qs({ status: f === "hoy" ? "" : f }));
        return f === "hoy" ? rows.filter((r) => (r.executed_at || r.created_at || "").slice(0, 10) === today()) : rows;
      },
      columns: [
        { data: "id", title: "#", className: "dt-right" }, { data: "created_at", title: "Fecha", render: (v) => NX.fmtDate(v) },
        { data: "source", title: "Origen", render: (v) => NX.badge(v, "") }, { data: "tool", title: "Acción", render: (v) => `<span class="mono">${esc(v)}</span>` },
        { data: "risk", title: "Riesgo", render: (v) => NX.badge(v) }, { data: "status", title: "Estado", render: (v) => NX.badge(v) },
        { data: "reason", title: "Motivo", render: (v) => esc((v || "").slice(0, 90)) },
      ],
      order: [], href: (r) => `#/operations/${r.id}`,
      del: { url: (r) => `/api/actions/${r.id}`, can: (r) => r.status !== "ejecutando", name: (r) => `la operación #${r.id}`, warn: () => "Solo se borra del registro." },
      onNew: async (reload) => {
        const res = await NX.modal({ title: "Nueva operación", wide: true,
          body: `<div class="form"><div class="field"><label>Herramienta</label><select id="opTool">${catalog.map((t) => `<option value="${t.tool}">${t.tool} · ${t.risk}</option>`).join("")}</select></div>
            <div class="field"><label>Motivo</label><input type="text" id="opWhy" value="Lanzada a mano"></div>
            <div class="field wide"><label>Argumentos (JSON)</label><textarea id="opArgs">{}</textarea><span class="hint" id="opHint"></span></div></div>`,
          onOpen: (m) => { const h = () => { const t = catalog.find((x) => x.tool === $("#opTool", m).value); $("#opHint", m).textContent = "Formato: " + t.args; }; $("#opTool", m).onchange = h; h(); },
          buttons: [{ label: "Cancelar", value: null, cls: "ghost" }, { label: "Ejecutar", cls: "primary", action: async (m) => {
            let args; try { args = JSON.parse($("#opArgs", m).value || "{}"); } catch { throw new Error("Los argumentos no son JSON válido."); }
            const tool = $("#opTool", m).value, t = catalog.find((x) => x.tool === tool);
            if (t.risk !== "lectura" && !(await NX.confirm({ title: "Confirmar operación", ok: "Sí, ejecutar", html: `<div class="warnbox">Se ejecutará <b>${esc(tool)}</b> (${esc(t.risk)}) en este PC.</div><pre class="log" style="margin-top:8px">${esc(JSON.stringify(args, null, 2))}</pre>` }))) return false;
            return NX.post("/api/actions/run", { tool, args, reason: $("#opWhy", m).value, confirmed: true, source: "operaciones" });
          } }] });
        if (res) { NX.toast(`Operación #${res.id}: ${res.status}`); NX.go(`#/operations/${res.id}`); }
      },
    });
  });
  NX.route("operations/(\\d+)", async (id) => NX.ficha({
    zone: "operations", listTitle: "Operaciones", id, endpoint: "/api/actions", readonly: true, fields: [], canDelete: (a) => a.status !== "ejecutando",
    title: (a) => `#${a.id} · ${a.tool}`, badges: (a) => NX.badge(a.risk) + " " + NX.badge(a.status),
    buttons: (a) => (a.status === "pendiente" ? '<button class="btn danger" id="opRej">Rechazar</button><button class="btn primary" id="opOk">Aprobar y ejecutar</button>'
      : ["hecho", "error"].includes(a.status) ? `${a.status === "error" ? '<button class="btn primary" id="opDiag" title="La IA de tu cascada lee el error y explica cómo arreglarlo">🩺 Analizar error</button>' : ""}<button class="btn" id="opAgain">Repetir</button>` : ""),
    extra: async (a, el, reload) => {
      el.innerHTML = `<div class="grid two"><div class="panel"><dl class="kv"><dt>Origen</dt><dd>${esc(a.source)}</dd><dt>Sesión</dt><dd>${esc(a.session_id)}</dd>
        <dt>Propuesta</dt><dd>${NX.fmtDate(a.created_at)}</dd><dt>Ejecutada</dt><dd>${NX.fmtDate(a.executed_at) || "—"}</dd><dt>Motivo</dt><dd>${esc(a.reason)}</dd></dl>
        <h3 style="margin:12px 0 8px">Argumentos</h3><pre class="log">${esc(NX.pretty(a.args))}</pre></div>
        <div class="panel"><h3 style="margin-bottom:8px">Resultado</h3><pre class="log">${esc(NX.pretty(a.result) || "—")}</pre></div></div>`;
      const ok = $("#opOk"), rej = $("#opRej"), again = $("#opAgain"), diag = $("#opDiag");
      if (diag) diag.onclick = () => NX.diagnose("action", a.id, diag);
      if (ok) ok.onclick = async () => {
        if (a.risk === "alto" && !(await NX.confirm({ title: "Confirmar", ok: "Ejecutar", html: `<div class="warnbox">Se ejecutará <b>${esc(a.tool)}</b> en este PC.</div>` }))) return;
        await NX.busy(ok, () => NX.post(`/api/actions/${a.id}/approve`)); NX.refreshStatus(); reload();
      };
      if (rej) rej.onclick = async () => { await NX.post(`/api/actions/${a.id}/reject`); NX.refreshStatus(); reload(); };
      if (again) again.onclick = async () => {
        if (!(await NX.confirm({ title: "Repetir operación", ok: "Repetir", html: `Se volverá a ejecutar <b>${esc(a.tool)}</b> con los mismos argumentos.` }))) return;
        const r = await NX.post("/api/actions/run", { tool: a.tool, args: NX.json(a.args), reason: `Repetición de #${a.id}`, confirmed: true, source: "operaciones" });
        NX.go(`#/operations/${r.id}`);
      };
    },
  }));

  // ── EQUIPO ─────────────────────────────────────────────────────────────
  NX.route("team", async () => {
    const st = await NX.get("/api/team/status");
    if (!st.enabled) {
      NX.view(`<div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / Equipo</div><h1>Equipo</h1></div></div>
        <div class="panel"><p>El modo equipo está <b>desactivado</b>: Nexus solo atiende desde este ordenador. Actívalo para que otras personas de tu red entren con usuario y contraseña (el control del PC sigue reservado a administración).</p>
        <div class="form" style="max-width:640px"><div class="field"><label>Usuario administrador</label><input type="text" id="tbU" value="admin"></div>
        <div class="field"><label>Nombre visible</label><input type="text" id="tbN" value="Administrador"></div>
        <div class="field"><label>Contraseña (mín. 12)</label><input type="password" id="tbP"></div></div>
        <button class="btn primary" id="tbGo" style="margin-top:12px">Activar modo equipo</button>
        <p class="muted small">Después arranca con <span class="mono">start_network.bat</span> para escuchar en la red local.</p></div>`);
      $("#tbGo").onclick = (e) => NX.busy(e.currentTarget, async () => {
        const r = await NX.post("/api/team/bootstrap", { username: $("#tbU").value, display_name: $("#tbN").value, password: $("#tbP").value });
        localStorage.setItem("nx_token", r.token); NX.toast("Modo equipo activado."); NX.render();
      });
      return;
    }
    await NX.list({
      zone: "team", title: "Equipo", icon: "☺", newLabel: "Nuevo usuario", load: () => NX.get("/api/team/users"),
      headButtons: '<a class="btn" href="#/team/invitations">✉ Invitaciones</a><button class="btn" id="tmOut">Cerrar sesión</button>',
      columns: [{ data: "username", title: "Usuario", render: (v) => `<b>${esc(v)}</b>` }, { data: "display_name", title: "Nombre" }, { data: "role", title: "Rol", render: (v) => NX.badge(v, "info") },
        { data: "projects", title: "Proyectos", className: "dt-right" }, { data: "active", title: "Activo", render: (v) => (v ? '<span class="dot on"></span>' : '<span class="dot off"></span>') },
        { data: "last_login", title: "Último acceso", render: (v) => NX.fmtDate(v) }],
      href: (r) => `#/team/${r.id}`, del: { url: (r) => `/api/team/users/${r.id}`, name: (r) => r.username },
      after: async () => { $("#tmOut").onclick = async () => { await NX.post("/api/auth/logout"); localStorage.removeItem("nx_token"); NX.loginDialog(); }; },
    });
  });
  const ROLE_OPTS = [["admin", "Administración (todo, incluido el PC)"], ["manager", "Responsable (todos los proyectos)"], ["developer", "Desarrollo (proyectos asignados)"], ["viewer", "Solo lectura"]];
  NX.route("team/(new|\\d+)", async (id) => {
    const projects = await NX.options("projects");
    const folders = await NX.get("/api/folders");
    let members = [];
    await NX.ficha({
      zone: "team", listTitle: "Equipo", id, newTitle: "Nuevo usuario", defaults: { role: "developer", active: 1 },
      endpoint: "/api/team/users", load: (uid) => NX.get(`/api/team/users/${uid}`), title: (u) => u.username, badges: (u) => NX.badge(u.role, "info"),
      fields: [{ name: "username", label: "Usuario", readonly: id !== "new" }, { name: "display_name", label: "Nombre" }, { name: "email", label: "Correo" },
        { name: "role", label: "Rol", type: "select", options: ROLE_OPTS }, { name: "active", label: "Estado", type: "checkbox", text: "Activo" },
        ...(id === "new" ? [{ name: "password", label: "Contraseña (mín. 12)", type: "password" }] : [])],
      transform: (b) => ({ ...b, members: $$("#tmMembers select[data-p]").filter((s) => s.value).map((s) => ({ project_id: +s.dataset.p, permission: s.value })),
        folders: $$("#tmMembers select[data-f]").filter((s) => s.value).map((s) => ({ folder_id: +s.dataset.f, permission: s.value })) }),
      extra: async (u, el) => {
        members = u.members || [];
        const perm = (pid) => (members.find((m) => m.project_id === pid) || {}).permission || "";
        const fperm = (fid) => ((u.folders || []).find((m) => m.folder_id === fid) || {}).permission || "";
        const sel = (attr, id, v) => `<select ${attr}="${id}"><option value="">Sin acceso</option><option value="read" ${v === "read" ? "selected" : ""}>Lectura</option><option value="write" ${v === "write" ? "selected" : ""}>Escritura</option></select>`;
        el.innerHTML = `<div class="panel" id="tmMembers"><h3 style="margin-bottom:8px">Acceso a carpetas completas</h3>
          <p class="muted small">Dar acceso a una carpeta del sistema da acceso a todos los proyectos que contiene, también a los que se creen después.</p>
          <div class="grid three">${folders.map((f) => `<div class="field"><label>🗀 ${esc(f.label)}</label>${sel("data-f", f.id, fperm(f.id))}</div>`).join("") || '<p class="muted">No hay carpetas del sistema. <a href="#/folders">Añadir</a></p>'}</div>
          <h3 style="margin:14px 0 8px">Acceso a proyectos</h3><p class="muted small">Solo aplica a Desarrollo y Solo lectura; Administración y Responsable ven todo.</p>
          <div class="grid three">${projects.map(([pid, n]) => `<div class="field"><label>${esc(n)}</label>${sel("data-p", pid, perm(pid))}</div>`).join("")}</div></div>`;
      },
    });
  });

  // ── AJUSTES ────────────────────────────────────────────────────────────
  NX.route("settings", async () => {
    const s = await NX.get("/api/settings");
    const langs = await NX.get("/api/i18n");
    const fields = [
      { name: "language", label: "Idioma de la interfaz y del copiloto", type: "select", options: langs.languages.map((l) => [l.code, l.name]),
        hint: "Castellano e inglés vienen de serie. Otros idiomas se instalan con los paquetes." },
      { name: "autonomy", label: "Autonomía del copiloto", type: "select", options: [["manual", "Manual: solo consultas sin preguntar"], ["asistido", "Asistido: también tareas y notas sin preguntar"]],
        hint: "Las acciones de riesgo alto (comandos, archivos, teclado/ratón, Freefall real) siempre piden confirmación." },
      { name: "shell", label: "Consola para comandos", type: "select", options: [["powershell", "PowerShell"], ["cmd", "CMD"]] },
      { name: "command_timeout", label: "Tiempo máximo por comando (s)", type: "number" },
      { name: "max_context_files", label: "Máx. archivos de contexto para agentes", type: "number" },
      { name: "max_file_chars", label: "Máx. caracteres por archivo para IA", type: "number" },
      { name: "freefall_provider", label: "Modelo de Freefall", placeholder: "vacío = el primer modelo con visión (p. ej. anthropic:claude-sonnet-5-5)",
        hint: "proveedor:modelo, o solo el proveedor (gemini, claude, openai, openrouter, ollama) y Nexus elige su mejor modelo de la cascada." },
      { name: "freefall_decider", label: "Comprobador de seguridad de Freefall", placeholder: "local", hint: "local (sin conexión, recomendado) · structured:&lt;proveedor&gt; · openai:&lt;modelo&gt;" },
      { name: "freefall_max_turns", label: "Turnos máximos de Freefall", type: "number" },
      { name: "freefall_python", label: "Python para Freefall", placeholder: "vacío = el mismo de Nexus", wide: true },
      { name: "exclude_dirs", label: "Carpetas que no se indexan (separadas por comas)", wide: true },
      { name: "exclude_extensions", label: "Extensiones que no se indexan", wide: true },
      { name: "allowed_hosts", label: "Nombres para abrir Nexus en la red (modo equipo)", placeholder: "p. ej. mipc.local, oficina-pc", wide: true,
        hint: "Las IP y el nombre de este equipo ya se aceptan. Cualquier otro nombre se rechaza para que ninguna web pueda suplantar a Nexus." },
    ];
    const vals = { ...s, exclude_dirs: (s.exclude_dirs || []).join(", "), exclude_extensions: (s.exclude_extensions || []).join(", "), allowed_hosts: (s.allowed_hosts || []).join(", ") };
    NX.view(`<div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / Ajustes</div><h1>Ajustes</h1></div><div class="spacer"></div><button class="btn primary" id="stSave">Guardar</button></div>
      <div class="panel" id="stForm">${await NX.renderForm(fields, vals)}</div>
      <div class="grid two" style="margin-top:16px"><div class="panel"><h3 style="margin-bottom:8px">Sistema</h3><dl class="kv"><dt>Versión</dt><dd>${esc(s.version)}</dd>
        <dt>PHP para auditoría</dt><dd>${(s.php || []).map((p) => `<div class="mono small">${esc(p)}</div>`).join("") || '<span class="muted">no encontrado (la auditoría PHP usa solo reglas)</span>'}</dd>
        <dt>Modo equipo</dt><dd>${s.team_mode ? '<span class="badge ok">activo</span>' : '<a href="#/team">desactivado</a>'}</dd></dl></div>
        <div class="panel"><h3 style="margin-bottom:8px">Accesos</h3><div class="btn-row"><a class="btn" href="#/ai">Proveedores IA</a><a class="btn" href="#/ai?tab=cascadas">Cascadas</a><a class="btn" href="#/folders">Carpetas del sistema</a><a class="btn" href="#/team">Equipo</a><a class="btn" href="#/freefall">Freefall</a></div>
        <h3 style="margin:14px 0 8px">Idiomas instalados</h3><ul class="clean">${langs.languages.map((l) => `<li>${esc(l.name)} <span class="muted small">${esc(l.code)} · ${esc(l.source)}</span></li>`).join("")}</ul></div></div>`);
    $("#stSave").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const b = NX.readForm($("#stForm"), fields);
      b.exclude_dirs = b.exclude_dirs.split(",").map((x) => x.trim()).filter(Boolean);
      b.exclude_extensions = b.exclude_extensions.split(",").map((x) => x.trim()).filter(Boolean);
      b.allowed_hosts = b.allowed_hosts.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
      await NX.post("/api/settings", b); NX.toast("Ajustes guardados."); NX.refreshStatus();
      if (b.language && b.language !== NX.lang) { localStorage.setItem("nx_lang", b.language); location.reload(); }
    });
  });
})();
