import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "automatizacion_pods.db"
REPORT_SCRIPT = ROOT_DIR / "generar_informes.py"
REPORT_TIMEOUT_SECONDS = 900


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def row_to_dict(row):
    return dict(row) if row else None


def column_exists(conn, table, column):
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row["name"] == column for row in rows)


def init_db():
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                namespace TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL DEFAULT 'principal',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        if not column_exists(conn, "projects", "pod_patterns"):
            conn.execute("ALTER TABLE projects ADD COLUMN pod_patterns TEXT NOT NULL DEFAULT ''")
        conn.execute(
            """
            UPDATE projects
            SET pod_patterns = ?
            WHERE pod_patterns = ''
            """,
            (
                "ads-runtime-service, ads-proxy, bastudio-deployment, cpe-deploy, navigator, zen-minio, ads-rr-registration",
            ),
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS urls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                kind TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        migrate_urls_unique_constraint(conn)
        seed_urls_from_env(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS report_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                primary_project_id INTEGER,
                ops_project_id INTEGER,
                status TEXT NOT NULL,
                stdout TEXT,
                stderr TEXT,
                report_path TEXT,
                created_at TEXT NOT NULL,
                finished_at TEXT
            )
            """
        )
        if not column_exists(conn, "report_runs", "request_json"):
            conn.execute("ALTER TABLE report_runs ADD COLUMN request_json TEXT")
        conn.execute(
            """
            UPDATE report_runs
            SET status = ?,
                stderr = COALESCE(NULLIF(stderr, ''), ?),
                finished_at = ?
            WHERE status = ? AND finished_at IS NULL
            """,
            (
                "error",
                "Ejecución interrumpida antes de finalizar. Reinicia la generación con la versión actualizada.",
                now_iso(),
                "running",
            ),
        )


def json_response(handler, status, payload):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.end_headers()
    handler.wfile.write(data)


def read_json(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if length == 0:
        return {}
    return json.loads(handler.rfile.read(length).decode("utf-8"))


def parse_patterns(value):
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def read_env_values():
    values = {}
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return values

    for line in env_path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.strip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def migrate_urls_unique_constraint(conn):
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'urls'"
    ).fetchone()
    if not row or "url TEXT NOT NULL UNIQUE" not in (row["sql"] or ""):
        return

    conn.execute("ALTER TABLE urls RENAME TO urls_old")
    conn.execute(
        """
        CREATE TABLE urls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            kind TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO urls (id, url, kind, created_at, updated_at)
        SELECT id, url, kind, created_at, updated_at FROM urls_old
        """
    )
    conn.execute("DROP TABLE urls_old")


def parse_csv(value):
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def seed_urls_from_env(conn):
    env_values = read_env_values()
    timestamp = now_iso()
    seeds = []

    for url in parse_csv(env_values.get("URLS-VERIFICAR-ESTADO")):
        seeds.append((url, "estado", timestamp, timestamp))

    for url in parse_csv(env_values.get("URLS-CERTIFICADOS") or env_values.get("URL_CERTIFICADOS")):
        seeds.append((url, "certificado", timestamp, timestamp))

    for url, kind, created_at, updated_at in seeds:
        exists = conn.execute(
            "SELECT 1 FROM urls WHERE url = ? AND kind = ?",
            (url, kind),
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO urls (url, kind, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (url, kind, created_at, updated_at),
            )


def list_projects():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM projects ORDER BY namespace COLLATE NOCASE"
        ).fetchall()
        return [row_to_dict(row) for row in rows]


def get_project(project_id):
    with get_connection() as conn:
        return row_to_dict(
            conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        )


def save_project(payload, project_id=None):
    namespace = (payload.get("namespace") or "").strip()
    pod_patterns = (payload.get("pod_patterns") or "").strip()

    if not namespace:
        raise ValueError("El namespace es obligatorio.")

    if not pod_patterns:
        raise ValueError("Nombres-pods es obligatorio.")

    timestamp = now_iso()
    name = namespace

    with get_connection() as conn:
        if project_id:
            conn.execute(
                """
                UPDATE projects
                SET name = ?, namespace = ?, pod_patterns = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, namespace, pod_patterns, timestamp, project_id),
            )
        else:
            cursor = conn.execute(
                """
                INSERT INTO projects
                (name, namespace, kind, pod_patterns, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, namespace, "principal", pod_patterns, timestamp, timestamp),
            )
            project_id = cursor.lastrowid

    return get_project(project_id)


def delete_project(project_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))


def list_urls():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM urls ORDER BY kind, url COLLATE NOCASE"
        ).fetchall()
        return [row_to_dict(row) for row in rows]


def get_url(url_id):
    with get_connection() as conn:
        return row_to_dict(conn.execute("SELECT * FROM urls WHERE id = ?", (url_id,)).fetchone())


def save_url(payload, url_id=None):
    url = (payload.get("url") or "").strip()
    kind = (payload.get("kind") or "").strip()

    if not url:
        raise ValueError("La URL es obligatoria.")

    if kind not in {"estado", "certificado"}:
        raise ValueError("El tipo de URL debe ser estado o certificado.")

    timestamp = now_iso()

    with get_connection() as conn:
        if url_id:
            conn.execute(
                "UPDATE urls SET url = ?, kind = ?, updated_at = ? WHERE id = ?",
                (url, kind, timestamp, url_id),
            )
        else:
            cursor = conn.execute(
                "INSERT INTO urls (url, kind, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (url, kind, timestamp, timestamp),
            )
            url_id = cursor.lastrowid

    return get_url(url_id)


def delete_url(url_id):
    with get_connection() as conn:
        conn.execute("DELETE FROM urls WHERE id = ?", (url_id,))


def extract_report_path(stdout):
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.endswith(".docx"):
            return str((ROOT_DIR / line).resolve()) if not os.path.isabs(line) else line
    return ""


def build_report_config(payload):
    project_ids = [int(value) for value in payload.get("project_ids", [])]
    estado_url_ids = [int(value) for value in payload.get("estado_url_ids", [])]
    cert_url_ids = [int(value) for value in payload.get("cert_url_ids", [])]

    if not project_ids:
        raise ValueError("Selecciona al menos un namespace.")

    projects = [get_project(project_id) for project_id in project_ids]
    if any(project is None for project in projects):
        raise ValueError("Uno o más namespaces seleccionados no existen.")

    estado_urls = [get_url(url_id) for url_id in estado_url_ids]
    cert_urls = [get_url(url_id) for url_id in cert_url_ids]

    return {
        "namespaces": [
            {
                "label": project["namespace"],
                "namespace": project["namespace"],
                "pod_patterns": parse_patterns(project["pod_patterns"]),
            }
            for project in projects
        ],
        "urls_estado": [item["url"] for item in estado_urls if item],
        "urls_certificados": [item["url"] for item in cert_urls if item],
    }


def run_report(payload):
    report_config = build_report_config(payload)
    created_at = now_iso()

    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO report_runs
            (primary_project_id, status, request_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                int(payload["project_ids"][0]),
                "running",
                json.dumps(report_config, ensure_ascii=False),
                created_at,
            ),
        )
        run_id = cursor.lastrowid

    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        suffix=".json",
        delete=False,
        dir=ROOT_DIR,
    ) as temp_config:
        json.dump(report_config, temp_config, ensure_ascii=False)
        temp_path = temp_config.name

    try:
        result = subprocess.run(
            [sys.executable, str(REPORT_SCRIPT), "--config", temp_path],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=REPORT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        stderr = (
            stderr.strip()
            + f"\nLa generación superó {REPORT_TIMEOUT_SECONDS} segundos y fue detenida."
        ).strip()

        with get_connection() as conn:
            conn.execute(
                """
                UPDATE report_runs
                SET status = ?, stdout = ?, stderr = ?, report_path = ?, finished_at = ?
                WHERE id = ?
                """,
                ("error", stdout, stderr, extract_report_path(stdout), now_iso(), run_id),
            )

        try:
            os.remove(temp_path)
        except OSError:
            pass

        return {
            "id": run_id,
            "status": "error",
            "stdout": stdout,
            "stderr": stderr,
            "report_path": extract_report_path(stdout),
        }
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass

    status = "success" if result.returncode == 0 else "error"
    report_path = extract_report_path(result.stdout)

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE report_runs
            SET status = ?, stdout = ?, stderr = ?, report_path = ?, finished_at = ?
            WHERE id = ?
            """,
            (status, result.stdout, result.stderr, report_path, now_iso(), run_id),
        )

    return {
        "id": run_id,
        "status": status,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "report_path": report_path,
    }


