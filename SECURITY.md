# Seguridad en Freefall Nexus

Nexus puede ejecutar comandos, mover el ratón, teclear y modificar archivos y datos de tu PC. Estas son las protecciones:

0. **Ninguna otra web puede usar la API.** Una página abierta en tu navegador podría intentar llamar a `http://127.0.0.1:8790` o apuntar su dominio a tu PC (*DNS rebinding*). Nexus lo impide con tres barreras independientes (`nexus/app.py → _guard`): solo acepta nombres de host conocidos (`localhost`, IP, el nombre del equipo y `allowed_hosts` en modo equipo), rechaza `POST/PUT/DELETE` con un `Origin` distinto, y exige la cabecera propia `X-Nexus: 1`, que una web ajena no puede enviar sin permiso CORS (Nexus no lo concede nunca). Además envía `X-Frame-Options: DENY` para que nadie meta el panel en un marco y te haga pulsar «Aprobar».
1. **Solo local por defecto.** Sin modo equipo, la API rechaza cualquier petición que no venga de `127.0.0.1`. El administrador del modo equipo solo se puede crear desde el propio PC.
2. **Riesgo por herramienta.** *Lectura*: automática. *Bajo* (tareas, notas, auditar): automática solo en modo *Asistido*. *Alto* (comandos, programas, abrir URL, escribir y borrar, cambiar agentes, habilidades o proyectos, procesos, teclado y ratón, ventanas, Freefall): **siempre** con confirmación, en el chat (Aprobar/Rechazar) y en la interfaz (diálogo). La API rechaza `/api/actions/run` de riesgo no-lectura sin `confirmed=true`.
3. **Lista de bloqueo** (`nexus/pccontrol.py → BLOCKED_COMMANDS`). Estos comandos no se ejecutan aunque se aprueben: formatear y gestionar discos, `bcdedit`, borrar instantáneas y copias, borrado recursivo de `C:\Windows`, `Program Files`, `ProgramData`, `Users` o de la raíz de una unidad, borrar `HKLM` y `HKCR`, desactivar Defender o el firewall, y descargar y ejecutar código remoto (`iwr … | iex`, `curl … | sh`, `-EncodedCommand`, `mshta http…`, `certutil -urlcache`).
4. **Procesos protegidos.** No se pueden terminar `csrss`, `wininit`, `winlogon`, `lsass`, `services`, `smss`, `System` ni el propio Nexus.
5. **Trazabilidad.** Cada acción queda en *Operaciones* con argumentos, origen, quién la aprobó, hora y resultado.
6. **IA y secretos.** No se envían a los modelos ni lee el copiloto archivos sensibles (`.env`, `.pem`, `.key`, `.pfx`, `id_rsa`, `.git-credentials`, `.npmrc`, `.pypirc`, `.netrc`, carpetas `.ssh`, `.aws`, `.azure`, `.kube`…) ni la carpeta `data` de Nexus. Los tokens y contraseñas que aparezcan en el código se ocultan antes de enviarlos. Las capturas de pantalla del copiloto se quedan en local; Freefall solo envía la pantalla al modelo que configures, como hace en su versión original.
7. **Claves de proveedores** cifradas con Fernet usando `data/.secret`. No compartas la carpeta `data`.
8. **Copias antes de escribir.** El IDE, la restauración y `write_file` con sobrescritura guardan una copia en `data/backups/`.
9. **Freefall real.** Siempre con confirmación explícita. Se para con Esc dos veces o con el botón **Parar**. Cuando Nexus se reinicia, las ejecuciones que estaban en marcha se marcan como *interrumpidas*.

10. **Archivos de proyecto servidos sin riesgo.** `/api/projects/{id}/raw` sirve con `Content-Security-Policy: sandbox` y `nosniff`; HTML y similares se descargan en vez de abrirse, así un `.html` o `.svg` malicioso no puede ejecutar código con los permisos de Nexus.
11. **Modo equipo.** Además de los roles, cada tarea, nota, hallazgo, informe, borrador IA y cambio se comprueba contra los permisos del proyecto al que pertenece. *Abrir en Windows* (que ejecuta `.bat`, `.exe`…) está reservado a administración.

## Auditoría de la versión 1.1

