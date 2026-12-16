# Arquitectura de Freefall Nexus 1.2

## Visión general

```
┌──────────────────────────── Navegador (SPA, web/) ────────────────────────────┐
│ Panel+chat · Proyectos · IDE · Tareas · Notas · Hallazgos · Informes ·        │
│ Resultados · Operaciones · Control PC · Freefall · IA · Carpetas · Equipo     │
│ core.js: router #/zona/id · NX.list (DataTables) · NX.ficha · NX.confirm      │
└───────────────▲───────────────────────────────────────────────────────────────┘
                │ JSON /api/*   (127.0.0.1:8790; red local solo con modo equipo)
┌───────────────┴──────────────── FastAPI (nexus/app.py) ───────────────────────┐
│ middleware de equipo (roles, permisos por proyecto, control del PC = admin)   │
├──────────────┬──────────────┬──────────────┬──────────────┬──────────────────┤
│ scanner.py   │ ide.py       │ auditor.py   │ agents.py    │ copilot.py       │
│ inspección,  │ guardar con  │ reglas PHP/  │ ámbitos,     │ bucle agéntico   │
│ índice,      │ copia,       │ Py/JS, nota  │ borradores   │ JSON, registro   │
│ árbol lazy   │ changelog,   │ 0-100,       │ FILE/PATCH,  │ de herramientas  │
│ y binarios   │ deps, diff   │ tareas auto  │ equipo       │ y riesgos        │
├──────────────┴──────────────┴──────────────┴──────────────┴─────────┬────────┤
│ models.py (cascada Claude/Gemini/OpenAI-compatible/Ollama/LM Studio) │ actions│
│ packages.py (instalar/desinstalar con registro) · auth.py (equipo)   │ (log)  │
├──────────────────────────────────────────────────────────────────────┴────────┤
│ pccontrol.py: comandos (con lista de bloqueo), apps, archivos, procesos,       │
│               ventanas y controles UIA (pywinauto), teclado/ratón, capturas    │
│ freefall_bridge.py: `python -P -m freefall run …` en subproceso + log en BD    │
└───────────────▲───────────────────────────────────────────────▲───────────────┘
                │ SQLite WAL (data/nexus.db)                     │ subproceso
                │                                       ┌────────┴────────┐
                │                                       │ engine/ Freefall│
                │                                       │ (MIT, completo) │
                │                                       └─────────────────┘
```

## Decisiones y por qué

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Un solo entorno virtual** (`pip install -e engine`) | Dos venvs (Nexus y Freefall) | Las versiones fijadas de Freefall (starlette 1.10, uvicorn 0.57, pydantic 2.14, httpx 0.29) son compatibles con FastAPI 0.168.1. `pip check` queda limpio. Así hay una sola instalación y un único Python. |
| **Freefall en subproceso**, no importado | Importar `freefall` en el servidor | Freefall instala ganchos de teclado y controla ratón y pantalla. En su propio proceso se puede parar con `terminate` sin tumbar la web, y su salida queda línea a línea en `freefall_runs.log`. |
| **`python -P -m freefall`** | `python -m freefall` | Freefall tiene un `types.py` que tapa el módulo estándar si se ejecuta desde su carpeta. `-P` evita que el directorio actual entre en `sys.path`. |
| **Registro `actions` para todo** | Ejecutar directamente | Hay un único punto de verdad: qué se propuso, quién lo aprobó, cuándo y con qué resultado. El chat, la consola, el escritorio y Freefall pasan por él. |
| **Riesgo por herramienta** (lectura/bajo/alto) | Confirmar todo / nada | Confirmar todo hace inútil al agente y no confirmar nada es peligroso. Lo destructivo se bloquea siempre. |
| **Protocolo JSON del copiloto** (`html`, `plan`, `files`, `records`, `agent_tasks`, `actions`, `questions`, `done`) | *Function calling* nativo de cada proveedor | Funciona igual con Claude, Gemini, OpenAI y modelos locales pequeños. Se pide en modo JSON nativo cuando existe y se repara una vez si falla. `files/records/agent_tasks` se traducen a acciones con riesgo (`normalize`). Con `done=false` el modelo ve los resultados y sigue, hasta 8 rondas; tras aprobar, `resume` continúa solo. |
| **Cascadas por tipo de resultado** | Una sola cascada para todo | Un modelo de imagen no sirve para chat. Cada tipo (chat, imagen, vídeo, sonido, 3D, embeddings) tiene su orden. Un fallo manda el modelo al final; una cuota agotada solo lo pausa (`cooldown_until`), porque vuelve a funcionar en minutos. |
| **Catálogo de proveedores en código** (`ai_catalog.py`) | Pedir siempre la dirección | Es lo que hacía DevonMux: la persona solo pega la clave. El proveedor a medida sigue para lo que no está en el catálogo. |
| **Traducción del DOM con diccionario** (`i18n.js`) | Claves en todas las plantillas | Cero cambios en las pantallas: un `MutationObserver` traduce lo que se pinta. Un idioma nuevo es solo un JSON (de serie o en un paquete). Los textos se escriben como texto, nunca como HTML. |
| **Invitaciones con token de un solo uso visible** | Crear usuarios a mano | La persona invitada elige su contraseña; el admin nunca la conoce. Solo se guarda el hash del token. |
| **Borradores IA (ghost files)** | Que el agente escriba en disco | Revisión humana con diff. Al aplicar se guarda una copia y se puede restaurar. Es lo heredado de DevonMux. |
| **Árbol perezoso** | Recorrer todo al abrir la ficha | Este era el origen del error de la 0.3: carpetas sin permiso y binarios. Ahora solo se lee lo que se abre y los errores se muestran en el nodo. |
| **SPA sin framework + DataTables + CodeMirror 5 incluidos** | React/Vue con compilación | Sin Node ni compilación, funciona sin Internet y cualquier cambio es editar un .js. |
| **SQLite WAL** | PostgreSQL | Es una app de escritorio de un solo nodo. En modo equipo los demás equipos entran por la API, nunca abren el archivo. |
| **Puerto 8790** | 8765 / 8770 | Freefall usa el 8765–8767 y el 8770. |

