# Demo guiada reproducible

Usa únicamente identidades y documentos sintéticos. Duración orientativa: 10–15 minutos
después de instalar y construir. Ejecutar en desarrollo, nunca sembrar esta demo en
una base con datos reales.

## Preparación

Desde un clon con `make bootstrap`, `make dev` y `make smoke` completados:

```bash
uv run --locked rag-admin demo --output demo.token.json
uv run --locked python scripts/demo-documents.py data/portfolio-demo
```

Ambos comandos rechazan destinos existentes. Si ya creaste el token en el arranque,
reutiliza ese archivo mientras sea válido (una hora por defecto). No lo publiques:
contiene credenciales. El generador crea dos DOCX de vacaciones (20 y 25 días), uno
reservado con un código ficticio y un PDF compuesto solo por una imagen para OCR.
Los documentos son originales sintéticos, no normas de una empresa real.

## Recorrido y resultados esperados

1. Abre `http://localhost:8000/app/`. Entra con `accounts.viewer.access_token` del
   archivo privado. Solo ves documentos de acceso lector; no hay botón de subida.
2. Sal y entra como `editor`. Sube `vacaciones-v1.docx` con título «Vacaciones demo»
   y acceso `viewer`. Espera «Procesado» y abre «Ver texto v1»: debe indicar 20 días.
3. En el mismo documento añade `vacaciones-v2.docx`. Espera «Versión activa: v2»;
   el texto nuevo indica 25 días y v1 sigue consultable. La indexación puede tardar
   después de la extracción; un 503 de preparación se resuelve al terminar el índice.
4. Sube `inventario-escaneado.pdf`. En el texto extraído comprueba la referencia a
   página y la procedencia OCR, además de «El inventario se revisa cada lunes».
5. Entra como `admin`, sube `reservado.docx` con acceso `admin` y abre «Actividad»
   para revisar eventos, tiempos y consumo. Vuelve a `viewer`: el reservado no aparece.
6. Entra como `outsider`: pertenece a otra empresa y no ve los documentos anteriores.
   Los recorridos automatizados prueban además que forzar el UUID ajeno devuelve 403.
7. En «Consultas» pregunta «¿Cuántos días de vacaciones hay?». Sin LLM configurado,
   el sistema se abstiene; eso no es una demostración de calidad generativa. Para una
   respuesta real configura explícitamente el [proveedor](generation-provider.md),
   recrea la API y compara cada afirmación con su cita y la versión v2. Pregunta también
   por un dato ausente y por el código reservado como lector. No aceptar información
   inventada o sin autorización aunque exista una cita literal.

Al salir, la UI borra la credencial y las consultas en memoria; recargar también cierra
sesión. La salida del navegador no revoca un token. Para invalidarlo usa `rag-admin revoke`
con el UUID del token; consulta [administración](access-control.md).

## Capturas y prueba automatizada

![Versiones de un DOCX publicadas mediante la interfaz](screenshots/document-versions.png)

![Actividad administrativa sobre datos sintéticos](screenshots/admin-activity.png)

Capturas producidas por Playwright contra API/PostgreSQL y worker reales. Muestran
contenido sintético del fixture, distinto del generador manual anterior. Embeddings,
reranker y LLM son dobles deterministas en estos recorridos: las capturas no acreditan
la calidad del modelo. No se captura el formulario de credenciales ni se guardan trazas.
Para regenerarlas después de instalar Chromium:

```bash
EHR_SCREENSHOT_DIR="$PWD/docs/screenshots" make test-browser
```

Para OCR y modelos locales reales usa `make smoke`; para generación real, las
[mediciones reproducibles](../evaluation/generation.md). `make down` conserva tus datos;
no ejecutes borrados de volúmenes compartidos para limpiar una demo.
