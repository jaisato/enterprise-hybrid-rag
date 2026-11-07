# Plan de implementación

Cada fase tiene entregas independientes. Desde la fase 5, cada funcionalidad tiene su propia rama y PR, y las PR dependientes se encadenan para revisar únicamente su incremento. Las fases dependientes comienzan después de integrar la anterior. Las pruebas acompañan cada entrega. No se fusionan PR automáticamente.

## Fase 1 — Base reproducible (`phase/01-foundation`)

- [x] Crear repositorio local y remoto con una base mínima en `main`.
- [x] Crear guía de contribución, configuración, factoría FastAPI y pool PostgreSQL.
- [x] Preparar Docker nativo WSL2, Compose y base de pruebas aislada.
- [x] Añadir tests de salud, fallos, configuración e integración con pgvector.
- [x] Verificar formato, tipos, cobertura >=90 %, imagen y arranque desde un clon limpio.
- [x] Publicar [PR #1](https://github.com/jaisato/enterprise-hybrid-rag/pull/1) independiente y comprobar GitHub Actions.

## Fase 2 — Identidad y permisos (`phase/02-access-control`)

- [x] Definir esquema, migraciones, usuarios de base separados, autenticación, RBAC y RLS.
- [x] Verificar denegaciones, acceso directo, aislamiento y esquema de eventos de auditoría.

## Fase 3 — Ingesta documental (`phase/03-document-ingestion`)

- [x] Ingesta PDF/DOCX, tablas, referencias, metadatos y permisos; worker con trabajos idempotentes.
- [x] Probar fallos, reintentos, versionado y consistencia de fragmentos.
- [x] Ampliación solicitada: OCR local español/inglés en PDF escaneado e imágenes DOCX, con procedencia y límites de recursos.

## Fase 4 — Búsqueda híbrida (`phase/04-hybrid-retrieval`)

- [x] Embeddings, búsqueda densa, BM25 real y RRF; comprobar aislamiento antes del ranking final.
- [x] Medir baseline vectorial y recuperación híbrida; validar extensiones y licencias.

## Fase 5 — Generación, por funcionalidades

- [x] 5a — `phase/05a-reranking`: cross-encoder multilingüe local sobre candidatos autorizados; límites, modelo fijado y referencias conservadas. [Contrato y validación](reranking.md).
- [x] 5b — `phase/05b-llm-adapter`: adaptador LLM configurable, secretos, límites, cancelación y errores sanitizados. [Configuración y contrato](generation-provider.md).
- [x] 5c — `phase/05c-grounded-answers`: respuestas con citas verificadas contra fragmentos autorizados y abstención sin evidencia; documentos tratados como datos no confiables. [Contrato y límites de verificación](answers.md).
- [x] 5d — `phase/05d-answer-streaming`: SSE, eventos de progreso y respuesta verificada, desconexiones y limpieza de recursos. [Contrato SSE](answer-streaming.md).

## Fase 6 — Demo (`phase/06-demo-interface`)

- [ ] React/TypeScript: chat, fuentes, gestión documental y estados de ingesta.
- [ ] Identidades de demo controladas y recorridos Playwright con distintos permisos.

## Fase 7 — Auditoría (`phase/07-audit-observability`)

- [ ] Trazas, consumo, límites, versiones, métricas y eventos protegidos con detección de alteraciones.
- [ ] Verificar redacción de secretos, acceso a logs y correlación de eventos.

## Fase 8 — Evaluación (`phase/08-quality-benchmarks`)

- [ ] Dataset versionado con conjunto reservado; evaluar baseline, híbrido e híbrido con reranking.
- [ ] Publicar Ragas, recuperación, citas, abstención, carga, p50/p95 y coste por consulta.

## Fase 9 — Producción (`phase/09-production`)

- [ ] Concretar VPS, dominio y presupuesto; infraestructura reproducible y HTTPS.
- [ ] GHCR, Coolify, migraciones compatibles, smoke tests, backups, restauración y rollback probado.

## Fase 10 — Portfolio (`phase/10-portfolio-release`)

- [ ] Publicar documentación, decisiones, demo guiada e informe de evaluación reproducible.
- [ ] Validar onboarding independiente y preparar release.

## Próximo paso

Las fases 1 a 4 están fusionadas, incluidas las PR #8 y #9. La fase 5 está implementada en cuatro PR encadenadas por funcionalidades, pendientes de integración. La generación admite un proveedor configurable; su calidad con un LLM real queda pendiente de configurarlo y evaluarlo. El despliegue público corresponde a la fase 9.
