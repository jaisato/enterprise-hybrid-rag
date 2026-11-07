# Validación OCR y fase 4

Fecha: 2026-11-06. Rama: `phase/04-hybrid-retrieval`, basada en `main` después de fusionar la PR #6 y la actualización de mypy de la PR #3. OCR se entrega en el primer commit; búsqueda híbrida en el siguiente.

Revisión de cierre, 2026-11-07: contrastados los requisitos de OCR y fase 4, los cambios de la PR #9 y las correcciones de sus dos revisiones automáticas. La PR #8 actualiza únicamente ReportLab de desarrollo a 5.1.0 y su bloqueo de dependencias. Ambas PR se comprobaron juntas con `make check`: **238 pruebas, 98,50 % de cobertura, Ruff y mypy correctos**, sin nuevos cambios necesarios en la implementación.

## Calidad y aislamiento

`make check`: **238 pruebas y 98,50 % de cobertura**, incluyendo ramas; Ruff, formato y mypy estricto correctos. PostgreSQL/pgvector efímero. Se comprueban OCR real en PDF e imágenes DOCX, publicación atómica, reintentos, modelo/pooling, BM25 con cálculo manual, RRF, variantes de búsqueda, versiones activas y espacios de embeddings. El conjunto cubre lectura SQL directa, permisos por documento, revocación, actor con acceso a dos empresas y ausencia de efectos de documentos ocultos en las puntuaciones. Suite repetida con SQLAlchemy 2.1.6 tras integrar las actualizaciones de `main`.

La revisión automática detectó que NFKD puede expandir un fragmento válido por encima de 1.200 palabras. Se eliminó ese máximo incorrecto en `token_count`; los límites de entrada siguen acotando la extracción. La regresión verifica un fragmento de 800 caracteres que produce 1.600 palabras y confirma que otro tenant se indexa en el mismo lote sin bloqueos.

También se corrigió la compatibilidad de DOCX con ilustraciones EMF/WMF/SVG: las imágenes no compatibles o no decodificables se omiten sin descartar párrafos y tablas nativos. Las regresiones cubren estos formatos, MIME incoherente y conservación de los límites de descompresión. El OCR raster válido continúa funcionando.

La batería determinista utiliza un adaptador semántico de prueba; no se presenta como validación de calidad del modelo. El smoke Docker usa los pesos ONNX reales fijados, y comprueba OCR, las tres modalidades de búsqueda y referencias con permisos a través de HTTP.

Una segunda instalación con volumen vacío superó bootstrap/dev/smoke. También se ejecutó E5 en un contenedor con `--network none`: produjo un vector de 384 dimensiones usando exclusivamente los archivos empaquetados.

## Actualización con datos existentes

Se construyó una instalación aislada desde `543335b` (fase 3), con puertos y proyecto Compose propios. Se añadieron un registro de control y un documento publicado con fragmento y localizador anteriores al OCR. Tras copiar la fase 4 y ejecutar bootstrap/dev/smoke:

- Se conservaron el volumen, la configuración y el registro de control.
- `0003_hybrid_retrieval` se aplicó sin modificar documentos ni fragmentos existentes.
- El indexador preparó automáticamente el fragmento antiguo.
- API, worker, indexador y PostgreSQL alcanzaron estado saludable.
- El smoke verificó una imagen DOCX con OCR, búsqueda E5/BM25/RRF y exclusión de fuentes restringidas.

Solo se eliminaron los contenedores y el volumen de ese proyecto de prueba al terminar. La base de desarrollo no se utilizó.

## Baseline medido

Modelo real E5 multilingüe pequeño cuantizado; 16 fragmentos sintéticos y 12 consultas en español/inglés, incluyendo códigos exactos. Mismo corpus y parámetros para las tres modalidades. [Resultados completos y tiempos](benchmarks/phase04-results.json).

| Modalidad | Recall@1 | Recall@3 | MRR |
| --- | ---: | ---: | ---: |
| Densa | 1,000 | 1,000 | 1,000 |
| BM25 | 0,667 | 0,833 | 0,736 |
| Híbrida RRF | 0,917 | 1,000 | 0,958 |

En este conjunto, RRF no mejora el baseline denso y empeora una primera posición. No se retocaron los parámetros ni el corpus después de observar el resultado. Es una comprobación pequeña, sintética y no reservada; no permite estimar calidad empresarial ni justificar porcentajes de mejora. Los tiempos del script incluyen inferencia y ranking local, excluyendo HTTP, base de datos y autorización. La evaluación amplia, datos reservados, carga y reranking siguen pendientes en sus fases.
