<div align="center">

# ◈ Freefall Nexus

**A local command center to run your Windows PC with AI.**

`Python 3.12/3.13` · `FastAPI + SQLite` · `Windows 10/11` · `MIT`

[English](#english) · [Español](#español) · [Manual EN/ES](docs/manual.html)

<img src="docs/screenshots/panel.png" alt="Freefall Nexus dashboard" width="900">

</div>

---

## English

Freefall Nexus brings projects, an IDE, tasks, AI agents and real PC control into one local web app. Sensitive copilot actions wait for your approval.

### Features
- **AI copilot**: runs commands, opens apps, creates files and delegates work to agents.
- **PC control**: console, processes, windows (UI Automation), keyboard and mouse.
- **Remote control**: live view of the primary screen with real mouse and keyboard input.
- **Projects**: file explorer, IDE with backups, code audit, tasks, notes and reports.
- **Providers**: Claude, Gemini, OpenAI, OpenRouter and others, or local models (Ollama, LM Studio).
- **Freefall engine**: an agent that looks at the screen and uses the computer.

### Quick start
1. Install Python 3.12 or 3.13.
2. `git clone https://github.com/ferastur3d/FreefallNexus.git`
3. Run `install.bat`, then `start.bat`.
4. Open <http://127.0.0.1:8790> and add your API key under **System → AI · providers and keys**.

PHP, XAMPP and Apache are **not required**. PHP is only used, if present, to syntax-check `.php` files during audits.

### Security
- Never commit `data/`: it holds your database and the secret that decrypts your API keys.
- For access from another device, enable **Team mode**, then run `open_firewall.bat` and `start_network.bat`.
- Network access uses plain HTTP. Use it only on a trusted network and never expose it to the internet.
- Remote control input is immediate: it asks for no confirmation and is not logged.

See [SECURITY.md](SECURITY.md) and [ARQUITECTURA.md](ARQUITECTURA.md).

---

## Español

Freefall Nexus reúne proyectos, IDE, tareas, agentes de IA y control real del PC en una sola app web local. Las acciones delicadas del copiloto esperan tu aprobación.

### Funciones
- **Copiloto de IA**: ejecuta comandos, abre aplicaciones, crea archivos y encarga trabajo a los agentes.
- **Control del PC**: consola, procesos, ventanas (UI Automation), teclado y ratón.
- **Control remoto**: pantalla principal en directo con ratón y teclado reales.
- **Proyectos**: explorador, IDE con copias, auditoría de código, tareas, notas e informes.
- **Proveedores**: Claude, Gemini, OpenAI, OpenRouter y otros, o modelos locales (Ollama, LM Studio).
- **Motor Freefall**: un agente que mira la pantalla y usa el ordenador.

### Arranque rápido
1. Instala Python 3.12 o 3.13.
2. `git clone https://github.com/ferastur3d/FreefallNexus.git`
3. Ejecuta `install.bat` y después `start.bat`.
4. Abre <http://127.0.0.1:8790> y añade tu clave en **Sistema → IA · proveedores y claves**.

**No hacen falta** PHP, XAMPP ni Apache. PHP solo se usa, si existe, para revisar la sintaxis de archivos `.php` en las auditorías.

### Seguridad
- No subas nunca `data/`: contiene tu base de datos y el secreto que descifra tus claves.
- Para entrar desde otro equipo, activa el **Modo equipo** y ejecuta `open_firewall.bat` y `start_network.bat`.
- El acceso por red usa HTTP sin cifrar. Úsalo solo en una red de confianza y no lo expongas a Internet.
- El control remoto es inmediato: no pide confirmación ni queda registrado.

---

## License / Licencia

[MIT](LICENSE) © 2026 Fernando (ferastur3d).

Includes / Incluye [Freefall](https://github.com/walidboulanouar/freefall) (`engine/`, MIT), jQuery, DataTables & CodeMirror (`web/vendor/`, MIT). Each keeps its own copyright / Cada uno conserva sus derechos.
