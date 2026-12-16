/* ═══════════════════════════════════════════════════════════════════════
   dashboard.js · Panel de control inicial
   Arriba: botones a cada zona importante + indicadores (cada uno ENLAZA a la
   zona que muestra esos datos; no se muestra información de proyectos aquí).
   Abajo: chat del copiloto agéntico que ejecuta cosas en el PC, crea/guarda
   archivos y modifica registros de la base de datos del sistema.
   Seguridad: las acciones de lectura se ejecutan solas; las de riesgo bajo
   solo en modo "asistido"; las de riesgo alto SIEMPRE piden Aprobar/Rechazar.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const { esc, $, $$ } = NX;

  const ZONES = [
    ["#/projects", "▣", "Proyectos"], ["#/tasks?f=abiertas", "✓", "Tareas"], ["#/operations", "⚡", "Operaciones"],
    ["#/pc", "⌘", "Control PC"], ["#/freefall", "◉", "Freefall"], ["#/findings", "⚠", "Hallazgos"],
    ["#/reports", "▤", "Informes"], ["#/agents", "✦", "Agentes"],
    ["#/packages", "⬢", "Paquetes"], ["#/ai", "◎", "IA"], ["#/results", "◆", "Resultados"],
  ];

  const kpi = (href, n, label, cls = "") => `<a class="kpi ${cls}" href="${href}"><div class="n">${n}</div><div class="l">${label}</div></a>`;

  NX.route("", async () => {
    NX.view(`
      <div class="dash">
        <div class="zones">${ZONES.map(([h, i, l]) => `<a class="zone-btn" href="${h}"><span class="ic">${i}</span><span>${l}</span></a>`).join("")}</div>
        <div class="kpis compact" id="kpis"><span class="loader"></span></div>
        <div id="dashChat" class="chat-host"></div>
      </div>`, { full: true });

    // Indicadores enlazados (se recargan tras cada mensaje o aprobación)
    const loadKpis = async () => {
      const d = await NX.get("/api/dashboard");
      const k = $("#kpis");
      if (!k) return;
      k.innerHTML = [
        kpi("#/tasks?f=abiertas", d.tasks_pending + d.tasks_doing, "Tareas por hacer", d.tasks_pending ? "alert" : "good"),
        kpi("#/tasks?f=vencidas", d.tasks_overdue, "Tareas vencidas", d.tasks_overdue ? "danger" : "good"),
        kpi("#/operations?f=pendiente", d.actions_pending, "Acciones por aprobar", d.actions_pending ? "alert" : ""),
        kpi("#/operations?f=hoy", d.actions_done_today, "Acciones hechas hoy"),
        kpi("#/results", d.results_today ?? 0, "Resultados hoy", d.results_today ? "good" : ""),
        kpi("#/findings?f=graves", d.findings_critical, "Riesgos graves", d.findings_critical ? "danger" : "good"),
        kpi("#/freefall", d.freefall_running ? "● " + d.freefall_running : d.freefall_installed ? "listo" : "no", "Motor Freefall", d.freefall_installed ? "good" : "danger"),
        kpi("#/ai", d.models, "Modelos IA activos", d.models ? "good" : "alert"),
        kpi("#/packages?f=instalados", d.packages_installed, "Paquetes instalados"),
      ].join("");
    };
    await loadKpis();
    await NX.mountChat($("#dashChat"), {
      session: "main", onActivity: loadKpis,
      placeholder: "Pide lo que quieras: «abre el bloc de notas», «crea una tarea para revisar backups», «qué procesos usan más memoria»…  (Enter envía · Mayús+Enter salto de línea)",
      greeting: "Hola. Soy el copiloto de Nexus: puedo consultar y modificar los datos del sistema (tareas, notas, agentes…), crear y guardar archivos, ejecutar comandos y aplicaciones, manejar ventanas de Windows, encargar trabajo a los agentes o delegar en Freefall las tareas visuales.\nTodo lo delicado te lo propongo primero; cuando lo apruebas, sigo yo solo con el siguiente paso. Escribe /ayuda para ver los comandos rápidos.",
    });
  });
})();
