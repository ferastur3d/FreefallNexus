<div align="center">

# ◈ Freefall Nexus

**Your Windows PC, operated by AI — from one local app.**
**Puesto de mando local para controlar tu PC con IA.**

Projects, IDE with backups, tasks, agents, remote control, and the Freefall engine in a single app — with confirmation for every sensitive action.

`v1.2.1` · `English / Español` · `Python 3.12 / 3.13` · `FastAPI + SQLite` · `Windows 10 / 11` · `MIT`

[English](#-english) · [Español](#-español) · [Interactive Manual (EN/ES)](docs/manual.html) · [Screenshots](#-screenshots--capturas) · [Credits](#-credits--créditos)

<p align="center">
  <img src="docs/screenshots/panel.png" alt="Freefall Nexus dashboard: zone buttons, linked indicators, and the copilot with a pending approval action" width="900">
</p>

</div>

---

## English

**Freefall Nexus** is a local web application that combines two pieces into a single workspace:

1. **DevonMux (Ferastur3D project manager):** folder explorer, CodeMirror IDE with automatic backups, security and quality code audits, AI agents with reviewable diff drafts, reports, notes, and tasks.
2. **Freefall (full engine, MIT):** a fork of [Freefall](https://github.com/walidboulanouar/freefall) by Walid Boulanouar — the desktop agent that **looks at the screen and operates Windows** using UI Automation, real mouse and keyboard input, and optional voice.

On top of both sits an **agentic AI copilot** on the main dashboard and inside **PC Control**. Tell the assistant what you need: it opens applications, runs system commands, creates and edits files, updates database records, assigns tasks to specialized agents, generates images, and asks for your confirmation before anything delicate. Once approved, it **continues automatically** with the next step. Everything executed is logged in **Operations**, everything produced is tracked in **Results**, and pending work lives in **Tasks**.

Works offline for all local features and local models (Ollama / LM Studio); Internet is only required for cloud AI providers. PHP, XAMPP, and Apache are **not** required. Desktop control works on **Windows 10/11** only.

### What’s new in v1.2

- **Streamlined AI setup:** known providers come preconfigured with their base URL — just paste your API key. Shows **ACTIVATED**, with *Edit*, key removal (with confirmation), and *Get key* links. Custom OpenAI-compatible providers are also supported.
- **Model cascades by output type:** chat, image, video, audio, 3D objects, and embeddings. Click models in your preferred order. Failures move a model to the end; rate limits (`429`) apply a short cooldown while keeping its priority slot.
- **Structured JSON copilot protocol:** `html` for the chat UI, `plan`, `files`, `records`, `agent_tasks`, `actions`, `questions`, and `done`. Every file write, DB mutation, or agent task becomes a risk-rated action subject to approval.
- **New project form & bulk discovery:** name plus optional folder (linked if it exists, created on save if it does not). If a folder contains subfolders, Nexus asks whether to create one project per subfolder.
- **System folders:** register root directories (e.g., `C:\xampp\htdocs`) to bulk-create projects or grant full-folder access in Team mode.
- **Team mode, users & invitations:** invite links with preconfigured roles and per-project or per-folder permissions.
- **Results center:** unified list of all agentic outputs (files, DB records, reports, images, commands, Freefall runs).
- **Language packs:** Spanish and English built in; additional UI languages can be installed via `.json` packages.
- **Live Remote Control:** operate your PC from a phone or another computer on your LAN with a live view of the primary screen.

### How a request flows & architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/overview.dark.svg">
  <img alt="Flow: chat → API guard → copilot proposes → you approve delicate actions → executed and logged" src="docs/visuals/overview.light.svg" width="760">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/architecture.dark.svg">
  <img alt="Architecture: SPA UI → FastAPI API → copilot and SQLite; copilot → PC control and Freefall engine" src="docs/visuals/architecture.light.svg" width="900">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/quickstart.dark.svg">
  <img alt="Install with install.bat, start with start.bat, open http://127.0.0.1:8790, and test with run_tests.bat" src="docs/visuals/quickstart.light.svg" width="760">
</picture>

> Each card in the diagrams references the exact source file and line numbers backing it. Regenerate them with `python docs/visuals/render.py` (*readme-visual-kit* format, which verifies line ranges first).

### Installation & Quick Start (Windows)

1. Install [Python](https://www.python.org/downloads/) **3.12 or 3.13** (check *Add Python to PATH*).
2. Clone or extract the repository (e.g., into `C:\FreefallNexus`):
   ```bat
   git clone https://github.com/ferastur3d/FreefallNexus.git
   cd FreefallNexus
   ```
3. Double-click **`install.bat`**. It creates `.venv` with Python 3.12/3.13 and installs Nexus, the Freefall engine (`engine/`), and desktop automation dependencies.
4. Double-click **`start.bat`**. Your browser opens `http://127.0.0.1:8790`.
5. Go to **System → AI · providers and keys**, paste your API key (Gemini, OpenAI, Claude, OpenRouter, DeepSeek, Mistral, Groq, xAI, or local Ollama / LM Studio). Models are detected automatically. Then order your models in **AI · cascades by type**.
6. Under **Projects → New project**, create a workspace or use **System → System folders** to scan existing directories.
7. Switch UI language (English / Español) in the top-right corner.

Optional scripts:

- `install_voice.bat`: installs local microphone & voice support for Freefall (~120 MB).
- `open_firewall.bat`: opens port `8790` in Windows Firewall for LAN access.
- `start_network.bat`: exposes the app on the local network (enable **Team mode** under *System → Team* first).
- `run_tests.bat`: runs the automated test suite.

> **Why port 8790?** Freefall already uses `8765–8767` (`freefall serve`) and `8770` (pointer lane). Port `8790` lets both run simultaneously without conflicts. Use `start.bat --port 8800` if you need another port.

### Example Prompts

- *“Open Notepad and write a shopping list.”*
- *“Send a WhatsApp to +34 600 000 000 saying I’ll be there in 10 minutes.”*
- *“What is taking up space on drive C:?”*

Results depend on the chosen AI model and on the UI controls each Windows application exposes.

### Application Zones

| Zone | List View (DataTable) | Detail View | What you can do |
|---|---|---|---|
| **Dashboard** | Zone shortcuts & linked KPIs | — | Chat with the copilot, approve, reject, or **Approve all**. Voice dictation. |
| **Projects** | Registered projects | Tabs: Summary, Folders, Explorer, Tasks, Notes, Findings, Reports, Changes, AI Drafts | Open IDE, run code audits, launch agent teams, add folders, unlink project (does not delete disk files). |
| **IDE** | — | `#/ide/<id>` | Syntax-highlighted editor, save with backup, create/rename/delete files, launch scoped agents, review diffs, apply patches. Includes **← Project sheet** & **Folder sheet** buttons. |
| **Tasks** | Open, overdue, in progress… | Editable sheet | Track manual, audit, agent, and copilot tasks. |
| **Notes** | All notes | Detail sheet | Project decisions, ideas, and reminders. |
| **Findings** | Critical, open, resolved… | Code snippet + exact line link to IDE | Resolve, ignore, or reopen audit findings. |
| **Reports** | Audits & agent jobs | Report viewer + `.md` download | Inspect full audit and agent summaries. |
| **Results** | Files, records, agents, reports, images, commands, Freefall | Detail & direct links | Review everything produced by agentic runs. |
| **Operations** | Pending approval, today, done, failed… | Arguments & output | Approve, reject, retry, or manually trigger an operation. |
| **PC Control** | Processes & windows | Tabs | **PC Agent** chat, system/disk info, PowerShell/CMD console, app/URL/path launcher, file save, kill process, UI Automation inspector, mouse/keyboard, screenshots, and **Remote control**. |
| **Freefall** | Engine runs | Live log + **Stop** button | Run desktop tasks in simulation or live mode, run `doctor` diagnostics, or open the original desktop app. |
| **Agents / Skills** | Yes | Yes | Create specialist agents with scope, model, and reusable skills. |
| **Packages** | All, installed, system, external, custom | Detail sheet | Install/uninstall safely (tracks created items in `package_installs`), import/export `.json`, or build custom packages. |
| **AI** | Known & custom providers; cascades | Provider card | Key stored encrypted (**ACTIVATED**), edit, delete, get key; order models by media/task type. |
| **System Folders** | Root directories | Subfolders & linked projects | Bulk-create projects from subdirectories; grant full-folder access in Team mode. |
| **Team / Settings** | Users & invite links | Per-project & per-folder ACLs | Toggle Team mode, generate role-scoped invite links, set language, autonomy level, console rules, Freefall model. |

### IDE Agent Scopes & Diff Protocol

| Scope | Context sent to the AI model |
|---|---|
| `archivo` (`file`) | Currently open file in the editor, **including unsaved changes**. |
| `archivo_deps` (`file_deps`) | Open file plus local referenced dependencies (`import`, `include/require`, `src`/`href`, `@import`). |
| `carpeta` (`folder`) | All files in the active directory of the project tree. |
| `proyecto` (`project`) | Project inventory, findings, and tasks, plus the active file and its dependencies. |

Agents **never write directly to disk**. They propose reviewable drafts using the DevonMux protocol (`<<<FILE:…>>>` and `<<<PATCH:…>>><<<SEARCH>>>…<<<REPLACE>>>`). You inspect the diff and decide whether to apply it; applying automatically creates a restorable backup under *Changes*. Sensitive files (`.env`, keys, certificates, `data/`) are never sent, and secrets are masked prior to sending context.

### Copilot Structured JSON Protocol

The copilot enforces **JSON-only output** (native JSON mode on OpenAI/compatible APIs, `responseMimeType` on Gemini, with automatic repair fallback for local models):

```json
{
  "html": "<p>Chat response content (body-inner HTML only, no markdown)</p>",
  "plan": ["step 1", "step 2"],
  "files": [{"path": "report.md", "project_id": 3, "op": "write", "content": "…", "why": "…"}],
  "records": [{"table": "tasks", "op": "insert", "values": {"title": "…"}, "why": "…"}],
  "agent_tasks": [{"project_id": 3, "agent": "Security Auditor", "task": "…"}],
  "actions": [{"tool": "run_command", "args": {"command": "Get-Process"}, "why": "…"}],
  "questions": ["Clarification needed to continue"],
  "done": false
}
```

- `html` is sanitized twice (server and browser): strips `<script>`, `<style>`, `on*` handlers, and `javascript:` URIs.
- `files`, `records`, and `agent_tasks` are converted into risk-tagged actions (`write_file`, `db_insert/update/delete`, `agent_task`). Nothing bypasses approval.
- `done: false` loops automatically for safe read-only calls (up to 8 turns) or pauses for approval and **resumes automatically** once approved.

Language packs inside packages follow:
```json
"languages": [{"code": "fr", "name": "Français", "strings": {"Nuevo proyecto": "Nouveau projet"}}]
```

### Remote Control (Phone or Another PC)

1. Enable **Team mode** under *System → Team* and create the administrator account.
2. Run `open_firewall.bat`, then run `start_network.bat`.
3. Find your PC’s LAN IP with `ipconfig`, then open `http://PC-IP:8790` on your phone or secondary PC and sign in.
4. Open **PC Control → Remote control**.

| Action | Mouse | Touch |
|---|---|---|
| **Click** | Left button | Tap |
| **Right click** | Right button | Press & hold |
| **Drag** | Drag | Swipe |
| **Scroll** | Scroll wheel | — |

To type, click on the live screen view and use your keyboard, or use the dedicated text input box.

### Confirmations, Security & Safety

| Risk Level | Examples | Asks for confirmation? |
|---|---|---|
| **Read** | Listing tasks, reading files, processes, windows, system info, DB read queries | No — runs immediately and is logged. |
| **Low** | Opening apps, typing/clicking routine UI, creating/updating tasks & notes, running audits | Yes in *Manual* mode (default). Automatic in *Assisted* mode. |
| **High** | Scripts, most shell commands, terminals, overwriting/deleting files, opening URLs, modifying agents/skills/projects, killing processes, delete/buy/pay UI actions, Freefall live mode | **Always**, in every autonomy mode. |

Key security guarantees and cautions:

- **Blocked destructive commands:** formatting drives, `diskpart`, `bcdedit`, deleting `C:\Windows`, `Program Files`, or drive roots, disabling Windows Defender/Firewall, and remote download-and-execute (`iex … DownloadString`) are blocked even if confirmed.
- **Emergency stop for Freefall:** live desktop execution requires confirmation and can be stopped anytime with **Esc twice** or the **Stop** button.
- **Prompt injection caution:** because AI can chain steps autonomously, a malicious webpage or file could attempt to mislead it. Supervise the assistant around banking, email, and sensitive accounts.
- **Local-only default & origin guard:** without Team mode, the API binds strictly to `127.0.0.1`. Cross-origin requests, unknown `Host` headers (DNS rebinding), and mutating requests without the custom `X-Nexus` header are rejected.
- **Secrets & `data/` protection:** API keys are encrypted with Fernet using `data/.secret`. Never commit or share `data/`.
- **LAN HTTP warning:** `open_firewall.bat`, `start_network.bat`, and **Team mode** serve plain HTTP without TLS. Use only on trusted private networks.
- **Remote control:** remote mouse/keyboard input executes immediately with no confirmation and is not logged.

### Troubleshooting (Quick Fixes)

| Problem | Solution |
|---|---|
| Missing Python module on startup | Run `install.bat` again. |
| Port `8790` already in use | Run `start.bat --port 8800`. |
| Elevated/Administrator windows ignore input | Launch Freefall Nexus as Administrator. |
| Remote page not reachable from phone/PC | Verify Windows Firewall (`open_firewall.bat`), check `ipconfig`, and make sure `start_network.bat` is running. |

### Data, Migration & Development

All state is stored in `data/`: `nexus.db` (SQLite WAL), `settings.json`, `.secret`, `backups/`, and `captures/`. To migrate from `0.3`, `1.0`, or `1.1`, close both versions and copy your old `data/` folder into the new installation — schema migrations run automatically on startup (note: packages installed in `0.3` lack `package_installs` tracking and appear as *available* while keeping their agents).

```bat
.venv\Scripts\python.exe launcher.py --no-browser   :: start server without opening browser
.venv\Scripts\python.exe -m pytest                   :: run 48 automated tests
.venv\Scripts\python.exe docs\visuals\render.py      :: regenerate README SVG diagrams
```

OpenAPI docs are served at `http://127.0.0.1:8790/docs` (include header `X-Nexus: 1` when testing `POST`/`PUT`/`DELETE`). See [SECURITY.md](SECURITY.md) and [ARQUITECTURA.md](ARQUITECTURA.md) for deeper technical details.

---

## Español

**Freefall Nexus** une dos piezas en una sola aplicación web local:

1. **DevonMux (gestor de proyectos propio de Ferastur3D):** explorador de carpetas, IDE CodeMirror con copias de seguridad automáticas, auditoría de seguridad y calidad, agentes IA con borradores revisables mediante diff, informes, notas y tareas.
2. **Freefall (motor completo, MIT):** fork de [Freefall](https://github.com/walidboulanouar/freefall), de Walid Boulanouar — el agente que **mira la pantalla y maneja el ordenador** mediante UI Automation de Windows, ratón y teclado reales y voz opcional.

Por encima trabaja un **copiloto agéntico** en el panel inicial y en **Control PC**. Pide lo que necesites al asistente: abre programas, encuentra botones y campos, hace clic, escribe, ejecuta comandos, crea y guarda archivos, modifica la base de datos, encarga trabajo a agentes especializados, genera imágenes y comprueba el resultado, pidiendo confirmación para todo lo delicado. Cuando apruebas, **sigue solo** con el siguiente paso. Todo lo ejecutado queda en **Operaciones**, lo producido en **Resultados** y lo pendiente en **Tareas**.

Funciona sin Internet para todas las funciones locales y modelos locales (Ollama / LM Studio); solo requiere conexión para proveedores en la nube. **No hacen falta PHP, XAMPP ni Apache.** El control del escritorio funciona únicamente en **Windows 10/11**.

### Novedades de la versión 1.2

- **IA como en DevonMux:** los proveedores conocidos ya traen su dirección base; solo pegas tu clave. Aparece como **ACTIVADA**, con *Editar ficha*, borrado con confirmación y enlace *Conseguir clave* en la web del proveedor. Se mantiene soporte para proveedores a medida compatibles con OpenAI.
- **Cascadas por tipo de resultado:** chat, imagen, vídeo, sonido, objetos 3D y embeddings. Pinchas los modelos en el orden que prefieras. Si uno falla pasa al final; si es por cuota (`429`), descansa unos minutos conservando su puesto.
- **Respuesta estructurada del copiloto (JSON):** `html` para el chat, `plan`, `files`, `records`, `agent_tasks`, `actions`, `questions` y `done`. Cada archivo, registro o tarea de agente se convierte en una acción con nivel de riesgo y aprobación.
- **Nuevo proyecto con formulario:** nombre y carpeta opcional (se asocia si existe o se crea al guardar). Si tiene subcarpetas, pregunta si crear un proyecto por subcarpeta.
- **Carpetas del sistema:** registras carpetas raíz (p. ej. `C:\xampp\htdocs`) y Nexus ofrece crear proyectos desde su contenido o dar acceso a la carpeta completa en modo equipo.
- **Usuarios e invitaciones (Modo equipo):** enlaces de invitación con rol y permisos prefijados por proyecto o por carpeta.
- **Resultados:** lista unificada de todo lo producido (archivos, registros, informes, imágenes, comandos, ejecuciones de Freefall).
- **Idiomas en paquetes:** castellano e inglés de serie; otros idiomas se instalan mediante paquetes `.json`.
- **Control remoto en directo:** maneja tu PC desde el móvil u otro ordenador de la red local viendo la pantalla principal en directo.

### Flujo de petición y arquitectura

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/overview.dark.svg">
  <img alt="Flujo: chat → guardia de la API → copiloto propone → apruebas lo delicado → se ejecuta y se registra" src="docs/visuals/overview.light.svg" width="760">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/architecture.dark.svg">
  <img alt="Arquitectura: interfaz SPA → API FastAPI → copiloto y SQLite; copiloto → control del PC y motor Freefall" src="docs/visuals/architecture.light.svg" width="900">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/visuals/quickstart.dark.svg">
  <img alt="Instalar con install.bat, arrancar con start.bat, abrir http://127.0.0.1:8790 y comprobar con run_tests.bat" src="docs/visuals/quickstart.light.svg" width="760">
</picture>

> Cada tarjeta de los diagramas indica el archivo y las líneas de código que la respaldan. Se regeneran con `python docs/visuals/render.py`, que verifica previamente que las líneas siguen existiendo.

### Instalación y arranque rápido (Windows)

1. Instala [Python](https://www.python.org/downloads/) **3.12 o 3.13** (marca *Add Python to PATH*).
2. Clona el repositorio o descomprime el zip, por ejemplo en `C:\FreefallNexus`:
   ```bat
   git clone https://github.com/ferastur3d/FreefallNexus.git
   cd FreefallNexus
   ```
3. Doble clic en **`install.bat`**. Crea `.venv` con Python 3.12/3.13 e instala Nexus, el motor Freefall (`engine/`) y el control de escritorio.
4. Doble clic en **`start.bat`**. Se abre `http://127.0.0.1:8790`.
5. En **Sistema → IA · proveedores y claves**, pega la clave de Gemini, OpenAI, Claude, OpenRouter, DeepSeek, Mistral, Groq o xAI (o usa Ollama / LM Studio en local). Los modelos se detectan solos. Después ordénalos en **IA · cascadas por tipo**.
6. En **Proyectos → Nuevo proyecto** registra tu primer proyecto o usa **Sistema → Carpetas del sistema** para detectar varios de golpe.
7. Cambia el idioma arriba a la derecha (castellano / English).

Scripts opcionales:

- `install_voice.bat`: instala micrófono y voz local de Freefall (~120 MB).
- `open_firewall.bat`: abre el puerto en el firewall de Windows para acceso en red local.
- `start_network.bat`: sirve la app en la red local (activa antes **Modo equipo** en *Sistema → Equipo*).
- `run_tests.bat`: ejecuta las pruebas automáticas.

> **¿Por qué el puerto 8790?** Freefall ya usa `8765–8767` (`freefall serve`) y `8770` (pointer lane). Con `8790` ambos conviven sin conflictos. Si necesitas otro: `start.bat --port 8800`.

### Ejemplos de uso

- *«Abre el Bloc de notas y escribe la lista de la compra».*
- *«Envía un WhatsApp al +34 600 000 000 diciendo que llego en 10 minutos».*
- *«¿Qué está ocupando espacio en el disco C:?»*

El resultado depende del modelo seleccionado y de los controles que cada aplicación muestre a Windows.

### Qué hay en cada zona

| Zona | Lista (DataTable) | Ficha | Qué puedes hacer |
|---|---|---|---|
| **Panel** | Botones a cada zona e indicadores enlazados | — | Chatear con el copiloto, que actúa sobre el PC. Aprobar, rechazar o **Aprobar todo**. Dictar por voz. |
| **Proyectos** | Proyectos registrados | Pestañas: Resumen, Carpetas, Explorador, Tareas, Notas, Hallazgos, Informes, Cambios y Borradores IA | Abrir el IDE, auditar, lanzar el equipo de agentes, añadir carpetas, dar de baja (no borra el disco). |
| **IDE** | — | `#/ide/<id>` | Editar con resaltado, guardar con copia, crear, renombrar y borrar. Lanzar un agente por ámbito. Revisar diffs y aplicar. Botones **← Ficha del proyecto** y **Ficha de la carpeta**. |
| **Tareas** | Abiertas, vencidas, en curso… | Ficha editable | Controlar lo hecho y lo que falta (manuales, de auditoría, de agentes y del copiloto). |
| **Notas** | Todas | Ficha | Decisiones, ideas y pendientes por proyecto. |
| **Hallazgos** | Graves, abiertos, resueltos… | Ficha con código y enlace al IDE en la línea exacta | Resolver, ignorar o reabrir. |
| **Informes** | Auditorías y trabajos de agentes | Ficha con informe y descarga `.md` | Consultar auditorías e informes completos. |
| **Resultados** | Archivos, registros, agentes, informes, imágenes, comandos, Freefall | Ficha con detalle y enlaces | Ver todo lo producido por el trabajo agéntico. |
| **Operaciones** | Por aprobar, hoy, hechas, con error… | Ficha con argumentos y resultado | Aprobar, rechazar, repetir o lanzar una operación manualmente. |
| **Control PC** | Procesos y ventanas | Pestañas | **Agente del PC**, sistema y discos, consola PowerShell/CMD, abrir webs/rutas/apps, guardar archivos, terminar procesos, inspeccionar controles UI Automation, teclado/ratón, capturas y **Control remoto**. |
| **Freefall** | Ejecuciones | Ficha con registro en directo y botón **Parar** | Lanzar tareas en simulación o real, diagnóstico (`doctor`) y abrir la app de escritorio original. |
| **Agentes / Habilidades** | Sí | Sí | Crear especialistas con ámbito, modelo y habilidades. |
| **Paquetes** | Todos, instalados, sistema, externos, propios | Ficha | Instalar y desinstalar con seguridad (muestra antes qué borrará usando `package_installs`), importar/exportar `.json` o crear paquetes propios. |
| **IA** | Proveedores conocidos y a medida; cascadas por tipo | Tarjeta por proveedor | Clave ACTIVADA sin mostrarla, editar, borrar, conseguir clave; elegir y ordenar modelos por tipo. |
| **Carpetas del sistema** | Carpetas raíz | Ficha con subcarpetas y sus proyectos | Crear proyectos desde el contenido; dar acceso a la carpeta completa en modo equipo. |
| **Equipo / Ajustes** | Usuarios e invitaciones | Ficha con permisos por proyecto y carpeta | Modo equipo, enlaces de invitación con rango, idioma, autonomía, consola, modelo de Freefall… |

Todas las listas siguen el mismo patrón **lista → ficha** (`#/zona/id`), con botón **Nuevo** arriba y confirmación obligatoria al borrar.

### Agentes en el IDE: ámbitos y protocolo

| Ámbito | Contexto que recibe el modelo |
|---|---|
| `archivo` | El archivo abierto en el editor, **incluidos los cambios sin guardar**. |
| `archivo_deps` | El archivo abierto más los archivos locales que usa (`import`, `include/require`, `src`/`href`, `@import`). |
| `carpeta` | Todos los archivos de la carpeta actual del árbol. |
| `proyecto` | Inventario, hallazgos y tareas del proyecto, más el archivo actual y sus dependencias. |

Los agentes **no escriben en disco**. Proponen *borradores* con el protocolo de DevonMux (`<<<FILE:…>>>` y `<<<PATCH:…>>><<<SEARCH>>>…<<<REPLACE>>>`). Tú ves el diff y decides si aplicarlo; al hacerlo se crea una copia de seguridad restaurable en *Cambios*. Los archivos sensibles (`.env`, claves, certificados…) nunca se envían y los secretos se ocultan.

### Formato JSON del copiloto e idiomas en paquetes

El copiloto exige **solo JSON** (modo JSON nativo en OpenAI/compatibles y `responseMimeType` en Gemini, con reparación automática para modelos locales):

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

- `html` se sanea dos veces (servidor y navegador) eliminando `script`, `style`, `on…` y enlaces `javascript:`.
- `files`, `records` y `agent_tasks` se convierten en acciones (`write_file`, `db_insert/update/delete`, `agent_task`) con riesgo y aprobación.
- `done: false` encadena lecturas automáticas (hasta 8 vueltas) o espera tu aprobación y **continúa solo** al aprobar.

Idiomas en paquetes `.json`:
```json
"languages": [{"code": "fr", "name": "Français", "strings": {"Nuevo proyecto": "Nouveau projet"}}]
```

### Control remoto desde móvil u otro PC

1. Activa el **Modo equipo** en *Sistema → Equipo* y crea el administrador.
2. Ejecuta `open_firewall.bat` y luego `start_network.bat`.
3. Mira la IP de tu PC con `ipconfig`, abre `http://IP-DEL-PC:8790` en el móvil u otro PC (en la misma red) e inicia sesión.
4. Pulsa **Control remoto** dentro de **Control PC**.

| Acción | Ratón | Táctil |
|---|---|---|
| **Clic** | Botón izquierdo | Toque |
| **Clic derecho** | Botón derecho | Mantener pulsado |
| **Arrastrar** | Arrastrar | Deslizar |
| **Desplazar** | Rueda | — |

Para escribir, pulsa sobre la pantalla en directo y usa tu teclado o el cuadro de texto.

### Seguridad y confirmaciones

| Riesgo | Ejemplos | ¿Pide confirmación? |
|---|---|---|
| **Lectura** | Listar tareas, leer archivos, procesos, ventanas, info del sistema, consultas de lectura a BD | No. Se ejecuta y queda registrado. |
| **Bajo** | Abrir programas, escribir/hacer clic normal, crear y actualizar tareas y notas, auditar | Sí en modo *Manual* (predeterminado). Automático en modo *Asistido*. |
| **Alto** | Scripts, la mayoría de comandos, consolas/terminales, abrir URLs, escribir/sobrescribir/borrar archivos, cambiar agentes/habilidades/proyectos, borrar registros, terminar procesos, botones como eliminar/comprar/pagar, teclado y ratón directos, Freefall en modo real | **Siempre**, en cualquier modo. |

Reglas críticas de seguridad:

- **Comandos destructivos bloqueados:** formatear, `diskpart`, `bcdedit`, borrar `C:\Windows`, `Program Files` o la raíz de un disco, desactivar Defender o el firewall, y descargar/ejecutar código remoto (`iex … DownloadString`) se bloquean incluso aunque se intenten confirmar.
- **Parada de emergencia de Freefall:** el modo **real** exige confirmación previa y se detiene pulsando **Esc dos veces** o con el botón **Parar**.
- **Supervisión con banca y correo:** la IA puede actuar sin preguntar en acciones permitidas; una web o archivo malicioso podría intentar engañarla (*prompt injection*). Supervísala con banca online y correo.
- **Solo localhost por defecto y protección anti-origen:** sin Modo equipo la API solo responde a `127.0.0.1`. Rechaza peticiones de otro origen, hosts desconocidos (*DNS rebinding*) y mutaciones sin cabecera `X-Nexus`.
- **Protege `data/`:** las claves de IA se guardan cifradas (Fernet) usando `data/.secret`. Haz copia de seguridad de `data/` y **nunca** la subas a Git ni la compartas.
- **Red local sin HTTPS:** `open_firewall.bat`, `start_network.bat` y **Modo equipo** usan HTTP sin cifrar. Solo en redes de confianza.
- **Control remoto:** la entrada remota es inmediata, no pide confirmación y no queda registrada.

Más detalles y auditorías 1.1 / 1.2 en [SECURITY.md](SECURITY.md).

### Problemas comunes

| Problema | Solución |
|---|---|
| Falta un módulo al arrancar | Ejecuta de nuevo `install.bat`. |
| Puerto `8790` ocupado | Arranca con `start.bat --port 8800`. |
| Las ventanas de administrador no responden | Ejecuta Nexus como administrador. |
| No carga la página desde otro dispositivo | Revisa el firewall (`open_firewall.bat`), la IP (`ipconfig`) y que `start_network.bat` esté abierto. |

### Problemas de la v0.3 corregidos y migración

- **Binarios `.pspimage`/`.jbf` y permisos:** el árbol carga bajo demanda tolerando carpetas sin permiso y ofreciendo abrir binarios con su app de Windows.
- **Carpetas con subcarpetas y menús:** pregunta *un proyecto por subcarpeta / uno solo / elegir en tabla*, barra superior sin floats, patrón **lista → ficha**, indicador de **Panel** limpio, desinstalación precisa vía `package_installs`, IDE completo con retorno a ficha, y Control PC completo.
- **Migración:** con las dos versiones cerradas, copia el contenido de `data/` (de 0.3, 1.0 o 1.1) dentro del `data/` de la 1.2. Las tablas se migran solas al arrancar (en paquetes de la 0.3 sus agentes se conservan, pero deben gestionarse manualmente al no existir `package_installs`).

### Desarrollo

```bat
.venv\Scripts\python.exe launcher.py --no-browser   :: servidor sin navegador
.venv\Scripts\python.exe -m pytest                   :: 48 pruebas (API, IDE, auditoría, paquetes, copiloto, seguridad)
.venv\Scripts\python.exe docs\visuals\render.py      :: regenera los diagramas del README
```

Documentación OpenAPI en `http://127.0.0.1:8790/docs` (añade cabecera `X-Nexus: 1` para probar `POST`/`PUT`/`DELETE`). Arquitectura en [ARQUITECTURA.md](ARQUITECTURA.md).

---

## 📸 Screenshots / Capturas

| IA · proveedores y claves | IA · cascadas por tipo | Nuevo proyecto |
|---|---|---|
| <img src="docs/screenshots/ia-proveedores.png" alt="AI providers and keys" width="300"> | <img src="docs/screenshots/ia-cascadas.png" alt="AI cascades by type" width="300"> | <img src="docs/screenshots/nuevo-proyecto.png" alt="New project form" width="300"> |
| **Carpeta del sistema / System folder** | **Resultados / Results** | **Interfaz en inglés / English UI** |
| <img src="docs/screenshots/carpeta-sistema.png" alt="System folder detail" width="300"> | <img src="docs/screenshots/resultados.png" alt="Results list" width="300"> | <img src="docs/screenshots/panel-en.png" alt="Dashboard in English" width="300"> |
| **Proyectos / Projects** | **Ficha de proyecto / Project sheet** | **IDE con agentes / IDE** |
| <img src="docs/screenshots/proyectos.png" alt="Projects list" width="300"> | <img src="docs/screenshots/ficha-proyecto.png" alt="Project sheet" width="300"> | <img src="docs/screenshots/ide.png" alt="IDE with agents" width="300"> |
| **Control del PC / PC Control** | **Freefall** | **Operaciones / Operations** |
| <img src="docs/screenshots/control-pc.png" alt="PC Control" width="300"> | <img src="docs/screenshots/freefall.png" alt="Freefall runs" width="300"> | <img src="docs/screenshots/operaciones.png" alt="Operations log" width="300"> |

---

## 👥 Credits / Créditos

- **Ferastur3D** (Fernando): author of Freefall Nexus / autor de Freefall Nexus.
- **[Walid Boulanouar](https://github.com/walidboulanouar/freefall)**: creator of Freefall, the engine forked in `engine/` / creador de Freefall, el motor incluido como fork en `engine/`.
- **Javier López Presa**: collaboration / colaboración.
- **Claude** (Anthropic) & **Gemini** (Google): AI assistance in development / asistencia de IA en el desarrollo.

## 📄 License / Licencia

[MIT](LICENSE) © 2026 Ferastur3D. Freefall (`engine/`) keeps its own MIT copyright (see `engine/LICENSE`). jQuery, DataTables, and CodeMirror 5 (`web/vendor/`) are also MIT licensed and bundled for offline use.