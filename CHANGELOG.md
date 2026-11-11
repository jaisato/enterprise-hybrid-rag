# Changelog

## Sin publicar — 2026-11-11

- Protocolo congelado con documentos corporativos públicos, OCR controlado y carga
  abierta sostenida; informes de calidad, integridad, recursos y rechazo bajo carga.
  La medición identifica límites pendientes; no declara aceptación empresarial.
- Perfil opcional de producción con Ollama CPU/GPU interno, pesos verificados y
  arranque condicionado al calentamiento; operaciones con selector de perfil y
  ensayo explícito de la topología completa antes de publicar una imagen.
- Primera reclamación de ingesta independiente de retrocesos del reloj e
  invalidación atómica de leases agotados; reintentos conservan su calendario.
- Readiness PostgreSQL por TCP para no adelantar servicios durante la inicialización;
  regresión con inicialización retardada en CI.

- Retirada de Ragas y DiskCache para resolver los avisos opcionales de evaluación;
  juez textual local con métricas propias, salida validada y consumo/errores registrados.

- Stack Docker completo para WSL: UI, API, PostgreSQL, OCR, búsqueda y Ollama local,
  con arranque CPU/GPU, modelo fijado por digest, configuración privada y demo.
- Plantilla de generación sin razonamiento aplicada explícitamente en ambos motores
  de Ollama; API nativa y comprobación funcional con el modelo real.
- Respuestas extractivas con referencias resueltas por el servidor y contexto completo.
- Cola de reranking acotada para tolerar peticiones concurrentes.
- Dataset v2 congelado antes de calibrar y nuevas mediciones de calidad/regresión.
- Comprobación en CI de ausencia de Ragas/DiskCache en todos los grupos del lock.
- Evaluación del stack CPU con LLM en workflow explícito y como requisito de publicación.

[Validación local, resultados y pendientes](docs/local-validation.md).
Estos cambios no modifican retrospectivamente el tag ni la imagen de rc.1.

## 0.1.0-rc.1 — 2026-11-08

Primera candidata del recorrido completo de diez fases. Versión Python `0.1.0rc1`,
interfaz y tag `0.1.0-rc.1` / `v0.1.0-rc.1`. No se declara disponibilidad de producción.

### Funcionalidad incluida

- Identidad Bearer, roles por empresa y RLS forzado, con administración separada.
- Ingesta PDF/DOCX y OCR local español/inglés, cola durable, versiones y referencias.
- E5/pgvector, BM25 con estadísticas autorizadas, RRF y reranking local.
- Adaptador LLM explícito, citas literales comprobadas, abstención y SSE cancelable.
- UI de biblioteca, subida, versiones, consultas/fuentes y actividad/consumo.
- Auditoría encadenada, checkpoints independientes y cuotas compartidas.
- Dataset congelado y evaluaciones reales de recuperación, generación y carga.
- Imágenes GHCR por digest, HTTPS, copias age, restauración y rollback compatibles.
- Arquitectura, decisiones, demo sintética, capturas y onboarding desde clon limpio.

### Evidencia de entrega

CI exige Ruff, mypy estricto, cobertura con ramas >=90 %, recorridos de navegador,
smoke con modelos reales, TLS, restauración cifrada, rollback de una candidata sin
salud y arranque independiente. Los resultados concretos y el digest de imagen de la
candidata se adjuntan a la release después de comprobar el commit de `main`.

### Límites abiertos

- El perfil local de generación no cumple aceptación: 15/32 contestables respondidas,
  faithfulness estimada 0,875/16 y accuracy operativa 0,359375/32, con fallos manuales
  semánticos/adversariales. Cita literal no significa afirmación respaldada.
- Reranker: 35/37 rechazos HTTP 503 en búsqueda con concurrencia 4 en el entorno medido.
- Datos sintéticos pequeños y juez local; no hay validación empresarial independiente.
- Sin VPS/dominio/presupuesto ni custodia externa activa de copias/anclajes.
- Dos avisos sin parche del grupo opcional de evaluación; ausentes en la imagen runtime.
  [Alcance y mitigación](deploy/dependency-review.md).

[Informe reproducible](docs/evaluation-report.md), [plan](docs/plan.md),
[procedimiento de publicación](docs/release-readiness.md).
