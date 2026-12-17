/* ═══════════════════════════════════════════════════════════════════════
   pc.js · Control del PC (Windows) y motor Freefall
   Todo lo que cambia algo en el PC pasa por /api/actions/run con
   confirmed=true DESPUÉS de un diálogo de confirmación, y queda registrado
   en Operaciones. Las consultas (info, procesos, ventanas) no piden permiso.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $, $$ } = NX;

  /** Ejecuta una herramienta del copiloto con confirmación previa. Devuelve la operación registrada. */
  NX.runTool = async (tool, args, { title, html, reason, source = "control-pc", skipConfirm = false } = {}) => {
    const fluid = ["launch_app", "open_path", "open_url", "type_text", "hotkey", "click", "activate_window", "click_control", "set_control_text"];
    if (!skipConfirm && !fluid.includes(tool)) {
      const ok = await NX.confirm({ title: title || "Confirmar acción en el PC", ok: "Sí, ejecutar",
        html: (html || `<div class="warnbox">Se ejecutará <b>${esc(tool)}</b> en este ordenador.</div>`) + `<pre class="log" style="margin-top:10px">${esc(JSON.stringify(args, null, 2))}</pre>` });
      if (!ok) return null;
    }
    const r = await NX.post("/api/actions/run", { tool, args, reason: reason || "Desde la interfaz", confirmed: true, source });
    const res = NX.json(r.result);
    if (r.status === "error") NX.toast((res && res.error) || "La acción falló.", "err");
    NX.refreshStatus();
    return { ...r, result: res };
  };

  // ── CONTROL PC ─────────────────────────────────────────────────────────
  const PC_TABS = [["agente", "✦ Agente"], ["sistema", "Sistema"], ["consola", "Consola"], ["abrir", "Abrir y lanzar"], ["procesos", "Procesos"], ["ventanas", "Ventanas"], ["pantalla", "Pantalla"]];
  NX.route("pc", async (q) => {
    const tab = q.get("tab") || "agente";
    const st = await NX.get("/api/pc/status");
    NX.view(`<div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / Control PC</div>
      <h1><span style="color:var(--cyan)">⌘</span> Control del PC</h1><div class="muted small">${esc(st.os)}</div></div><div class="spacer"></div>
      ${st.supported ? `<span class="badge ok">Escritorio: ${esc(st.backend)}</span>` : `<span class="badge warn" title="${esc(st.message || "")}">Escritorio no disponible</span>`}
      <a class="btn primary" href="/static/remote.html" target="_blank">🖱 Control remoto</a><a class="btn" href="#/operations">Registro de operaciones</a><a class="btn primary" href="#/freefall">◉ Freefall</a></div>
      ${st.supported ? "" : `<div class="warnbox" style="margin-bottom:14px">${esc(st.message || "")}</div>`}
      <nav class="tabs">${PC_TABS.map(([k, l]) => `<a href="#/pc?tab=${k}" class="${k === tab ? "active" : ""}">${l}</a>`).join("")}</nav><div id="pcTab"></div>`);
    await PC[tab]($("#pcTab"), st);
  });

  const PC = {
    // Chat agéntico dedicado al PC (conversación propia "pc"): investiga con lectura y propone acciones.
    async agente(box) {
      box.innerHTML = '<div class="chat-host pc-chat" id="pcChat"></div>';
      await NX.mountChat($("#pcChat"), {
        session: "pc", title: "Agente del PC", projectSelect: false,
        placeholder: "¿Qué hago en el PC? «limpia la carpeta Descargas de instaladores viejos», «abre Excel con el último informe», «qué ocupa más en C:»…",
        greeting: "Soy el agente del PC. Primero miro (procesos, ventanas, archivos, sistema) y luego te propongo las acciones; cuando las apruebas, sigo yo solo hasta terminar. Para tareas visuales en programas sin API uso Freefall.",
      });
    },

    async sistema(box) {
      const i = await NX.get("/api/pc/info");
      box.innerHTML = `<div class="kpis" style="margin-bottom:16px">
          <div class="kpi"><div class="n">${i.cpu_percent ?? "—"}%</div><div class="l">CPU (${i.cpus ?? "?"} <span>núcleos</span>)</div></div>
          <div class="kpi"><div class="n">${i.ram_used_percent ?? "—"}%</div><div class="l"><span>RAM usada de</span> ${i.ram_total_gb ?? "?"} GB</div></div>
          <a class="kpi" href="#/pc?tab=procesos"><div class="n">⇢</div><div class="l">Procesos</div></a>
          <a class="kpi" href="#/pc?tab=ventanas"><div class="n">⇢</div><div class="l">Ventanas</div></a></div>
        <div class="grid two"><div class="panel"><h3 style="margin-bottom:8px">Equipo</h3><dl class="kv"><dt>Sistema</dt><dd>${esc(i.os)}</dd><dt>Usuario</dt><dd>${esc(i.user)}</dd>
          <dt>Carpeta personal</dt><dd class="mono">${esc(i.home)}</dd><dt>Espacio de trabajo</dt><dd class="mono">${esc(i.workspace)}</dd><dt>Python</dt><dd>${esc(i.python)}</dd></dl></div>
          <div class="panel"><h3 style="margin-bottom:8px">Discos</h3>${(i.disks || []).map((d) => {
            const used = d.total_gb ? Math.round(100 - (d.free_gb / d.total_gb) * 100) : 0;
            return `<div style="margin-bottom:10px"><div class="small"><b>${esc(d.mount)}</b> <span class="muted">${d.free_gb} GB <span>libres de</span> ${d.total_gb} GB</span></div>
              <div style="height:6px;border-radius:4px;background:rgba(80,200,255,.1);margin-top:4px"><div style="height:6px;border-radius:4px;width:${used}%;background:${used > 90 ? "var(--red)" : "linear-gradient(90deg,var(--cyan),var(--violet))"}"></div></div></div>`;
          }).join("") || '<span class="muted">—</span>'}</div></div>`;
    },

    async consola(box) {
      const s = await NX.get("/api/settings");
      box.innerHTML = `<div class="panel"><div class="form">
          <div class="field wide"><label>Comando</label><textarea id="ccCmd" style="min-height:90px" placeholder="Get-ChildItem $HOME\\Desktop | Select-Object Name, Length"></textarea></div>
          <div class="field"><label>Consola</label><select id="ccShell"><option value="powershell">PowerShell</option><option value="cmd">CMD</option></select></div>
          <div class="field"><label>Carpeta de trabajo</label><input type="text" id="ccCwd" placeholder="vacío = espacio de trabajo de Nexus"></div></div>
        <div class="btn-row" style="margin-top:12px"><button class="btn primary" id="ccRun">▶ Ejecutar (pide confirmación)</button>
        <span class="muted small">Tiempo máximo ${s.command_timeout}s. Los comandos destructivos (formatear, borrar carpetas del sistema…) están bloqueados.</span></div></div>
        <div class="panel"><div class="panel-title"><h3>Salida</h3><span class="spacer"></span><span id="ccMeta" class="small muted"></span></div><div class="log" id="ccOut">—</div></div>`;
      $("#ccShell").value = s.shell || "powershell";
      $("#ccRun").onclick = (e) => NX.busy(e.currentTarget, async () => {
        const command = $("#ccCmd").value.trim(); if (!command) return;
        const r = await NX.runTool("run_command", { command, shell: $("#ccShell").value, cwd: $("#ccCwd").value || null }, { reason: "Consola de Control PC" });
        if (!r) return;
        const o = r.result || {};
        $("#ccMeta").innerHTML = `<a href="#/operations/${r.id}">operación #${r.id}</a> · código ${o.exit_code ?? "—"} · ${o.seconds ?? "?"}s`;
        $("#ccOut").textContent = (o.stdout || "") + (o.stderr ? "\n[stderr]\n" + o.stderr : "") + (o.error ? "\n" + o.error : "") || "(sin salida)";
      });
    },

    async abrir(box) {
      box.innerHTML = `<div class="grid two">
        <div class="panel"><h3 style="margin-bottom:8px">Abrir web, archivo o carpeta</h3><div class="field"><input type="text" id="opT" placeholder="https://…  ·  C:\\Users\\…\\informe.pdf  ·  D:\\proyectos"></div>
          <div class="btn-row" style="margin-top:10px"><button class="btn primary" id="opGo">Abrir</button></div></div>
        <div class="panel"><h3 style="margin-bottom:8px">Lanzar aplicación</h3><div class="form"><div class="field"><label>Aplicación</label><input type="text" id="apA" placeholder="notepad · code · excel · calc · ruta\\programa.exe"></div>
          <div class="field"><label>Argumentos</label><input type="text" id="apArgs"></div></div>
          <div class="btn-row" style="margin-top:10px"><button class="btn primary" id="apGo">Lanzar</button>${["notepad", "calc", "explorer", "code"].map((a) => `<button class="btn sm" data-app="${a}">${a}</button>`).join("")}</div></div>
        <div class="panel"><h3 style="margin-bottom:8px">Crear o guardar un archivo</h3><div class="form"><div class="field wide"><label>Ruta</label><input type="text" id="wfP" placeholder="C:\\Users\\…\\Documentos\\nota.txt"></div>
          <div class="field wide"><label>Contenido</label><textarea id="wfC"></textarea></div><div class="field"><label class="check"><input type="checkbox" id="wfO"> Sobrescribir si existe (se guarda copia)</label></div></div>
          <div class="btn-row" style="margin-top:10px"><button class="btn primary" id="wfGo">Guardar archivo</button></div></div>
        <div class="panel"><h3 style="margin-bottom:8px">Explorar una carpeta</h3><div class="field"><input type="text" id="ldP" placeholder="vacío = carpeta personal"></div>
          <div class="btn-row" style="margin-top:10px"><button class="btn" id="ldGo">Listar</button></div><div id="ldOut" class="small mono" style="margin-top:10px;max-height:300px;overflow:auto"></div></div></div>`;
      $("#opGo").onclick = () => { const t = $("#opT").value.trim(); if (t) NX.runTool(/^https?:/i.test(t) ? "open_url" : "open_path", /^https?:/i.test(t) ? { url: t } : { path: t }, { reason: "Abrir desde Control PC" }); };
      const launch = (app, args = "") => NX.runTool("launch_app", { app, args }, { reason: "Lanzar desde Control PC" });
      $("#apGo").onclick = () => $("#apA").value.trim() && launch($("#apA").value.trim(), $("#apArgs").value);
      $$("[data-app]").forEach((b) => (b.onclick = () => launch(b.dataset.app)));
      $("#wfGo").onclick = async () => {
        const r = await NX.runTool("write_file", { path: $("#wfP").value.trim(), content: $("#wfC").value, overwrite: $("#wfO").checked }, { reason: "Guardar desde Control PC" });
        if (r && r.status === "hecho") NX.toast("Archivo guardado: " + (r.result.path || ""));
      };
      $("#ldGo").onclick = async () => {
        const r = await NX.runTool("list_dir", { path: $("#ldP").value.trim() }, { skipConfirm: true, reason: "Explorar desde Control PC" });
        const d = r && r.result;
        $("#ldOut").innerHTML = d && d.entries ? `<div class="muted">${esc(d.path)}</div>` + d.entries.map((e) => `<div>${e.type === "dir" ? "📁" : "·"} ${esc(e.name)} ${e.size != null ? `<span class="muted">${NX.fmtSize(e.size)}</span>` : ""}</div>`).join("") : esc(JSON.stringify(d));
      };
    },

    async procesos(box) {
      box.innerHTML = `<div class="panel list-wrap"><table class="display no-click"></table></div>`;
      const data = await NX.get("/api/pc/processes");
      const dt = new DataTable($("table", box), { data, order: [[2, "desc"]], language: NX.dtLang, pageLength: 50, columns: [
        { data: "pid", title: "PID" }, { data: "name", title: "Proceso", render: (v) => `<b>${esc(v)}</b>` }, { data: "mem_mb", title: "Memoria (MB)", className: "dt-right" },
        { data: "user", title: "Usuario", render: (v) => esc(v) }, { data: null, title: "", orderable: false, render: () => '<button class="btn sm danger" data-kill>Terminar</button>' }] });
      NX.onLeave(() => dt.destroy());
      $("tbody", box).onclick = async (e) => {
        if (!e.target.closest("[data-kill]")) return;
        const p = dt.row(e.target.closest("tr")).data();
        const r = await NX.runTool("kill_process", { pid: p.pid }, { title: "Terminar proceso", html: `<div class="dangerbox">Se cerrará <b>${esc(p.name)}</b> (PID ${p.pid}). Puede perder trabajo sin guardar.</div>` });
        if (r && r.status === "hecho") { NX.toast("Proceso terminado."); NX.render(); }
      };
    },

    async ventanas(box, st) {
      if (!st.supported) { box.innerHTML = `<div class="empty">${esc(st.message || "No disponible.")}</div>`; return; }
      const wins = await NX.get("/api/pc/windows");
      box.innerHTML = `<div class="grid two"><div class="panel list-wrap"><table class="display no-click"></table></div><div class="panel" id="wnDetail"><div class="empty">Elige una ventana para ver sus controles (UI Automation).</div></div></div>`;
      const dt = new DataTable($("table", box), { data: wins, order: [], language: NX.dtLang, columns: [{ data: "title", title: "Ventana", render: (v) => esc(v) },
        { data: null, title: "", orderable: false, render: () => '<div class="row-actions"><button class="btn sm" data-ins>Inspeccionar</button><button class="btn sm primary" data-act>Activar</button></div>' }] });
      NX.onLeave(() => dt.destroy());
      $("tbody", box).onclick = async (e) => {
        const tr = e.target.closest("tr"); if (!tr) return;
        const w = dt.row(tr).data();
        if (e.target.closest("[data-act]")) await NX.runTool("activate_window", { title: w.title }, { reason: "Activar ventana" });
        if (e.target.closest("[data-ins]")) inspect(w.title);
      };
      const inspect = async (title) => {
        const d = $("#wnDetail"); d.innerHTML = '<span class="loader"></span>';
        try {
          const r = await NX.get("/api/pc/inspect?title=" + encodeURIComponent(title));
          d.innerHTML = `<div class="panel-title"><h3>${esc(r.window)}</h3></div>
            <div class="form" style="margin-bottom:10px"><div class="field"><label>Escribir en el control elegido</label><input type="text" id="wnText"></div></div>
            <div style="max-height:55vh;overflow:auto">${r.controls.map((c, i) => `<div class="gfile" style="margin-bottom:4px"><span class="p">${esc(c.type)} · <b>${esc(c.name)}</b></span>
              ${c.enabled ? `<button class="btn sm" data-c="${i}" data-a="click">Pulsar</button><button class="btn sm" data-c="${i}" data-a="text">Escribir</button>` : '<span class="badge">inactivo</span>'}</div>`).join("") || '<div class="empty">Sin controles con nombre.</div>'}</div>`;
          $$("[data-c]", d).forEach((b) => (b.onclick = () => {
            const c = r.controls[+b.dataset.c];
            if (b.dataset.a === "click") NX.runTool("click_control", { title: r.window, name: c.name }, { reason: "Pulsar control" });
            else NX.runTool("set_control_text", { title: r.window, name: c.name, text: $("#wnText").value }, { reason: "Escribir en control" });
          }));
        } catch (err) { d.innerHTML = `<div class="dangerbox">${esc(err.message)}</div>`; }
      };
    },

    async pantalla(box, st) {
      box.innerHTML = `<div class="panel"><div class="panel-title"><h3>Captura de pantalla</h3><span class="spacer"></span><button class="btn primary" id="scGo" ${st.supported ? "" : "disabled"}>📷 Capturar</button></div>
        <p class="muted small">La captura se guarda solo en este PC (data/captures, se guardan las 30 últimas).</p><div id="scOut"></div></div>
        <div class="panel"><h3 style="margin-bottom:8px">Teclado y ratón</h3><div class="form">
          <div class="field"><label>Escribir texto en la ventana activa</label><input type="text" id="kbT"></div>
          <div class="field"><label>Atajo (teclas separadas por +)</label><input type="text" id="kbH" placeholder="ctrl+s"></div>
          <div class="field"><label>Clic en coordenadas (x,y)</label><input type="text" id="msXY" placeholder="800,450"></div></div>
          <div class="btn-row" style="margin-top:10px"><button class="btn" id="kbTGo">Escribir</button><button class="btn" id="kbHGo">Pulsar atajo</button><button class="btn" id="msGo">Hacer clic</button></div></div>`;
      $("#scGo").onclick = (e) => NX.busy(e.currentTarget, async () => { const r = await NX.post("/api/pc/screenshot"); $("#scOut").innerHTML = `<img class="shot" src="${r.url}?t=${Date.now()}">`; });
      $("#kbTGo").onclick = () => NX.runTool("type_text", { text: $("#kbT").value }, { reason: "Teclado" });
      $("#kbHGo").onclick = () => NX.runTool("hotkey", { keys: $("#kbH").value.split("+").map((k) => k.trim().toLowerCase()).filter(Boolean) }, { reason: "Atajo de teclado" });
      $("#msGo").onclick = () => { const [x, y] = $("#msXY").value.split(",").map((n) => parseInt(n, 10)); if (!isNaN(x) && !isNaN(y)) NX.runTool("click", { x, y }, { reason: "Clic de ratón" }); };
    },
  };

  // ── FREEFALL ───────────────────────────────────────────────────────────
  NX.route("freefall", async () => {
    const st = await NX.get("/api/freefall/status");
    await NX.list({
      zone: "freefall", title: "Freefall · agente que usa el PC", icon: "◉", newLabel: "Nueva tarea para Freefall",
      headButtons: '<button class="btn" id="ffDoctor">Diagnóstico</button><button class="btn" id="ffDesk" title="Abre la app original de Freefall (voz y pantalla)">App de escritorio</button>',
      intro: `${st.installed ? `<span class="badge ok">${esc(st.version)}</span>` : `<span class="badge bad">motor no disponible</span> ${esc(st.detail || "")}`}
        · modelo: <b>${esc(st.provider || "el primero con visión de tus proveedores")}</b> · comprobador: ${esc(st.decider)}.
        Freefall mira la pantalla y decide clics y teclas. En <b>simulación</b> solo planifica; en <b>real</b> actúa (siempre con confirmación). Pulsa Esc dos veces para pararlo.`,
      load: () => NX.get("/api/freefall/runs"),
      columns: [
        { data: "id", title: "#", className: "dt-right" }, { data: "created_at", title: "Fecha", render: (v) => NX.fmtDate(v) },
        { data: "task", title: "Tarea", render: (v) => `<b>${esc(v)}</b>` }, { data: "mode", title: "Modo", render: (v) => NX.badge(v) },
        { data: "status", title: "Estado", render: (v) => NX.badge(v) }, { data: "provider", title: "Modelo", render: (v) => `<span class="small mono">${esc(v)}</span>` },
      ],
      href: (r) => `#/freefall/${r.id}`, del: { url: (r) => `/api/freefall/runs/${r.id}`, can: (r) => r.status !== "ejecutando", name: (r) => `la ejecución #${r.id}` },
      onNew: () => NX.go("#/freefall/new"),
      after: async () => {
        $("#ffDoctor").onclick = (e) => NX.busy(e.currentTarget, async () => {
          const r = await NX.post("/api/freefall/doctor");
          NX.modal({ title: "Diagnóstico de Freefall", wide: true, body: `<div class="log">${esc(r.output)}</div>` });
        });
        $("#ffDesk").onclick = async () => {
          if (!(await NX.confirm({ title: "Abrir Freefall de escritorio", ok: "Abrir", html: "Se abrirá la ventana original de Freefall en este PC (micrófono y pantalla)." }))) return;
          try { await NX.post("/api/freefall/desktop"); NX.toast("Abriendo Freefall…"); } catch (e) { NX.toast(e.message, "err"); }
        };
      },
    });
  });
  NX.route("freefall/new", async () => {
    NX.view(`<div class="page-head"><div><div class="crumb"><a href="#/">Panel</a> / <a href="#/freefall">Freefall</a> / nueva</div><h1>Nueva tarea para Freefall</h1></div>
      <div class="spacer"></div><a class="btn ghost" href="#/freefall">← Volver a la lista</a></div>
      <div class="panel"><div class="form"><div class="field wide"><label>¿Qué debe hacer?</label><textarea id="ffTask" placeholder="Abre el Bloc de notas y escribe la lista de la compra"></textarea></div>
        <div class="field"><label>Modo</label><select id="ffMode"><option value="sim">Simulación: mira y planifica, no toca nada</option><option value="live">Real: mueve el ratón y teclea</option></select></div></div>
        <div class="warnbox" id="ffWarn" style="margin-top:12px" hidden>En modo real Freefall controla el ratón y el teclado. No uses el PC mientras trabaja. Para pararlo: Esc dos veces o el botón «Parar».</div>
        <div class="btn-row" style="margin-top:12px"><button class="btn primary" id="ffGo">Lanzar</button></div></div>`);
    $("#ffMode").onchange = (e) => ($("#ffWarn").hidden = e.target.value !== "live");
    $("#ffGo").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const live = $("#ffMode").value === "live";
      const r = await NX.runTool("freefall_task", { task: $("#ffTask").value.trim(), live }, {
        title: live ? "Freefall en modo REAL" : "Lanzar Freefall (simulación)", source: "freefall", reason: "Lanzado desde la zona Freefall",
        html: live ? '<div class="dangerbox">Freefall va a <b>controlar el ratón y el teclado</b> de este PC.</div>' : '<div class="infobox">Freefall mirará la pantalla y planificará sin tocar nada.</div>' });
      if (r && r.result && r.result.run_id) NX.go(`#/freefall/${r.result.run_id}`);
    });
  });
  NX.route("freefall/(\\d+)", async (id) => NX.ficha({
    zone: "freefall", listTitle: "Freefall", id, endpoint: "/api/freefall/runs", readonly: true, fields: [], canDelete: (r) => r.status !== "ejecutando",
    title: (r) => `#${r.id} · ${r.task}`, badges: (r) => NX.badge(r.mode) + " " + NX.badge(r.status),
    buttons: (r) => (r.status === "ejecutando" ? '<button class="btn danger" id="ffStop">■ Parar</button>'
      : `${r.status !== "terminado" || r.exit_code ? '<button class="btn primary" id="ffDiag" title="La IA de tu cascada lee la consola y explica el fallo">🩺 Analizar error</button>' : ""}<button class="btn" id="ffAgain">Repetir</button>`),
    extra: async (r, el, reload) => {
      el.innerHTML = `<div class="panel"><dl class="kv" style="margin-bottom:12px"><dt>Modelo</dt><dd class="mono">${esc(r.provider)}</dd><dt>Inicio</dt><dd>${NX.fmtDate(r.created_at)}</dd>
        <dt>Fin</dt><dd>${r.finished_at ? NX.fmtDate(r.finished_at) : "—"}</dd><dt>Código</dt><dd>${r.exit_code ?? "—"}</dd></dl><div class="log" id="ffLog">${esc(r.log)}</div></div>`;
      const logEl = $("#ffLog"); logEl.scrollTop = logEl.scrollHeight;
      const diag = $("#ffDiag"); if (diag) diag.onclick = () => NX.diagnose("freefall", r.id, diag);
      if (r.status === "ejecutando") {   // refresco en directo mientras se ejecuta
        const t = setInterval(async () => {
          const x = await NX.get(`/api/freefall/runs/${id}`).catch(() => null);
          if (!x) return;
          logEl.textContent = x.log; logEl.scrollTop = logEl.scrollHeight;
          if (x.status !== "ejecutando") { clearInterval(t); reload(); }
        }, 1500);
        NX.onLeave(() => clearInterval(t));
      }
      const stop = $("#ffStop"), again = $("#ffAgain");
      if (stop) stop.onclick = async () => { await NX.post(`/api/freefall/runs/${id}/stop`); NX.toast("Freefall detenido."); reload(); };
      if (again) again.onclick = async () => {
        const r2 = await NX.runTool("freefall_task", { task: r.task, live: r.mode === "real" }, { source: "freefall", reason: `Repetición de #${r.id}`,
          html: r.mode === "real" ? '<div class="dangerbox">Modo <b>real</b>: controlará ratón y teclado.</div>' : "" });
        if (r2 && r2.result && r2.result.run_id) NX.go(`#/freefall/${r2.result.run_id}`);
      };
    },
  }));
})();
