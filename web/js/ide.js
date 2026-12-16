/* ═══════════════════════════════════════════════════════════════════════
   ide.js · IDE del proyecto  (#/ide/<id>?file=ruta&line=n)
   Tres columnas: árbol · editor (CodeMirror) · agente IA.
   - Botones «← Ficha del proyecto» y «Ficha de la carpeta» para volver.
   - El agente trabaja según su ÁMBITO:
       archivo       → el archivo abierto (con lo que tengas sin guardar)
       archivo_deps  → el archivo abierto + los archivos que usa (imports/includes)
       carpeta       → la carpeta actual completa
       proyecto      → visión global + archivo actual y sus dependencias
   - Los cambios que propone el agente quedan como BORRADORES (diff → aplicar).
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $, $$ } = NX;

  const MODES = {
    py: "python", php: "application/x-httpd-php", js: "javascript", mjs: "javascript", cjs: "javascript", ts: "text/typescript", jsx: "jsx",
    json: { name: "javascript", json: true }, html: "htmlmixed", htm: "htmlmixed", vue: "htmlmixed", xml: "xml", svg: "xml", css: "css", scss: "text/x-scss",
    less: "text/x-less", sql: "sql", md: "markdown", sh: "shell", bash: "shell", ps1: "powershell", psm1: "powershell", yml: "yaml", yaml: "yaml",
    toml: "toml", ini: "properties", env: "properties", cfg: "properties", conf: "properties", c: "text/x-csrc", h: "text/x-csrc",
    cpp: "text/x-c++src", cs: "text/x-csharp", java: "text/x-java", kt: "text/x-kotlin", bat: "shell",
  };
  const modeFor = (path) => MODES[(path.split(".").pop() || "").toLowerCase()] || "text/plain";

  NX.route("ide/(\\d+)", async (pid, q) => {
    const d = await NX.get(`/api/projects/${pid}`);
    const p = d.project;
    const st = { file: null, folder: "", dirty: false, kind: null };

    NX.view(`
      <div class="ide">
        <div class="ide-bar">
          <a class="btn sm" href="#/projects/${pid}" title="Volver a la ficha del proyecto">← Ficha del proyecto</a>
          <button class="btn sm" id="ideFolder" title="Ver la carpeta actual en la ficha del proyecto">▤ Ficha de la carpeta</button>
          <b style="margin:0 6px">${esc(p.name)}</b>${p.read_only ? '<span class="badge warn" title="Cámbialo en la ficha del proyecto">solo lectura</span>' : ""}
          <span class="file" id="ideFile">—</span><span id="ideDirty" class="badge warn" hidden>sin guardar</span>
          <span class="spacer"></span>
          <button class="btn sm" id="ideNewFile">＋ Archivo</button><button class="btn sm" id="ideNewDir">＋ Carpeta</button>
          <button class="btn sm" id="ideRename" disabled>Renombrar</button><button class="btn sm danger" id="ideDelete" disabled>Borrar</button>
          <button class="btn sm" id="ideNative" disabled title="Abrir con su aplicación de Windows">Abrir en Windows</button>
          <button class="btn sm primary" id="ideSave" disabled title="Ctrl+S">Guardar</button>
        </div>
        <div class="ide-body">
          <aside class="ide-side"><div class="head"><h3>Archivos</h3><span class="spacer" style="flex:1"></span><button class="btn ghost sm" id="ideReload" title="Recargar árbol">⟳</button></div>
            <div class="tree" id="ideTree"></div></aside>
          <section class="ide-main" id="ideMain"><div class="placeholder">Abre un archivo del árbol.<br><span class="small">Doble clic en la ficha del proyecto también te trae aquí.</span></div></section>
          <aside class="ide-agent">
            <div><h3 style="margin-bottom:8px">Agente IA</h3>
              <div class="field"><label>Agente</label><select id="agAgent"></select></div>
              <div class="field" style="margin-top:8px"><label>Ámbito</label><select id="agScope"></select><span class="hint" id="agScopeHint"></span></div>
              <div class="field" style="margin-top:8px"><label>Modelo</label><select id="agModel"><option value="">Automático (cascada)</option></select></div>
              <div class="field" style="margin-top:8px"><label>Petición</label><textarea id="agPrompt" style="min-height:90px" placeholder="Ej.: revisa la seguridad de este archivo y propón el arreglo"></textarea></div>
              <div class="btn-row" style="margin-top:8px"><button class="btn primary" id="agRun">✦ Ejecutar agente</button></div>
            </div>
            <div id="agOut"></div>
            <div><h3 style="margin-bottom:8px">Borradores propuestos</h3><div id="agGhosts"></div></div>
            <div><h3 style="margin-bottom:8px">Archivos que usa el actual</h3><div id="agDeps" class="small muted">Abre un archivo.</div></div>
          </aside>
        </div>
      </div>`, { full: true });

    // ── Editor ───────────────────────────────────────────────────────────
    let cm = null;
    const main = $("#ideMain");
    const setDirty = (v) => { st.dirty = v; $("#ideDirty").hidden = !v; };
    const canEdit = () => !p.read_only && st.kind === "text";
    const refreshButtons = () => {
      $("#ideSave").disabled = !canEdit();
      ["#ideRename", "#ideDelete"].forEach((s) => ($(s).disabled = !st.file || p.read_only));
      $("#ideNative").disabled = !st.file;
    };
    const guardDirty = async () => !st.dirty || NX.confirm({ title: "Cambios sin guardar", html: `Hay cambios sin guardar en <b class="mono">${esc(st.file)}</b>. ¿Descartarlos?`, ok: "Descartar", danger: true });

    const openFile = async (path, line) => {
      if (!(await guardDirty())) return;
      main.innerHTML = '<div class="placeholder"><span class="loader"></span></div>';
      let f;
      try { f = await NX.get(`/api/projects/${pid}/file?path=${encodeURIComponent(path)}`); } catch (e) {
        main.innerHTML = `<div class="placeholder"><div class="dangerbox">${esc(e.message)}</div></div>`; return;
      }
      st.file = f.path; st.kind = f.kind; st.folder = f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "";
      $("#ideFile").textContent = f.path;
      NX.setQuery({ file: f.path, line: null });
      setDirty(false);
      if (f.kind !== "text") {
        cm = null;
        main.innerHTML = f.kind === "image"
          ? `<div class="placeholder"><img class="shot" src="/api/projects/${pid}/raw?path=${encodeURIComponent(f.path)}"></div>`
          : `<div class="placeholder">${esc(f.message || "Este archivo no se puede editar aquí.")}<br><br><button class="btn" onclick="document.getElementById('ideNative').click()">Abrir en Windows</button></div>`;
      } else {
        main.innerHTML = "";
        cm = CodeMirror(main, { value: f.content, mode: modeFor(f.path), lineNumbers: true, matchBrackets: true, autoCloseBrackets: true,
          styleActiveLine: true, indentUnit: 4, tabSize: 4, readOnly: !!p.read_only, lineWrapping: false,
          extraKeys: { "Ctrl-S": () => save(), "Cmd-S": () => save() } });
        cm.on("change", () => setDirty(true));
        setTimeout(() => { cm.refresh(); if (line) { cm.setCursor(+line - 1, 0); cm.scrollIntoView({ line: +line - 1, ch: 0 }, 160); cm.addLineClass(+line - 1, "background", "CodeMirror-activeline-background"); } cm.focus(); }, 30);
      }
      refreshButtons();
      loadDeps();
    };

    const save = async () => {
      if (!cm || !canEdit()) return;
      await NX.busy($("#ideSave"), async () => {
        await NX.post(`/api/ide/${pid}/save`, { path: st.file, content: cm.getValue() });
        setDirty(false); NX.toast("Guardado (copia en Cambios).");
      });
    };
    $("#ideSave").onclick = save;

    // ── Árbol ────────────────────────────────────────────────────────────
    const mountTree = () => NX.mountTree($("#ideTree"), pid, {
      start: q.get("file") && q.get("file").includes("/") ? q.get("file").slice(0, q.get("file").lastIndexOf("/")) : "",
      selected: q.get("file"),
      onFile: (f) => openFile(f.path),
      onFolder: (path) => (st.folder = path),
    });
    mountTree();
    $("#ideReload").onclick = mountTree;
    $("#ideFolder").onclick = () => NX.go(`#/projects/${pid}?tab=explorador&path=${encodeURIComponent(st.folder)}`);

    // ── Operaciones de archivo (todas con confirmación o copia de seguridad) ──
    const base = () => (st.folder ? st.folder + "/" : "");
    $("#ideNewFile").onclick = async () => {
      if (p.read_only) return NX.toast("Proyecto en solo lectura. Cámbialo en su ficha.", "err");
      const name = await NX.prompt({ title: "Nuevo archivo", label: "Ruta (relativa al proyecto)", value: base(), ok: "Crear" });
      if (!name) return;
      try { await NX.post(`/api/ide/${pid}/create`, { path: name, content: "" }); mountTree(); openFile(name); } catch (e) { NX.toast(e.message, "err"); }
    };
    $("#ideNewDir").onclick = async () => {
      if (p.read_only) return NX.toast("Proyecto en solo lectura.", "err");
      const name = await NX.prompt({ title: "Nueva carpeta", label: "Ruta (relativa al proyecto)", value: base(), ok: "Crear" });
      if (!name) return;
      try { await NX.post(`/api/ide/${pid}/create`, { path: name, kind: "folder" }); mountTree(); } catch (e) { NX.toast(e.message, "err"); }
    };
    $("#ideRename").onclick = async () => {
      const nn = await NX.prompt({ title: "Renombrar / mover", label: "Nueva ruta", value: st.file, ok: "Renombrar" });
      if (!nn || nn === st.file) return;
      try { await NX.post(`/api/ide/${pid}/rename`, { old: st.file, new: nn }); setDirty(false); mountTree(); openFile(nn); } catch (e) { NX.toast(e.message, "err"); }
    };
    $("#ideDelete").onclick = async () => {
      if (!(await NX.confirm({ title: "Borrar archivo", danger: true, ok: "Borrar", html: `¿Borrar <b class="mono">${esc(st.file)}</b>?<div class="infobox" style="margin-top:8px">Se guarda una copia y se puede restaurar desde la pestaña Cambios de la ficha.</div>` }))) return;
      try { await NX.post(`/api/ide/${pid}/delete`, { path: st.file }); setDirty(false); st.file = null; cm = null; main.innerHTML = '<div class="placeholder">Archivo borrado.</div>'; $("#ideFile").textContent = "—"; refreshButtons(); mountTree(); } catch (e) { NX.toast(e.message, "err"); }
    };
    $("#ideNative").onclick = async () => {
      if (!(await NX.confirm({ title: "Abrir en Windows", ok: "Abrir", html: `Se abrirá <b class="mono">${esc(st.file)}</b> con su aplicación en este PC.` }))) return;
      try { await NX.post(`/api/projects/${pid}/open-native`, { path: st.file }); } catch (e) { NX.toast(e.message, "err"); }
    };

    // ── Panel del agente ─────────────────────────────────────────────────
    const [agents, scopes, models] = await Promise.all([NX.get("/api/agents"), NX.options("scopes"), NX.get("/api/models")]);
    const enabled = agents.filter((a) => a.enabled);
    $("#agAgent").innerHTML = `<option value="">Asistente del IDE (general)</option>` + enabled.map((a) => `<option value="${a.id}" data-scope="${a.scope || ""}">${esc(a.name)}</option>`).join("");
    $("#agScope").innerHTML = scopes.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
    $("#agScope").value = "archivo_deps";
    $("#agModel").innerHTML += models.filter((m) => m.enabled).map((m) => `<option value="${m.id}">${esc(m.display_name)} · ${esc(m.provider)}</option>`).join("");
    const HINTS = { archivo: "Usa el archivo abierto, incluido lo que no has guardado.", archivo_deps: "El archivo abierto y los archivos locales que importa o incluye.",
      carpeta: "Todos los archivos de la carpeta actual del árbol.", proyecto: "Inventario, hallazgos y tareas del proyecto + el archivo actual y sus dependencias." };
    const hint = () => ($("#agScopeHint").textContent = HINTS[$("#agScope").value] || "");
    $("#agScope").onchange = hint; hint();
    $("#agAgent").onchange = (e) => { const s = e.target.selectedOptions[0].dataset.scope; if (s) { $("#agScope").value = s; hint(); } };

    $("#agRun").onclick = (e) => NX.busy(e.currentTarget, async () => {
      const scope = $("#agScope").value;
      if ((scope === "archivo" || scope === "archivo_deps") && !st.file) throw new Error("Abre un archivo: este ámbito trabaja con el archivo actual.");
      const r = await NX.post(`/api/ide/${pid}/agent`, {
        agent_id: $("#agAgent").value || null, scope, prompt: $("#agPrompt").value, file: st.file || "", folder: st.folder,
        content: cm && st.kind === "text" ? cm.getValue() : null, model_id: $("#agModel").value || null,
      });
      $("#agOut").innerHTML = `<h3 style="margin-bottom:6px">Respuesta · ${esc(r.agent)}</h3><div class="small muted" style="margin-bottom:6px">${esc(r.provider)} · ${esc(r.model)} · ámbito ${esc(r.scope)}</div>
        <div class="answer"><pre>${esc(r.answer || "(sin texto: revisa los borradores)")}</pre></div>
        <details style="margin-top:6px"><summary class="small muted">${r.files_included.length} archivos enviados como contexto</summary>${r.files_included.map((f) => `<div class="small mono">${esc(f)}</div>`).join("")}</details>
        ${r.ghosts.length || r.patches.length ? `<div class="infobox small" style="margin-top:6px">${r.ghosts.length + r.patches.length} borradores nuevos: revísalos abajo.</div>` : ""}
        ${r.patches_failed.length ? `<div class="warnbox small" style="margin-top:6px">No se pudieron aplicar ${r.patches_failed.length} parches: ${r.patches_failed.map(esc).join(", ")}</div>` : ""}`;
      loadGhosts();
    });

    const loadGhosts = async () => NX.renderGhosts($("#agGhosts"), pid, await NX.get(`/api/projects/${pid}/ghosts`), async (act, g) => {
      loadGhosts();
      if (act === "apply" && g && g.file_path === st.file) { setDirty(false); openFile(st.file); }
    });
    const loadDeps = async () => {
      if (!st.file || st.kind !== "text") { $("#agDeps").textContent = "—"; return; }
      const r = await NX.get(`/api/ide/${pid}/deps?path=${encodeURIComponent(st.file)}`);
      $("#agDeps").innerHTML = r.deps.length ? r.deps.map((x) => `<div><a href="#" class="mono" data-dep="${esc(x)}">${esc(x)}</a></div>`).join("") : "No usa otros archivos locales.";
      $$("[data-dep]", $("#agDeps")).forEach((a) => (a.onclick = (e) => { e.preventDefault(); openFile(a.dataset.dep); }));
    };
    loadGhosts();

    // Aviso al salir con cambios sin guardar
    const before = (e) => { if (st.dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", before);
    NX.onLeave(() => window.removeEventListener("beforeunload", before));

    if (q.get("file")) openFile(q.get("file"), q.get("line"));
  });
})();
