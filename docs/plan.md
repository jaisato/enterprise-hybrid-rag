# Plan de implementación

Cada fase tiene entregas independientes. Desde la fase 5, cada funcionalidad tiene su propia rama y PR, y las PR dependientes se encadenan para revisar únicamente su incremento. Las fases dependientes comienzan después de integrar la anterior. Las pruebas acompañan cada entrega. Las PR se revisan antes de fusionarlas.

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

Entrega integrada mediante [#10](https://github.com/jaisato/enterprise-hybrid-rag/pull/10) → [#11](https://github.com/jaisato/enterprise-hybrid-rag/pull/11) → [#12](https://github.com/jaisato/enterprise-hybrid-rag/pull/12) → [#13](https://github.com/jaisato/enterprise-hybrid-rag/pull/13). Validación del conjunto: 336 pruebas, 98,77 % de cobertura y smoke Docker con modelos locales reales; el proveedor de generación se simula en las pruebas.

- [x] 5a — `phase/05a-reranking`: cross-encoder multilingüe local sobre candidatos autorizados; límites, modelo fijado y referencias conservadas. [Contrato y validación](reranking.md).
- [x] 5b — `phase/05b-llm-adapter`: adaptador LLM configurable, secretos, límites, cancelación y errores sanitizados. [Configuración y contrato](generation-provider.md).
- [x] 5c — `phase/05c-grounded-answers`: respuestas con citas verificadas contra fragmentos autorizados y abstención sin evidencia; documentos tratados como datos no confiables. [Contrato y límites de verificación](answers.md).
- [x] 5d — `phase/05d-answer-streaming`: SSE, eventos de progreso y respuesta verificada, desconexiones y limpieza de recursos. [Contrato SSE](answer-streaming.md).

## Fase 6 — Demo (`phase/06-demo-interface`)

- [x] 6a — `phase/06a-workspace`: React/TypeScript, sesión en memoria, espacios autorizados y biblioteca; distribución Docker y pruebas de navegador.
- [x] 6b — `phase/06b-document-workflows`: subida, versiones, estados de ingesta y procedencia OCR.
- [x] 6c — `phase/06c-cited-chat`: chat SSE, fuentes, cancelación y recorridos Playwright con identidades controladas contra la API real.

## Fase 7 — Auditoría (`phase/07-audit-observability`)

- [x] 7a — `phase/07a-observability`: trazas correlacionadas, tiempos, consumo y versiones; redacción de secretos.
- [x] 7b — `phase/07b-audit-integrity`: registro protegido, detección de alteraciones, verificación y exportación de anclajes.
- [x] 7c — `phase/07c-usage-controls`: límites compartidos por empresa y consulta administrativa de métricas/auditoría.

## Fase 8 — Evaluación (`phase/08-quality-benchmarks`)

- [x] 8a — `phase/08a-retrieval-benchmarks`: dataset congelado por temas, métricas de recuperación e informe con modelos locales reales.
- [x] 8b — `phase/08b-generation-evaluation`: generación real, Ragas, citas, abstención y consumo, con procedencia de modelos.
- [x] 8c — `phase/08c-system-benchmarks`: carga HTTP/PostgreSQL, p50/p95, errores y coste explícito; ejecución reproducible.

## Fase 9 — Producción (`phase/09-production`)

- [x] 9a — `phase/09a-production-deployment`: imágenes GHCR por digest, Compose/Coolify, HTTPS y configuración privada.
- [ ] 9b — `phase/09b-backup-recovery`: copias cifradas, anclajes y restauración comprobada.
- [ ] 9c — `phase/09c-release-rollback`: compatibilidad de esquema, actualización y rollback ensayado.
- [ ] Puesta en servicio remota: VPS/Coolify, dominio, presupuesto y custodia externa aún por concretar.

## Fase 10 — Portfolio (`phase/10-portfolio-release`)

- [ ] Publicar documentación, decisiones, demo guiada e informe de evaluación reproducible.
- [ ] Validar onboarding independiente y preparar release.

## Próximo paso

Las fases 1 a 7 están implementadas, incluido OCR, interfaz de documentos y consultas con fuentes, auditoría verificable y límites compartidos. La fase 6 se integró mediante #14 → #15 → #16. La fase 7 se entrega mediante #17 → #18 → #19, con revisión y CI antes de fusionar.

Sigue la fase 8: dataset reservado, comparación de recuperación, calidad/citas/abstención, carga, latencias y coste. Es necesario configurar un proveedor/modelo real para evaluar generación; las pruebas automatizadas utilizan dobles deterministas. Producción y release corresponden a las fases 9 y 10, incluyendo custodia externa periódica de anclajes de auditoría.
