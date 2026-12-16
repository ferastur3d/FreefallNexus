<div align="center">

# ◈ Freefall Nexus

**Puesto de mando local para controlar tu PC con IA.**
Proyectos, IDE, tareas, agentes y el motor Freefall en una sola app, con confirmación para todo lo delicado.

`v1.2.1` · castellano / English · Python 3.12/3.13 · FastAPI + SQLite · Windows 10/11 · funciona sin Internet (salvo los modelos en la nube)

</div>

<p align="center"><img src="docs/screenshots/panel.png" alt="Panel de Freefall Nexus: botones de zona, indicadores enlazados y el copiloto con una acción pendiente de aprobar" width="900"></p>

Freefall Nexus une dos piezas en una sola aplicación:

- **DevonMux** (proyectos): explorador de carpetas, IDE con copias de seguridad, auditoría de seguridad y calidad, agentes IA con borradores revisables, informes y tareas.
- **Freefall** (motor completo, MIT): el agente que **mira la pantalla y usa el ordenador** (clics, teclado, voz).

Por encima hay un **copiloto agéntico** en el panel inicial y en **Control PC**. Ejecuta cosas en el PC, crea y guarda archivos, modifica la base de datos, encarga trabajo a los agentes y genera imágenes, y pide confirmación para lo delicado. Cuando apruebas, **sigue solo** con el siguiente paso. Todo lo que se hace queda en **Operaciones**, lo que produce en **Resultados** y lo que falta en **Tareas**.

#### Novedades de la 1.2

- **IA como en DevonMux:** los proveedores conocidos ya traen su dirección, solo pegas la clave. Se muestra **ACTIVADA**, con *Editar ficha*, borrar clave (con confirmación) y *Conseguir clave* en la web del proveedor. Se mantiene el proveedor a medida.
- **Cascadas por tipo de resultado:** chat, imagen, vídeo, sonido, objetos 3D y embeddings. Pinchas los modelos en el orden que quieras. Si uno falla pasa al final; si es por cuota (429) solo descansa unos minutos y conserva su puesto.
- **Respuesta estructurada del copiloto (JSON):** `html` para el chat, `plan`, `files`, `records`, `agent_tasks`, `actions`, `questions` y `done`. Cada archivo, registro o tarea de agente se convierte en una acción con riesgo y aprobación.
- **Nuevo proyecto con formulario:** nombre y carpeta opcional. Si la carpeta existe se asocia; si no, se crea al guardar.
- **Carpetas del sistema:** registras carpetas raíz (por ejemplo `C:\xampp\htdocs`) y Nexus pregunta si crear proyectos a partir de su contenido.
- **Usuarios e invitaciones:** enlace de invitación con el rango y los accesos ya fijados (proyectos o carpetas completas).
- **Resultados:** lista de todo lo producido (archivos, registros, informes, imágenes, comandos).
- **Idiomas:** castellano e inglés de serie; otros idiomas se instalan con paquetes.

### Cómo fluye una petición

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/overview.dark.svg">
  <img alt="Flujo: chat → guardia de la API → copiloto propone → apruebas lo delicado → se ejecuta y se registra" src="docs/visuals/overview.light.svg" width="760">
</picture>

### Piezas de la aplicación

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/architecture.dark.svg">
  <img alt="Arquitectura: interfaz SPA → API FastAPI → copiloto y SQLite; copiloto → control del PC y motor Freefall" src="docs/visuals/architecture.light.svg" width="900">
</picture>

### En marcha en Windows

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/quickstart.dark.svg">
  <img alt="Instalar con install.bat, arrancar con start.bat, abrir http://127.0.0.1:8790 y comprobar con run_tests.bat" src="docs/visuals/quickstart.light.svg" width="760">
</picture>

> Cada tarjeta de los diagramas indica el archivo y las líneas de código que la respaldan. Se regeneran con `python docs/visuals/render.py`, que antes comprueba que esas líneas siguen existiendo (formato del *readme-visual-kit*).

