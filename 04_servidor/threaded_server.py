from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # Sin caché: cada segmento debe cruzar la red ns-3 en cada experimento
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    print("Servidor multi-hilo en http://0.0.0.0:8080")
    print(f"Sirviendo desde: {os.getcwd()}")
    server.serve_forever()
