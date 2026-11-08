# Arquitectura implementada

El navegador y la API comparten origen. FastAPI abre el pool SQLAlchemy durante el
lifespan y usa exclusivamente el rol limitado `rag_app`. PostgreSQL contiene identidad,
permisos, documentos, originales, versiones, trabajos, características de búsqueda,
consumo y auditoría. Worker e indexador son procesos separados con `rag_worker`.

```mermaid
flowchart LR
    Browser[React: sesión en memoria] --> TLS[Proxy HTTPS: Coolify o Caddy]
    TLS --> API[FastAPI: identidad y límites]
    API --> DB[(PostgreSQL + pgvector + RLS)]
    Worker[Worker: PDF / DOCX / OCR] --> DB
    Indexer[Indexador: E5 ONNX] --> DB
    API --> Rank[Cross-encoder local]
    API --> LLM[Servidor LLM configurable]
    Admin[Administración / migraciones] --> DB
    DB --> Backup[pg_dump cifrado con age]
    Backup --> Custody[Custodia independiente pendiente]
```

El diagrama representa los componentes disponibles, incluida la ruta de producción
preparada. El proxy se ha probado con TLS local; todavía no hay instancia remota.

## Identidad y ámbito de datos

Los Bearer opacos se guardan como digest, con caducidad y revocación. Cada transacción
recibe el digest, no un rol elegido por el cliente. Funciones SQL con privilegios
acotados vuelven a resolver membresías; RLS forzado filtra documentos, versiones y
fragmentos. Una misma identidad puede tener roles distintos por empresa. Oculto e
inexistente producen el mismo 404. El navegador no es una autoridad de permisos.

El provisionamiento, la administración y Alembic usan credenciales distintas. Readiness
valida el rol de aplicación y el contrato de esquema; liveness solo comprueba el proceso.
La cuenta del servicio no puede escribir directamente en identidad o auditoría privada.
Los administradores de la base/host siguen siendo autoridades privilegiadas.
[Detalle de acceso](access-control.md).

## Ingesta y publicación

Una subida aceptada guarda original (máximo 10 MiB), versión y trabajo en una transacción.
Los workers reclaman con `SKIP LOCKED`, lease y token de intento; extraen fuera de la
transacción y publican fragmentos y versión activa de forma atómica. Un intento atrasado
no sustituye una publicación posterior. Los PDF escaneados e imágenes DOCX usan OCR
local español/inglés, con límites de páginas, píxeles y tiempo.

El indexador detecta características ausentes, calcula E5 fuera de la transacción y
publica por `(chunk_id, model_id)` comprobando el hash del texto. Una versión extraída
puede seguir pendiente de indexar: la API devuelve 503 si faltan características activas
visibles. Originales, fragmentos y versiones anteriores se conservan en PostgreSQL.
[Ingesta](document-ingestion.md), [OCR](validation-ocr.md).

## Consulta, generación y respuesta

```mermaid
flowchart TD
    Q[Pregunta autenticada] --> S[Transacción: identidad, empresa y cuota]
    S --> C[Corpus activo autorizado bajo RLS]
    C --> D[Distancia coseno exacta]
    C --> B[BM25: estadísticas del corpus visible]
    D --> F[RRF]
    B --> F
    F --> R[Reranker local y umbral]
    R --> E{Evidencia suficiente}
    E -->|No| A[Abstención]
    E -->|Sí| G[LLM: documentos como datos no confiables]
    G --> V[Validar JSON, IDs y citas literales]
    V --> O[Respuesta validada o abstención]
    A --> SSE[SSE: resultado y done]
    O --> SSE
```

La CTE materializada delimita el corpus autorizado antes del ranking y las estadísticas
BM25. El corpus visible se limita a 10.000 fragmentos; pgvector usa distancia exacta,
sin índice ANN. RRF combina rankings y el reranker puntúa solo candidatos autorizados.

El adaptador LLM tiene tiempos, tamaño, concurrencia y errores acotados. La validación
comprueba que las citas procedan de la evidencia y sean subcadenas exactas; no demuestra
implicación semántica. La evaluación real encontró afirmaciones sin apoyo suficiente.
SSE no publica tokens del borrador: la UI acepta el resultado después del evento `done`
coherente. La cancelación libera recursos. No se envía historial de conversación.
[Recuperación](hybrid-retrieval.md), [respuestas](answers.md), [SSE](answer-streaming.md).

## Auditoría y operación

La auditoría conserva identidad derivada del token, resultados, correlación, versiones,
tiempos y consumo, con campos sensibles redactados. La cadena SHA-256 detecta cambios
contra un checkpoint retenido independientemente; el administrador del host puede
reescribir una cadena si controla también todos sus anclajes. Los límites de consumo
se coordinan en PostgreSQL entre procesos. [Integridad](audit-integrity.md).

Producción separa red interna de base y red de proxy; no publica API ni PostgreSQL al
host. La imagen inmutable contiene UI y modelos locales, se ejecuta sin root y con
sistema de archivos de solo lectura. El backup cifra el dump completo y su confianza
requiere un manifiesto y checkpoint fuera del bundle. Restore exige base vacía. El
rollout compara configuración Compose, acepta solo el mismo esquema y recupera la
imagen anterior ante fallos de salud/smoke, sin bajar esquema ni reemplazar datos.
[Operación](../deploy/README.md), [decisiones](decisions.md).

## Límites demostrados

El benchmark pequeño no representa un corpus empresarial real. Las búsquedas con
reranker fallan por saturación bajo concurrencia y el perfil LLM no cumple aceptación
de calidad. No hay SSO, alta disponibilidad, custodia externa activa ni servicio remoto.
Los mecanismos implementados y sus ensayos no constituyen certificación normativa.
[Resultados y siguientes decisiones](evaluation-report.md).
