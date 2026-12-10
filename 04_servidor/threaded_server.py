"""
threaded_server.py
==================

Servidor HTTP multihilo que entrega DASHLab y los videos DASH en el puerto 8080, sin caché
y sin respuestas 304, para que cada segmento atraviese la red emulada en todas las pruebas.

Uso
---
    python3 threaded_server.py
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os


class Handler(SimpleHTTPRequestHandler):
    """Manejador de archivos estáticos sin caché y con CORS."""

    def send_head(self):
        """Elimina las cabeceras condicionales para que nunca se responda 304."""
        for h in ("If-Modified-Since", "If-None-Match"):
            if h in self.headers:
                del self.headers[h]
        return super().send_head()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, fmt, *args):
        """Desactiva el registro de cada petición en consola."""
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    print("Servidor multi-hilo en http://0.0.0.0:8080")
    print(f"Sirviendo desde: {os.getcwd()}")
    server.serve_forever()
