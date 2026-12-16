/* i18n.js · Idiomas de la interfaz (v1.2).
 *
 * Por qué así: toda la interfaz está escrita en castellano directamente en las plantillas. En vez de
 * reescribir cada pantalla con claves, se traduce el DOM ya pintado: un MutationObserver mira cada
 * nodo nuevo y cambia sus textos (y placeholder/title/aria-label) usando un diccionario
 * «texto en castellano → traducción». Ventajas: cero cambios en las pantallas y un idioma nuevo es
 * solo un JSON (inglés viene de serie; otros llegan en paquetes).
 *
 * Seguridad: las traducciones se escriben SIEMPRE como texto (nodeValue / setAttribute), nunca como
 * HTML, así que un paquete de idioma no puede inyectar código.
 */
(function () {
  "use strict";
  const NX = window.NX;
  NX.lang = localStorage.getItem("nx_lang") || "es";
  let dict = null;                         // null = castellano (no se traduce nada)
  const ATTRS = ["placeholder", "title", "aria-label"];
  // Zonas que NUNCA se traducen: código, editores, contenido escrito por la IA o por el usuario.
  const SKIP = "script,style,textarea,pre,code,.CodeMirror,.msg-body,.mono,[data-noi18n],[contenteditable]";
  // Separa símbolos iniciales (＋, ✓, ⟳, ←…) y puntuación final (: … .) para encontrar el texto base.
  // Los números de delante y detrás también se separan: «⚠ 3 por aprobar», «🖼 Imagen 2».
  const SPLIT = /^([^\p{L}¿¡«(]*)([\s\S]*?)([\s\d:.…·()]*)$/u;
  const norm = (x) => x.replace(/\s+/g, " ").trim();

  /** Traduce un texto suelto. Devuelve el original si no hay traducción. */
  NX.t = (text) => {
    if (!dict || !text) return text;
    const raw = String(text);
    const trimmed = norm(raw);
    if (!trimmed) return raw;
    let out = dict[trimmed];
    if (out == null) {
      const m = trimmed.match(SPLIT);
      if (m && m[2]) {
        const withPunct = dict[m[2] + m[3].trim()];
        if (withPunct != null) out = m[1] + withPunct;               // «Restaurado:» está entero en el diccionario
        else if (dict[m[2]] != null) out = m[1] + dict[m[2]] + m[3];  // «＋ Nueva tarea» → «＋ » + «New task»
      }
    }
    if (out == null) return raw;
    // Conserva los espacios de alrededor para no pegar palabras.
    const lead = raw.match(/^\s*/)[0], tail = raw.match(/\s*$/)[0];
    return lead + out + tail;
  };

  const done = new WeakMap();              // nodo → texto ya traducido (evita repetir trabajo)
  function translateText(node) {
    const v = node.nodeValue;
    if (!v || done.get(node) === v || !/\p{L}/u.test(v)) return;
    const p = node.parentElement;
    if (!p || p.closest(SKIP)) return;
    const t = NX.t(v);
    if (t !== v) node.nodeValue = t;
    done.set(node, node.nodeValue);
  }
  function translateAttrs(el) {
    if (el.closest(SKIP) && !el.matches("textarea")) return;
    for (const a of ATTRS) {
      const v = el.getAttribute(a);
      if (v) { const t = NX.t(v); if (t !== v) el.setAttribute(a, t); }
    }
    // Los botones <input type=button|submit> guardan el texto en value
    if (el.tagName === "INPUT" && /^(button|submit)$/i.test(el.type) && el.value) el.value = NX.t(el.value);
  }
  NX.translateTree = (root) => {
    if (!dict || !root) return;
    if (root.nodeType === 3) return translateText(root);
    if (root.nodeType !== 1) return;
    translateAttrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let n;
    while ((n = w.nextNode())) (n.nodeType === 3 ? translateText(n) : translateAttrs(n));
  };

  const observer = new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === "characterData") translateText(m.target);
      else m.addedNodes.forEach(NX.translateTree);
    }
  });

  /** Carga el diccionario del idioma elegido (castellano no necesita nada). */
  NX.i18nReady = (async () => {
    document.documentElement.lang = NX.lang;
    if (NX.lang === "es") return;
    try {
      const r = await fetch(`/api/i18n/${encodeURIComponent(NX.lang)}`);
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      // Las claves se normalizan (espacios y saltos de línea) para casar con el texto pintado.
      dict = {};
      for (const [k, v] of Object.entries(d.strings || {})) dict[norm(k)] = v;
      if (d.dt) Object.assign(NX.dtLang, d.dt);   // textos de las tablas (solo idiomas de serie)
      NX.translateTree(document.body);
      observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    } catch {
      // Idioma no disponible (p. ej. se desinstaló su paquete): volvemos a castellano.
      localStorage.setItem("nx_lang", "es"); NX.lang = "es"; dict = null;
    }
  })();

  /** Cambia de idioma: se guarda en este navegador y en los ajustes (idioma del copiloto) y recarga. */
  NX.setLang = async (code) => {
    localStorage.setItem("nx_lang", code);
    try { await NX.post("/api/settings", { language: code }); } catch { /* sin permiso: solo cambia este navegador */ }
    location.reload();
  };

  /** Selector de idioma de la barra superior. */
  NX.mountLangSwitch = async () => {
    const sel = document.getElementById("langSwitch");
    if (!sel) return;
    try {
      const d = await (await fetch("/api/i18n")).json();
      sel.innerHTML = "";
      for (const l of d.languages) {
        const o = document.createElement("option");
        o.value = l.code; o.textContent = l.name; if (l.code === NX.lang) o.selected = true;
        sel.appendChild(o);
      }
      sel.onchange = () => NX.setLang(sel.value);
      // La primera vez en este navegador se usa el idioma guardado en los ajustes del servidor.
      if (!localStorage.getItem("nx_lang") && d.current && d.current !== NX.lang) {
        localStorage.setItem("nx_lang", d.current); location.reload();
      }
    } catch { sel.hidden = true; }
  };
})();
