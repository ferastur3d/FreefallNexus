<div align="center">

# ◈ Freefall Nexus

**Your Windows PC, operated by AI — from one local app.**

`Python 3.12/3.13` · `FastAPI + SQLite` · `Windows 10/11` · `MIT`

[English](#english) · [Español](#español) · [Manual EN/ES](docs/manual.html) · [Credits](#credits--créditos)

<img src="docs/screenshots/panel.png" alt="Freefall Nexus dashboard" width="900">

</div>

## English

Freefall Nexus is a local web app that combines a fork of [Freefall](https://github.com/walidboulanouar/freefall), by Walid Boulanouar, with Ferastur3D’s own project manager. Tell the assistant what you need: it opens programs, finds buttons and fields, clicks, types and checks the result.

### Features
- **AI copilot** that chains steps and asks only when something is unclear or delicate.
- **App control** through Windows UI Automation, with real mouse and keyboard input.
- **Remote control** from a phone or another PC, with a live view of the primary screen.
- **System tools**: console, processes, windows, files and screenshots.
- **Projects**: explorer, IDE with backups, code audit, tasks, notes, agents and reports.
- **Your choice of AI**: Claude, Gemini, OpenAI, OpenRouter and others, or local models (Ollama, LM Studio).

### Installation
1. Install [Python](https://www.python.org/downloads/) 3.12 or 3.13.
2. `git clone https://github.com/ferastur3d/FreefallNexus.git`
3. Run `install.bat` (optional: `install_voice.bat`).
4. Run `start.bat` and open <http://127.0.0.1:8790>.
5. Add your API key under **System → AI · providers and keys** and order your models in **AI · cascades by type**.

PHP, XAMPP and Apache are not required. Desktop control works on Windows only.

### Examples
- “Open Notepad and write a shopping list.”
- “Send a WhatsApp to +34 600 000 000 saying I’ll be there in 10 minutes.”
- “What is taking up space on drive C:?”

Results depend on the model and on the controls each app exposes to Windows.

### What asks for confirmation
Opening apps, typing, clicking and sending messages run on their own. Scripts, most commands, overwriting or deleting, terminals, buttons such as delete, buy or pay, and Freefall in live mode wait for your approval.

### Security
- The AI can act without asking. A malicious web page or file could try to mislead it, so supervise it around banking and email.
- Never commit `data/`: it holds your database and the secret that decrypts your API keys.
- Network access (`open_firewall.bat`, `start_network.bat`, **Team mode**) uses plain HTTP. Trusted networks only.
- Remote control input is immediate and not logged.

## Español

Freefall Nexus es una app web local que combina un fork de [Freefall](https://github.com/walidboulanouar/freefall), de Walid Boulanouar, con un gestor de proyectos propio de Ferastur3D. Pide lo que necesites al asistente: abre programas, encuentra botones y campos, hace clic, escribe y comprueba el resultado.

### Funciones
- **Copiloto de IA** que encadena pasos y solo pregunta si hay dudas o algo delicado.
- **Manejo de aplicaciones** con UI Automation de Windows, ratón y teclado reales.
- **Control remoto** desde el móvil u otro PC, con la pantalla principal en directo.
- **Herramientas del sistema**: consola, procesos, ventanas, archivos y capturas.
- **Proyectos**: explorador, IDE con copias, auditoría de código, tareas, notas, agentes e informes.
- **La IA que prefieras**: Claude, Gemini, OpenAI, OpenRouter y otros, o modelos locales (Ollama, LM Studio).

### Instalación
1. Instala [Python](https://www.python.org/downloads/) 3.12 o 3.13.
2. `git clone https://github.com/ferastur3d/FreefallNexus.git`
3. Ejecuta `install.bat` (opcional: `install_voice.bat`).
4. Ejecuta `start.bat` y abre <http://127.0.0.1:8790>.
5. Añade tu clave en **Sistema → IA · proveedores y claves** y ordena los modelos en **IA · cascadas por tipo**.

No hacen falta PHP, XAMPP ni Apache. El control del escritorio solo funciona en Windows.

### Ejemplos
- «Abre el Bloc de notas y escribe la lista de la compra».
- «Envía un WhatsApp al +34 600 000 000 diciendo que llego en 10 minutos».
- «¿Qué está ocupando espacio en el disco C:?».

El resultado depende del modelo y de los controles que cada aplicación muestre a Windows.

### Qué pide confirmación
Abrir programas, escribir, hacer clic y enviar mensajes se hace solo. Los scripts, la mayoría de comandos, sobrescribir o borrar, las consolas, botones como eliminar, comprar o pagar y Freefall en modo real esperan tu aprobación.

### Seguridad
- La IA puede actuar sin preguntar. Una web o un archivo malicioso podría intentar engañarla: supervísala con el banco y el correo.
- No subas nunca `data/`: contiene tu base de datos y el secreto que descifra tus claves.
- El acceso por red (`open_firewall.bat`, `start_network.bat`, **Modo equipo**) usa HTTP sin cifrar. Solo en redes de confianza.
- El control remoto es inmediato y no queda registrado.

## Credits / Créditos

- **Ferastur3D** (Fernando): author of Freefall Nexus / autor de Freefall Nexus.
- **[Walid Boulanouar](https://github.com/walidboulanouar/freefall)**: creator of Freefall, the engine forked in `engine/` / creador de Freefall, el motor incluido como fork.
- **Javier López Presa**: collaboration / colaboración.
- **Claude** (Anthropic) & **Gemini** (Google): AI assistance in development / asistencia de IA en el desarrollo.

## License / Licencia

[MIT](LICENSE) © 2026 Ferastur3D. Freefall keeps its own MIT copyright / Freefall conserva su copyright MIT. jQuery, DataTables and CodeMirror (`web/vendor/`) are also MIT.