def list_runs():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM report_runs
            ORDER BY id DESC
            LIMIT 20
            """
        ).fetchall()
        return [row_to_dict(row) for row in rows]


def get_run(run_id):
    with get_connection() as conn:
        return row_to_dict(
            conn.execute("SELECT * FROM report_runs WHERE id = ?", (run_id,)).fetchone()
        )


def file_response(handler, file_path):
    resolved = Path(file_path or "").resolve()
    allowed_path = resolved == ROOT_DIR or ROOT_DIR in resolved.parents

    if not allowed_path:
        return json_response(handler, 403, {"error": "Ruta de informe no permitida."})

    if not resolved.exists() or resolved.suffix.lower() != ".docx":
        return json_response(handler, 404, {"error": "Informe no encontrado."})

    data = resolved.read_bytes()
    handler.send_response(200)
    handler.send_header(
        "Content-Type",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    handler.send_header("Content-Disposition", f'attachment; filename="{resolved.name}"')
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(data)


class ApiHandler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        parts = parsed.path.strip("/").split("/")

        if parsed.path == "/api/projects":
            return json_response(self, 200, {"projects": list_projects()})

        if parsed.path == "/api/urls":
            return json_response(self, 200, {"urls": list_urls()})

        if parsed.path == "/api/reports":
            return json_response(self, 200, {"runs": list_runs()})

        if len(parts) == 4 and parts[:2] == ["api", "reports"] and parts[3] == "download":
            run = get_run(int(parts[2]))
            if not run or run["status"] != "success":
                return json_response(self, 404, {"error": "Informe no disponible."})
            return file_response(self, run["report_path"])

        return json_response(self, 404, {"error": "Ruta no encontrada."})

    def do_POST(self):
        parsed = urlparse(self.path)

        try:
            payload = read_json(self)

            if parsed.path == "/api/projects":
                return json_response(self, 201, {"project": save_project(payload)})

            if parsed.path == "/api/urls":
                return json_response(self, 201, {"url": save_url(payload)})

            if parsed.path == "/api/reports/run":
                return json_response(self, 200, run_report(payload))

            return json_response(self, 404, {"error": "Ruta no encontrada."})
        except Exception as exc:
            return json_response(self, 400, {"error": str(exc)})

    def do_PUT(self):
        parsed = urlparse(self.path)
        parts = parsed.path.strip("/").split("/")

        try:
            if len(parts) == 3 and parts[:2] == ["api", "projects"]:
                return json_response(self, 200, {"project": save_project(read_json(self), int(parts[2]))})

            if len(parts) == 3 and parts[:2] == ["api", "urls"]:
                return json_response(self, 200, {"url": save_url(read_json(self), int(parts[2]))})

            return json_response(self, 404, {"error": "Ruta no encontrada."})
        except Exception as exc:
            return json_response(self, 400, {"error": str(exc)})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        parts = parsed.path.strip("/").split("/")

        try:
            if len(parts) == 3 and parts[:2] == ["api", "projects"]:
                delete_project(int(parts[2]))
                return json_response(self, 200, {"ok": True})

            if len(parts) == 3 and parts[:2] == ["api", "urls"]:
                delete_url(int(parts[2]))
                return json_response(self, 200, {"ok": True})

            return json_response(self, 404, {"error": "Ruta no encontrada."})
        except Exception as exc:
            return json_response(self, 400, {"error": str(exc)})

    def log_message(self, format, *args):
        return


def main():
    init_db()
    server = ThreadingHTTPServer(("127.0.0.1", 8000), ApiHandler)
    print("Backend disponible en http://127.0.0.1:8000")
    server.serve_forever()


if __name__ == "__main__":
    main()
