# Fase 5a — Reranking local

La búsqueda admite `rerank: true` para ordenar de nuevo los candidatos mediante un cross-encoder multilingüe. Por defecto sigue desactivado, manteniendo el comportamiento de la fase 4.

```json
{
  "query": "¿Cuántos días de vacaciones tengo?",
  "mode": "hybrid",
  "candidate_limit": 100,
  "rerank": true,
  "rerank_candidates": 20,
  "top_k": 10
}
```

Primero se aplican RLS, empresa, documentos y versión activa; después se calcula el ranking denso/BM25/RRF. Se pasan al reranker como máximo `rerank_candidates` de esos resultados, antes de recortar al `top_k` final. En modo híbrido, con `top_k >= 3`, se conserva una plaza para el mejor candidato léxico ya puntuado si el cross-encoder lo había relegado; los demás resultados mantienen su prioridad semántica. El umbral de generación sigue aplicándose a todas las fuentes. Se exige `top_k <= rerank_candidates <= candidate_limit`, con un máximo de 100. El modelo no puede introducir documentos ni fragmentos adicionales.

`score` pasa a ser el logit del cross-encoder cuando se solicita reranking. `rerank_score` hace explícito ese valor, `retrieval_score` conserva la puntuación original y `reranker_model_id` identifica el modelo. Se conservan las posiciones densa/léxica, IDs, texto y localizadores. Los logits no son probabilidades, verificaciones de hechos ni garantías de evidencia suficiente.

El adaptador usa [mmarco-mMiniLMv2-L12-H384-v1](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1), revisión `1427fd652930e4ba29e8149678df786c240d8825`, ONNX cuantizado del repositorio del autor, con licencia Apache-2.0 según su ficha. mMARCO incluye español e inglés entre sus [14 idiomas](https://huggingface.co/datasets/unicamp-dl/mmarco). El modelo recibe pares pregunta/pasaje, sin los prefijos de E5, y devuelve un logit por par. Cada entrada se limita a 512 tokens, con truncamiento `longest_first`, y cada par se infiere por separado. Esto evita que el padding de otros pasajes altere los logits del modelo cuantizado; el perfil se identifica como `mmarco-minilmv2-q8-1427fd652930-pair-v2`. Se comprueban forma, cardinalidad y finitud de las puntuaciones.

`rag-assets` verifica/provisiona los pesos, tokenizer, configuración, ficha y licencia. Son unos 136 MB adicionales; la imagen completa incorpora unos 279 MB de artefactos de modelos. No se descargan modelos durante peticiones y la telemetría ONNX está desactivada. La validación de esta entrega se realiza en Linux x86-64/CPU.

Una caché LRU en memoria conserva hasta 2048 puntuaciones durante una hora. Las claves
son hashes SHA-256 de la consulta y del texto exacto; no almacena textos, documentos,
permisos ni respuestas. Cada petición sigue aplicando RLS y versión activa antes de
consultarla. Cambios de texto producen otra clave y los identificadores de cita siempre
proceden de la consulta SQL actual. Fallos y puntuaciones no finitas no se almacenan.
Peticiones idénticas concurrentes comparten el cálculo tras una segunda consulta a la
caché dentro del bloqueo; las ya resueltas no esperan detrás de una inferencia distinta.

Una instancia calcula un trabajo cada vez, con hasta dos pares nativos concurrentes
y un hilo ONNX por par, y admite hasta ocho trabajos
(incluido el activo). Los demás esperan con un presupuesto total de 15 segundos que
incluye cola, carga y cálculo. Se rechaza la novena petición, y una espera vencida no
inicia inferencia. Un temporizador interrumpe ONNX al agotar el presupuesto restante.
Cancelar HTTP puede dejar terminar un trabajo ya admitido; la capacidad sigue ocupada
hasta terminar o vencer. Saturación, timeout y fallos devuelven `503` y `Retry-After: 2`.
La cola evita los rechazos inmediatos anteriores con concurrencia moderada; no promete
capacidad ilimitada. [Mediciones actualizadas](local-validation.md).

## Validación

`make check`: 257 pruebas, 98,49 % de cobertura, Ruff y mypy correctos. Se prueba que el reranker recibe únicamente candidatos autorizados, actúa antes del `top_k`, conserva procedencia, respeta la ventana y falla explícitamente ante resultados inválidos. Los unitarios cubren entradas, pares, lotes, saturación, errores y terminación por tiempo.

```bash
uv run --locked python scripts/evaluate-retrieval.py --rerank
```

El script conserva el corpus de fase 4 y guarda [resultados nuevos](benchmarks/phase05a-results.json) sin sobrescribir el baseline anterior. En 16 fragmentos y 12 consultas sintéticas, Recall@1 es 1,000 para densa, 0,917 para híbrida y 1,000 para híbrida con reranking. Es una comprobación pequeña y no reservada; no demuestra mejoras generales. Los tiempos incluyen el ranking local y excluyen HTTP/PostgreSQL. La evaluación amplia sigue prevista en la fase 8.

Esta PR cubre 5a. Adaptador LLM, respuestas verificadas y SSE se entregan por separado en 5b, 5c y 5d.

## Corrección de capacidad, 12 de noviembre de 2026

El diagnóstico aislado con 2 CPU y 1536 MiB, 50 fragmentos corporativos de 57–1200
caracteres, midió 4,41 s con lotes de cuatro frente a 3,64 s por pares individuales.
Repetir la misma consulta con la caché caliente costó 0,00011 s de reranking; otra
consulta nueva, 3,44 s. Son tiempos del modelo, no latencias HTTP ni capacidad para
consultas siempre nuevas. La carga empresarial completa se repetirá tras corregir
la selección de evidencias; se conservará el resultado anterior.

`make check`: 453 pruebas correctas, dos opt-in omitidas y cobertura superior al 95 %.
Las regresiones cubren expiración, LRU, orden, contenido cambiado, errores, concurrencia,
revocación, aislamiento y citas de una versión nueva con el mismo contenido.

El valor inicial de `rerank_candidates` pasa de 50 a 20; el límite configurable
explícito de búsqueda sigue siendo 100. La búsqueda densa/BM25 mantiene 100 candidatos
por modalidad. El evaluador y la API usan la misma ventana inicial. La reducción se
aceptará solo si conserva los objetivos de calidad del corpus de desarrollo; no se
cambian preguntas, referencias, umbrales de evidencia, cuotas ni plazos.

La ejecución de dos pares independientes usa una única sesión ONNX conforme a su
[contrato oficial de concurrencia](https://onnxruntime.ai/docs/reference/high-level-design.html).
La tokenización permanece secuencial. El pool se cierra y espera todas las tareas
antes de liberar admisión, incluso si una falla; cada ejecución nativa conserva su
temporizador y el mismo presupuesto total de 15 segundos. Los logits no cambian por
el paralelismo porque no hay padding entre pares. Se mide separadamente una carga
con consultas nuevas para no atribuir a la caché capacidad de inferencia en frío.

Set `RERANK_CACHE_ENTRIES=0` to disable the score cache for capacity measurements
that require native inference on every request. The default remains 2048 entries;
configuration is bounded at 8192. This does not change authorization, quotas,
queue admission or the inference deadline. Do not describe a repeated-query
measurement with the default cache as uncached throughput.

When `rerank_candidates` is omitted, the default grows to `top_k` for requests
above 20 results and is capped by `candidate_limit`. Explicit candidate counts
retain strict validation. Existing requests for up to 50 results remain supported.
