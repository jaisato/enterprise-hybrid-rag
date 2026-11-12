# Baseline empresarial y carga — 11 de noviembre de 2026

Estado posterior: [correcciones y aceptación del 12 de noviembre](enterprise-corrections.md).
Este documento conserva el resultado histórico anterior.

La medición con documentos empresariales públicos **no acepta todavía la calidad
del perfil medido entonces**: 4/13 respuestas contestables cumplen hecho y página de cita
(30,77 %, frente al objetivo previo del 80 %). Los cinco controles negativos se
abstienen. Es una evaluación del perfil, no un fallo de ejecución de la batería.

El [protocolo](../evaluation/enterprise.md), preguntas, referencias y objetivos se
congelaron en `5a64c10` antes de inferir. Incluye cuatro PDF oficiales de Telefónica
y Repsol (73 páginas) y una portada rasterizada de forma controlada para OCR (una
página). La política de privacidad se sube dos veces para comprobar la versión
vigente; son dos versiones técnicas del mismo fichero. Se procesan 90 páginas en
total y se conservan 385 fragmentos de las versiones actuales.

Los PDF originales y respuestas completas permanecen en `data/` local, fuera de Git.
Los informes públicos contienen métricas, hashes y localizadores. No se ha validado
un corpus privado del usuario ni la representatividad de estos documentos para su
actividad. Las empresas no participan en el ensayo.

## Calidad y diagnóstico

El perfil usa Qwen3 4B, alias `ehr-local:v1`, Ollama 0.32.6, salida extractiva,
umbral de reranking -3, temperatura 0,7 y semilla 20261110. Pesos, plantilla y
parámetros constan en el informe. El código de aplicación procede de `e3c57f5`;
el runner completo está fijado en `2065859`.

La búsqueda recupera la página esperada en 11/13 casos contestables. Los nueve
fallos se descomponen así:

- Dos abstenciones del modelo con la página esperada ausente del top 5: política
  sobre partidos y conservación de datos. Hace falta estudiar recuperación/extracción.
- Siete abstenciones `unverified_output`, pese a recuperar la página esperada:
  revisión de principios, desconexión, consentimiento, transferencias, alcance del
  código, canal de consultas y conflictos de interés. La salida no supera el contrato
  de verificación; esto no identifica por sí solo qué campo o cita propuso el modelo.
  El texto rechazado no se publica como respuesta válida.
- Cuatro respuestas correctas: objetivo climático, aprobación de igualdad,
  remuneración y aprobación desde la portada OCR. La cita OCR conserva página y método.

No se ajustaron preguntas, hechos esperados, umbral, prompt ni objetivos después de
observar las respuestas. Las dos ejecuciones repiten 4/13 positivos y 5/5 negativos;
la segunda ya es una repetición diagnóstica del mismo corpus, no un nuevo holdout.
HTTP 200 no implica una respuesta correcta: también se utiliza para abstenciones.

## Carga sostenida e integridad

El [informe completo](../evaluation/results/enterprise-public-v1-full.json) conserva
las 1170 llegadas, ventanas por minuto, latencias y estados. El objetivo de carga
**no se cumple**, tampoco en la fase de recuperación:

| Fase | Endpoint | HTTP 200 / ofrecidas | Error | p95 de HTTP 200 |
| --- | --- | ---: | ---: | ---: |
| Normal, 600 s | Búsqueda | 20 / 480 | 95,83 % | 14,78 s |
| Normal, 600 s | Respuestas | 8 / 120 | 93,33 % | 17,13 s |
| Sobrecarga, 60 s | Búsqueda | 9 / 480 | 98,13 % | 14,97 s |
| Sobrecarga, 60 s | Respuestas | 1 / 30 | 96,67 % | 14,36 s |
| Recuperación, 120 s | Búsqueda | 7 / 48 | 85,42 % | 15,03 s |
| Recuperación, 120 s | Respuestas | 1 / 12 | 91,67 % | 12,24 s |

Las tasas ofrecidas son respectivamente 0,8/0,2; 8/0,5 y 0,4/0,1 peticiones por
segundo de búsqueda/respuestas. Cada fase espera además sus peticiones pendientes:
los tiempos efectivos fueron 612,58; 69,85 y 132,59 segundos. No se oculta ese drenaje
en el throughput. El p95 de las últimas dos filas de respuestas procede de **una sola
respuesta HTTP 200** por fase; no es una estimación robusta de latencia.

Todos los errores fueron HTTP 503. No hubo errores de transporte, excepciones del
runner ni descartes por capacidad/retraso del cliente; su retraso p95 máximo fue
3,23 ms. No se hicieron reintentos. Las diez respuestas HTTP 200 de carga contienen
siete respuestas y tres abstenciones; no se puntúa su exactitud factual como un nuevo
conjunto de calidad. El rechazo masivo impide atribuir a este perfil capacidad para
la tasa normal fijada de una petición total por segundo.