### Capturas

| IA · proveedores y claves | IA · cascadas por tipo | Nuevo proyecto |
|---|---|---|
| <img src="docs/screenshots/ia-proveedores.png" alt="Proveedores conocidos con clave ACTIVADA" width="300"> | <img src="docs/screenshots/ia-cascadas.png" alt="Cascada de chat elegida pinchando modelos" width="300"> | <img src="docs/screenshots/nuevo-proyecto.png" alt="Formulario de nuevo proyecto" width="300"> |
| **Carpeta del sistema** | **Resultados** | **Interfaz en inglés** |
| <img src="docs/screenshots/carpeta-sistema.png" alt="Ficha de carpeta del sistema con sus subcarpetas" width="300"> | <img src="docs/screenshots/resultados.png" alt="Lista de resultados" width="300"> | <img src="docs/screenshots/panel-en.png" alt="Panel en inglés" width="300"> |
| **Proyectos (lista → ficha)** | **Ficha de proyecto** | **IDE con agentes** |
| <img src="docs/screenshots/proyectos.png" alt="Lista de proyectos" width="300"> | <img src="docs/screenshots/ficha-proyecto.png" alt="Ficha de proyecto" width="300"> | <img src="docs/screenshots/ide.png" alt="IDE" width="300"> |
| **Control del PC** | **Freefall** | **Resultados** | Archivos, registros, agentes, informes, imágenes, comandos, Freefall | Ficha con el detalle y enlaces | Ver qué ha producido el trabajo agéntico. |
| **Operaciones** |
| <img src="docs/screenshots/control-pc.png" alt="Control del PC" width="300"> | <img src="docs/screenshots/freefall.png" alt="Ejecuciones de Freefall" width="300"> | <img src="docs/screenshots/operaciones.png" alt="Registro de operaciones" width="300"> |

---

## 1. Arranque rápido (Windows)

1. Descomprime el zip, por ejemplo en `C:\FreefallNexus`.
2. Doble clic en **`install.bat`**. Crea `.venv` con Python 3.13 o 3.12 e instala Nexus, el motor Freefall (`engine/`) y el control de escritorio.
3. Doble clic en **`start.bat`**. Se abre `http://127.0.0.1:8790`.
4. En **Sistema → IA · proveedores y claves**, pega la clave de Gemini, OpenAI, Claude, OpenRouter, DeepSeek, Mistral, Groq o xAI (o usa Ollama/LM Studio en local). Los modelos se detectan solos. En **IA · cascadas por tipo**, pincha los modelos en el orden que quieras.
5. En **Proyectos → Nuevo proyecto**, escribe el nombre y, si quieres, una carpeta. Si la carpeta tiene subcarpetas, te preguntará si quieres **un proyecto por subcarpeta** o uno solo. Para registrar varias de golpe usa **Sistema → Carpetas del sistema**.
6. El idioma se cambia arriba a la derecha (castellano / English).

Opcional:

- `install_voice.bat` instala el micrófono y la voz local de Freefall (unos 120 MB).
- `start_network.bat` sirve la app en la red local. Antes, activa el modo equipo en *Sistema → Equipo*.
- `run_tests.bat` ejecuta las pruebas automáticas.

> **¿Por qué el puerto 8790?** Freefall ya usa el 8765–8767 (`freefall serve`) y el 8770 (pointer lane). Con 8790 los dos programas funcionan a la vez sin chocar. Si necesitas otro: `start.bat --port 8800`.

---

## 2. Qué hay en cada zona

