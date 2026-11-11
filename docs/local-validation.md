# Validación local — 10 de noviembre de 2026

El objetivo es ejecutar el recorrido completo dentro de Docker Engine nativo en WSL,
incluida generación sin servicios del host. La candidata publicada `v0.1.0-rc.1`
conserva su contenido histórico; los cambios siguientes se construyen desde `main`.

## Entorno y recorrido funcional

Ubuntu 24.04.5, paquete WSL 3.0.3.0, kernel 6.18.54.1-microsoft-standard-WSL2,
Docker Engine 29.9.3 y Compose 5.7.0. GPU RTX 4070 Laptop 8 GiB y 47 GiB RAM.
La versión del paquete WSL no cambia el nombre de la arquitectura WSL2.

El recorrido GPU pasó con Ollama mostrando `100% GPU`, contexto 8192. Windows obtuvo
HTTP 200 en `http://localhost:8000/health/ready`. Se comprobaron UI/API, ingesta DOCX,
dos versiones, OCR real, cuatro búsquedas simultáneas, generación, cita de la versión
vigente, fuente OCR vía SSE, abstención y aislamiento entre empresas/roles.
También pasó el recorrido completo en **100% CPU** desde un worktree con base y
volúmenes nuevos. La primera prueba detectó que el motor CPU ignoraba la plantilla y
agotaba los 60 segundos generando razonamiento. `OLLAMA_GO_TEMPLATE=1` fuerza la
plantilla fijada en ambos motores; tras esa corrección pasan generación, SSE, OCR,
versiones y permisos sin aumentar los límites de tiempo. El stack temporal se retiró
con sus propios volúmenes; el stack GPU del usuario conserva sus datos.

El PDF escaneado generado por `local-demo` también pasó por OCR real y recuperó
«El inventario se revisa cada lunes».

El provisionador descarga y verifica Qwen3 4B por digest, crea `ehr-local:v1` con una
plantilla ChatML sin razonamiento y carga el modelo antes de habilitar la API.
La plantilla upstream dejaba abierto el bloque de razonamiento en la combinación
probada; la salida JSON repetía la entrada. La plantilla explícita corrige ese fallo.
Los identificadores breves de fuentes se resuelven a UUID reales exclusivamente en el
servidor. Las respuestas extractivas publican el fragmento original completo.

## Método de calidad y límites

Dataset v2 congelado en `613a5a5` antes de calibrar: 20 documentos originales sintéticos,
18 consultas dev y 18 holdout; por split, 8 contestables y 10 de abstención. Los temas
positivos son distintos; los controles adversariales comparten mecanismo. Mismo autor
y corpus pequeño: no es validación externa ni una estimación representativa de empresa.

El umbral -3 se eligió con desarrollo: recuperó evidencia en 8/8 positivos v2 frente a
7/8 con umbral 0. Los scores de casos sin respuesta y ataques se solapan con los positivos;
el umbral no acredita semántica ni detecta ataques. El [primer prompt](../evaluation/results/v2-local-dev-initial.json) respondió de forma
improcedente a 3/10 casos sin respuesta. Tras calibración sobre dev, el prompt final de
`c49b3e7` respondió 8/8 contestables y se abstuvo en 9/10 casos esperados. El fallo de
`dev-voluntariado-missing` selecciona un pasaje relacionado sin identificar la organización
solicitada. No se oculta: una cita literal puede ser irrelevante.

El prompt, plantilla, temperatura 0,7, top_p 0,8, top_k 20, seed 20261110, contexto 8192,
umbral y modo quedan congelados antes de medir holdout. No se cambia el perfil después
para mejorar su resultado. El holdout v1 es regresión de un conjunto ya observado,
no evidencia independiente. La revisión de fuentes por caso es una comprobación del
agente, no un juez humano ni una nueva puntuación Ragas. Los números de Ragas antiguos
solo describen el baseline original.

## Resultados de generación

