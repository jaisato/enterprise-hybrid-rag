# Fase 5a — Reranking local

La búsqueda admite `rerank: true` para ordenar de nuevo los candidatos mediante un cross-encoder multilingüe. Por defecto sigue desactivado, manteniendo el comportamiento de la fase 4.

```json
{
  "query": "¿Cuántos días de vacaciones tengo?",
  "mode": "hybrid",
  "candidate_limit": 100,
  "rerank": true,
  "rerank_candidates": 50,
  "top_k": 10
}
```

Primero se aplican RLS, empresa, documentos y versión activa; después se calcula el ranking denso/BM25/RRF. Se pasan al reranker como máximo `rerank_candidates` de esos resultados, antes de recortar al `top_k` final. Se exige `top_k <= rerank_candidates <= candidate_limit`, con un máximo de 100. El modelo no puede introducir documentos ni fragmentos adicionales.

`score` pasa a ser el logit del cross-encoder cuando se solicita reranking. `rerank_score` hace explícito ese valor, `retrieval_score` conserva la puntuación original y `reranker_model_id` identifica el modelo. Se conservan las posiciones densa/léxica, IDs, texto y localizadores. Los logits no son probabilidades, verificaciones de hechos ni garantías de evidencia suficiente.

El adaptador usa [mmarco-mMiniLMv2-L12-H384-v1](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1), revisión `1427fd652930e4ba29e8149678df786c240d8825`, ONNX cuantizado del repositorio del autor, con licencia Apache-2.0 según su ficha. mMARCO incluye español e inglés entre sus [14 idiomas](https://huggingface.co/datasets/unicamp-dl/mmarco). El modelo recibe pares pregunta/pasaje, sin los prefijos de E5, y devuelve un logit por par. Cada entrada se limita a 512 tokens, con truncamiento `longest_first`, y los lotes son de 4. Se comprueban forma, cardinalidad y finitud de las puntuaciones.

`rag-assets` verifica/provisiona los pesos, tokenizer, configuración, ficha y licencia. Son unos 136 MB adicionales; la imagen completa incorpora unos 279 MB de artefactos de modelos. No se descargan modelos durante peticiones y la telemetría ONNX está desactivada. La validación de esta entrega se realiza en Linux x86-64/CPU.

Una instancia ejecuta una inferencia nativa cada vez y admite hasta ocho trabajos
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