| Zona | Lista (DataTable) | Ficha | Qué puedes hacer |
|---|---|---|---|
| **Panel** | Botones a cada zona e indicadores enlazados | — | Chatear con el copiloto, que actúa sobre el PC. Aprobar, rechazar o **Aprobar todo**. Dictar por voz. |
| **Proyectos** | Proyectos registrados | Pestañas: Resumen, Carpetas, Explorador, Tareas, Notas, Hallazgos, Informes, Cambios y Borradores IA | Abrir el IDE, auditar, lanzar el equipo de agentes, añadir carpetas, dar de baja (no borra el disco). |
| **IDE** | — | `#/ide/<id>` | Editar con resaltado, guardar con copia, crear, renombrar y borrar. Lanzar un agente por ámbito. Revisar diffs y aplicar. Botones **← Ficha del proyecto** y **Ficha de la carpeta**. |
| **Tareas** | Abiertas, vencidas, en curso… | Ficha editable | Controlar lo hecho y lo que falta (manuales, de auditoría, de agentes y del copiloto). |
| **Notas** | Todas | Ficha | Decisiones, ideas y pendientes por proyecto. |
| **Hallazgos** | Graves, abiertos, resueltos… | Ficha con código y enlace al IDE en la línea exacta | Resolver, ignorar o reabrir. |
| **Informes** | Auditorías y trabajos de agentes | Ficha con informe y descarga .md | — |
| **Resultados** | Archivos, registros, agentes, informes, imágenes, comandos, Freefall | Ficha con el detalle y enlaces | Ver qué ha producido el trabajo agéntico. |
| **Operaciones** | Por aprobar, hoy, hechas, con error… | Ficha con argumentos y resultado | Aprobar, rechazar, repetir o lanzar una operación a mano. |
| **Control PC** | Procesos y ventanas | Pestañas | **Agente del PC** (chat que hace tareas en el PC). Ver sistema y discos. Usar la consola (PowerShell/CMD), abrir webs, rutas y aplicaciones, guardar archivos, terminar procesos, inspeccionar controles de ventanas (UI Automation), teclado y ratón, capturas de pantalla. |
| **Freefall** | Ejecuciones | Ficha con registro en directo y botón **Parar** | Lanzar tareas en simulación o en real, diagnóstico (`doctor`) y abrir la app de escritorio original. |
| **Agentes / Habilidades** | Sí | Sí | Crear especialistas con ámbito, modelo y habilidades. |
| **Paquetes** | Todos, instalados, sistema, externos, propios | Ficha | Instalar y desinstalar. La desinstalación muestra antes lo que se borrará y solo borra lo que creó el paquete. También importar y exportar .json o crear tus propios paquetes. |
| **IA** | Proveedores conocidos y a medida; cascadas por tipo | Tarjeta por proveedor | Clave ACTIVADA sin mostrarla, editar, borrar, conseguir clave; elegir y ordenar modelos por tipo. |
| **Carpetas del sistema** | Carpetas raíz | Ficha con subcarpetas y sus proyectos | Crear proyectos desde el contenido; dar acceso a la carpeta completa en modo equipo. |
| **Equipo / Ajustes** | Usuarios e invitaciones | Ficha con permisos por proyecto y por carpeta | Modo equipo, enlaces de invitación con rango, idioma, autonomía, consola, modelo de Freefall… |

Todas las listas siguen el mismo patrón: el nombre de la zona y el botón **Nuevo** arriba, y la tabla debajo. Un clic en cualquier parte de una fila abre su ficha. Borrar siempre pide confirmación.

---

## 3. Agentes en el IDE: el ámbito decide qué ven

| Ámbito | Contexto que recibe el modelo |
|---|---|
| `archivo` | El archivo abierto en el editor, **incluidos los cambios sin guardar**. |
| `archivo_deps` | El archivo abierto más los archivos locales que usa (`import`, `include/require`, `src`/`href`, `@import`). |
| `carpeta` | Todos los archivos de la carpeta actual del árbol. |
| `proyecto` | Inventario, hallazgos y tareas del proyecto, más el archivo actual y sus dependencias. |

Los agentes **no escriben en disco**. Proponen *borradores* con el protocolo de DevonMux (`<<<FILE:…>>>` y `<<<PATCH:…>>><<<SEARCH>>>…<<<REPLACE>>>`). Tú ves el diff y decides si aplicarlo. Al aplicarlo se guarda una copia de seguridad que puedes restaurar desde *Cambios*.

