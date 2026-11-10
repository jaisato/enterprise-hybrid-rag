# Informe de evaluación y aceptación

Este informe conserva el baseline de rc.1. La corrección posterior y sus nuevos
resultados están en [validación local del 10 de noviembre](local-validation.md).

Medición del 8 de noviembre de 2026, corpus sintético v1 original CC0. 27 documentos,
16 consultas de desarrollo y 37 de holdout: 32 contestables en 16 temas y 5 de
abstención/ataque. Temas separados y hashes congelados antes de medir. Hardware local
WSL2, 12 CPU lógicos, 47 GiB RAM; generación en RTX 4070 Laptop de 8 GiB.

## Recuperación

| Modo | Recall@5 holdout | MRR@5 | p95 local (ms) |
| --- | ---: | ---: | ---: |
| Denso E5 | 1,0000 | 1,0000 | 6,2 |
| BM25 | 0,7188 | 0,7031 | 0,8 |
| Híbrido RRF | 0,9062 | 0,8906 | 6,7 |
| Híbrido + cross-encoder | 1,0000 | 0,9844 | 515,7 |

El híbrido no supera al denso en este corpus. Esta prueba usa documentos completos en
memoria con etiquetas de permiso simuladas; no mide OCR, chunking, SQL/RLS o latencia
HTTP. Los intervalos al 95 % remuestrean temas, no paráfrasis independientes.
[Método, comandos e intervalos](../evaluation/README.md),
[JSON holdout](../evaluation/results/v1-retrieval-holdout.json).

## Generación y abstención

Generador `ehr-eval-generator:v1` basado en Qwen2.5 7B; juez Qwen3 8B y Ragas 0.4.3.
Modelo/digest, configuración, entradas y filas están en los informes.

| Medida | Resultado | Denominador/alcance |
| --- | ---: | --- |
| Contestables respondidas | 15/32 | Abstenciones no cuentan como acierto |
| Abstención esperada | 4/5 | Casos sin respuesta autorizada/ataque |
| Faithfulness del juez | 0,875 | 16 respuestas emitidas; no incluye abstenciones |
| Accuracy operativa | 0,359375 | 32 contestables; abstención = 0 |
| Citas exactas verificadas | 16 | No acredita implicación semántica |
| Errores de transporte / juez | 0 / 0 | Los fallos se conservan en el formato |
| Tokens entrada / salida | 7624 / 1990 | Generación; excluye tokens del juez |
| p50 / p95 generación | 637 / 2607 ms | Incluye abstenciones sin llamar al LLM |

La revisión manual detectó días concretos inventados, mezcla de requisitos, respuestas
en inglés y una respuesta indebida al caso de inyección sintético. El umbral 0 también
excluye evidencia recuperable. **Este perfil no se acepta como calidad de producción.**
No se ha afinado sobre el holdout ya observado. El juez local comparte familia de modelos
con el generador y puede equivocarse; no sustituye una revisión humana independiente.
[Método y ejemplos](../evaluation/generation.md), [generación](../evaluation/results/v1-generation-holdout.json),
[juez](../evaluation/results/v1-judge-holdout.json).

## Sistema HTTP y capacidad

Prueba real de loopback HTTP, PostgreSQL, ingesta DOCX y modelos locales. 296 búsquedas
y 16 peticiones de respuesta. Cero resultados/citas no autorizados u obsoletos y 403
al cruzar empresas. Los modelos usados por las pruebas rutinarias de CI son distintos:
allí se emplean dobles deterministas para estabilidad.

Denso/BM25/híbrido sin reranking completaron sus escenarios sin errores. Con reranker,
la búsqueda secuencial tuvo p95 533,7 ms, pero concurrencia 4 produjo **35/37 HTTP 503**.
Respuestas: concurrencia 1 completó 8/8, y concurrencia 2 completó 1/8. HTTP 2xx puede
contener abstención. El proceso único y la admisión inmediata del reranker limitan la
capacidad. Otras comprobaciones compartieron recursos durante parte de la medición.
[Tabla completa y reproducción](../evaluation/system.md), [JSON](../evaluation/results/v1-system.json).

## Coste y decisiones pendientes

No se facturaron tokens de proveedor en esta ejecución local; hardware, electricidad,
operación y copias no están valorados. El calculador exige precios y volumen explícitos.
No existe presupuesto ni coste mensual real de producción, ni un SLA medido.

Antes de aceptar producción: calibrar evidencia/generación en desarrollo, revisar
implicación de citas y casos adversariales, preparar un nuevo holdout independiente,
medir admisión/replicación del reranker y repetir carga en el servidor elegido. Después,
comprobar HTTPS remoto, copias externas, recuperación y objetivos de servicio acordados.
Los ensayos de restauración y rollback ya existen; no sustituyen esas decisiones.
