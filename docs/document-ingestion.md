# Ingesta documental

La API acepta PDF con texto y DOCX, almacena el original y encola una versión. Un worker independiente extrae el contenido, conserva referencias al origen y publica fragmentos consultables con los permisos del documento. No requiere claves de modelos ni servicios adicionales a PostgreSQL.

## Uso

Arranca con `make bootstrap`, `make dev` y `make smoke`. Crea identidades de ejemplo con `uv run --locked rag-admin demo --output demo.token.json`; protege ese archivo y no lo incluyas en Git. En desarrollo, `/docs` permite autorizarse con un token y probar los formularios. Para usar curl, carga `TOKEN` y `TENANT_ID` de tu identidad `editor` o `admin`:

```bash
curl --fail-with-body http://localhost:8000/v1/tenants/$TENANT_ID/documents \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(python3 -c 'import uuid; print(uuid.uuid4())')" \
  -F 'title=Manual interno' \
  -F 'required_role=viewer' \
  -F 'file=@manual.pdf;type=application/pdf'
```

La respuesta `202` contiene `document_id`, `id` de versión, número de versión y estado `pending`. Consulta `/v1/tenants/{tenant}/documents/{document}/versions/{version}` hasta que sea `ready` o `failed`, y después `/v1/tenants/{tenant}/documents/{document}/chunks`.

| Operación | Método y ruta relativa a `/v1/tenants/{tenant}/documents` |
| --- | --- |
| Nuevo documento | `POST /` con `file`, `title`, `required_role` y cabecera `Idempotency-Key` |
| Nueva versión | `POST /{document}/versions` con `file` y `Idempotency-Key` |
| Historial | `GET /{document}/versions?limit=50&offset=0` |
| Estado y metadatos | `GET /{document}/versions/{version}` |
| Fragmentos publicados actuales | `GET /{document}/chunks?limit=50&offset=0` |
| Fragmentos de una versión anterior | `GET /{document}/chunks?version=1` |

La ruta de creación no lleva barra final en el contrato OpenAPI. Los listados permiten `limit` entre 1 y 100 y `offset` entre 0 y 10000. Para DOCX, usa `application/vnd.openxmlformats-officedocument.wordprocessingml.document`. También se admite `application/octet-stream` si extensión y firma coinciden.

Conserva la misma clave UUID al reintentar **la misma petición**. La clave está acotada a empresa y actor. Repetirla devuelve la misma versión; cambiar bytes, título, permisos, nombre o documento de destino produce `409`. Claves distintas crean versiones distintas incluso con bytes iguales: no hay deduplicación global entre empresas. Las subidas simultáneas al mismo documento asignan números consecutivos bajo bloqueo del documento.

## Versiones y publicación

Estados: `pending → processing → ready`; un error permanente termina en `failed`. Una versión en curso o fallida no elimina la última versión publicada. El campo `active_version` del documento apunta a la versión publicada más alta, independientemente del orden de finalización de los trabajos. Los originales y versiones anteriores se conservan; no se implementa todavía una política automática de retención.

Cada versión guarda nombre, formato, bytes originales, SHA-256, actor, fecha, intentos, código de error, versión del parser y cantidad de fragmentos. Los originales se almacenan como `bytea` limitado a 10 MiB en PostgreSQL: aceptación, versión y cola son atómicas, sin archivos huérfanos ni rutas elegidas por el cliente. Esta decisión simplifica la fase local; deberá revisarse junto al volumen real de documentos, copias de seguridad y almacenamiento de producción.

Los fragmentos contienen texto, orden estable, tipo `text`/`table`, SHA-256 y `locator`:

- PDF: página desde 1; tablas detectadas con índice, fila y coordenadas `bbox`.
- DOCX: número de párrafo o tabla/fila y último encabezado reconocido como sección. DOCX no tiene páginas estables sin un motor de maquetación.
- `start`/`end`: offsets de caracteres dentro del bloque normalizado, no dentro del archivo binario. Fragmentos de hasta 1200 caracteres con solapamiento de 150 dentro del mismo bloque.

