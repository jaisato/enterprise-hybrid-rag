# Correcciones y aceptación local — 12 de noviembre de 2026

El perfil extractivo corregido supera los objetivos fijados en las pruebas
publicadas. La aceptación es local y acotada: documentos corporativos públicos,
modelo Qwen3 4B fijado y Docker nativo sobre WSL 3.0.3.0/WSL2. No equivale a
aceptación con documentos privados, disponibilidad prolongada o despliegue remoto.

## Calidad y separación de corpus

| Conjunto | Respuestas correctas | Abstenciones correctas | Interpretación |
|---|---:|---:|---|
| Corpus público original, baseline | 4/13 | 5/5 | Fallo inicial conservado |
| Corpus público original, corregido | 13/13 | 5/5 | Regresión de desarrollo, incluye OCR |
| Informe reservado de 2017, primera ejecución | 5/8 | 5/5 | Falló; dejó de ser independiente al usarlo para depurar |
| Informe de 2017 tras la corrección | 8/8 | 5/5 | Regresión del fallo anterior |
| Manual de proveedores, documento nuevo de 33 páginas | 8/8 | 5/5 | Primera evaluación de respuestas, referencias congeladas antes |
| Sintético v2, desarrollo | 8/8 | 10/10 | Regresión; fuentes esperadas comprobadas |
| Sintético v2, antiguo holdout | 8/8 | 10/10 | Ya observado antes; no es un holdout nuevo |

Informes: [público final](../evaluation/results/enterprise-public-v1-attribution-final.json),
[primer informe reservado](../evaluation/results/enterprise-independent-v1-initial-quality.json),
[su regresión](../evaluation/results/enterprise-independent-v1-regression.json),
[manual nuevo](../evaluation/results/enterprise-supplier-v1-quality.json),
[sintético dev](../evaluation/results/v2-final-regression-dev.json) y
[sintético observado](../evaluation/results/v2-final-regression-holdout.json).
Se comprueban hechos esperados, páginas, versión vigente, contenido literal y acceso.
No se observaron referencias no autorizadas u obsoletas en estas ejecuciones.
Los términos esperados miden coincidencia factual, no una adjudicación humana exhaustiva.

El manual es bilingüe y procede de una organización ya representada; es independencia
de documento, no de organización. Sus preguntas se fijaron en `266ee37`, las variantes
de espacios del PDF en `4115f4a` y los títulos obligatorios en `8bf56cb`, todo antes de
la primera inferencia del sistema sobre sus preguntas. Una invocación previa se detuvo
con `KeyError` antes de subir documentos por faltar ese título: se conserva el
[error del harness](../evaluation/results/enterprise-supplier-v1-harness-error.json),
que no produjo resultados de calidad. No se cambiaron hechos, páginas ni umbrales.
Los PDF y respuestas completas siguen fuera de Git.

## Capacidad medida sin ocultar la caché

La primera aceptación de carga tras las correcciones conserva las tasas y objetivos
originales: 600 s normales, 60 s de sobrecarga y 120 s de recuperación. El corpus de
preguntas repetidas había calentado la caché. Resultado: **1170/1170 HTTP 200**.

| Fase | Peticiones búsqueda / respuesta | p95 búsqueda | p95 respuesta | Errores |
|---|---:|---:|---:|---:|
| Normal | 480 / 120 | 41,54 ms | 1066,96 ms | 0 % |
| Sobrecarga | 480 / 30 | 40,11 ms | 854,06 ms | 0 % |
| Recuperación | 48 / 12 | 38,76 ms | 1113,78 ms | 0 % |
| Sin caché, 300 s | 240 / 60 | 1302,67 ms | 2680,54 ms | 0 % |

La prueba sin caché fija `RERANK_CACHE_ENTRIES=0`: cada petición ejecuta inferencia
nativa. Ofrece 0,8 búsquedas y 0,2 respuestas por segundo durante cinco minutos;
**300/300 HTTP 200**. El límite del cliente es de 16 peticiones simultáneas por
endpoint. No se elevaron cuotas, no se redujo el umbral de evidencia y no hubo reintentos.
Las ventanas por minuto, tiempos de drenaje y todas las llegadas permanecen en los
[informes completos](../evaluation/results/enterprise-public-v1-corrected-full.json)
y [sin caché](../evaluation/results/enterprise-public-v1-uncached.json).

Estas primeras medidas están fijadas en `d4136cb` y `770ae40`, antes de los últimos
ajustes del prompt y de referencias fechadas; no se les atribuye otro commit.
Las repeticiones posteriores añaden `application_source_sha256`, además del commit,
imagen, manifiesto y protocolo, para comprobar igualdad del código de aplicación
cuando los commits posteriores solo publican documentación y resultados.
La API tiene 2 CPU y 1536 MiB; Ollama comparte la GPU del stack local. No son cifras
para una máquina remota ni para generación en CPU. Las muestras de recursos son
puntuales, no picos continuos, y el host comparte otros servicios. Los temporizadores
de carga son monotónicos; no se certifica la estabilidad horaria completa del host.

## Cambios y límites

Las correcciones de [extracción y selección](document-extraction-corrections.md)
conservan el flujo del PDF, distinguen tablas de párrafos enmarcados, cortan por
frases/palabras y devuelven fuentes literales resueltas por el servidor. Se incorpora
contexto solapado ya autorizado y acotado. BM25 combina coincidencia exacta y raíces
españolas; el tratamiento de referencias fechadas conserva la pregunta original
para embedding y generación. No hay reglas por empresa o pregunta concreta.

El [reranker](reranking.md) puntúa pares estables, utiliza dos workers nativos
acotados y conserva una caché limitada de puntuaciones, sin guardar resultados de
autorización. El presupuesto inicial es 20 candidatos, ajustado al top_k cuando se
omite, con máximo explícito 100. Se mantienen los límites de cola y tiempo.
Las nuevas ingestas se identifican como `pdfplumber-docx-ocr-v3`; los documentos
históricos no se reescriben. Una nueva versión aplica la nueva extracción.

Se conservan los intentos de calidad [10/13](../evaluation/results/enterprise-public-v1-correction-1-quality.json),
[10/13 posterior](../evaluation/results/enterprise-public-v1-correction-2-quality.json),
[12/13](../evaluation/results/enterprise-public-v1-correction-3-quality.json),
[la carga interrumpida](../evaluation/results/enterprise-public-v1-interrupted-full.json),
[la regresión de consentimiento](../evaluation/results/enterprise-public-v1-attribution-initial.json)
y las dos calibraciones sintéticas `v2-selection-initial-*` y `v2-selection-instruction-*`.
No se sustituyen los fallos por ejecuciones favorables ni se presentan corpus depurados
como independientes. La verificación literal sigue sin probar por sí sola que toda
selección responda semánticamente a cualquier pregunta futura.

La suite de código de la última corrección pasa **492 pruebas**, con dos escenarios
optativos separados, y **96,07 % de cobertura con ramas**. CI verifica además navegador,
contenedores/TLS, recuperación cifrada, rollback y onboarding. Dependabot no tiene
avisos abiertos; Ragas y DiskCache siguen fuera del lock y de la imagen de ejecución.

La puesta en servicio remota sigue requiriendo destino SSH/Coolify, dominio, acceso
y custodia externa de copias/anclajes; proveedor y presupuesto si hay que contratar
recursos. No se ha creado infraestructura ni desplegado un servidor remoto.