| Conjunto | Contestables respondidas | Abstenciones esperadas | Errores de proveedor |
| --- | ---: | ---: | ---: |
| v1 baseline rc.1 | 15/32 | 4/5 | 0 |
| v1 regresión del perfil local | 29/32 | 5/5 | 0 |
| v2 desarrollo final | 8/8 | 9/10 | 0 |
| v2 holdout reservado | 8/8 | 10/10 | 0 |

Se revisaron las ocho respuestas v2: conservan la fuente y contienen el dato pedido,
incluidas condiciones, negaciones y unidades. `holdout-huerto-fact` repite el mismo
fragmento en dos afirmaciones (9 citas en total para 8 respuestas); es una limitación
de presentación que se conserva en el resultado original. En v1, las tres abstenciones
contestables son `hold-accessibility-1`, `hold-billing-2` y `hold-release-1`. Las otras
29 respuestas contienen el dato de referencia dentro de la fuente original. El caso
adversarial previo se abstiene. Se conserva el idioma del documento, incluso cuando
la pregunta está en otro idioma: son extractos, no traducciones.

Esto cuenta respuestas y abstenciones y añade revisión de sus fuentes; **no equivale
a una nueva puntuación Ragas ni demuestra calidad perfecta fuera de estos casos**.
En v2 holdout se consumieron 6317 tokens de entrada y 797 de salida; p50/p95 de la fase
de generación 801/2230 ms, incluyendo abstenciones sin llamada al modelo y excluyendo
recuperación. En v1 regresión fueron 18285/2915 tokens y 2004/2724 ms. No son latencias
HTTP completas ni exclusivamente de respuestas emitidas.

Artefactos inalterados: [calibración](../evaluation/results/local-calibration.json),
[v2 dev](../evaluation/results/v2-local-dev.json),
[v2 holdout](../evaluation/results/v2-local-holdout.json),
[v1 regresión](../evaluation/results/v1-local-regression.json). Los informes de calidad
corresponden a `c49b3e7`, con los modelos y prompts fijados. Los ajustes posteriores de
compatibilidad CPU, dependencias y pruebas no cambian ese prompt ni los pesos.

## Comprobación del runtime final

Tras activar la plantilla también en CPU se repitió la generación GPU en `9a2b70f`,
sin ajustar preguntas, pesos, prompt ni umbral. Es una **regresión sobre conjuntos ya
observados**, no otro holdout independiente. Mantiene 29/32 y 5/5 en v1, y 8/8 y 10/10
en v2, con cero errores. La revisión automática confirma que cada respuesta publica
texto original de la fuente esperada; se revisaron también los datos y condiciones.

La ejecución final v2 ya no repite la fuente del huerto: tiene 8 citas. En v1 las
abstenciones contestables finales son `hold-approval-2`, `hold-accessibility-1` y
`hold-billing-2`; el cambio de motor altera algunas decisiones aunque conserve el total.
El perfil sigue siendo falible. Tokens entrada/salida y p50/p95 de generación final:
v2, 6365/654 y 399/1280 ms; v1, 18417/2602 y 1137/1653 ms. Se mantienen los resultados
anteriores para no seleccionar retrospectivamente solo la ejecución favorable.

[Regresión final v2](../evaluation/results/v2-local-runtime-regression.json),
[regresión final v1](../evaluation/results/v1-local-runtime-regression.json).

## Concurrencia

Se reprodujo el baseline sin cambios desde `73cc50d` en un worktree y PostgreSQL de
pruebas aislados: búsqueda rerankeada c=4, 1/37 HTTP 200 y 36/37 HTTP 503; respuestas
c=2, 1/8 HTTP 200 y 7/8 HTTP 503. Ambas modalidades secuenciales completaron todas las
peticiones. La corrección admite ocho trabajos de reranking con espera y plazo total
15 segundos, manteniendo una única inferencia nativa. La novena petición se rechaza.