Las filas de tabla se serializan como arrays JSON `header`/`cells`, conservando columnas, celdas vacías y delimitadores. Las filas largas pueden ocupar varios fragmentos: sus offsets permiten reconstruir el bloque y el JSON completo. En PDF el texto dentro de tablas detectadas se excluye del cuerpo para evitar duplicarlo. Las referencias escritas en el documento se mantienen como texto; no se visitan sus URLs ni se resuelven citas externas.

## Worker y recuperación

Compose inicia `rag-worker`; en el host puede ejecutarse `make worker` o `uv run --locked rag-worker --once`. Usa exclusivamente `WORKER_DATABASE_URL`, nunca el DSN de la API o migraciones.

- Reclama filas con `FOR UPDATE SKIP LOCKED`, lo que permite varios procesos worker. Cada reclamo incrementa intentos y genera un token de lease distinto.
- El lease dura 120 segundos. Si el proceso cae, otro worker recupera el trabajo al caducar. Máximo 3 intentos, incluyendo caídas.
- Los errores `parser_timeout` y `parser_failed` se reintentan tras 2 y 4 segundos. Documentos inválidos, cifrados, sin texto o fuera de límites fallan sin reintentos inútiles. Tras agotar intentos queda `failed`; puede enviarse una nueva versión con otra clave.
- Los fragmentos, estado `ready` y puntero activo se actualizan en una transacción. Un lease caducado o sustituido no puede publicar ni marcar fallido el trabajo de otro proceso.
- El parser corre en un subproceso sin credenciales en su entorno, con 512 MiB de espacio de direcciones, 30 segundos de CPU y 40 segundos de tiempo real por defecto. `WORKER_PARSE_TIMEOUT_SECONDS` admite hasta 60 segundos, siempre por debajo del lease. El proceso se mata y espera al alcanzar el plazo o cancelar la tarea.
- `WORKER_POLL_SECONDS` controla la espera sin trabajo, por defecto 2 segundos. Los fallos transitorios de base se registran sin detalles sensibles y el worker sigue sondeando; los trabajos reclamados conservan su lease hasta recuperación.
- `rag-worker --healthcheck` verifica una marca local actualizada tras cada sondeo o intento completado. Si no hay progreso durante 120 segundos, falla. Los errores de base no renuevan la marca; Compose usa esta comprobación para esperar el arranque también en versiones que exigen healthchecks explícitos.

Los límites del subproceso y contenedor reducen consumo; no constituyen una sandbox que impida syscalls o conexiones de red. Los parsers usados no descargan referencias externas. No se ejecutan macros ni instrucciones contenidas en documentos. El OCR se ejecuta localmente dentro del mismo subproceso limitado.

## Permisos y auditoría

Para subir hace falta `editor` o `admin` y acceso al nivel requerido por el documento. Solo `admin` puede crear un documento reservado a `admin`. Las nuevas versiones heredan los permisos del documento; el cliente no puede cambiarlos al versionar.

Documentos, versiones/originales y fragmentos tienen RLS forzada. El rol `rag_app` no puede modificar estado, intentos, leases, versión activa ni resultados del parser. Las consultas SQL directas sin filtro de empresa siguen sujetas a permisos. Una versión o documento oculto devuelve el mismo `404` que uno inexistente; un documento sin versión publicada devuelve `409` al pedir fragmentos.

`rag_worker` es un rol de confianza con acceso al contenido de todas las empresas para procesarlo. Tiene políticas explícitas para esas tablas, pero no `BYPASSRLS`, acceso a identidades/tokens/auditoría, capacidad DDL, cambios de tenant/permisos o capacidad de asumir `rag_app`/`rag_migrator`. API y worker rechazan DSN de otros roles. No se presenta el worker como una frontera de aislamiento entre empresas: esa frontera protege a los consumidores de la API.

Se registran las subidas y lecturas autorizadas y las denegaciones de acceso mediante el escritor de auditoría existente. Los eventos no incluyen contenido, bytes, tokens ni mensajes de parser. El estado durable del trabajo conserva intentos y códigos; la auditoría ampliada de ejecución corresponde a la fase 7.

## Formatos y límites

