/* ═══════════════════════════════════════════════════════════════════════
   chat.js · Componente de chat agéntico reutilizable (v1.2)
   Se usa en el Panel (sesión "main") y en Control PC (sesión "pc").

   Flujo:  mensaje ─► /api/copilot/chat ─► respuesta HTML + plan + acciones
           · acciones de lectura: ya ejecutadas (tarjeta con resultado)
           · acciones pendientes: tarjeta con Aprobar / Rechazar (o «Aprobar todo»)
           · al aprobar o rechazar, el copiloto CONTINÚA solo (followup) hasta acabar

   La respuesta del modelo llega en HTML: se limpia aquí con una lista blanca de
   etiquetas y atributos (nada de scripts, estilos ni eventos), porque lo que
   escribe la IA puede venir influido por archivos o webs no confiables.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $ } = NX;

  // ── Limpieza de HTML (lista blanca) ──────────────────────────────────────
  const TAGS = new Set(["P", "BR", "B", "STRONG", "I", "EM", "U", "UL", "OL", "LI", "CODE", "PRE", "TABLE", "THEAD", "TBODY",
    "TR", "TH", "TD", "H3", "H4", "H5", "A", "SPAN", "SMALL", "BLOCKQUOTE", "HR", "KBD", "MARK", "DIV"]);
  NX.safeHtml = (html) => {
    const doc = new DOMParser().parseFromString(`<div>${html || ""}</div>`, "text/html");
    const walk = (node) => {
      [...node.children].forEach((el) => {
        if (!TAGS.has(el.tagName)) {
          // Etiqueta no permitida: se conserva solo su texto.
          el.replaceWith(document.createTextNode(el.textContent || ""));
          return;
        }
        [...el.attributes].forEach((at) => {
          const keep = el.tagName === "A" && at.name === "href" && /^https?:\/\//i.test(at.value);
          if (!keep) el.removeAttribute(at.name);
        });
        if (el.tagName === "A") { el.target = "_blank"; el.rel = "noopener noreferrer"; }
        walk(el);
      });
    };
    const root = doc.body.firstChild;
    walk(root);
    return root.innerHTML;
  };
  const isHtml = (s) => /^\s*<[a-z]/i.test(s || "");

  /**
   * Monta un chat en `host`.
   * opts: { session, placeholder, projectSelect (bool), onActivity (fn), greeting }
   */
  NX.mountChat = async (host, opts = {}) => {
    const session = opts.session || "main";
    host.innerHTML = `
      <section class="chat">
        <div class="chat-head">
          <span class="title"><span class="dot on"></span> ${esc(opts.title || "Copiloto Nexus")}</span>
          ${opts.projectSelect !== false ? `<select class="chProject" title="Proyecto de contexto (opcional)"><option value="">Sin proyecto de contexto</option></select>` : ""}
          <select class="chAutonomy" title="Qué puede hacer el copiloto sin preguntar">
            <option value="manual">Manual · solo consulta sin preguntar</option>
            <option value="asistido">Asistido · también tareas/notas sin preguntar</option>
          </select>
          <span class="spacer"></span>
          <button class="btn sm chApproveAll" hidden title="Aprobar en orden todas las acciones pendientes de esta conversación">✓ Aprobar todo</button>
          <button class="btn ghost sm chHelp" title="Comandos rápidos">/ayuda</button>
          <a class="btn ghost sm" href="#/results">Resultados</a>
          <button class="btn ghost sm chClear" title="Vaciar la conversación">Vaciar</button>
        </div>
        <div class="chat-log"></div>
        <div class="chat-input">
          <button class="btn mic chMic" title="Dictar por voz">🎙</button>
          <textarea class="chText" placeholder="${esc(opts.placeholder || "Pide lo que quieras… (Enter envía · Mayús+Enter salto de línea)")}"></textarea>
          <button class="btn primary chSend">Enviar ➤</button>
        </div>
      </section>`;
    const q = (sel) => $(sel, host);
    const log = q(".chat-log"), ta = q(".chText");
    const scroll = () => (log.scrollTop = log.scrollHeight);
    const activity = () => { NX.refreshStatus(); if (opts.onActivity) opts.onActivity(); };
    const projectId = () => (q(".chProject") ? q(".chProject").value || null : opts.projectId || null);

    const addMsg = (role, content, meta = "") => {
      const m = document.createElement("div");
      m.className = "msg " + role;
      const body = role === "assistant" && isHtml(content) ? NX.safeHtml(content) : esc(content).replace(/\n/g, "<br>");
      m.innerHTML = `<div class="msg-body">${body}</div>` + (meta ? `<span class="meta">${esc(meta)}</span>` : "");
      log.appendChild(m); scroll(); return m;
    };
    const addPlan = (plan, questions) => {
      if (!(plan || []).length && !(questions || []).length) return;
      const box = document.createElement("div");
      box.className = "plan-card";
      box.innerHTML = (plan.length ? `<div class="plan-title">Plan</div><ol>${plan.map((p) => `<li>${esc(p)}</li>`).join("")}</ol>` : "") +
        (questions.length ? `<div class="plan-title warn">Necesito saber</div><ul>${questions.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : "");
      log.appendChild(box); scroll();
    };

    const pendingCount = () => log.querySelectorAll(".action-card.pendiente").length;
    const refreshApproveAll = () => { q(".chApproveAll").hidden = pendingCount() < 2; };

    // Tarjeta de acción con Aprobar / Rechazar. Tras decidir, se pinta lo que el copiloto hace después.
    const actionCard = (a) => {
      const c = document.createElement("div");
      const args = NX.pretty(a.args);
      const paint = (x) => {
        c.className = `action-card ${x.risk} ${x.status}`;
        c.dataset.id = x.id;
        c.innerHTML = `
          <div><span class="tool">${esc(x.tool)}</span> ${NX.badge(x.risk)} ${NX.badge(x.status)}
            <div class="small muted">${esc(x.reason || "")}</div></div>
          <div class="btn-row">${x.status === "pendiente" ? `<button class="btn sm danger" data-r>Rechazar</button><button class="btn sm primary" data-a>Aprobar y ejecutar</button>` : ""}
            <a class="btn sm ghost" href="#/operations/${x.id}">ficha</a></div>
          <details ${x.status === "pendiente" ? "open" : ""}><summary class="small muted">detalle</summary>
          <pre>${esc(args)}${x.result ? "\n── resultado ──\n" + esc(NX.pretty(x.result)).slice(0, 4000) : ""}</pre></details>`;
        const ab = $("[data-a]", c), rb = $("[data-r]", c);
        if (ab) ab.onclick = async () => {
          if (x.risk === "alto") {
            const ok = await NX.confirm({ title: "Confirmar acción en el PC", ok: "Sí, ejecutar",
              html: `<div class="warnbox">Vas a ejecutar <b>${esc(x.tool)}</b> en este ordenador.</div><pre class="log" style="margin-top:10px">${esc(args)}</pre>` });
            if (!ok) return;
          }
          await NX.busy(ab, async () => {
            const r = await NX.post(`/api/actions/${x.id}/approve`, { project_id: projectId() });
            paint(r); refreshApproveAll(); activity();
            if (r.followup) render(r.followup);
          });
        };
        if (rb) rb.onclick = async () => {
          const r = await NX.post(`/api/actions/${x.id}/reject`, { project_id: projectId() });
          paint(r); refreshApproveAll(); activity();
          if (r.followup) render(r.followup);
        };
      };
      paint(a);
      log.appendChild(c); scroll(); refreshApproveAll();
    };

    // Pinta una respuesta del copiloto (también las que llegan al continuar tras aprobar).
    const render = (r) => {
      (r.executed || []).forEach(actionCard);
      addMsg("assistant", r.html || r.reply || "", r.model || "");
      addPlan(r.plan || [], r.questions || []);
      (r.pending || []).forEach(actionCard);
    };

    // Selectores
    const d = await NX.get("/api/dashboard");
    q(".chAutonomy").value = d.autonomy || "manual";
    q(".chAutonomy").onchange = async (e) => {
      await NX.post("/api/settings", { autonomy: e.target.value });
      NX.toast(e.target.value === "asistido" ? "Modo asistido: tareas y notas se crean sin preguntar. Lo delicado sigue pidiendo confirmación." : "Modo manual: solo las consultas se hacen sin preguntar.");
      NX.refreshStatus();
      document.querySelectorAll(".chAutonomy").forEach((s) => (s.value = e.target.value));
    };
    if (q(".chProject")) {
      const projects = await NX.options("projects");
      const last = localStorage.getItem("nx_chat_project") || "";
      q(".chProject").innerHTML += projects.map(([id, n]) => `<option value="${id}" ${String(id) === last ? "selected" : ""}>${esc(n)}</option>`).join("");
      q(".chProject").onchange = (e) => localStorage.setItem("nx_chat_project", e.target.value);
    }

    // Historial y acciones pendientes de ESTA conversación
    const hist = await NX.get(`/api/copilot/history?session_id=${encodeURIComponent(session)}`);
    if (!hist.length && opts.greeting) addMsg("assistant", NX.t ? NX.t(opts.greeting) : opts.greeting);
    hist.forEach((m) => addMsg(m.role, m.content, NX.fmtDate(m.created_at)));
    (await NX.get("/api/actions?status=pendiente")).filter((a) => a.source === "copiloto" && (a.session_id || "main") === session).reverse().forEach(actionCard);

    // Envío
    const send = async (text) => {
      text = (text ?? ta.value).trim();
      if (!text) return;
      ta.value = "";
      addMsg("user", text);
      const typing = document.createElement("div");
      typing.className = "typing"; typing.innerHTML = '<span class="loader"></span> pensando y actuando…';
      log.appendChild(typing); scroll();
      try {
        const r = await NX.post("/api/copilot/chat", { message: text, session_id: session, project_id: projectId() });
        typing.remove();
        render(r);
        activity();
      } catch (e) { typing.remove(); addMsg("assistant", "⚠ " + e.message); }
    };
    q(".chSend").onclick = () => send();
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
    q(".chHelp").onclick = () => send("/ayuda");
    q(".chApproveAll").onclick = async (e) => {
      const cards = [...log.querySelectorAll(".action-card.pendiente")];
      const ok = await NX.confirm({ title: "Aprobar todo", ok: `Sí, ejecutar ${cards.length} acciones`,
        html: `<div class="warnbox">Se ejecutarán en orden <b>${cards.length}</b> acciones pendientes de esta conversación, algunas en tu PC.</div>
               <ul>${cards.map((c) => `<li class="mono small">${esc(c.querySelector(".tool").textContent)}</li>`).join("")}</ul>` });
      if (!ok) return;
      await NX.busy(e.currentTarget, async () => {
        const r = await NX.post("/api/copilot/approve-all", { session_id: session, project_id: projectId() });
        cards.forEach((c) => c.remove());
        (r.executed || []).forEach(actionCard);
        if (r.followup) render(r.followup);
        refreshApproveAll(); activity();
      });
    };
    q(".chClear").onclick = async () => {
      if (!(await NX.confirm({ title: "Vaciar conversación", html: "Se borra el historial del chat. Las operaciones siguen registradas en Operaciones.", ok: "Vaciar", danger: true }))) return;
      await NX.del(`/api/copilot/history?session_id=${encodeURIComponent(session)}`); NX.render();
    };

    // Dictado por voz (Web Speech API del navegador)
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    const mic = q(".chMic");
    if (!SR) { mic.disabled = true; mic.title = "Tu navegador no permite dictado"; }
    else {
      let rec = null;
      mic.onclick = () => {
        if (rec) { rec.stop(); return; }
        rec = new SR(); rec.lang = NX.lang === "en" ? "en-US" : "es-ES"; rec.interimResults = true;
        mic.classList.add("rec");
        rec.onresult = (e) => (ta.value = Array.from(e.results).map((r) => r[0].transcript).join(""));
        rec.onend = () => { mic.classList.remove("rec"); rec = null; if (ta.value.trim()) send(); };
        rec.start();
      };
    }
    ta.focus();
    return { send };
  };
})();
