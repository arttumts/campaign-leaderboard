"""Local preview of the site: serves this repo's index.html, img/ and flags/ as they are on disk, and fetches
everything under data/ from the live site (data/ is built by the workflows and is not in git).

Usage:  python tools/local_preview.py [port]      then open the address it prints (default http://localhost:8000/;
        if that port is taken, the next free one)
        Other sets: http://localhost:8000/?set=training  (or discovery, learn)
Needs only the Python standard library."""
import http.server, socketserver, sys, os, urllib.request, urllib.error, pathlib

LIVE = "https://arttumts.github.io/campaign-leaderboard/"
ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def do_GET(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        local = ROOT / path.lstrip("/")
        if path.startswith("/data/") and not local.is_file():
            try:
                with urllib.request.urlopen(LIVE + path.lstrip("/"), timeout=30) as r:
                    body = r.read()
                    ctype = r.headers.get("Content-Type", "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except urllib.error.HTTPError as e:
                self.send_error(e.code)
            except Exception as e:  # network trouble: answer instead of hanging the page
                self.send_error(502, str(e))
            return
        super().do_GET()

    def end_headers(self):
        if not self.path.startswith("/data/"):
            self.send_header("Cache-Control", "no-store")   # always the index.html on disk
        super().end_headers()

    def log_message(self, *a):
        pass

class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

if __name__ == "__main__":
    os.chdir(ROOT)
    # Windows refuses ports that are in use or reserved (WinError 10013), so try the next ones
    for port in range(PORT, PORT + 50):
        try:
            srv = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        sys.exit(f"No free port between {PORT} and {PORT + 49}: give another one, e.g. python tools/local_preview.py 8765")
    print(f"Local preview: http://localhost:{port}/  (data from {LIVE})  Ctrl+C stops.")
    srv.serve_forever()
