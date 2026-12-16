"""Arranque de Freefall Nexus.

Uso:
    python launcher.py               -> solo este PC (127.0.0.1:8790) y abre el navegador
    python launcher.py --network     -> accesible en la red local (requiere modo equipo activado)
    python launcher.py --port 8800   -> otro puerto
Por qué 8790: Freefall usa 8765-8767 y 8770; así ambos conviven sin choques.
"""
from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn

from nexus.config import DEFAULT_PORT, VERSION


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Freefall Nexus {VERSION}")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--network", action="store_true", help="escuchar en 0.0.0.0 (red local)")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    host = "0.0.0.0" if args.network else "127.0.0.1"
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Freefall Nexus {VERSION} -> {url}  (Ctrl+C para parar)")
    if not args.no_browser:
        # Abrimos el navegador un segundo después para dar tiempo al servidor.
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run("nexus.app:app", host=host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
