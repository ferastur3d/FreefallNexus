/* boot.js · Arranque: comprueba sesión (modo equipo), pinta la vista y refresca la barra de estado. */
(async function () {
  "use strict";
  await NX.i18nReady;          // diccionario del idioma antes de pintar nada, también el acceso
  NX.mountLangSwitch();
  try {
    const team = await (await fetch("/api/team/status")).json();
    // La página de invitación es pública: quien llega con el enlace todavía no tiene cuenta.
    if (team.enabled && !NX.token() && !location.hash.startsWith("#/invite/")) { await NX.loginDialog(); }
  } catch { /* servidor no disponible: la vista mostrará el error */ }
  if (!location.hash) history.replaceState(null, "", "#/");
  await NX.render();
  NX.refreshStatus();
  setInterval(NX.refreshStatus, 15000);
  // El menú "Sistema ▾" se cierra al elegir una opción
  document.querySelectorAll(".nav-menu a").forEach((a) => a.addEventListener("click", () => document.activeElement.blur()));
})();
