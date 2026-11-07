# Búsqueda híbrida — fase 4

`POST /v1/tenants/{tenant_id}/search` requiere Bearer válido y membresía en la empresa. Busca únicamente versiones activas ya extraídas y visibles para el actor. Conserva `chunk_id`, `document_id`, `version_id`, número de versión, título, texto y `locator`, incluidos página/sección y procedencia OCR.

```json
{
  "query": "¿Cuántos días de vacaciones tengo?",
  "mode": "hybrid",
  "top_k": 10,
  "candidate_limit": 100
}
```

`mode` acepta `dense`, `bm25` o `hybrid` (predeterminado). `document_ids`, opcional, restringe a entre 1 y 100 UUID; identificadores inexistentes u ocultos no aportan resultados. Consulta: 1–1000 caracteres, sin texto vacío ni NUL. `top_k`: 1–50; `candidate_limit`: desde `top_k` hasta 200, por modalidad. Los empates se resuelven por UUID del fragmento.

La respuesta contiene `mode`, `model_id` y `results`. Cada resultado incluye `score`, puntuaciones y posiciones de las modalidades utilizadas. La puntuación híbrida es RRF; las puntuaciones no representan probabilidades ni verifican que el texto responda a la pregunta. La búsqueda densa puede devolver vecinos poco relevantes. La abstención y el reranking se implementarán en la fase 5.

## Permisos y consistencia

Las tablas de documentos, versiones, fragmentos y características tienen RLS forzada. La cuenta `rag_app` solo puede leer características, nunca escribir embeddings o modificar permisos desde este endpoint. Una CTE `MATERIALIZED` selecciona el ámbito autorizado y activo; la misma sentencia une las características y calcula distancias con pgvector. BM25 y RRF trabajan exclusivamente con esas filas. Por tanto, documentos ocultos no afectan ni las frecuencias, ni el IDF, ni la longitud media, ni las posiciones finales. Se prueban también SQL directo, revocación y un actor con acceso a dos empresas.

Una búsqueda registra `search.query` permitido/denegado, actor y empresa en la auditoría existente, sin almacenar consulta, texto ni embeddings. Los errores de modelo no publican detalles internos. No existe caché de resultados compartida entre usuarios.

Si cualquier fragmento activo visible carece de características para el modelo actual, se devuelve `503` con `Retry-After: 2`; no se presenta un índice parcial como completo. Los documentos pendientes de extracción todavía no son activos. Al publicar una nueva versión, la búsqueda espera a su indexación; los fragmentos de versiones históricas dejan de participar. Un ámbito vacío devuelve una lista vacía.

## Modelo e indexador

