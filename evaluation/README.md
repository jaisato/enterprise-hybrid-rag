# Evaluación reproducible

`datasets/v1` contiene 27 documentos ficticios originales y 53 consultas en español,
publicados bajo CC0-1.0. No contiene datos de clientes. El manifiesto fija los bytes
con SHA-256. Desarrollo tiene 16 consultas de 8 temas; holdout, 37 de 21 grupos
(32 contestables y 5 de abstención/ataque). Los temas no se solapan. Corpus, preguntas,
etiquetas y parámetros se congelaron antes de medir. No modificar v1 para mejorar
resultados; cualquier cambio exige una nueva versión y un nuevo conjunto reservado.

Este es un benchmark sintético pequeño, escrito por el mismo equipo que desarrolla
el sistema. No representa una evaluación externa ni demuestra calidad de producción.
Cada consulta contestable tiene un documento relevante. Se conservan documentos de
otro tenant, un documento restringido y una versión obsoleta para comprobar filtros.

```bash
uv run --locked rag-assets
uv run --locked python -m enterprise_hybrid_rag.evaluation.retrieval --split dev --output /tmp/retrieval-dev.json
uv run --locked python -m enterprise_hybrid_rag.evaluation.retrieval --split holdout --output /tmp/retrieval-holdout.json
```

Los informes incluyen commit, hashes, modelos, parámetros y filas individuales. La
salida se crea de forma exclusiva: no sobrescribe una medición previa. Embeddings E5,
BM25, RRF y cross-encoder utilizan los componentes reales. Esta comparación ejecuta
el ranking en memoria sobre documentos completos: **no** mide HTTP, PostgreSQL,
chunking, OCR, RLS ni su latencia. El filtro de permisos simula las etiquetas del
dataset; las garantías RLS se prueban separadamente con PostgreSQL.

Recall@5, precisión@5, MRR@5 y nDCG@5 binario se calculan únicamente en consultas
contestables. Precisión divide siempre por 5. Las consultas sin respuesta se mantienen
en las filas y latencias, sin inventar una relevancia para ellas. Los intervalos al
95 % usan 1000 remuestreos por tema, semilla fija, para no tratar paráfrasis del mismo
tema como observaciones independientes. Se informa el tamaño de muestra. Las latencias
son locales, secuenciales y con modelos calientes; no son un SLA ni una prueba de carga.

## Primera medición: 8 de noviembre de 2026

[Resultados dev](results/v1-retrieval-dev.json) y
[resultados holdout](results/v1-retrieval-holdout.json), commit `23c4bd5`.
Equipo: WSL2, 12 CPU lógicos, 47 GiB RAM; ONNX ejecutado en CPU.

| Modo | Recall@5 holdout | MRR@5 | nDCG@5 | p95 local (ms) |
| --- | ---: | ---: | ---: | ---: |
| Denso | 1,0000 | 1,0000 | 1,0000 | 6,2 |
| BM25 | 0,7188 | 0,7031 | 0,7072 | 0,8 |
| Híbrido RRF | 0,9062 | 0,8906 | 0,8947 | 6,7 |
| Híbrido + reranker | 1,0000 | 0,9844 | 0,9885 | 515,7 |

El híbrido sin reranking empeora frente al denso en este corpus; el reranker recupera
recall a cambio de latencia, sin superar al denso en MRR. No hay evidencia aquí para
atribuir una mejora general al híbrido. En desarrollo, el recall denso/reranked fue
0,9375: el resultado perfecto del holdout no se extrapola a datos reales. Todos los
modos devolvieron cero documentos no autorizados/obsoletos bajo el filtro simulado.
Los intervalos completos están en los JSON, con 16 temas contestables de holdout.