## Modelo de datos (principal)

- `projects` 1─N `project_roots` (varias carpetas por proyecto) 1─N `files` (índice)
- `tasks` (manual / auditoría / agente / copiloto) ─ opcional `finding_id` → `findings`
- `notes`, `runs` (informes de auditoría y de agentes), `changelog` (copias del IDE), `ghost_files` (borradores)
- `agents` N─N `skills`; `packages` + `package_installs` (qué creó cada instalación)
- `providers` (con `catalog_key`) 1─N `models` (con `mtype`, `cooldown_until`, `fail_count`); `model_chains` (una por `mtype`) → `model_chain_items`
- `actions` (registro de operaciones), `freefall_runs`, `chat_messages`
- `users`, `user_tokens`, `project_members`, `folder_members`, `invitations` (modo equipo)
- `system_folders` (carpetas raíz; `projects.folder_id`), `results` (lo producido), `languages` (idiomas de paquetes)

## MVP y fases

| Fase | Contenido | Estado |
|---|---|---|
| **1 · MVP** | Proyectos con reparto por subcarpetas, explorador robusto, IDE con copias, auditoría, tareas y notas, panel con chat y comandos rápidos, registro de operaciones, interfaz nueva | ✅ 1.0 |
| **2 · Agéntico** | Copiloto con herramientas por riesgo, agentes por ámbito con borradores, equipo de agentes, paquetes instalables y desinstalables | ✅ 1.0 |
| **3 · Control del PC** | Consola, apps, archivos, procesos, ventanas y UIA, teclado y ratón, capturas, Freefall integrado (simulación y real, log en directo, parar) | ✅ 1.0 |
| **4 · 1.2** | IA estilo DevonMux, cascadas por tipo, copiloto JSON con continuación, agente del PC, carpetas del sistema, invitaciones, resultados, idiomas | ✅ 1.2 |
| 5 · Siguiente | Tareas programadas (cron) del copiloto, flujos de varios pasos guardados como «recetas», RAG local de la documentación de cada proyecto (ChromaDB), voz de respuesta (TTS) en el panel, empaquetado como servicio de Windows | Propuesta |

## Cómo añadir una herramienta al copiloto

1. Escribe la función en `pccontrol.py` (o el módulo que toque).
2. Regístrala en `copilot.TOOLS` con su riesgo y el formato de sus argumentos.
3. Ya aparece en el prompt del modelo, en *Operaciones → Nueva operación* y en el registro. Si es de riesgo `alto`, la confirmación es automática.
