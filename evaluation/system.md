# Carga del sistema y coste

```bash
EVALUATION_OUTPUT=/tmp/system-report.json make eval-system
```

Requiere Docker, modelos locales descargados por `rag-assets` y el alias Ollama de
[generation.md](generation.md). Usa una base **efímera separada**, puerto 55434,
proyecto Compose `enterprise-hybrid-rag-evaluation`, credenciales aleatorias y limpieza
al salir. No reutiliza una base de desarrollo/producción. La salida no puede existir.

Carga los 27 documentos sintéticos mediante HTTP, extracción DOCX real y worker;
publica la versión antigua antes de la actual, indexa con E5 real y sirve consultas
con un proceso Uvicorn. Las peticiones comprueban RLS/rol/tenant y versión activa en
cada resultado/cita. Prueba rechazo de acceso cruzado. No se inyectan dobles de modelos.

Después del calentamiento mide 37 consultas por modo de búsqueda y nivel de concurrencia
(1 y 4), y 8 consultas de generación por nivel (1 y 2). Son 296 búsquedas y 16 llamadas
al endpoint de respuestas. Carga cerrada: cada slot envía otra petición al terminar la
anterior; no reproduce llegadas abiertas ni tráfico sostenido. La cola del cliente no
entra en latencias individuales, pero sí en el tiempo total y throughput.

Se conservan errores HTTP/transporte, p50/p95 de todas las peticiones y de las exitosas
por separado, códigos y throughput exitoso. Un rechazo rápido no se presenta como una
respuesta rápida. El cross-encoder admite un trabajo simultáneo por proceso: es esperable
observar 503 al saturarlo. No hay reintentos del cliente que oculten esos rechazos.
La observabilidad final conserva tokens de borradores rechazados y abstenciones.

No se mide HTTPS, red pública, OCR, distribución entre réplicas ni capacidad sostenida.
Las pruebas de OCR y navegador se ejecutan por separado. Los resultados de este portátil
no son un SLA de VPS ni permiten dimensionar producción sin una prueba allí.

## Escenarios de coste

El cálculo exige precios, moneda y volumen explícitos; no usa tarifas supuestas como
si fueran una oferta. Ejemplo **ilustrativo**, no presupuesto contratado:

```bash
uv run --locked python -m enterprise_hybrid_rag.evaluation.system evaluation/results/v1-generation-holdout.json --monthly-requests 10000 --input-per-million 0 --output-per-million 0 --monthly-hosting 20 --currency EUR
```

Distribuye tokens medidos por todas las consultas (incluidas abstenciones), aplica las
tarifas indicadas y suma alojamiento mensual dividido por volumen mensual. Rechaza
informes con consumo desconocido. El coste del juez queda fuera del servicio. Backups,
impuestos, tráfico y operación deben añadirse al supuesto de alojamiento o presupuestarse
aparte. En la medición local no hay facturación por tokens; hardware y energía no están
valorados. Sin VPS/presupuesto definido, no se publica un coste real de producción.

## Medición del 8 de noviembre de 2026

[Informe completo](results/v1-system.json), código `2c2d0ce`.
Equipo compartido WSL2/12 CPU/47 GiB y RTX 4070 Laptop (8 GiB).
Las comprobaciones de calidad se ejecutaron en otra base durante parte de la medición;
la competencia de recursos limita comparaciones finas de rendimiento.

| Endpoint/modo | Concurrencia | HTTP 2xx / total | p50 éxito (ms) | p95 éxito (ms) | Error |
| --- | ---: | ---: | ---: | ---: | ---: |
| search/dense | 1 | 37/37 | 63.9 | 67.9 | 0.0% |
| search/dense | 4 | 37/37 | 64.0 | 70.7 | 0.0% |
| search/bm25 | 1 | 37/37 | 56.1 | 61.1 | 0.0% |
| search/bm25 | 4 | 37/37 | 59.9 | 64.6 | 0.0% |
| search/hybrid | 1 | 37/37 | 63.9 | 68.0 | 0.0% |
| search/hybrid | 4 | 37/37 | 67.4 | 72.2 | 0.0% |
| search/hybrid_reranked | 1 | 37/37 | 500.2 | 533.7 | 0.0% |
| search/hybrid_reranked | 4 | 2/37 | 518.0 | 523.4 | 94.6% |
| answers/hybrid_reranked | 1 | 8/8 | 968.0 | 5117.3 | 0.0% |
| answers/hybrid_reranked | 2 | 1/8 | 899.9 | 899.9 | 87.5% |

Cero resultados/citas no autorizados u obsoletos; acceso entre tenants rechazado con
403. HTTP 2xx incluye abstenciones: no equivale a respuesta correcta. Los 503 bajo
concurrencia reflejan saturación del reranker de un único proceso. No aceptar este
perfil como servicio de alta concurrencia: requiere dimensionado y una estrategia
de admisión/replicación medida. No se oculta el 94,6 % de rechazos tras un p95 global
bajo causado por errores rápidos.
