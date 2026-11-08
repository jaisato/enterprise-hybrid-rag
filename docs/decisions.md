# Decisiones de arquitectura

Registro de las decisiones vigentes tras las fases 1–9, fechado el 8 de noviembre de
2026. Las referencias enlazan la implementación y sus contratos; los cambios futuros
deben registrar qué decisión sustituyen y la evidencia que los justifica.

## ADR-001 — PostgreSQL como unidad transaccional de contenido y trabajos

**Aceptada.** Originales de hasta 10 MiB, versiones, cola y fragmentos viven en la misma
base. La aceptación y publicación son atómicas; leases con token impiden que intentos
caducados publiquen. Evita coordinar un almacén de objetos y una cola adicional en esta
escala. A cambio, originales y versiones hacen crecer la base y sus backups. Migrar a
objetos externos exigiría revisar consistencia, retención y recuperación conjunta.
[Ingesta](document-ingestion.md), `ingestion.py`, `worker.py`.

## ADR-002 — Permisos antes de recuperar y puntuar

**Aceptada.** El token identifica una transacción; PostgreSQL vuelve a validar identidad
y membresía bajo RLS forzado. BM25 calcula IDF solo con contenido activo visible y la
búsqueda vectorial es exacta. Filtrar únicamente el resultado final expondría señales
estadísticas o reduciría resultados útiles. El coste es un límite de 10.000 fragmentos
visibles y menos opciones de indexación masiva. [Recuperación](hybrid-retrieval.md).

## ADR-003 — Modelos locales fijados; proveedor generativo explícito

**Aceptada.** E5 y cross-encoder ONNX y OCR español/inglés se descargan con revisiones y
checksums durante preparación/construcción. El runtime no descarga modelos. El LLM
permanece desactivado hasta configurar un endpoint y modelo. Esto separa pruebas
reproducibles de costes y disponibilidad del proveedor. La imagen pesa más y el
reranker de un proceso necesita mejorar admisión/capacidad antes de servir concurrencia.
[Modelos](reranking.md), [proveedor](generation-provider.md).

## ADR-004 — Publicar solo una respuesta estructurada con citas comprobadas

**Aceptada con límite de calidad abierto.** El LLM recibe evidencia delimitada como
datos, produce claims y citas estructuradas y el servidor valida IDs y citas literales
antes de emitir el resultado SSE. Se admite abstención y se descartan borradores
inválidos. El usuario espera más hasta ver la respuesta, pero no recibe tokens sin
validar. La coincidencia literal no prueba apoyo semántico: la evaluación muestra
errores y exige revisión de calidad independiente. [Contrato](answers.md).

## ADR-005 — Anclajes y manifiesto de backup fuera de la copia

**Aceptada.** Una cadena local no detecta la reescritura completa por un administrador.
La verificación usa un checkpoint independiente. Ese checkpoint cubre auditoría, no
el resto del SQL; por ello la restauración también exige una copia confiable del
manifiesto que vincula el ciphertext completo. Cifrar para una clave pública no prueba
quién creó el dump. La custodia externa, sus permisos y frecuencia son responsabilidad
operativa y siguen pendientes. [Auditoría](audit-integrity.md), [recuperación](../deploy/recovery.md).

## ADR-006 — Imágenes por digest y rollback de aplicación con esquema compatible

**Aceptada.** La publicación requiere CI del commit exacto y produce una referencia
GHCR inmutable. El rollout valida configuración, esquema y copia, luego comprueba
salud y smoke; ante fallos vuelve a la imagen anterior. No restaura una base antigua
ni baja migraciones, pues perdería escrituras recientes. La herramienta admite solo
el mismo esquema; un cambio de esquema necesita un plan expand/contract revisado.
No es un despliegue sin interrupción ni tolera automáticamente muerte del host/SIGKILL.
[Releases](../deploy/releases.md).

## ADR-007 — Medición congelada y publicación de regresiones

**Aceptada.** Datos, temas reservados y parámetros se fijan antes de medir. Se publican
filas, errores, abstenciones, denominadores, latencias de éxitos y consumo. No se ajusta
v1 tras observar holdout. Un corpus sintético pequeño y un juez local de la misma
familia que el generador no justifican afirmaciones generales. La siguiente iteración
requiere calibración en desarrollo y un nuevo conjunto reservado independiente.
[Informe](evaluation-report.md).