Revisión hecha con el método de *security-audit* (cada hallazgo necesita una frontera de confianza concreta y una prueba que lo demuestre). Todas las pruebas están en `tests/test_security.py`: se escribieron primero en rojo y ahora pasan.

| # | Gravedad | Hallazgo | Quién podía aprovecharlo | Corrección |
|---|---|---|---|---|
| H1 | Crítica | Cualquier web abierta en el navegador podía llamar a la API local (CSRF / DNS rebinding) y, con `confirmed=true`, ejecutar comandos en el PC | Una página web visitada | Host permitido + `Origin` + cabecera `X-Nexus` + `X-Frame-Options` |
| H2 | Alta | En modo *Asistido*, un archivo con instrucciones ocultas podía hacer que la IA reescribiera agentes o habilidades (envenenamiento persistente) o abriera una URL con datos (fuga) sin pedir permiso | Contenido de un archivo o web leído por la IA | `open_url` y escribir en agentes, habilidades o proyectos pasan a riesgo **alto** |
| H3 | Alta | Modo equipo: un desarrollador podía crear un `.bat` en el IDE y ejecutarlo en el PC anfitrión con *Abrir en Windows* | Usuario con rol desarrollador | Solo administración |
| H4 | Media | Modo equipo: tareas, notas, hallazgos, informes, borradores y cambios de otros proyectos accesibles por su número | Usuario de otro proyecto | Comprobación por objeto |
| H5 | Media | `/raw` servía HTML/SVG del proyecto en el mismo origen que la API | Archivo malicioso en un proyecto | CSP `sandbox`, `nosniff` y descarga |
| H6 | Baja | Lectura de claves (`.pem`, `.git-credentials`…) y de `data/` desde el chat; faltaban patrones de descarga+ejecución | Contenido leído por la IA | Lista ampliada, redacción y bloqueo de `data/` |

Fallo funcional corregido en la misma revisión (método *diagnose*: reproducir con una prueba roja, hipótesis, arreglo, prueba de regresión):

| # | Fallo | Causa | Corrección |
|---|---|---|---|
| B1 | Al aplicar un parche de agente aparecía una línea en blanco de más | La expresión `PATCH_RX` quitaba el salto de línea antes de `<<<REPLACE>>>` pero no antes de `<<</PATCH>>>` | Se quita en ambos sitios (`nexus/agents.py`) |

## Revisión de la versión 1.2

| Novedad | Riesgo considerado | Medida (con prueba en `tests/test_v12.py`) |
|---|---|---|
| Claves de proveedores en tarjetas | Que la clave vuelva al navegador | La API solo devuelve `key_active`; nunca el valor. Editar muestra el campo vacío. |
| Invitaciones por enlace | Robo o reutilización del enlace | Token aleatorio de 256 bits mostrado una sola vez; se guarda solo su SHA-256; caducidad, usos máximos (contados de forma atómica) y anulación. Solo administración las crea y solo con modo equipo. |
| Acceso por carpeta | Ver proyectos de fuera de lo asignado | `_member` combina permisos de proyecto y de carpeta; los proyectos se filtran en listas y fichas. |
| HTML que escribe la IA | Inyección de scripts en el chat | Limpieza en servidor (`to_html`) y en navegador (`NX.safeHtml`, lista blanca de etiquetas y atributos). |
| *Aprobar todo* y continuación automática | Que la IA se apruebe sola | Solo lo lanza tu clic; cada acción sigue registrada con quién la aprobó. La continuación vuelve a pasar por el mismo filtro de riesgo. |
| Idiomas de paquetes | Inyección al traducir | Las traducciones se escriben como texto (`nodeValue`), nunca como HTML; códigos validados; no pueden sustituir castellano ni inglés. `/api/i18n` es público pero solo devuelve textos de interfaz. |
| Carpetas del sistema y nuevo proyecto | Rutas con caracteres peligrosos | Nombres de carpeta saneados; la carpeta solo se crea tras confirmarlo. |

Riesgos que quedan y conviene conocer: con un modelo en la nube, lo que el copiloto lee de tus archivos viaja a ese proveedor (los secretos se ocultan, pero el resto no). Y una acción de riesgo alto que apruebas se ejecuta con tus permisos de Windows: lee siempre la tarjeta antes de pulsar *Aprobar y ejecutar*.

Si encuentras un fallo de seguridad, no lo publiques con datos reales: reprodúcelo con datos de prueba.