Los archivos sensibles (`.env`, claves, certificados…) nunca se envían a la IA, y los secretos se ocultan antes de enviar el contexto.

---

## 3b. Cómo responde el copiloto (formato JSON)

El copiloto pide a la IA **solo JSON** (modo JSON nativo en OpenAI y compatibles, `responseMimeType` en Gemini) y, si un modelo local mete texto alrededor, hace un intento de reparación.

```json
{
  "html": "<p>Contenido del chat, solo lo de dentro del body, sin markdown</p>",
  "plan": ["paso 1", "paso 2"],
  "files": [{"path": "informe.md", "project_id": 3, "op": "write", "content": "…", "why": "…"}],
  "records": [{"table": "tasks", "op": "insert", "values": {"title": "…"}, "why": "…"}],
  "agent_tasks": [{"project_id": 3, "agent": "Auditor de seguridad", "task": "…"}],
  "actions": [{"tool": "run_command", "args": {"command": "Get-Process"}, "why": "…"}],
  "questions": ["Lo que necesito saber para seguir"],
  "done": false
}
```

- `html` se limpia dos veces (servidor y navegador): sin `script`, `style`, `on…` ni enlaces `javascript:`.
- `files`, `records` y `agent_tasks` se convierten en acciones (`write_file`, `db_insert/update/delete`, `agent_task`) con su riesgo. Nada se salta la aprobación.
- `done: false` significa «quiero ver el resultado antes de seguir». Con lecturas automáticas vuelve a llamar al modelo (hasta 8 vueltas); con acciones pendientes espera a que apruebes y luego **continúa solo**.
- Lo producido queda en **Resultados**.

### Idiomas en paquetes

Un paquete puede traer idiomas además de agentes y habilidades. La clave es el texto en castellano tal como aparece en pantalla:

```json
"languages": [{"code": "fr", "name": "Français", "strings": {"Nuevo proyecto": "Nouveau projet"}}]
```

Al desinstalar el paquete se quita el idioma. Castellano e inglés no se pueden sustituir. Los textos se pintan siempre como texto, nunca como HTML. El contenido que escribes tú o la IA (nombres de proyectos, tareas, agentes) no se traduce.

---

## 4. Seguridad y confirmaciones

| Riesgo | Ejemplos | ¿Pide confirmación? |
|---|---|---|
| **Lectura** | listar tareas, leer archivos, procesos, ventanas, información del sistema, consultas a la base de datos | No. Se ejecuta y queda registrado. |
| **Bajo** | crear y actualizar tareas y notas, auditar | Sí en modo *Manual* (el predeterminado). No en modo *Asistido*. |
| **Alto** | comandos, lanzar o abrir programas, **abrir una URL**, escribir archivos, **cambiar agentes, habilidades o proyectos**, borrar registros, terminar procesos, teclado y ratón, Freefall | **Siempre**, en cualquier modo. |

Además:

- Los **comandos destructivos están bloqueados** aunque se confirmen: formatear, `diskpart`, `bcdedit`, borrar `C:\Windows`, `Program Files` o la raíz de un disco, desactivar Defender o el firewall, y descargar y ejecutar código remoto (`iex … DownloadString`). Para eso hay que usar Windows directamente.
- Freefall en modo **real** se lanza solo tras confirmarlo. Se para con **Esc dos veces** o con el botón **Parar**.
- Sin modo equipo, la API **solo responde a este PC** (127.0.0.1). Con modo equipo hay usuarios, roles y permisos por proyecto, y el control del PC queda reservado a administración.
- **Ninguna otra web puede usar la API**, aunque la tengas abierta en el mismo navegador: Nexus rechaza nombres de host desconocidos (*DNS rebinding*), peticiones de otro origen y cualquier acción sin la cabecera propia `X-Nexus`.
- El copiloto no lee claves ni certificados (`.pem`, `.key`, `.pfx`, `.ssh`, `.aws`, `.git-credentials`…) ni la carpeta `data` de Nexus, y oculta contraseñas y tokens en lo que lee.
- Las claves de los proveedores se guardan cifradas (Fernet) con la clave local `data/.secret`.

