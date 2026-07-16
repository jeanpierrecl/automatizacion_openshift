import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import generar_informes
from openpyxl import load_workbook


ROOT_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
REPORT_SCRIPT = ROOT_DIR / "generar_informes.py"


def normalizar(valor):
    return str(valor or "").strip()


def clave(valor):
    return normalizar(valor).lower().replace("-", "_").replace(" ", "_")


def obtener_hoja(workbook, nombre):
    for hoja in workbook.worksheets:
        if clave(hoja.title) == clave(nombre):
            return hoja
    raise ValueError(f"No se encontro la hoja '{nombre}'.")


def filas_como_diccionarios(hoja):
    filas = list(hoja.iter_rows(values_only=True))
    if not filas:
        return []

    encabezados = [clave(celda) for celda in filas[0]]
    resultado = []

    for fila in filas[1:]:
        if not any(normalizar(celda) for celda in fila):
            continue
        item = {}
        for indice, encabezado in enumerate(encabezados):
            if encabezado:
                item[encabezado] = normalizar(fila[indice] if indice < len(fila) else "")
        resultado.append(item)

    return resultado


def leer_credenciales(workbook):
    hoja = obtener_hoja(workbook, "Credenciales")
    filas = filas_como_diccionarios(hoja)

    if not filas:
        raise ValueError("La hoja Credenciales no tiene valores.")

    credenciales = []
    for indice, fila in enumerate(filas, start=1):
        servidor = fila.get("openshift_server", "")
        token = fila.get("openshift_token", "")
        ambiente = fila.get("ambiente", "") or f"Ambiente {indice}"

        if not servidor or not token:
            raise ValueError("Cada fila de Credenciales debe tener OPENSHIFT_SERVER y OPENSHIFT_TOKEN.")

        credenciales.append(
            {
                "nombre": ambiente,
                "openshift_server": servidor,
                "openshift_token": token,
            }
        )

    return credenciales


def separar_lista(valor):
    return [item.strip() for item in normalizar(valor).split(",") if item.strip()]


def leer_namespaces(workbook):
    hoja = obtener_hoja(workbook, "Namespaces")
    namespaces = []

    for fila in filas_como_diccionarios(hoja):
        namespace = fila.get("namespace", "")
        nombres_pods = fila.get("nombres_pods", "") or fila.get("nombres_pods_", "")
        patrones = separar_lista(nombres_pods)

        if not namespace:
            raise ValueError("Hay una fila en Namespaces sin namespace.")
        if not patrones:
            raise ValueError(f"El namespace {namespace} no tiene nombres_pods.")

        namespaces.append(
            {
                "ambiente": fila.get("ambiente", ""),
                "label": namespace,
                "namespace": namespace,
                "pod_patterns": patrones,
            }
        )

    if not namespaces:
        raise ValueError("La hoja Namespaces no tiene filas validas.")

    return namespaces


def leer_urls(workbook):
    hoja = obtener_hoja(workbook, "URLs")
    urls = []

    for fila in filas_como_diccionarios(hoja):
        url = fila.get("url", "")
        tipo = clave(fila.get("tipo", ""))

        if not url:
            raise ValueError("Hay una fila en URLs sin url.")

        if tipo not in {"estado", "certificado", "certificados", "tls"}:
            raise ValueError(f"Tipo de URL no valido para {url}: {fila.get('tipo', '')}")

        urls.append(
            {
                "ambiente": fila.get("ambiente", ""),
                "url": url,
                "tipo": "certificado" if tipo in {"certificado", "certificados", "tls"} else "estado",
            }
        )

    return urls


def aplica_a_ambiente(item, ambiente):
    ambiente_item = clave(item.get("ambiente", ""))
    return not ambiente_item or ambiente_item == clave(ambiente)


def leer_configuracion_excel(ruta_excel):
    workbook = load_workbook(ruta_excel, data_only=True)
    credenciales = leer_credenciales(workbook)
    namespaces = leer_namespaces(workbook)
    urls = leer_urls(workbook)
    urls_globales = [item for item in urls if not clave(item.get("ambiente", ""))]

    ambientes = []
    for credencial in credenciales:
        nombre_ambiente = credencial["nombre"]
        namespaces_ambiente = [
            {clave_item: valor for clave_item, valor in item.items() if clave_item != "ambiente"}
            for item in namespaces
            if aplica_a_ambiente(item, nombre_ambiente)
        ]

        ambientes.append(
            {
                **credencial,
                "namespaces": namespaces_ambiente,
            }
        )

    return {
        "ambientes": ambientes,
        "urls_estado": [item["url"] for item in urls_globales if item["tipo"] == "estado"],
        "urls_certificados": [item["url"] for item in urls_globales if item["tipo"] == "certificado"],
    }


def ejecutar_generador(ruta_excel):
    config = leer_configuracion_excel(ruta_excel)
    env = os.environ.copy()

    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        suffix=".json",
        delete=False,
        dir=ROOT_DIR,
    ) as archivo_config:
        json.dump(config, archivo_config, ensure_ascii=False)
        ruta_config = archivo_config.name

    try:
        if getattr(sys, "frozen", False):
            argv_original = sys.argv[:]
            env_original = os.environ.copy()
            sys.argv = ["generar_informes.py", "--config", ruta_config]
            try:
                codigo = generar_informes.main()
                return int(codigo or 0)
            except SystemExit as exc:
                return int(exc.code or 0)
            finally:
                sys.argv = argv_original
                os.environ.clear()
                os.environ.update(env_original)

        resultado = subprocess.run(
            [sys.executable, str(REPORT_SCRIPT), "--config", ruta_config],
            cwd=ROOT_DIR,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return resultado.returncode
    finally:
        try:
            os.remove(ruta_config)
        except OSError:
            pass


def main():
    argumentos = [arg for arg in sys.argv[1:] if arg != "--dry-run"]
    dry_run = "--dry-run" in sys.argv[1:]
    ruta_excel = Path(argumentos[0]) if argumentos else ROOT_DIR / "configuracion.xlsx"

    if not ruta_excel.exists():
        print(f"No se encontro el Excel: {ruta_excel}")
        return 1

    try:
        if dry_run:
            config = leer_configuracion_excel(ruta_excel)
            print("Excel valido.")
            print(f"Ambientes: {len(config['ambientes'])}")
            for ambiente in config["ambientes"]:
                print(
                    f"- {ambiente['nombre']}: "
                    f"{len(ambiente['namespaces'])} namespaces"
                )
            print(f"URLs estado globales: {len(config['urls_estado'])}")
            print(f"URLs certificados globales: {len(config['urls_certificados'])}")
            return 0

        return ejecutar_generador(ruta_excel)
    except Exception as exc:
        print(f"Error leyendo configuracion Excel: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
