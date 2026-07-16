# Automatizacion de informes PODS OpenShift

Aplicacion local para generar informes Word de salud de pods en OpenShift. Permite administrar namespaces, patrones de pods, URLs de estado y URLs para certificados TLS desde una interfaz React.

## Componentes

- `generar_informes.py`: motor principal del informe. Ejecuta comandos `oc`, valida URLs, consulta certificados TLS, toma capturas y genera el documento Word.
- `backend/app.py`: API local en Python. Guarda configuracion e historial en SQLite y ejecuta el generador.
- `frontend/`: interfaz React/Vite para administrar namespaces, URLs y lanzar informes.
- `requirements.txt`: dependencias Python necesarias para generar el informe.
- `frontend/package.json`: dependencias y scripts del frontend.

## Requisitos

- Python 3.11 o superior.
- Node.js y npm.
- OpenShift CLI (`oc`) instalado en el `PATH` o copiado junto al ejecutable.
- Acceso de red al cluster OpenShift, por ejemplo red corporativa o VPN si aplica.
- Credenciales validas para el cluster, ya sea en `.env` o en el Excel.

## Instalar OpenShift CLI (`oc`)

En Windows, puedes instalar el cliente de OpenShift con `winget`:

```powershell
winget install --id RedHat.OpenShift-Client -e
```

Cierra y vuelve a abrir la terminal. Luego valida la instalacion:

```powershell
oc version
```

Si `oc` no se reconoce, revisa que la ruta de instalacion haya quedado agregada al `PATH` de Windows.

Tambien puedes usar `oc` en modo portable, sin instalarlo en el sistema. El programa busca primero el binario en la misma carpeta donde se ejecuta:

Windows:

```text
generador/
├── generar_desde_excel.exe
├── configuracion.xlsx
└── oc.exe
```

Linux:

```text
generador/
├── generar_desde_excel
├── configuracion.xlsx
└── oc
```

En Linux debes dar permisos de ejecucion:

```bash
chmod +x generar_desde_excel
chmod +x oc
```

Si no encuentra `oc` junto al ejecutable, intentara usar el `oc` disponible en el `PATH`.

Tener conexion al cluster significa dos cosas:

- La PC debe poder llegar por red al endpoint del cluster, por ejemplo `https://api...:6443` o el servidor que figure en el Excel.
- El token debe estar vigente y tener permisos sobre los namespaces que se quieren revisar.

## Configuracion

Crea un archivo `.env` en la raiz del proyecto. No subas este archivo al repositorio.

Ejemplo:

```env
OPENSHIFT_SERVER=https://api.cluster.example.com:6443
OPENSHIFT_TOKEN=tu_token
```

Los namespaces, patrones de pods, URLs de estado y URLs de certificados se registran desde la interfaz y se guardan en SQLite.

## Instalacion

Desde la raiz del proyecto:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

Luego instala el frontend:

```powershell
cd frontend
npm install
cd ..
```

## Ejecutar en desarrollo

Terminal 1, backend:

```powershell
.\.venv\Scripts\activate
python backend\app.py
```

Terminal 2, frontend:

```powershell
cd frontend
npm run dev
```

Abre:

```text
http://127.0.0.1:5173
```

## Uso

1. Entra al modulo `Namespaces`.
2. Agrega uno o mas namespaces.
3. En `Nombres-pods`, escribe los patrones separados por coma.
4. Entra al modulo `URLs`.
5. Registra URLs de estado y URLs de certificados.
6. Presiona `Generar informe`.
7. Selecciona los namespaces y URLs a analizar.
8. Descarga el informe desde el historial.

## Generar desde Excel

Tambien puedes generar el informe sin usar React ni la base SQLite, usando un archivo Excel.

El archivo debe tener estas hojas:

- `Credenciales`: columnas `OPENSHIFT_SERVER`, `OPENSHIFT_TOKEN` y `AMBIENTE`.
- `Namespaces`: columnas `namespace` y `nombres_pods`. Opcionalmente puede tener `AMBIENTE`.
- `URLs`: columnas `url` y `tipo`. Estas URLs se evaluan una sola vez como validaciones globales del informe.

Valores validos para `tipo`:

- `estado`
- `certificado`

Validar el Excel sin ejecutar OpenShift:

```powershell
python generar_desde_excel.py configuracion.xlsx --dry-run
```

Generar el informe desde el Excel:

```powershell
python generar_desde_excel.py configuracion.xlsx
```

Crear ejecutable autonomo:

```powershell
pyinstaller --onefile --name generar_desde_excel generar_desde_excel.py
```

El ejecutable queda en:

```text
dist\generar_desde_excel.exe
```

Validar el ejecutable sin ejecutar OpenShift:

```powershell
dist\generar_desde_excel.exe configuracion.xlsx --dry-run
```

Generar el informe usando el ejecutable:

```powershell
dist\generar_desde_excel.exe configuracion.xlsx
```

Para compartirlo con otra persona, envia una carpeta o `.zip` con:

```text
generar_desde_excel.exe
configuracion.xlsx
README_USO.txt
```

El `.exe` ya incluye la logica de `generar_informes.py`, por lo que no necesitas enviar ese archivo Python aparte.

El script lee el Excel, arma la configuracion temporal y ejecuta:

```powershell
python generar_informes.py --config archivo_config.json
```

El script crea un JSON temporal para ejecutar el generador y lo elimina al finalizar. No subas el Excel al repositorio porque contiene tokens.

Si `Namespaces` no tiene columna `AMBIENTE`, esos namespaces aplican para todos los ambientes definidos en `Credenciales`.

En el informe, cada ambiente se muestra como una seccion principal:

```text
1. Ambiente: dev
   1.1. Validaciones generales
   1.2. Analisis de pods con posibles problemas
   1.3. Conclusion del ambiente

2. Ambiente: qa
   2.1. Validaciones generales
   ...

Validaciones globales de URLs
   Validacion de paginas
   Certificados TLS de URLs
```

## Notas importantes

- El archivo `.env` contiene secretos y esta ignorado por Git.
- El `.env` solo debe contener credenciales de conexion a OpenShift.
- `automatizacion_pods.db` es una base local SQLite y no debe subirse.
- Las carpetas `informe_pods_*` contienen Word, capturas y salidas generadas; tampoco deben subirse.
- `Invoke-WebRequest` se ejecuta con `-UseBasicParsing` y timeout para evitar bloqueos por confirmaciones interactivas.
- Solo se ejecutan `oc describe pod` y `oc logs` para pods detectados en estado `Error`.

## Comandos utiles

Validar sintaxis Python:

```powershell
python -m py_compile generar_informes.py generar_desde_excel.py backend\app.py
```

Compilar frontend:

```powershell
cd frontend
npm run build
```

## Estructura

```text
.
├── backend/
│   └── app.py
├── frontend/
│   ├── src/
│   ├── package.json
│   └── vite.config.js
├── generar_informes.py
├── generar_desde_excel.py
├── requirements.txt
├── .gitignore
└── README.md
```