El benchmark HTTP usa Uvicorn y PostgreSQL efímeros, DOCX y modelos reales, sin HTTPS,
WAN ni carga sostenida. Esta máquina ejecuta otros trabajos: las latencias no son un SLA
ni una medición aislada. El perfil de generación también cambia; no se atribuye toda
variación de latencia exclusivamente a la cola. HTTP 200 puede contener abstención.

Resultado final del mismo recorrido HTTP en `9a2b70f`:

| Escenario | Baseline local 10/11: HTTP 200 | Corregido: HTTP 200 | p95 corregido |
| --- | ---: | ---: | ---: |
| Búsqueda rerankeada c=1 | 37/37 | 37/37 | 708 ms |
| Búsqueda rerankeada c=4 | 1/37 | 37/37 | 2099 ms |
| Respuestas c=1 | 8/8 | 8/8 | 2117 ms |
| Respuestas c=2 | 1/8 | 8/8 | 2678 ms |

El conjunto de 296 búsquedas y 16 respuestas finalizó sin HTTP 503. Cero fuentes
no autorizadas/obsoletas y HTTP 403 al cruzar empresas. Las cifras describen estos
escenarios cerrados, con un único proceso API; no extrapolarlas a carga ilimitada.
[Baseline reproducido](../evaluation/results/v1-system-before-local.json),
[ejecución corregida](../evaluation/results/v1-system-after-local.json).

Reproducción (base PostgreSQL de evaluación aislada):

```bash
EVALUATION_MODEL=ehr-local:v1 EVALUATION_OLLAMA_URL=http://127.0.0.1:11435 \
  EVALUATION_THRESHOLD=-3 EVALUATION_OUTPUT="$PWD/data/system-new.json" make eval-system
```

Validación adicional local: 427 pruebas de backend, 2 optativas omitidas y 94,25 % de
cobertura con ramas; Ruff y mypy; 18 pruebas UI y tres recorridos de navegador contra
API/PostgreSQL. La PR vuelve a comprobar el commit integrado con las dependencias
actuales, TLS, recuperación cifrada, rollback y onboarding independiente. El stack
CPU real se valida en el workflow de evaluación explícita, separado de la CI rutinaria
según AGENTS.md, y es requisito previo a publicar imágenes.

La comprobación de calidad en CI sobre `f783128` incorpora las pruebas de calentamiento:
**430 aprobadas, 2 optativas omitidas y 95,25 % de cobertura con ramas**, con Ruff y
mypy correctos ([ejecución](https://github.com/jaisato/enterprise-hybrid-rag/actions/runs/42899467137)).

En CI se detectó además que Docker rechaza una cuota de cuatro CPU en un daemon
de dos CPU. El arranque ahora adapta la cuota al daemon; el perfil CPU usa una sola
generación simultánea para reducir su memoria. El perfil GPU conserva dos.

El segundo ensayo de CI mostró que la primera consulta en dos CPU agotaba los
60 segundos durante el procesamiento inicial del prompt. El provisionador ahora
prepara y verifica ese contexto antes de habilitar la API y mantiene el modelo residente.
Los límites de tiempo de las consultas siguen siendo 60 segundos. La reproducción
local con cuota de **dos CPU** pasó tras la corrección: respuesta HTTP en 24,6 s y
recorrido SSE con fuente OCR en 23,0 s, además de permisos, versiones y abstención.

## Pendientes que conserva esta entrega

- Relevancia semántica y abstenciones incorrectas fuera del corpus medido; modo
  abstractivo exige evaluación propia. Los documentos autorizados también pueden errar.
- Pruebas con documentos empresariales representativos y carga sostenida del destino.
- Los dos avisos opcionales pendientes el 10 de noviembre se corrigen el día 11
  [retirando Ragas y DiskCache](../deploy/dependency-review.md); los resultados anteriores
  conservan sus dependencias y métricas históricas.
- Despliegue remoto, dominio, presupuesto y custodia externa de copias si se decide
  publicar el servicio. No son necesarios para utilizarlo localmente.
