"""Energy360 deploy receiver (Fermachi).

GitHub Actions POSTs a tar.gz of the pushed commit to /_deploy with a GitHub OIDC token.
No shared secret: the token must be signed by GitHub and name VaskaMc/Energy360, refs/heads/main.
The new code is staged, built and import-checked before it replaces the live copy; if the app
does not answer after the restart, the previous copy is put back.
"""
import io, json, os, shutil, subprocess, tarfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jwt

REPO, REF, AUD = "VaskaMc/Energy360", "refs/heads/main", "energy360-fermachi"
ISS = "https://token.actions.githubusercontent.com"
HOME = Path.home() / "apps"
LIVE, STAGE, PREV = HOME / "energy360", HOME / "energy360-stage", HOME / "energy360-prev"
PY = LIVE / ".venv/bin/python"
UV = Path.home() / ".local/bin/uv"
SNAP = "frontend/dist/demo_snapshot.js"
jwks = jwt.PyJWKClient(ISS + "/.well-known/jwks", cache_keys=True)
lock = threading.Lock()


def log(msg):
    print(time.strftime("%F %T"), msg, flush=True)


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600,
                       env={**os.environ, "ENERGY_DB": "/tmp/energy360-deploy-check.sqlite"})
    if r.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))} failed:\n{(r.stdout + r.stderr)[-1500:]}")
    return r.stdout


def healthy():
    for _ in range(20):
        time.sleep(1)
        try:
            if urllib.request.urlopen("http://127.0.0.1:8765/", timeout=3).status == 200:
                return True
        except Exception:
            pass
    return False


def deploy(blob, sha):
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as t:
        t.extractall(STAGE, filter="data")
    if (LIVE / SNAP).exists():  # git-ignored demo data; build.py keeps it
        (STAGE / SNAP).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LIVE / SNAP, STAGE / SNAP)
    run([UV, "pip", "install", "-q", "--python", PY, "-r", "requirements.txt"], STAGE)
    run([PY, "frontend/build.py"], STAGE)
    run([PY, "-c", "import backend.main"], STAGE)
    (STAGE / "REVISION").write_text(sha + "\n")
    shutil.rmtree(PREV, ignore_errors=True)
    run(["rsync", "-a", "--exclude", ".venv", f"{LIVE}/", f"{PREV}/"], HOME)
    run(["rsync", "-a", "--delete", "--exclude", ".venv", f"{STAGE}/", f"{LIVE}/"], HOME)
    run(["sudo", "-n", "/usr/bin/supervisorctl", "restart", "energy360"], HOME)
    if not healthy():
        run(["rsync", "-a", "--delete", "--exclude", ".venv", f"{PREV}/", f"{LIVE}/"], HOME)
        run(["sudo", "-n", "/usr/bin/supervisorctl", "restart", "energy360"], HOME)
        raise RuntimeError("new version did not answer on :8765; rolled back")


class H(BaseHTTPRequestHandler):
    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/_deploy":
            return self.reply(404, {"error": "not found"})
        try:
            tok = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            key = jwks.get_signing_key_from_jwt(tok).key
            c = jwt.decode(tok, key, algorithms=["RS256"], audience=AUD, issuer=ISS)
            if c.get("repository") != REPO or c.get("ref") != REF:
                raise PermissionError(f"{c.get('repository')} {c.get('ref')}")
        except Exception as e:
            log(f"rejected: {e}")
            return self.reply(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length", 0))
        if not 0 < n < 50_000_000:
            return self.reply(413, {"error": "bad size"})
        blob = self.rfile.read(n)
        sha = c.get("sha", "?")[:7]
        if not lock.acquire(blocking=False):
            return self.reply(409, {"error": "a deploy is already running"})
        try:
            log(f"deploying {sha} by {c.get('actor')}")
            deploy(blob, sha)
            log(f"live {sha}")
            self.reply(200, {"deployed": sha})
        except Exception as e:
            log(f"failed {sha}: {e}")
            self.reply(500, {"error": str(e)[-1500:]})
        finally:
            lock.release()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    log("listening on 127.0.0.1:8766")
    ThreadingHTTPServer(("127.0.0.1", 8766), H).serve_forever()