E5 multilingüe pequeño, ONNX int8: 384 dimensiones, hasta 512 tokens, prefijos `query: ` y `passage: ` también en español, pooling medio con máscara y normalización L2. Se comprueban dimensión, finitud y vector no nulo. Identificador del espacio: `multilingual-e5-small-q8-761b726dd34f-v1`. El modelo se carga localmente, con un hilo por sesión ONNX, lotes de 8 y telemetría desactivada. Los archivos y sus avisos se fijan por revisión, tamaño y SHA-256 en `assets.py`; ningún proceso de inferencia descarga modelos. [Ficha del modelo original](https://huggingface.co/intfloat/multilingual-e5-small).

`rag-index` procesa lotes de hasta 32 fragmentos activos sin características. La inferencia ocurre fuera de una transacción; la publicación comprueba ID/hash y usa `ON CONFLICT DO NOTHING`. Un cierre durante el cálculo deja el backlog intacto, y varios indexadores pueden duplicar cómputo pero no filas. `--once` procesa un lote; `--healthcheck` comprueba progreso en los últimos 120 segundos. En Compose dispone de 1 GiB de memoria y 1 CPU. La ausencia de características sirve de backlog durable, sin añadir otra cola.

El indexador comparte el rol de contenido `rag_worker`, que puede leer los documentos de todas las empresas. Es un componente interno de confianza con permisos explícitos, sin acceso a tokens, administración de identidades ni capacidad de cambiar permisos. Una futura separación de responsabilidades podría crear otro rol. Un cambio de pesos, prefijos o tokenización exige un nuevo `model_id` y backfill; no se pueden mezclar espacios aunque tengan la misma dimensión.

## Ranking y extensiones

BM25 usa `k1=1.2`, `b=0.75` y la variante de IDF positiva de Lucene:

```text
idf(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
score(t,d) = idf(t) * tf(t,d) * (k1 + 1)
             / (tf(t,d) + k1 * (1 - b + b * length(d) / avg_length))
RRF(d) = sum(1 / (60 + rank(d)))
```

El analizador aplica casefold, NFKD y elimina marcas diacríticas; separa secuencias Unicode de letras/dígitos, sin stemming ni sintaxis de consulta. Los términos repetidos en la consulta cuentan una vez. BM25 solo aporta candidatos con puntuación positiva. Un fragmento cuenta como un documento del corpus léxico. Las frecuencias y longitudes se calculan sobre el ámbito autorizado, incluyendo `document_ids`. [Referencia de BM25Similarity](https://lucene.apache.org/core/9_12_0/core/org/apache/lucene/search/similarities/BM25Similarity.html).

pgvector realiza búsqueda coseno exacta, sin HNSW/IVFFlat ni filtros posteriores a un ANN global. Se mantiene un máximo de 10.000 fragmentos por ámbito y se devuelve `422` al excederlo, pidiendo restringir `document_ids`; no se trunca silenciosamente el corpus. Ese límite acota la memoria del ranking, no garantiza un SLA: el plazo SQL existente sigue siendo 3 segundos. El corpus grande y el rendimiento concurrente se evaluarán en fases posteriores.

| Componente | Decisión y licencia consultada |
| --- | --- |
| PostgreSQL 17 | Base ya existente; PostgreSQL License. |
| pgvector | Extensión ya incluida en la imagen fijada por digest; PostgreSQL License. Se utiliza el operador coseno `<=>`. |
| ParadeDB `pg_search` | No se instala. Su licencia AGPL-3.0 y la dependencia operativa adicional se evitan en esta fase; BM25 explícito permite delimitar también las estadísticas por actor. No se afirma que la extensión carezca de RLS. |
| E5 original | MIT según la ficha del autor; se conservan ficha y aviso del repositorio Microsoft UniLM. |
| Conversión ONNX de Xenova | Revisión `761b726dd34fb83930e26aab4e9ac3899aa1fa78`; se conserva su ficha y atribución al modelo original. |
| ONNX Runtime / Tokenizers | MIT / Apache-2.0; versiones bloqueadas en `uv.lock`. |
| Tesseract / tessdata_fast | Apache-2.0; pesos español/inglés y aviso incluidos en la imagen. |

Fuentes: [pgvector LICENSE](https://github.com/pgvector/pgvector/blob/master/LICENSE), [ParadeDB LICENSE](https://github.com/paradedb/paradedb/blob/main/LICENSE), [E5/UniLM](https://github.com/microsoft/unilm/tree/master/e5), [conversión ONNX](https://huggingface.co/Xenova/multilingual-e5-small), [ONNX Runtime LICENSE](https://github.com/microsoft/onnxruntime/blob/main/LICENSE), [Tokenizers LICENSE](https://github.com/huggingface/tokenizers/blob/main/LICENSE).

## Medición reproducible

```bash
uv run --locked rag-assets
uv run --locked python scripts/evaluate-retrieval.py
```

El [corpus sintético versionado](benchmarks/phase04-corpus.json) y los [resultados por consulta](benchmarks/phase04-results.json) comparan densa, BM25 e híbrida con el modelo real y las funciones de ranking de producción. Esta comprobación matemática usa coseno sobre vectores unitarios; el operador de PostgreSQL y el contrato HTTP se verifican en integración y en el smoke Docker. Sus tiempos excluyen red, PostgreSQL y autorización. No sustituye al conjunto reservado ni a las pruebas de carga de la fase 8.
