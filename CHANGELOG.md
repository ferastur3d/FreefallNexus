# Cambios

## 1.2.1
- **Corregido:** Freefall fallaba con «provider spec 'gemini' needs a model» si en Ajustes › Modelo de Freefall se escribía solo el proveedor. Ahora Nexus lo completa con el mejor modelo de ese proveedor en la cascada (primero los que tienen visión y no están en pausa).
- **Nuevo botón «🩺 Analizar error»** en las ejecuciones de Freefall y en las operaciones con error: reconoce sin IA los errores conocidos y pide a la IA de la cascada de chat la causa y los pasos para arreglarlo (la consola se envía con las claves ocultas). El diagnóstico queda en Resultados.
- 80 pruebas automáticas.

## 1.2.0
- **IA como en DevonMux:** catálogo de proveedores (Gemini, OpenAI, Claude, OpenRouter, DeepSeek, Mistral, Groq, xAI y locales Ollama, LM Studio, llama.cpp, Jan, vLLM) sin pedir direcciones. Clave **ACTIVADA** que nunca vuelve a la pantalla, *Editar ficha*, borrar clave con confirmación y *Conseguir clave*. Proveedor a medida intacto.
- **Cascadas por tipo** (chat, imagen, vídeo, sonido, 3D, embeddings, ampliable): se eligen pinchando modelos; fallo → al final de la cascada; cuota (429) → pausa temporal (`cascade_cooldown_s`, o `Retry-After`) sin perder el puesto. Los modelos de Gemini se clasifican por tipo.
- **Copiloto agéntico:** respuesta en JSON (`html`, `plan`, `files`, `records`, `agent_tasks`, `actions`, `questions`, `done`), modo JSON nativo y reparación; continúa solo tras aprobar; **Aprobar todo**; herramientas nuevas `agent_task` y `generate_image`; idioma de respuesta según los ajustes.
- **Agente del PC** en Control PC (pestaña por defecto) con su propia conversación y prompt de control del PC.
- **Nuevo proyecto** con formulario (nombre + carpeta opcional; se crea al guardar si no existe).
- **Carpetas del sistema** con creación de proyectos a partir del contenido (preguntando).
- **Equipo:** acceso por carpeta completa además de por proyecto; **invitaciones** por enlace con rango, permiso, proyectos/carpetas, usos y caducidad.
- **Resultados:** lista y ficha de todo lo producido por el trabajo agéntico; indicador «Resultados hoy» en el panel.
- **Idiomas:** castellano e inglés de serie, selector arriba a la derecha y en Ajustes; idiomas extra en paquetes.
- Interfaz: barra superior compacta en portátiles, fechas alineadas en las tablas, tarjetas de proveedor sin cortes.
- 76 pruebas automáticas (antes 48).

## 1.1.0
- **Seguridad** (auditoría completa en [SECURITY.md](SECURITY.md)): la API ya no acepta peticiones de otras webs ni *DNS rebinding* (host permitido, `Origin` y cabecera `X-Nexus`); abrir URL y cambiar agentes, habilidades o proyectos pasan a pedir confirmación siempre; en modo equipo, control por objeto y *Abrir en Windows* solo para administración; `/raw` en sandbox; más archivos sensibles protegidos y más comandos de descarga+ejecución bloqueados.
- **Corregido:** los parches de los agentes del IDE añadían una línea en blanco.
- **Interfaz:** respuesta al pulsar, foco visible con teclado, cifras de ancho fijo y respeto a «reducir movimiento».
- **README** con diagramas respaldados por el código (`docs/visuals/`) y capturas.
- Ajuste nuevo `allowed_hosts` para abrir Nexus por nombre en la red local.
- 48 pruebas automáticas (antes 15).

## 1.0.0
- Integración completa de **DevonMux** (auditoría con reglas y nota de salud, IDE con copias y changelog, borradores IA con diff, agentes por ámbito, informes) y del **motor Freefall 0.2.0** (incluido en `engine/`, mismo entorno virtual).
- **Copiloto agéntico** en el panel: herramientas con riesgo, aprobación en el chat, bucle de varios pasos, comandos rápidos sin IA y dictado por voz.
- **Control del PC**: consola, aplicaciones, archivos, procesos, ventanas y controles UIA, teclado y ratón, capturas.
- **Operaciones**: registro de todo lo que se hace en el PC y la base de datos.
- **Paquetes**: los instalados se marcan y se desinstalan borrando solo lo que crearon (con vista previa). Tres paquetes nuevos: laboratorio de prótesis dental, consulta de reflexología podal y operador del PC.
- Interfaz nueva: barra superior única, patrón lista → ficha con DataTables y estilo futurista.
- Corregido: error al explorar carpetas con binarios o sin permiso, alta de carpetas sin preguntar por el reparto en subcarpetas, menús descolocados y fichas mezcladas con listas.
- Puerto por defecto **8790** (Freefall usa el 8765–8767 y el 8770).
- Migración automática de la base de datos de la 0.3.
