import subprocess
import os
import sys
import ssl
import socket
import hashlib
import re
import json
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from datetime import datetime
from docx import Document
from docx.shared import Inches
from PIL import Image, ImageDraw, ImageFont
from dotenv import load_dotenv
import textwrap


TIMEOUT_COMANDO_SEGUNDOS = 90
TIMEOUT_WEB_SEGUNDOS = 30
ESTADOS_PODS_PROBLEMA = (
    "Error",
    "Pending",
    "Failed",
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
)
ESTADOS_PODS_PROBLEMA_NORMALIZADOS = {
    estado.lower() for estado in ESTADOS_PODS_PROBLEMA
}


def obtener_directorio_runtime():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def detectar_oc():
    base = obtener_directorio_runtime()
    candidatos = [
        os.path.join(base, "oc.exe"),
        os.path.join(base, "oc"),
    ]

    for candidato in candidatos:
        if os.path.isfile(candidato):
            return candidato

    return "oc"


OC_BIN = detectar_oc()


def formatear_salida_comando(comando_visible, salida, error):
    """
    Construye el texto de consola que se inserta como captura.
    """
    contenido = f"> {comando_visible}\n\n"

    if salida:
        contenido += salida

    if error:
        contenido += "\n\n[STDERR]\n" + error

    if not salida and not error:
        contenido += "(Sin salida)"

    return contenido


def salida_timeout(comando_visible, timeout):
    return (
        f"> {comando_visible}\n\n"
        f"[STDERR]\nEl comando supero el tiempo maximo de espera ({timeout} segundos) y fue detenido."
    )