- Máximo 10 MiB por original; cuerpo HTTP limitado a 10 MiB más 64 KiB para multipart, también sin `Content-Length`.
- PDF: máximo 200 páginas. Se extrae texto digital y tablas con líneas detectables por `pdfplumber`. Las páginas con imágenes y menos de 40 caracteres de texto nativo pasan por OCR local en español e inglés; su texto se incorpora una sola vez. Una página vacía no dispara OCR. Columnas complejas, tablas sin líneas, fuentes inusuales y orden de lectura pueden requerir ajustes futuros.
- DOCX: párrafos, encabezados y tablas del cuerpo en orden, más OCR de imágenes incrustadas en párrafos del cuerpo. No se extraen encabezados/pies de página, comentarios, notas al pie, cuadros de texto ni contenido de revisiones. Las tablas anidadas se rechazan explícitamente para no perderlas silenciosamente.
- ZIP DOCX: hasta 2000 entradas y 50 MiB descomprimidos declarados; límite de compresión 200:1 por entrada. Se rechazan entradas duplicadas, rutas inseguras, XML con declaraciones DTD/ENTITY y macros.
- Máximo 1 millón de caracteres normalizados y 2000 fragmentos por versión. Los documentos cifrados se rechazan; no hay API de contraseñas.

PDF/DOCX malformados pueden superar la validación superficial de subida y quedar en `failed` tras la validación del worker. Los códigos públicos son `invalid_document`, `encrypted_document`, `no_extractable_text`, `document_limit`, `parser_timeout`, `parser_failed` o `lease_expired`.

## OCR local

El parser actual `pdfplumber-docx-ocr-v3` usa PDFium para rasterizar hasta 200 DPI y Tesseract mediante `tesserocr`, con `tessdata_fast` 4.1.0 en `spa+eng`. Los modelos y su licencia se descargan explícitamente con `rag-assets` durante bootstrap/build y se verifican por SHA-256. `RAG_MODEL_DIR` permite elegir su directorio; no hay descargas ni envío de documentos durante la extracción. Las wheels bloqueadas incluyen la biblioteca nativa, por lo que no se necesita instalar Tesseract globalmente con sudo.

Se admiten hasta 20 páginas/imágenes OCR por documento y 12 millones de píxeles por imagen, además del límite total de tiempo, CPU, memoria y caracteres del parser. Si faltan modelos, el trabajo falla con un código sanitizado. El locator incluye `method=ocr`, confianza media de Tesseract, página o párrafo/imagen y coordenadas de página PDF. Los locators previos siguen siendo válidos como `method=native`.

En DOCX, OCR admite imágenes PNG, JPEG, TIFF, BMP, GIF y WebP decodificables localmente. Se omiten ilustraciones vectoriales como EMF/WMF/SVG y las imágenes que no puedan decodificarse, conservando párrafos y tablas nativos. No se invocan programas externos para convertirlas ni se inventa contenido OCR. Si el documento solo contiene imágenes no compatibles, queda en `no_extractable_text`. Los límites de píxeles y los fallos del motor OCR siguen produciendo error; no se ocultan como imágenes opcionales.

OCR reconoce texto, no reconstruye automáticamente celdas de tablas escaneadas. Manuscritos, inclinaciones, baja resolución o imágenes combinadas con abundante texto nativo pueden requerir preprocesamiento o revisión. La confianza es un indicador del motor, no una garantía de exactitud. Las versiones previamente fallidas deben subirse de nuevo con otra clave para aplicar el nuevo parser.

## Migración

`0002_document_ingestion` añade las tablas y `active_version` sin borrar documentos de la fase 2. Bootstrap añade únicamente las credenciales nuevas del worker. El downgrade a `0001_access_control` **borra originales, versiones, cola y fragmentos** y elimina el puntero activo; conserva documentos y eventos de auditoría. No lo uses como rollback de datos: prepara una copia restaurable antes de cualquier downgrade. La prueba de downgrade se ejecuta únicamente en la base efímera de tests.

## Referencias

- [pdfplumber: extracción de texto y tablas, licencia MIT](https://github.com/jsvine/pdfplumber).
- [python-docx: iteración de párrafos y tablas en orden](https://python-docx.readthedocs.io/en/latest/api/document.html).
- [PostgreSQL: bloqueo de filas y SKIP LOCKED](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE).
