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
- OpenShift CLI (`oc`) instalado y disponible en el PATH.
- Acceso al cluster OpenShift con token valido.

## Configuracion

Crea un archivo `.env` en la raiz del proyecto. No subas este archivo al repositorio.

Ejemplo:

```env
OPENSHIFT_SERVER=https://api.cluster.example.com:6443
OPENSHIFT_TOKEN=tu_token
NAMESPACE=cp4ba-project

URLS-VERIFICAR-ESTADO=https://url-1.example.com/, https://url-2.example.com/
URLS-CERTIFICADOS=https://url-1.example.com/
```

Las URLs se separan con coma. Puedes registrar y modificar namespaces y URLs tambien desde la interfaz.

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

## Notas importantes

- El archivo `.env` contiene secretos y esta ignorado por Git.
- `automatizacion_pods.db` es una base local SQLite y no debe subirse.
- Las carpetas `informe_pods_*` contienen Word, capturas y salidas generadas; tampoco deben subirse.
- `Invoke-WebRequest` se ejecuta con `-UseBasicParsing` y timeout para evitar bloqueos por confirmaciones interactivas.
- Solo se ejecutan `oc describe pod` y `oc logs` para pods detectados en estado `Error`.

## Comandos utiles

Validar sintaxis Python:

```powershell
python -m py_compile generar_informes.py backend\app.py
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
├── requirements.txt
├── .gitignore
└── README.md
```
