# Arquitectura y decisiones iniciales

## Alcance actual

API FastAPI con factoría de aplicación y pool SQLAlchemy asíncrono. El pool se crea y cierra durante el lifespan, evitando conexiones globales abiertas durante imports. Liveness no consulta PostgreSQL; readiness valida el rol limitado, el acceso al esquema y la revisión de Alembic esperada dentro de un plazo acotado. Los errores de conectividad producen `503` sin publicar credenciales ni mensajes internos.

PostgreSQL 17 con pgvector es la única dependencia operativa de la fase 1. No se añaden Redis, colas, proveedores de IA o interfaces vacías antes de necesitarlos. La base de tests utiliza su propio proyecto Compose y almacenamiento efímero.

## Identidad y permisos implementados en la fase 2

La API usa una cuenta PostgreSQL limitada y credenciales Bearer opacas, con digest, caducidad y revocación en un esquema privado. Cada petición valida la credencial y limita su contexto a una transacción. PostgreSQL vuelve a validar ese digest en las políticas RLS forzadas de documentos, sin confiar en roles o identificadores elegidos por el cliente. Las membresías se resuelven por empresa con niveles `viewer`, `editor` y `admin`.

El provisionamiento de roles, Alembic y la administración de identidades tienen credenciales separadas y no se ejecutan desde la API. Los eventos de acceso usan un esquema privado y un escritor con actor derivado de la credencial; la cuenta de aplicación no puede leerlos ni modificarlos. Los detalles y límites están en [Identidad y permisos](access-control.md).

## Ingesta y búsqueda implementadas

La fase 3 añade un worker independiente, versiones inmutables de originales y fragmentos con procedencia. Originales de hasta 10 MiB y cola se almacenan en PostgreSQL para que la aceptación de una subida sea una única transacción durable. Las reclamaciones usan `FOR UPDATE SKIP LOCKED`, leases de 120 segundos y un token por intento. El worker publica todos los fragmentos y la versión activa en una sola transacción. Un intento atrasado no puede sobrescribir otro ni sustituir una versión más reciente. Los detalles y límites de extracción están en [ingesta documental](document-ingestion.md).

```mermaid
flowchart LR
    U[Usuario autenticado] --> A[Autorización]
    A --> V[Recuperación vectorial autorizada]
    A --> B[BM25 autorizado]
    V --> F[RRF]
    B --> F
    F --> R[Cross-encoder]
    R --> G[Generación con citas]
    G --> S[SSE]
```

La ingesta PDF/DOCX conserva texto, tablas compatibles y referencias de página o bloque; los encabezados DOCX proporcionan secciones. El OCR local español/inglés procesa páginas escaneadas e imágenes DOCX dentro de los límites del parser.

La fase 4 utiliza E5 multilingüe pequeño cuantizado, mediante un adaptador local ONNX fijado por revisión y checksum. pgvector calcula distancias coseno exactas. BM25 calcula frecuencias e IDF exclusivamente sobre los fragmentos activos que el usuario puede leer; RRF combina ambos rankings. Una CTE materializada bajo RLS delimita ese corpus antes de acceder a las características. No se instala `pg_search`: la implementación explícita permite mantener también las estadísticas de BM25 dentro del ámbito autorizado, sin incorporar otra extensión. [Contrato, decisiones y licencias](hybrid-retrieval.md).

El indexador usa el rol de contenido `rag_worker`; las características ausentes forman su backlog durable. Calcula fuera de la transacción y publica por clave `(chunk_id, model_id)`, comprobando el hash del texto. La API devuelve `503` si falta indexar algún fragmento activo visible y limita cada ámbito de búsqueda a 10.000 fragmentos. La fase 5 completa ese flujo con cross-encoder local, generación con validación de citas y SSE con cancelación. La interfaz de fase 6 se sirve desde el mismo origen que la API y conserva la credencial solo en memoria.

## Límites de la propuesta

- La demo de roles usará identidades de prueba y documentos sintéticos. Los roles no se confiarán al cliente.
- La auditoría empezará con eventos estructurados y evolucionará a registros protegidos y detección de alteraciones con anclaje externo. No se presentará como certificación normativa.
- Los porcentajes del PDF son objetivos por evaluar, no resultados del proyecto. Se publicarán datos reproducibles, incluyendo regresiones y coste.
- Producción propone Hetzner y Coolify. VPS, dominio, presupuesto y proveedor de modelos siguen pendientes; no se han contratado recursos.

## Referencias

- [FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/)
- [uv y Docker](https://docs.astral.sh/uv/guides/integration/docker/)
- [pgvector](https://github.com/pgvector/pgvector)
- [Ragas Faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/)
- [GitHub Actions y Coolify](https://coolify.io/docs/applications/sources/github/actions)