Más detalle, y las auditorías de las versiones 1.1 y 1.2 con sus pruebas, en [SECURITY.md](SECURITY.md).

---

## 5. Problemas de la versión 0.3 que se han corregido

| Problema | Causa | Solución (1.0) |
|---|---|---|
| Daba error al explorar una carpeta con `.pspimage` o `.jbf` | La ficha recorría todo el disco sin controlar permisos y el lector rechazaba los binarios con una excepción | El árbol carga cada carpeta al abrirla y tolera las carpetas sin permiso. Los binarios se reconocen y se ofrece abrirlos con su aplicación de Windows. |
| Registraba la carpeta entera sin preguntar | No había paso de inspección | Al registrar, la carpeta se **analiza** y, si tiene subcarpetas, aparece la pregunta *un proyecto por subcarpeta / uno solo / elegir en la tabla*. |
| Menús de la derecha descolocados (bajaban) | Maquetación con columnas flotantes y un div sin cerrar | Una sola barra superior horizontal, todo con flex/grid y sin elementos flotantes. |
| Fichas mezcladas con listas | Lista y edición en la misma vista | Patrón **lista → ficha** con dirección propia (`#/zona/id`), botón Nuevo y borrado controlado. |
| El panel mostraba datos de proyectos | — | El panel tiene botones de zona, indicadores que enlazan a su zona y el chat abajo. |
| Los paquetes instalados no aparecían ni se podían desinstalar | No se registraba qué creaba cada instalación | La tabla `package_installs` guarda lo creado. Al desinstalar se ve antes lo que se borrará y solo se borra eso. |
| No había IDE ni forma de volver a la ficha | — | IDE completo con **← Ficha del proyecto** y **Ficha de la carpeta**. |
| Control de Windows muy limitado | — | Consola, aplicaciones, archivos, procesos, ventanas y controles UIA, teclado y ratón, capturas y Freefall, todo registrado en Operaciones. |

---

## 6. Datos y migración desde la versión 0.3

Todo se guarda en `data/`: `nexus.db` (SQLite en modo WAL), `settings.json`, `.secret`, `backups/` (copias del IDE) y `captures/`.

**Para migrar:** con las dos versiones cerradas, copia el contenido de la carpeta `data` de la versión anterior (0.3, 1.0 o 1.1) en la `data` de la 1.2. Al arrancar, las tablas se migran solas (columnas nuevas y tablas nuevas) sin perder proyectos, tareas, notas, modelos ni agentes. Está probado con el esquema de la 0.3.
Hay una excepción: los paquetes que instalaste con la 0.3 no tienen registro de qué crearon. Aparecen como *disponibles* y sus agentes se conservan, pero hay que gestionarlos a mano.

---

## 7. Desarrollo

```bat
.venv\Scripts\python.exe launcher.py --no-browser   :: servidor
.venv\Scripts\python.exe -m pytest                   :: 48 pruebas (API, IDE, auditoría, paquetes, copiloto, seguridad)
.venv\Scripts\python.exe docs\visuals\render.py      :: regenera los diagramas del README
```

La documentación de la API está en `http://127.0.0.1:8790/docs`. Para probar desde ahí un `POST`, `PUT` o `DELETE` añade la cabecera `X-Nexus: 1`; sin ella la API lo rechaza a propósito. La arquitectura y las decisiones están en [ARQUITECTURA.md](ARQUITECTURA.md).

## 8. Licencias

- Freefall (`engine/`): MIT, de sus autores (ver `engine/LICENSE`).
- jQuery, DataTables y CodeMirror 5 (`web/vendor/`): MIT. Van incluidos para que todo funcione sin Internet.
"# freefall-nexus" 
