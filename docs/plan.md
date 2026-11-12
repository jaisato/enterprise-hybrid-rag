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
- [x] 9b — `phase/09b-backup-recovery`: copias cifradas, anclajes y restauración comprobada.
- [x] 9c — `phase/09c-release-rollback`: compatibilidad de esquema, actualización y rollback ensayado.
- [ ] Puesta en servicio remota: VPS/Coolify, dominio, presupuesto y custodia externa aún por concretar.

## Fase 10 — Portfolio (`phase/10-portfolio-release`)

- [x] 10a — `phase/10a-portfolio-documentation`: arquitectura, decisiones, demo guiada, capturas e informe reproducible.
- [x] 10b — `phase/10b-release-readiness`: onboarding desde clon limpio, versión candidata y publicación condicionada a CI.

## Estado y próximos pasos

Fases 1–7 integradas (OCR, búsqueda, generación, UI, auditoría y límites). Fase 8 integrada
mediante [#20](https://github.com/jaisato/enterprise-hybrid-rag/pull/20),
[#21](https://github.com/jaisato/enterprise-hybrid-rag/pull/21) y
[#22](https://github.com/jaisato/enterprise-hybrid-rag/pull/22), con mediciones reales
publicadas. Fase 9: [#23](https://github.com/jaisato/enterprise-hybrid-rag/pull/23),
[#24](https://github.com/jaisato/enterprise-hybrid-rag/pull/24) y
[#25](https://github.com/jaisato/enterprise-hybrid-rag/pull/25), con TLS, backup cifrado,
restauración y rollback ensayados. La fase 10 entrega documentación/demo y preparación de la candidata `v0.1.0-rc.1`; publicación tras CI del commit exacto.

## Corrección local posterior a rc.1

- [x] Reproducir tareas inicialmente futuras por retroceso horario y endurecer
  reclamación/agotamiento de leases; [diagnóstico y alcance](clock-ingestion.md).
- [x] Reproducir y corregir el falso readiness de PostgreSQL durante la inicialización,
  esperando su servidor TCP antes de migraciones/aprovisionado.
- [x] Reproducir los rechazos del reranker y los límites de generación del baseline.
- [x] Integrar Ollama en Docker con pesos verificados y plantilla explícita en CPU/GPU.
- [x] Ejecutar el recorrido completo en WSL 3.0.3.0/WSL2, incluyendo OCR y generación real.
- [x] Añadir cola acotada, salida extractiva, calibración de desarrollo y nuevo holdout v2.
- [x] Reproducir y corregir la incompatibilidad introducida por langchain-community 0.4.2.
- [x] Completar comparación HTTP: 37/37 búsquedas c=4 y 8/8 respuestas c=2, sin fuentes ajenas.
- Revisión y CI son requisitos de integración de esta entrega; se comprobarán antes de fusionarla.

La [validación corregida](enterprise-corrections.md) supera los objetivos locales
fijados: regresiones públicas, nuevo manual de proveedores y cargas con/sin caché.
El [baseline fallido](enterprise-validation.md) y los intentos intermedios se conservan.
Los dos avisos opcionales están corregidos en GitHub tras retirar Ragas/DiskCache y
usar un juez textual local (PR #35, 11 de noviembre).
La puesta en servicio remota requiere servidor/Coolify, dominio, presupuesto y custodia
externa de backups/anclajes. No se ha contratado ni desplegado infraestructura remota.
El [perfil de producción con modelo interno](../deploy/internal-model.md) prepara
el stack completo CPU/GPU y su ensayo explícito, separado de la puesta en servicio.
[Validación y resultados actualizados](local-validation.md); el informe anterior se
conserva como baseline histórico.

## Correcciones de aceptación empresarial, 12 de noviembre

- [x] Medir el coste nativo y evitar cálculo repetido con caché acotada de puntuaciones;
  inferencia por pares estable respecto al orden/padding de candidatos.
- [x] Corregir el contrato extractivo con selección de fuentes y JSON Schema;
  conservar orden del flujo PDF y cortar fragmentos por frases/palabras.
  Mejora acreditada con regresiones y documento nuevo, conservando los fallos previos.
- [x] Congelar documentos/preguntas independientes y repetir aceptación y carga.
- Integración: correcciones funcionales revisadas y fusionadas; informes y protocolos
  en PR #43. La publicación exige CI del commit exacto y evaluación CPU real.
