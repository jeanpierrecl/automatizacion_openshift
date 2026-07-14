import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ChevronRight,
  FileText,
  LayoutDashboard,
  Link2,
  Menu,
  Pencil,
  Play,
  Plus,
  Server,
  Trash2,
  X,
} from "lucide-react";
import "./styles.css";

const emptyNamespace = { id: null, namespace: "", pod_patterns: "" };
const emptyUrl = { id: null, url: "", kind: "estado" };

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Error inesperado");
  return data;
}

function getFilenameFromDisposition(disposition, fallback) {
  const match = /filename="?([^"]+)"?/i.exec(disposition || "");
  return match?.[1] || fallback;
}

function saveBlob(blob, filename) {
  const downloadUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = downloadUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(downloadUrl);
}

function Modal({ title, children, onClose, footer }) {
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal">
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-button" onClick={onClose} aria-label="Cerrar">
            <X size={18} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  );
}

function IconButton({ label, children, ...props }) {
  return (
    <button className="icon-action" title={label} aria-label={label} {...props}>
      {children}
    </button>
  );
}

function App() {
  const [activeView, setActiveView] = useState("home");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [namespaces, setNamespaces] = useState([]);
  const [urls, setUrls] = useState([]);
  const [runs, setRuns] = useState([]);
  const [namespaceForm, setNamespaceForm] = useState(emptyNamespace);
  const [urlForm, setUrlForm] = useState(emptyUrl);
  const [namespaceModalOpen, setNamespaceModalOpen] = useState(false);
  const [urlModalOpen, setUrlModalOpen] = useState(false);
  const [runModalOpen, setRunModalOpen] = useState(false);
  const [runStep, setRunStep] = useState(1);
  const [selectedNamespaces, setSelectedNamespaces] = useState([]);
  const [selectedEstadoUrls, setSelectedEstadoUrls] = useState([]);
  const [selectedCertUrls, setSelectedCertUrls] = useState([]);
  const [status, setStatus] = useState("");
  const [running, setRunning] = useState(false);

  const estadoUrls = useMemo(() => urls.filter((item) => item.kind === "estado"), [urls]);
  const certUrls = useMemo(
    () => urls.filter((item) => item.kind === "certificado"),
    [urls]
  );
  const successfulRuns = useMemo(
    () => runs.filter((run) => run.status === "success").length,
    [runs]
  );

  const navItems = [
    { id: "home", label: "Inicio", icon: LayoutDashboard },
    { id: "namespaces", label: "Namespaces", icon: Server },
    { id: "urls", label: "URLs", icon: Link2 },
    { id: "runs", label: "Informes", icon: FileText },
  ];

  function showToast(message) {
    setStatus(message);
  }

  async function loadData() {
    const [projectData, urlData, reportData] = await Promise.all([
      api("/api/projects"),
      api("/api/urls"),
      api("/api/reports"),
    ]);
    setNamespaces(projectData.projects);
    setUrls(urlData.urls);
    setRuns(reportData.runs);
  }

  useEffect(() => {
    loadData().catch((error) => showToast(error.message));
  }, []);

  useEffect(() => {
    if (!status) return undefined;

    const timer = window.setTimeout(() => {
      setStatus("");
    }, 5000);

    return () => window.clearTimeout(timer);
  }, [status]);

  function openNamespaceModal(namespace = emptyNamespace) {
    setNamespaceForm({
      id: namespace.id || null,
      namespace: namespace.namespace || "",
      pod_patterns: namespace.pod_patterns || "",
    });
    setNamespaceModalOpen(true);
  }

  function openUrlModal(url = emptyUrl) {
    setUrlForm({
      id: url.id || null,
      url: url.url || "",
      kind: url.kind || "estado",
    });
    setUrlModalOpen(true);
  }

  async function saveNamespace(event) {
    event.preventDefault();
    const method = namespaceForm.id ? "PUT" : "POST";
    const path = namespaceForm.id ? `/api/projects/${namespaceForm.id}` : "/api/projects";
    await api(path, { method, body: JSON.stringify(namespaceForm) });
    setNamespaceModalOpen(false);
    showToast("Namespace guardado.");
    await loadData();
  }

  async function saveUrl(event) {
    event.preventDefault();
    const method = urlForm.id ? "PUT" : "POST";
    const path = urlForm.id ? `/api/urls/${urlForm.id}` : "/api/urls";
    await api(path, { method, body: JSON.stringify(urlForm) });
    setUrlModalOpen(false);
    showToast("URL guardada.");
    await loadData();
  }

  async function remove(path, successMessage) {
    await api(path, { method: "DELETE" });
    showToast(successMessage);
    await loadData();
  }

  function toggleSelected(value, selected, setter) {
    setter(
      selected.includes(value)
        ? selected.filter((item) => item !== value)
        : [...selected, value]
    );
  }

  function openRunModal() {
    setStatus("");
    setSelectedNamespaces(namespaces.map((item) => item.id));
    setSelectedEstadoUrls(estadoUrls.map((item) => item.id));
    setSelectedCertUrls(certUrls.map((item) => item.id));
    setRunStep(1);
    setRunModalOpen(true);
  }

  async function runReport() {
    if (!selectedNamespaces.length) {
      showToast("Selecciona al menos un namespace.");
      return;
    }

    setRunning(true);
    showToast("Ejecutando informe...");
    try {
      const response = await fetch("/api/reports/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_ids: selectedNamespaces,
          estado_url_ids: selectedEstadoUrls,
          cert_url_ids: selectedCertUrls,
        }),
      });

      if (!response.ok) {
        let message = "La ejecución terminó con error. Revisa el historial.";
        try {
          const data = await response.json();
          message = data.error || message;
        } catch {
          message = `${message} Codigo HTTP ${response.status}.`;
        }
        throw new Error(message);
      }

      const contentType = response.headers.get("Content-Type") || "";
      if (contentType.includes("application/json")) {
        const data = await response.json();
        if (data.status === "success" && data.id) {
          throw new Error(
            "El backend activo esta devolviendo JSON en vez del Word. Reinicia el backend con Ctrl+C y vuelve a ejecutar python backend\\app.py."
          );
        }
        throw new Error(data.error || "La ejecución terminó con error. Revisa el historial.");
      }

      const blob = await response.blob();
      const filename = getFilenameFromDisposition(
        response.headers.get("Content-Disposition"),
        "informe_pods.docx"
      );
      saveBlob(blob, filename);

      setRunModalOpen(false);
      await loadData();
      setActiveView("runs");
      showToast("Informe generado y descargado correctamente.");
    } catch (error) {
      await loadData().catch(() => {});
      setActiveView("runs");
      showToast(error.message);
    } finally {
      setRunning(false);
    }
  }

  function renderHome() {
    const cards = [
      {
        id: "namespaces",
        title: "Namespaces",
        description: "Administra namespaces y patrones de pods a validar.",
        icon: Server,
        value: namespaces.length,
        action: "Gestionar namespaces",
      },
      {
        id: "urls",
        title: "URLs",
        description: "Configura URLs de estado y certificados TLS.",
        icon: Link2,
        value: urls.length,
        action: "Gestionar URLs",
      },
      {
        id: "runs",
        title: "Informes",
        description: "Revisa el historial de ejecuciones generadas.",
        icon: FileText,
        value: runs.length,
        action: "Ver historial",
      },
    ];

    return (
      <>
        <section className="hero-panel">
          <div>
            <span className="eyebrow">Panel OpenShift</span>
            <h1>Automatización de informes PODS</h1>
            <p>
              Configura namespaces, patrones, URLs y certificados. Luego genera un informe
              Word con capturas, logs e interpretación automática.
            </p>
          </div>
          <button className="primary large" onClick={openRunModal}>
            <Play size={17} />
            Generar informe
          </button>
        </section>

        <section className="summary-grid">
          <article className="metric-card">
            <span>Namespaces</span>
            <strong>{namespaces.length}</strong>
            <small>Proyectos disponibles</small>
          </article>
          <article className="metric-card">
            <span>URLs estado</span>
            <strong>{estadoUrls.length}</strong>
            <small>Validaciones web</small>
          </article>
          <article className="metric-card">
            <span>Certificados</span>
            <strong>{certUrls.length}</strong>
            <small>URLs TLS</small>
          </article>
          <article className="metric-card">
            <span>Informes OK</span>
            <strong>{successfulRuns}</strong>
            <small>Últimas ejecuciones</small>
          </article>
        </section>

        <section className="module-grid">
          {cards.map((card) => {
            const Icon = card.icon;
            return (
              <button
                className="module-card"
                key={card.id}
                onClick={() => setActiveView(card.id)}
              >
                <span className="module-icon">
                  <Icon size={22} />
                </span>
                <strong>{card.title}</strong>
                <small>{card.description}</small>
                <div>
                  <span>{card.value} registros</span>
                  <ChevronRight size={18} />
                </div>
              </button>
            );
          })}
        </section>
      </>
    );
  }

  function renderNamespaces() {
    return (
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>Namespaces</h2>
            <p>Seleccionables al generar el informe.</p>
          </div>
          <button onClick={() => openNamespaceModal()}>
            <Plus size={16} />
            Añadir
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>Namespace</th>
              <th>Nombres-pods</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {namespaces.map((item) => (
              <tr key={item.id}>
                <td>{item.namespace}</td>
                <td className="wide-text">{item.pod_patterns}</td>
                <td className="actions-cell">
                  <IconButton label="Editar" onClick={() => openNamespaceModal(item)}>
                    <Pencil size={16} />
                  </IconButton>
                  <IconButton
                    label="Eliminar"
                    onClick={() => remove(`/api/projects/${item.id}`, "Namespace eliminado.")}
                  >
                    <Trash2 size={16} />
                  </IconButton>
                </td>
              </tr>
            ))}
            {!namespaces.length && (
              <tr>
                <td colSpan="3" className="empty-cell">
                  No hay namespaces registrados.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    );
  }

  function renderUrls() {
    return (
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>URLs</h2>
            <p>Estado web y certificados TLS.</p>
          </div>
          <button onClick={() => openUrlModal()}>
            <Plus size={16} />
            Añadir
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>URL</th>
              <th>Tipo</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {urls.map((item) => (
              <tr key={item.id}>
                <td className="wide-text">{item.url}</td>
                <td>
                  <span className="badge">{item.kind}</span>
                </td>
                <td className="actions-cell">
                  <IconButton label="Editar" onClick={() => openUrlModal(item)}>
                    <Pencil size={16} />
                  </IconButton>
                  <IconButton
                    label="Eliminar"
                    onClick={() => remove(`/api/urls/${item.id}`, "URL eliminada.")}
                  >
                    <Trash2 size={16} />
                  </IconButton>
                </td>
              </tr>
            ))}
            {!urls.length && (
              <tr>
                <td colSpan="3" className="empty-cell">
                  No hay URLs registradas.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    );
  }

  function renderRuns() {
    return (
      <section className="panel">
        <div className="panel-head">
          <div>
            <h2>Últimas ejecuciones</h2>
            <p>Historial de informes generados desde la interfaz.</p>
          </div>
          <button className="primary" onClick={openRunModal}>
            <Play size={16} />
            Generar
          </button>
        </div>
        <div className="runs">
          {runs.map((run) => (
            <div className="run-item" key={run.id}>
              <span className={`dot ${run.status}`} />
              <div>
                <strong>{run.status}</strong>
                <span>{run.created_at}</span>
              </div>
            </div>
          ))}
          {!runs.length && <p className="muted empty-run">Sin ejecuciones registradas.</p>}
        </div>
      </section>
    );
  }

  const activeTitle = {
    home: "Inicio",
    namespaces: "Namespaces",
    urls: "URLs",
    runs: "Informes",
  }[activeView];

  return (
    <div className={`app-frame ${sidebarCollapsed ? "sidebar-collapsed" : ""}`}>
      <aside className="sidebar">
        <div className="sidebar-head">
          <div className="brand">
            <span className="brand-mark">OS</span>
            <div className="brand-copy">
              <strong>OpenShift Reports</strong>
              <small>Automatización PODS</small>
            </div>
          </div>
          <button
            className="sidebar-toggle"
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
            aria-label="Ocultar o mostrar sidebar"
            title="Ocultar o mostrar sidebar"
          >
            <Menu size={18} />
          </button>
        </div>
        <p className="nav-caption">Gestión de informes</p>
        <nav className="nav-list">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                className={activeView === item.id ? "active" : ""}
                onClick={() => setActiveView(item.id)}
                title={item.label}
              >
                <Icon size={17} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>
      </aside>

      <main className="app-shell">
        <header className="topbar">
          <div>
            <span className="eyebrow">OpenShift</span>
            <h1>{activeTitle}</h1>
          </div>
          {activeView !== "home" && (
            <button className="primary" onClick={openRunModal}>
              <Play size={16} />
              Generar informe
            </button>
          )}
        </header>

        {status && (
          <div className="toast" role="status" aria-live="polite">
            <span>{status}</span>
          </div>
        )}

        {activeView === "home" && renderHome()}
        {activeView === "namespaces" && renderNamespaces()}
        {activeView === "urls" && renderUrls()}
        {activeView === "runs" && renderRuns()}

        {namespaceModalOpen && (
          <Modal
            title={namespaceForm.id ? "Editar namespace" : "Añadir namespace"}
            onClose={() => setNamespaceModalOpen(false)}
            footer={
              <>
                <button onClick={() => setNamespaceModalOpen(false)}>Cancelar</button>
                <button className="primary" onClick={saveNamespace}>
                  Guardar
                </button>
              </>
            }
          >
            <form className="modal-form" onSubmit={saveNamespace}>
              <label>Namespace</label>
              <input
                value={namespaceForm.namespace}
                onChange={(event) =>
                  setNamespaceForm({ ...namespaceForm, namespace: event.target.value })
                }
                placeholder="cp4ba-project"
              />
              <label>Nombres-pods</label>
              <textarea
                rows="6"
                value={namespaceForm.pod_patterns}
                onChange={(event) =>
                  setNamespaceForm({ ...namespaceForm, pod_patterns: event.target.value })
                }
                placeholder="ads-runtime-service, ads-proxy, bastudio-deployment"
              />
            </form>
          </Modal>
        )}

        {urlModalOpen && (
          <Modal
            title={urlForm.id ? "Editar URL" : "Añadir URL"}
            onClose={() => setUrlModalOpen(false)}
            footer={
              <>
                <button onClick={() => setUrlModalOpen(false)}>Cancelar</button>
                <button className="primary" onClick={saveUrl}>
                  Guardar
                </button>
              </>
            }
          >
            <form className="modal-form" onSubmit={saveUrl}>
              <label>URL</label>
              <textarea
                rows="4"
                value={urlForm.url}
                onChange={(event) => setUrlForm({ ...urlForm, url: event.target.value })}
                placeholder="https://cp-console..."
              />
              <label>Tipo</label>
              <select
                value={urlForm.kind}
                onChange={(event) => setUrlForm({ ...urlForm, kind: event.target.value })}
              >
                <option value="estado">URLS-VERIFICAR-ESTADO</option>
                <option value="certificado">URLS-CERTIFICADOS</option>
              </select>
            </form>
          </Modal>
        )}

        {runModalOpen && (
          <Modal
            title="Generar informe"
            onClose={() => setRunModalOpen(false)}
            footer={
              <>
                <button onClick={() => setRunModalOpen(false)}>Cancelar</button>
                {runStep === 2 && <button onClick={() => setRunStep(1)}>Atrás</button>}
                {runStep === 1 ? (
                  <button className="primary" onClick={() => setRunStep(2)}>
                    Siguiente
                  </button>
                ) : (
                  <button className="primary" onClick={runReport} disabled={running}>
                    {running ? "Generando..." : "Generar"}
                  </button>
                )}
              </>
            }
          >
            {runStep === 1 ? (
              <div className="check-list">
                <div className="step-title">
                  <span>Paso 1 de 2</span>
                  <h3>Selecciona namespaces</h3>
                </div>
                {namespaces.map((item) => (
                  <label className="check-row" key={item.id}>
                    <input
                      type="checkbox"
                      checked={selectedNamespaces.includes(item.id)}
                      onChange={() =>
                        toggleSelected(item.id, selectedNamespaces, setSelectedNamespaces)
                      }
                    />
                    <strong>{item.namespace}</strong>
                    <small>{item.pod_patterns}</small>
                  </label>
                ))}
              </div>
            ) : (
              <div className="check-list">
                <div className="step-title">
                  <span>Paso 2 de 2</span>
                  <h3>Selecciona URLs</h3>
                </div>
                <h4>URLS-VERIFICAR-ESTADO</h4>
                {estadoUrls.map((item) => (
                  <label className="check-row" key={item.id}>
                    <input
                      type="checkbox"
                      checked={selectedEstadoUrls.includes(item.id)}
                      onChange={() =>
                        toggleSelected(item.id, selectedEstadoUrls, setSelectedEstadoUrls)
                      }
                    />
                    <span>{item.url}</span>
                  </label>
                ))}
                <h4>URLS-CERTIFICADOS</h4>
                {certUrls.map((item) => (
                  <label className="check-row" key={item.id}>
                    <input
                      type="checkbox"
                      checked={selectedCertUrls.includes(item.id)}
                      onChange={() =>
                        toggleSelected(item.id, selectedCertUrls, setSelectedCertUrls)
                      }
                    />
                    <span>{item.url}</span>
                  </label>
                ))}
              </div>
            )}
          </Modal>
        )}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);
