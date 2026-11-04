# Arquitectura y decisiones iniciales

## Alcance actual

API FastAPI con factoría de aplicación y pool SQLAlchemy asíncrono. El pool se crea y cierra durante el lifespan, evitando conexiones globales abiertas durante imports. Liveness no consulta PostgreSQL; readiness consulta `SELECT 1` con un plazo total acotado. Los errores de conectividad producen `503` sin publicar credenciales ni mensajes internos.

PostgreSQL 17 con pgvector es la única dependencia operativa de la fase 1. No se añaden Redis, colas, proveedores de IA o interfaces vacías antes de necesitarlos. La base de tests utiliza su propio proyecto Compose y almacenamiento efímero.

## Evolución prevista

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

La ingesta PDF/DOCX conservará tablas, secciones, referencias y permisos. Los modelos serán adaptadores configurables; BGE-M3 es candidato para español/inglés. BM25 será real, no un nombre alternativo para `ts_rank`; la fase 4 verificará versiones de `pg_search`, pgvector y RLS con pruebas de aislamiento.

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
