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
