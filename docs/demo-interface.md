# Interfaz de demo

La interfaz React/TypeScript se publica en `/app/`, en el mismo origen que la API. Docker compila el frontend con Node fijado por digest y npm lockfile; la imagen final solo incorpora los archivos estáticos. No ejecuta Node ni inyecta credenciales de demo en JavaScript. La API aplica CSP, `nosniff`, `no-referrer` y `no-store` a los archivos de la interfaz.

En Docker: `make dev` y abrir `http://localhost:8000/app/`. Para desarrollo separado: `make ui-install`, `make run` y `make ui-dev`; Vite publica `http://localhost:5173/app/` y redirige `/v1` a la API local. Para servir una compilación desde la API del host, ejecutar `npm --prefix frontend run build` y definir `UI_DIRECTORY=frontend/dist`. La ruta vacía desactiva el montaje; Docker configura `/opt/rag-ui`.

La credencial se obtiene con los comandos administrativos de [identidad](access-control.md), por ejemplo `rag-admin demo --output demo.token.json`. Copiar únicamente el `access_token` de la identidad elegida al formulario. No hay selector público que emita tokens o cambie roles. La interfaz carga los espacios y permisos desde `/v1/me`. La credencial vive en memoria y se elimina al salir, recargar o cerrar la página; no se usa localStorage, sessionStorage, cookies ni parámetros de URL. Una respuesta 401 cierra la sesión; cambiar espacio desmonta sus datos y cancela las consultas pendientes. Cerrar la sesión del navegador no revoca el token emitido: para ello se usa `rag-admin revoke`.

La biblioteca se pagina en bloques de 50 documentos y solo contiene lo que devuelve el servidor bajo RLS. Los textos se representan mediante React, sin interpretar HTML ni cargar recursos de títulos/documentos. El rol mostrado orienta al usuario; la API y PostgreSQL siguen siendo la autoridad de acceso.

`make ui-check` comprueba TypeScript estricto, formato, compilación y recorridos Chromium. Instalar antes `cd frontend && npx playwright install chromium`; CI instala también las bibliotecas del sistema. Las pruebas de esta primera entrega simulan contratos HTTP con datos sintéticos; los recorridos contra una API y base reales se incorporan en la etapa 6c. No se guardan trazas ni capturas automáticas que puedan contener credenciales.

## Documentos y versiones

Lectores consultan versiones y texto extraído; editores y administradores pueden subir PDF/DOCX o añadir versiones. El selector de acceso solo ofrece niveles compatibles con el rol y el servidor vuelve a autorizarlos. El tamaño se comprueba antes de enviar (10 MiB), sin sustituir la validación de firma y formato del backend. Cada formulario mantiene su clave de idempotencia al reintentar una petición sin cambios; cambiar archivo, título o acceso genera una clave nueva.

El detalle muestra cola, extracción, éxito o fallo y revisa el estado cada dos segundos mientras haya trabajo pendiente, durante un máximo de dos minutos. Después se puede actualizar manualmente. «Procesado» indica extracción finalizada; la búsqueda puede seguir preparando el índice. Las versiones anteriores conservan texto y referencias, incluidas página, párrafo, tabla y OCR. Cerrar el detalle o cambiar espacio cancela sus consultas. Cerrar un envío interrumpe la espera del navegador, pero no revierte un documento ya aceptado por el servidor.