def ejecutar_comando(comando, comando_visible=None, timeout=TIMEOUT_COMANDO_SEGUNDOS):
    """
    Ejecuta un comando en consola y devuelve salida, error y código de retorno.
    """
    visible = comando_visible or comando
    try:
        resultado = subprocess.run(
            comando,
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return salida_timeout(visible, timeout), 124

    contenido = formatear_salida_comando(
        visible,
        resultado.stdout.strip(),
        resultado.stderr.strip(),
    )

    return contenido, resultado.returncode


def ejecutar_comando_args(argumentos, comando_visible, timeout=TIMEOUT_COMANDO_SEGUNDOS):
    """
    Ejecuta un comando como lista de argumentos para evitar problemas del shell.
    """
    try:
        resultado = subprocess.run(
            argumentos,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return salida_timeout(comando_visible, timeout), 124

    contenido = formatear_salida_comando(
        comando_visible,
        resultado.stdout.strip(),
        resultado.stderr.strip(),
    )

    return contenido, resultado.returncode


def ejecutar_powershell(comando, comando_visible=None, timeout=TIMEOUT_COMANDO_SEGUNDOS):
    """
    Ejecuta un comando usando PowerShell y devuelve texto listo para captura.
    """
    visible = comando_visible or comando
    try:
        resultado = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", comando],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return salida_timeout(visible, timeout), 124

    contenido = formatear_salida_comando(
        visible,
        resultado.stdout.strip(),
        resultado.stderr.strip(),
    )

    return contenido, resultado.returncode


def verificar_estado_url(url):
    """
    Verifica una URL con Python para que funcione en Windows y Linux sin depender de PowerShell.
    """
    comando_visible = f"Verificacion HTTP URL: {url}"
    contenido = f"> {comando_visible}\n\n"

    try:
        request = Request(
            url,
            headers={
                "User-Agent": "automatizacion-pods/1.0",
            },
        )
        with urlopen(request, timeout=TIMEOUT_WEB_SEGUNDOS) as response:
            headers = dict(response.headers.items())
            body = response.read(4096)
            contenido += f"StatusCode        : {response.status}\n"
            contenido += f"StatusDescription : {response.reason}\n"
            contenido += f"ContentLength     : {headers.get('Content-Length', '(No disponible)')}\n"
            contenido += "Headers           :\n"
            for clave_header, valor_header in headers.items():
                contenido += f"  {clave_header}: {valor_header}\n"
            contenido += "\nContentPreview    :\n"
            contenido += body.decode("utf-8", errors="replace")[:1200]
            return contenido, 0
    except Exception as exc:
        contenido += "[STDERR]\n"
        contenido += f"Error consultando URL: {exc}"
        return contenido, 1


def ejecutar_estado_pods(patrones, comando_visible):
    """
    Ejecuta oc get pods y aplica en Python el filtro que en Git Bash se haria con grep.
    """
    contenido, codigo = ejecutar_comando_args([OC_BIN, "get", "pods"], comando_visible)
    lineas = []
    capturando_stderr = False

    for linea in contenido.splitlines():
        if linea.startswith(">"):
            continue
        if linea.startswith("[STDERR]"):
            capturando_stderr = True
            continue
        if capturando_stderr:
            continue
        if any(patron in linea for patron in patrones):
            lineas.append(linea)

    salida_filtrada = f"> {comando_visible}\n\n"

    if lineas:
        salida_filtrada += "\n".join(lineas)
    else:
        salida_filtrada += "(Sin pods coincidentes)"

    return salida_filtrada, codigo


def cargar_configuracion(requerido=True):
    """
    Carga las credenciales de OpenShift desde el archivo .env.
    """
    load_dotenv(override=False)

    servidor = os.getenv("OPENSHIFT_SERVER", "").strip()
    token = os.getenv("OPENSHIFT_TOKEN", "").strip().strip('"').strip("'")

    faltantes = [
        nombre
        for nombre, valor in {
            "OPENSHIFT_SERVER": servidor,
            "OPENSHIFT_TOKEN": token,
        }.items()
        if not valor
    ]

    if faltantes:
        if not requerido:
            return "", ""
        print("Faltan variables requeridas en .env:")
        for variable in faltantes:
            print(f"- {variable}")
        sys.exit(1)

    return servidor, token


def formatear_certificado_url(url):
    """
    Obtiene informacion del certificado TLS de una URL HTTPS.
    """
    parsed = urlparse(url)
    host = parsed.hostname
    puerto = parsed.port or 443

    if parsed.scheme.lower() != "https" or not host:
        return (
            f"> certificado TLS: {url}\n\n"
            "No se consulto certificado porque la URL no es HTTPS o no tiene host valido."
        )

    contexto = ssl.create_default_context()

    try:
        with socket.create_connection((host, puerto), timeout=15) as sock:
            with contexto.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
                cert_der = ssock.getpeercert(binary_form=True)
    except Exception as exc:
        return f"> certificado TLS: {url}\n\nError consultando certificado: {exc}"

    def buscar_campo(nombre, campos):
        for grupo in campos:
            for clave, valor in grupo:
                if clave == nombre:
                    return valor
        return "(No disponible)"

    subject = cert.get("subject", [])
    issuer = cert.get("issuer", [])
    san = [
        valor
        for tipo, valor in cert.get("subjectAltName", [])
        if tipo.lower() == "dns"
    ]
    huella = hashlib.sha256(cert_der).hexdigest().upper()
    huella_formateada = ":".join(
        huella[indice:indice + 2] for indice in range(0, len(huella), 2)
    )

    lineas = [
        f"> certificado TLS: {url}",
        "",
        "Emitido a",
        f"  Nombre comun (CN): {buscar_campo('commonName', subject)}",
        f"  Organizacion (O): {buscar_campo('organizationName', subject)}",
        "",
        "Proporcionado por",
        f"  Nombre comun (CN): {buscar_campo('commonName', issuer)}",
        f"  Organizacion (O): {buscar_campo('organizationName', issuer)}",
        "",
        "Periodo de validez",
        f"  Emitido el: {cert.get('notBefore', '(No disponible)')}",
        f"  Vence el: {cert.get('notAfter', '(No disponible)')}",
        "",
        "Huellas digitales SHA-256",
        f"  Certificado: {huella_formateada}",
        "",
        "Nombres alternativos DNS",
    ]

    if san:
        lineas.extend(f"  - {nombre}" for nombre in san)
    else:
        lineas.append("  (No disponible)")

    return "\n".join(lineas)


def cargar_fuente(tamano=16):
    """
    Intenta cargar una fuente tipo consola en Windows.
    """
    posibles_fuentes = [
        "C:/Windows/Fonts/consola.ttf",
        "C:/Windows/Fonts/cour.ttf",
        "C:/Windows/Fonts/arial.ttf"
    ]

    for fuente in posibles_fuentes:
        if os.path.exists(fuente):
            return ImageFont.truetype(fuente, tamano)

    return ImageFont.load_default()


def texto_a_imagen(texto, ruta_imagen, ancho=1600, margen=30, tamano_fuente=16, max_lineas=350):
    """
    Convierte texto de consola en una imagen PNG tipo captura.
    """
    fuente = cargar_fuente(tamano_fuente)

    lineas_finales = []

    lineas_texto = texto.splitlines()
    texto_truncado = False

    if len(lineas_texto) > max_lineas:
        lineas_texto = lineas_texto[:max_lineas]
        texto_truncado = True

    for linea in lineas_texto:
        if len(linea) == 0:
            lineas_finales.append("")
        else:
            partes = textwrap.wrap(linea, width=150, replace_whitespace=False)
            lineas_finales.extend(partes if partes else [""])

    if texto_truncado:
        lineas_finales.extend(
            [
                "",
                f"... salida truncada para evitar una captura demasiado grande. Se muestran las primeras {max_lineas} lineas.",
            ]
        )

    alto_linea = tamano_fuente + 8
    alto = margen * 2 + alto_linea * len(lineas_finales)

    # Evita imágenes excesivamente gigantes
    alto = max(alto, 300)

    imagen = Image.new("RGB", (ancho, alto), color=(20, 20, 20))
    dibujo = ImageDraw.Draw(imagen)

    y = margen
    for linea in lineas_finales:
        dibujo.text((margen, y), linea, font=fuente, fill=(230, 230, 230))
        y += alto_linea

    imagen.save(ruta_imagen)


def agregar_captura(documento, titulo, ruta_imagen, max_ancho=6.2, max_alto=7.1):
    """
    Inserta una captura al documento Word ajustada al area util de la hoja.
    """
    titulo_parrafo = documento.add_heading(titulo, level=2)
    titulo_parrafo.paragraph_format.keep_with_next = True

    with Image.open(ruta_imagen) as imagen:
        ancho_px, alto_px = imagen.size

    proporcion = ancho_px / alto_px if alto_px else 1
    ancho = max_ancho
    alto = ancho / proporcion

    if alto > max_alto:
        alto = max_alto
        ancho = alto * proporcion

    imagen_parrafo = documento.add_paragraph()
    imagen_parrafo.paragraph_format.keep_together = True
    run = imagen_parrafo.add_run()
    run.add_picture(ruta_imagen, width=Inches(ancho), height=Inches(alto))


def agregar_salida_como_captura(documento, carpeta_capturas, contador, titulo, salida):
    """
    Convierte una salida de consola en captura y la agrega al documento.
    """
    ruta_img = os.path.join(carpeta_capturas, f"captura_{contador}.png")
    texto_a_imagen(salida, ruta_img)
    agregar_captura(documento, titulo, ruta_img)
    return contador + 1


def extraer_pods_desde_salida(salida_comando, patrones):
    """
    Extrae nombre, READY, STATUS y RESTARTS desde la salida de oc get pods filtrada.
    """
    pods = []

    for linea in salida_comando.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith(">") or linea.startswith("[STDERR]"):
            continue

        columnas = linea.split()
        if len(columnas) < 4:
            continue

        nombre = columnas[0]
        if not any(patron in nombre for patron in patrones):
            continue

        pods.append(
            {
                "nombre": nombre,
                "ready": columnas[1],
                "status": columnas[2],
                "restarts": columnas[3],
                "linea": linea,
            }
        )

    return pods


def pod_tiene_problema(pod):
    """
    Detecta pods cuyo STATUS requiere revision tecnica.
    """
    status = (pod.get("status") or "").strip().lower()
    return status in ESTADOS_PODS_PROBLEMA_NORMALIZADOS


def buscar_evidencias(texto, patrones, limite=4):
    """
    Devuelve lineas relevantes donde aparecen los patrones encontrados.
    """
    evidencias = []
    texto_lower = texto.lower()

    for linea in texto.splitlines():
        linea_limpia = linea.strip()
        if not linea_limpia:
            continue

        linea_lower = linea_limpia.lower()
        if any(patron in linea_lower for patron in patrones):
            evidencias.append(linea_limpia[:250])

        if len(evidencias) >= limite:
            break

    if not evidencias and any(patron in texto_lower for patron in patrones):
        evidencias.append("Se detecto el patron en la salida tecnica del pod.")

    return evidencias


def normalizar_evidencia(evidencia):
    """
    Normaliza espacios y mayusculas para comparar evidencias repetidas.
    """
    return re.sub(r"\s+", " ", evidencia.strip()).lower()


def deduplicar_evidencias(evidencias):
    """
    Conserva el orden original y evita lineas duplicadas en el informe.
    """
    evidencias_unicas = []
    vistas = set()

    for evidencia in evidencias:
        clave = normalizar_evidencia(evidencia)
        if not clave or clave in vistas:
            continue

        vistas.add(clave)
        evidencias_unicas.append(evidencia)

    return evidencias_unicas


def extraer_info_contenedor_describe(texto_describe):
    """
    Extrae datos del contenedor afectado desde oc describe pod.
    """
    seccion_contenedores = extraer_regex(
        r"\nContainers:\n(.*?)(?=\nConditions:|\nVolumes:|\nQoS Class:|\nNode-Selectors:|\Z)",
        texto_describe,
        default="",
    )
    texto_busqueda = seccion_contenedores or texto_describe

    bloques = re.findall(
        r"\n\s{2}([A-Za-z0-9_.-]+):\n(.*?)(?=\n\s{2}[A-Za-z0-9_.-]+:\n|\nConditions:|\nVolumes:|\Z)",
        texto_busqueda,
        flags=re.S,
    )

    candidatos = []
    for nombre, bloque in bloques:
        estado = extraer_regex(r"\bState:\s+([A-Za-z]+)", bloque)
        reason = extraer_regex(r"\bReason:\s+([A-Za-z0-9_.-]+)", bloque)
        exit_code = extraer_regex(r"\bExit Code:\s+([0-9]+)", bloque)

        if estado or reason or exit_code:
            candidatos.append(
                {
                    "contenedor": nombre.strip(),
                    "estado": estado or "(No disponible)",
                    "reason": reason or "(No disponible)",
                    "exit_code": exit_code or "(No disponible)",
                }
            )

    for candidato in candidatos:
        if candidato["reason"].lower() == "error":
            return candidato

    for candidato in candidatos:
        exit_code = candidato["exit_code"]
        if exit_code.isdigit() and int(exit_code) != 0:
            return candidato

    for candidato in candidatos:
        if (
            candidato["estado"].lower() == "terminated"
            and candidato["reason"].lower() != "completed"
        ):
            return candidato

    for candidato in candidatos:
        if candidato["estado"].lower() in {"waiting", "running"}:
            return candidato

    return candidatos[0] if candidatos else {
        "contenedor": "(No disponible)",
        "estado": "(No disponible)",
        "reason": "(No disponible)",
        "exit_code": "(No disponible)",
    }


def extraer_regex(patron, texto, default=""):
    """
    Devuelve el primer grupo capturado para un patron regex.
    """
    coincidencia = re.search(patron, texto, flags=re.I)
    return coincidencia.group(1).strip() if coincidencia else default


def extraer_destinos_red(texto):
    """
    Extrae servicios internos, IPs, puertos y error de conectividad desde logs/describe.
    """
    servicios = []
    ips = []

    for host, puerto in re.findall(
        r"\b([a-z0-9][a-z0-9-]*\.[a-z0-9-]+\.svc(?:\.cluster\.local)?)(?::([0-9]{2,5}))?",
        texto,
        flags=re.I,
    ):
        servicios.append({"host": host, "puerto": puerto or "(No disponible)"})

    for ip, puerto in re.findall(
        r"\b((?:\d{1,3}\.){3}\d{1,3})(?::([0-9]{2,5}))",
        texto,
    ):
        ips.append({"ip": ip, "puerto": puerto})

    error_reportado = extraer_regex(
        r"((?:connect:\s*)?connection refused|connection timed out|no route to host|temporary failure in name resolution|no such host)",
        texto,
    )

    return {
        "servicios": servicios,
        "ips": ips,
        "error_reportado": error_reportado,
    }


def obtener_nombre_servicio(host_servicio, namespace_default):
    """
    Obtiene el nombre base desde un host tipo servicio.namespace.svc.cluster.local.
    """
    partes = host_servicio.split(".")
    if len(partes) >= 3 and partes[2] == "svc":
        return partes[0]
    return partes[0] if partes else namespace_default


def interpretar_error_pod(nombre_pod, estado_pod, texto_tecnico, namespace):
    """
    Interpreta errores comunes de Kubernetes/OpenShift usando reglas locales.
    """
    texto_lower = texto_tecnico.lower()
    estado_normalizado = (estado_pod or "").strip().lower()
    info_contenedor = extraer_info_contenedor_describe(texto_tecnico)
    destinos_red = extraer_destinos_red(texto_tecnico)
    servicio_destino = destinos_red["servicios"][0] if destinos_red["servicios"] else None
    ip_destino = destinos_red["ips"][0] if destinos_red["ips"] else None
    error_reportado = destinos_red["error_reportado"]
    evidencias_base = [
        f"Pod: {nombre_pod}",
        f"Contenedor afectado: {info_contenedor['contenedor']}",
        f"Estado del contenedor: {info_contenedor['estado']}",
        f"Reason: {info_contenedor['reason']}",
        f"Exit Code: {info_contenedor['exit_code']}",
    ]

    interpretaciones_estado = {
        "pending": {
            "patrones": [
                "pending",
                "failedscheduling",
                "insufficient",
                "persistentvolumeclaim",
                "pod has unbound immediate persistentvolumeclaims",
                "taint",
                "toleration",
                "node(s)",
                "0/",
            ],
            "causa": (
                "El pod permanece en Pending porque OpenShift todavia no pudo programarlo o completar los recursos "
                "necesarios para iniciar. Usualmente se relaciona con falta de CPU/memoria, PVC pendiente, taints, "
                "afinidad o restricciones del scheduler."
            ),
            "recomendacion": (
                "Revisar los eventos del describe del pod, disponibilidad de nodos, cuotas del namespace, requests/limits, "
                "PVC asociados, taints/tolerations y reglas de afinidad."
            ),
        },
        "failed": {
            "patrones": ["failed", "exit code", "terminated", "reason:", "error"],
            "causa": (
                "El pod termino en estado Failed, lo que indica que uno o mas contenedores finalizaron con error "
                "y el ciclo de ejecucion del pod no pudo completarse correctamente."
            ),
            "recomendacion": (
                "Revisar el Reason, Exit Code y los logs del contenedor afectado. Validar tambien cambios recientes "
                "en configuracion, secretos, imagenes y dependencias usadas durante el arranque."
            ),
        },
        "crashloopbackoff": {
            "patrones": ["crashloopbackoff", "back-off restarting failed container", "exit code", "exception", "error"],
            "causa": (
                "El contenedor inicia, falla y OpenShift intenta reiniciarlo repetidamente, generando el estado "
                "CrashLoopBackOff."
            ),
            "recomendacion": (
                "Revisar las primeras lineas de error del log, variables de entorno, Secrets, ConfigMaps, health checks, "
                "comandos de inicio y disponibilidad de dependencias externas."
            ),
        },
        "imagepullbackoff": {
            "patrones": ["imagepullbackoff", "errimagepull", "pull access denied", "manifest unknown", "unauthorized"],
            "causa": (
                "OpenShift no puede descargar la imagen del contenedor. Puede ser un tag inexistente, registry inaccesible, "
                "credenciales imagePullSecret invalidas o permisos insuficientes."
            ),
            "recomendacion": (
                "Validar nombre de imagen, tag, registry, conectividad, imagePullSecret y permisos de acceso al repositorio."
            ),
        },
        "errimagepull": {
            "patrones": ["errimagepull", "imagepullbackoff", "pull access denied", "manifest unknown", "unauthorized"],
            "causa": (
                "OpenShift fallo al intentar descargar la imagen del contenedor. Normalmente es el primer intento fallido "
                "antes de pasar a ImagePullBackOff."
            ),
            "recomendacion": (
                "Validar nombre de imagen, tag, registry, conectividad, imagePullSecret y permisos de acceso al repositorio."
            ),
        },
    }

    if estado_normalizado in interpretaciones_estado:
        regla_estado = interpretaciones_estado[estado_normalizado]
        return {
            "pod": nombre_pod,
            "estado": estado_pod,
            "causa": regla_estado["causa"],
            "recomendacion": regla_estado["recomendacion"],
            "evidencias": evidencias_base + buscar_evidencias(texto_tecnico, regla_estado["patrones"]),
        }

    if servicio_destino and error_reportado and "connection refused" in error_reportado.lower():
        servicio = obtener_nombre_servicio(servicio_destino["host"], namespace)
        servicio_texto = servicio_destino["host"]
        puerto_texto = servicio_destino["puerto"]
        ip_texto = (
            f"{ip_destino['ip']}:{ip_destino['puerto']}"
            if ip_destino
            else "(No disponible)"
        )

        if puerto_texto == "(No disponible)" and ip_destino:
            puerto_texto = ip_destino["puerto"]

        recomendacion = (
            f"Validar la disponibilidad del destino interno {servicio} y los pods backend asociados. "
            f"Revisar si existen endpoints activos, si los pods relacionados estan en Running/Ready y si el puerto {puerto_texto} "
            "esta correctamente expuesto y escuchando. Como validacion complementaria, revisar ConfigMaps, Secrets y variables "
            "de entorno relacionadas con la aplicacion solo si el destino interno se encuentra correctamente levantado."
        )

        return {
            "pod": nombre_pod,
            "estado": estado_pod,
            "causa": (
                f"El contenedor principal del pod fallo porque no pudo conectarse al destino interno {servicio_texto} "
                f"por el puerto {puerto_texto}. El error \"{error_reportado}\" indica que el servicio destino no esta disponible, "
                "no tiene endpoints saludables o el proceso backend no esta escuchando en dicho puerto."
            ),
            "recomendacion": recomendacion,
            "evidencias": evidencias_base + [
                f"Destino interno: {servicio_texto}:{puerto_texto}",
                f"IP destino: {ip_texto}",
                f"Error reportado: {error_reportado}",
            ],
        }

    reglas = [
        {
            "patrones": ["imagepullbackoff", "errimagepull", "pull access denied", "manifest unknown"],
            "causa": "El pod no puede descargar la imagen del contenedor.",
            "recomendacion": "Validar nombre de imagen, tag, registry, credenciales imagePullSecret y permisos de acceso al repositorio.",
        },
        {
            "patrones": ["crashloopbackoff", "back-off restarting failed container"],
            "causa": "El contenedor inicia, falla y Kubernetes/OpenShift intenta reiniciarlo repetidamente.",
            "recomendacion": "Revisar el primer error del log, variables de entorno, secretos, configuracion del deployment y dependencias externas.",
        },
        {
            "patrones": ["oomkilled", "exit code: 137", "reason: oomkilled"],
            "causa": "El contenedor fue terminado por consumo excesivo de memoria.",
            "recomendacion": "Revisar limites de memoria, consumo de la aplicacion y metricas del pod. Ajustar recursos si corresponde.",
        },
        {
            "patrones": ["createcontainerconfigerror", "secret", "configmap not found", "couldn't find key", "not found"],
            "causa": "El pod podria tener un problema de configuracion, ConfigMap o Secret requerido.",
            "recomendacion": "Validar que los ConfigMaps, Secrets, claves y variables de entorno referenciadas por el deployment existan y sean correctas.",
        },
        {
            "patrones": ["cannot allocate memory", "insufficient memory", "insufficient cpu", "0/"],
            "causa": "El pod podria no tener recursos suficientes o no estar pudiendo ser programado correctamente.",
            "recomendacion": "Revisar requests/limits, capacidad de nodos, cuotas del namespace, taints, tolerations y afinidad.",
        },
        {
            "patrones": ["connection refused", "connection timed out", "timeout", "no route to host", "temporary failure in name resolution"],
            "causa": "La aplicacion podria estar fallando por conectividad hacia un servicio externo o dependencia interna.",
            "recomendacion": "Validar DNS, rutas, servicios, endpoints, NetworkPolicy, certificados y disponibilidad de la dependencia.",
        },
        {
            "patrones": ["certificate", "x509", "tls", "ssl", "handshake"],
            "causa": "La aplicacion podria estar fallando por un problema de certificado TLS/SSL.",
            "recomendacion": "Revisar vigencia del certificado, cadena de confianza, hostname/SAN, truststore y configuracion TLS de la aplicacion.",
        },
        {
            "patrones": ["permission denied", "forbidden", "unauthorized", "serviceaccount", "rbac"],
            "causa": "El pod podria estar fallando por permisos insuficientes o credenciales no autorizadas.",
            "recomendacion": "Validar ServiceAccount, Roles, RoleBindings, Secrets, tokens y permisos hacia los recursos requeridos.",
        },
        {
            "patrones": ["exit code: 1", "exit code 1", "error", "exception", "failed"],
            "causa": "El contenedor termino con error durante la ejecucion de la aplicacion.",
            "recomendacion": "Revisar las lineas de error del log, ultimos cambios de configuracion y dependencias usadas al iniciar el servicio.",
        },
    ]

    for regla in reglas:
        if any(patron in texto_lower for patron in regla["patrones"]):
            return {
                "pod": nombre_pod,
                "estado": estado_pod,
                "causa": regla["causa"],
                "recomendacion": regla["recomendacion"],
                "evidencias": evidencias_base + buscar_evidencias(texto_tecnico, regla["patrones"]),
            }

    return {
        "pod": nombre_pod,
        "estado": estado_pod,
        "causa": "No se pudo determinar automaticamente una causa especifica con las reglas actuales.",
        "recomendacion": "Revisar el describe y logs adjuntos. Si el patron se repite, se puede agregar una nueva regla al script.",
        "evidencias": evidencias_base + [
            "No se encontraron patrones conocidos en la salida capturada.",
        ],
    }


def agregar_interpretacion(documento, interpretacion):
    """
    Agrega la interpretacion automatica al documento Word.
    """
    documento.add_heading("Interpretacion automatica", level=3)
    documento.add_paragraph(f"Estado detectado: {interpretacion['estado']}")
    documento.add_paragraph(f"Causa probable: {interpretacion['causa']}")
    documento.add_paragraph("Evidencia encontrada:")

    for evidencia in deduplicar_evidencias(interpretacion["evidencias"]):
        documento.add_paragraph(f"- {evidencia}")

    documento.add_paragraph(f"Recomendacion: {interpretacion['recomendacion']}")


def analizar_pods_error(documento, carpeta_capturas, contador, namespace, pods):
    """
    Agrega al informe el detalle, logs e interpretacion de pods en estados problematicos.
    """
    pods_problema = [pod for pod in pods if pod_tiene_problema(pod)]

    if not pods_problema:
        documento.add_paragraph(
            "No se encontraron pods en estados problematicos."
        )
        return contador, pods_problema

    documento.add_paragraph(
        f"Se encontraron {len(pods_problema)} pod(s) en estados problematicos:"
    )

    for pod in pods_problema:
        documento.add_paragraph(f"- {pod['linea']}")

    for pod in pods_problema:
        nombre_pod = pod["nombre"]
        documento.add_heading(f"Detalle del pod: {nombre_pod}", level=2)

        comandos_pod = [
            {
                "visible": f'oc describe pod "{nombre_pod}"',
                "argumentos": [OC_BIN, "describe", "pod", nombre_pod],
            },
            {
                "visible": f'oc logs "{nombre_pod}"',
                "argumentos": [OC_BIN, "logs", nombre_pod],
            },
        ]

        salidas_pod = []

        for comando in comandos_pod:
            salida, _ = ejecutar_comando_args(comando["argumentos"], comando["visible"])
            salidas_pod.append(salida)

        texto_tecnico_pod = "\n\n".join(salidas_pod)
        interpretacion = interpretar_error_pod(
            nombre_pod,
            pod["status"],
            texto_tecnico_pod,
            namespace,
        )
        agregar_interpretacion(documento, interpretacion)

        for indice, comando in enumerate(comandos_pod):
            contador = agregar_salida_como_captura(
                documento,
                carpeta_capturas,
                contador,
                f"Comando {contador}: {comando['visible']}",
                salidas_pod[indice],
            )

    return contador, pods_problema


def construir_grupos_pods(namespaces_config):
    if not namespaces_config:
        raise ValueError("No se recibieron namespaces desde la configuracion.")

    grupos_pods = []
    for item in namespaces_config:
        namespace_item = (item.get("namespace") or "").strip()
        patrones = [patron for patron in (item.get("pod_patterns") or item.get("patrones") or []) if patron]

        if not namespace_item:
            raise ValueError("Se recibio un namespace vacio en la configuracion.")

        if not patrones:
            raise ValueError(f"El namespace {namespace_item} no tiene nombres-pods configurados.")

        grupos_pods.append(
            {
                "titulo": item.get("label") or "Namespace",
                "namespace": namespace_item,
                "patrones": patrones,
                "comando_estado": 'oc get pods | grep -E "' + "|".join(patrones) + '"',
            }
        )

    return grupos_pods


def construir_ambientes(config):
    ambientes = config.get("ambientes") or []
    if ambientes:
        return ambientes

    servidor, token = cargar_configuracion(requerido=True)
    return [
        {
            "nombre": config.get("ambiente") or "Principal",
            "openshift_server": servidor,
            "openshift_token": token,
            "namespaces": config.get("namespaces") or [],
            "urls_estado": config.get("urls_estado") or [],
            "urls_certificados": config.get("urls_certificados") or [],
        }
    ]


def ejecutar_ambiente(documento, carpeta_capturas, contador, indice_ambiente, ambiente):
    nombre_ambiente = (ambiente.get("nombre") or ambiente.get("ambiente") or f"Ambiente {indice_ambiente}").strip()
    servidor = (ambiente.get("openshift_server") or ambiente.get("server") or "").strip()
    token = (ambiente.get("openshift_token") or ambiente.get("token") or "").strip().strip('"').strip("'")
    namespaces_config = ambiente.get("namespaces") or []

    if not servidor or not token:
        raise ValueError(f"El ambiente {nombre_ambiente} no tiene servidor/token configurado.")

    grupos_pods = construir_grupos_pods(namespaces_config)
    pods_problema_total = []

    documento.add_heading(f"{indice_ambiente}. Ambiente: {nombre_ambiente}", level=1)
    documento.add_heading(f"{indice_ambiente}.1. Validaciones generales", level=2)

    comando_login_visible = f"oc login {servidor} --token=***"
    salida, codigo = ejecutar_comando_args(
        [OC_BIN, "login", f"--token={token}", f"--server={servidor}"],
        comando_login_visible,
    )
    contador = agregar_salida_como_captura(
        documento,
        carpeta_capturas,
        contador,
        f"Comando {contador}: {comando_login_visible}",
        salida,
    )

    if codigo != 0:
        documento.add_paragraph(
            f"No se pudo iniciar sesion en el ambiente {nombre_ambiente}. Se omiten sus validaciones restantes."
        )
        return contador, pods_problema_total

    documento.add_heading(f"{indice_ambiente}.2. Analisis de pods con posibles problemas", level=2)

    for grupo in grupos_pods:
        documento.add_heading(
            f"{grupo['titulo']} - Namespace: {grupo['namespace']}",
            level=3,
        )

        salida, _ = ejecutar_comando_args(
            [OC_BIN, "project", grupo["namespace"]],
            f"oc project {grupo['namespace']}",
        )
        contador = agregar_salida_como_captura(
            documento,
            carpeta_capturas,
            contador,
            f"Comando {contador}: oc project {grupo['namespace']}",
            salida,
        )

        salida_estado_pods, _ = ejecutar_estado_pods(
            grupo["patrones"],
            grupo["comando_estado"],
        )
        contador = agregar_salida_como_captura(
            documento,
            carpeta_capturas,
            contador,
            f"Comando {contador}: {grupo['comando_estado']}",
            salida_estado_pods,
        )

        pods = extraer_pods_desde_salida(salida_estado_pods, grupo["patrones"])
        contador, pods_problema = analizar_pods_error(
            documento,
            carpeta_capturas,
            contador,
            grupo["namespace"],
            pods,
        )
        pods_problema_total.extend(pods_problema)

    documento.add_heading(f"{indice_ambiente}.3. Conclusion del ambiente", level=2)

    if not pods_problema_total:
        documento.add_paragraph(
            "Durante la revision automatica no se identificaron pods en estados problematicos. "
            "Se recomienda continuar con el monitoreo periodico del proyecto."
        )
    else:
        documento.add_paragraph(
            "Durante la revision automatica se identificaron pods en estados problematicos. "
            "Se recomienda revisar el detalle del pod, los logs y la interpretacion automatica incluidos en este informe."
        )

    return contador, pods_problema_total


def agregar_validaciones_urls_globales(documento, carpeta_capturas, contador, urls_estado, urls_certificados):
    documento.add_heading("Validaciones globales de URLs", level=1)
    documento.add_heading("Validacion de paginas", level=2)

    if not urls_estado:
        documento.add_paragraph("No se configuraron URLs globales para verificar estado.")
    else:
        documento.add_paragraph("Se verifica el estado HTTP de cada URL configurada.")

        for url in urls_estado:
            salida, _ = verificar_estado_url(url)

            contador = agregar_salida_como_captura(
                documento,
                carpeta_capturas,
                contador,
                f"Comando {contador}: Verificacion HTTP URL: {url}",
                salida,
            )

    documento.add_heading("Certificados TLS de URLs", level=2)

    if not urls_certificados:
        documento.add_paragraph("No se configuraron URLs globales para verificar certificados.")
    else:
        documento.add_paragraph("Se consulta el certificado TLS de cada URL HTTPS configurada.")

        for url in urls_certificados:
            salida = formatear_certificado_url(url)

            contador = agregar_salida_como_captura(
                documento,
                carpeta_capturas,
                contador,
                f"Certificado TLS {contador}: {url}",
                salida,
            )

    return contador


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "--config":
        print("Uso requerido: python generar_informes.py --config <archivo_config.json>")
        sys.exit(1)

    with open(sys.argv[2], "r", encoding="utf-8") as archivo_config:
        config = json.load(archivo_config)

    try:
        ambientes = construir_ambientes(config)
        primer_namespace = (ambientes[0].get("namespaces") or [{}])[0].get("namespace", "multiambiente")
    except Exception as exc:
        print(f"Configuracion invalida: {exc}")
        sys.exit(1)

    fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
    nombre_salida = primer_namespace if len(ambientes) == 1 else "multiambiente"
    carpeta_salida = f"informe_pods_{nombre_salida}_{fecha}"
    carpeta_capturas = os.path.join(carpeta_salida, "capturas")

    os.makedirs(carpeta_capturas, exist_ok=True)

    documento = Document()
    documento.add_heading("Informe de salud de pods OpenShift", level=1)
    documento.add_paragraph(f"Fecha de generacion: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")
    documento.add_paragraph(
        "El presente informe muestra el estado de los pods definidos y el detalle tecnico de los pods cuyo estado sea problematico."
    )

    contador = 1
    pods_problema_total = []
    urls_estado = config.get("urls_estado") or []
    urls_certificados = config.get("urls_certificados") or []

    try:
        for indice, ambiente in enumerate(ambientes, start=1):
            contador, pods_problema = ejecutar_ambiente(
                documento,
                carpeta_capturas,
                contador,
                indice,
                ambiente,
            )
            pods_problema_total.extend(pods_problema)

        contador = agregar_validaciones_urls_globales(
            documento,
            carpeta_capturas,
            contador,
            urls_estado,
            urls_certificados,
        )
    except Exception as exc:
        documento.add_heading("Ejecucion detenida", level=1)
        documento.add_paragraph(str(exc))

    documento.add_heading("Conclusion general", level=1)
    if not pods_problema_total:
        documento.add_paragraph(
            "Durante la revision automatica no se identificaron pods en estados problematicos en los ambientes evaluados."
        )
    else:
        documento.add_paragraph(
            "Durante la revision automatica se identificaron pods en estados problematicos en uno o mas ambientes evaluados."
        )

    ruta_docx = os.path.join(carpeta_salida, f"informe_pods_{nombre_salida}_{fecha}.docx")
    documento.save(ruta_docx)

    print("")
    print("Informe generado correctamente:")
    print(ruta_docx)


if __name__ == "__main__":
    main()