La comprobación corregida detectó **cero** referencias no autorizadas, obsoletas,
mal atribuidas, con localizador incorrecto o cita no contenida en el fragmento.
El intento entre empresas devuelve 403 y readiness termina en 200. Son resultados
observados sobre las respuestas atendidas, no una prueba universal de seguridad ni
evidencia de que el servicio cumpla su objetivo bajo carga.

Las [muestras de recursos](../evaluation/results/enterprise-public-v1-resources.json)
registran 18 observaciones por servicio, aproximadamente cada minuto. Máximos
muestreados: API 1,044 GiB/1,5 GiB y 132,5 % de CPU; indexador 820,4 MiB/1 GiB;
worker 71,1 MiB/768 MiB; PostgreSQL 153,4 MiB/1,5 GiB. Un 100 % de CPU representa
un núcleo lógico. No son picos continuos, no incluyen el Ollama compartido y no
aislan otros procesos del host. Los rechazos y plazos observados requieren estudiar
el coste/admisión de búsqueda y reranking antes de dimensionar un servidor.

## Procedencia de las ejecuciones

La [primera medición](../evaluation/results/enterprise-public-v1-initial-quality.json)
(`29091b1`, solo calidad) se conserva íntegra, incluidos ocho avisos de integridad
**falsos** del comprobador. Buscaba `chunk_id` en las citas de respuesta, cuyo contrato
expone `source_id`. Se corrigió el comprobador y se añadieron pruebas para ambos
contratos antes de la ejecución completa; no se modificó la autorización del servicio.
Esos ocho avisos no constituyen evidencia de acceso a fuentes ajenas.

La ejecución completa termina con `quality=false`, `sustained_load=false`,
`integrity=true`, `readiness=true`, sin error fatal del runner. El proceso devuelve
1 por incumplir objetivos y Make lo refleja como fallo; se conservaron las mediciones
y se eliminaron solamente la base/servicios temporales de evaluación.

La suite de código posterior reprodujo una tarea recién creada 5,61 segundos por
delante del reloj de PostgreSQL. El [diagnóstico de ingesta](clock-ingestion.md)
describe la corrección separada de reclamación/leases y sus regresiones. El conjunto
de cambios pasa 450 pruebas y 95,85 % de cobertura con ramas sobre `0b35393`.
Los fallos previos se conservaron; no se añadió un reintento global a los tests.
La medición de carga usa reloj monotónico para llegadas/latencias, pero los estados
temporales de base usan hora de pared. No se ha acreditado estabilidad horaria del
host durante toda la carga. Repetir en un destino estable antes de extrapolar.

## Límites y siguiente trabajo

La máquina de medición es WSL 3.0.3.0/WSL2, 47 GiB de RAM, 12 CPU lógicas y GPU
RTX 4070 Laptop de 8 GiB, compartida con otros servicios. La API de evaluación tiene
dos CPU y 1536 MiB; worker/indexador y base tienen sus propios límites. El proyecto
Docker, base y credenciales son exclusivos del ensayo; solo se comparte Ollama con
el stack local. No se alteraron documentos, cuotas ni datos de ese stack.

Antes de aceptar uso empresarial, corregir recuperación/extracción y las salidas
rechazadas usando un conjunto de desarrollo, congelar un corpus independiente y
repetir calidad y capacidad en el servidor definitivo. Estas medidas no acreditan
TLS/WAN, disponibilidad prolongada, RPO/RTO ni capacidad de una máquina remota.


## Correction acceptance protocol (frozen before execution)

`VALIDATION_PROFILE=full make eval-enterprise` retains the original 13-minute
arrival schedule, thresholds and admission/usage limits. Quality cases warm its
representative query pool; this is explicitly a repeated-query load result.
`VALIDATION_PROFILE=cold make eval-enterprise` disables score caching and applies
`evaluation/protocols/cold-capacity-v1.json`: five minutes at 0.8 searches and 0.2
answers per second, 16 in flight per endpoint, no retries, at most 1% errors, p95 search 10 s and
answers 30 s. Native model inference executes on every request. These finite
workloads do not establish a universal SLA.

`VALIDATION_DATASET=enterprise-independent-v1 VALIDATION_PROFILE=quality make eval-enterprise`
uses a separately frozen 20-page 2017 corporate report with eight positive and
five negative cases. Questions and expected pages were committed before inference.
It is a document-level holdout from the same organization, not an independent
organization or private enterprise acceptance. Public-v1 is now a development
regression corpus; preserve intermediate failed runs. The original question,
permission, version, citation and quality checks remain active in every profile.
Reports record the code/image/manifest/protocol hashes, reranker identifier,
candidate count and cache capacity, including failed requests.


The first reserved report (`enterprise-independent-v1`) scored 5/8 positives and
5/5 negatives on its first run. Once used to debug source-attribution ranking, it
became a regression set. Its failure is retained and must not be replaced by a
later passing result. A fresh `enterprise-supplier-v1` freezes a bilingual 33-page
supplier manual, eight positive and five negative cases, before application
inference. It is a new document, still from an organization already represented.
Select it with `VALIDATION_DATASET=enterprise-supplier-v1 VALIDATION_PROFILE=quality`.
