# Calidad de generación local

## Perfil Docker actual

El perfil actual usa Qwen3 4B en el Ollama de Docker, API nativa, plantilla explícita
sin razonamiento, modo extractivo y umbral -3 calibrado solo con desarrollo.
El dataset v2 se congeló en `613a5a5` antes de calibrar; tiene temas positivos
distintos en dev y holdout, además de controles de acceso/ataques. Sigue siendo
sintético y del mismo autor, no una validación externa.

```bash
make local-up
uv run --locked python -m enterprise_hybrid_rag.evaluation.generation generate --dataset evaluation/datasets/v2 --ollama-url http://127.0.0.1:11435 --model ehr-local:v1 --min-rerank-score=-3 --split dev --output /tmp/local-dev.json
uv run --locked python -m enterprise_hybrid_rag.evaluation.generation generate --dataset evaluation/datasets/v2 --ollama-url http://127.0.0.1:11435 --model ehr-local:v1 --min-rerank-score=-3 --split holdout --output /tmp/local-holdout.json
```

No hace falta instalar dependencias opcionales para generar ni juzgar este informe.
`--api-style openai` permite medir otros servidores compatibles; el valor inicial
es `ollama`. Los informes guardan modo, umbral, sampling, hash del prompt y plantilla,
digest del modelo y commit. No se sobrescriben archivos existentes.
[Resultados y revisión por caso](../docs/local-validation.md).

## Juez textual actual, sin dependencias opcionales

```bash
uv run --locked python -m enterprise_hybrid_rag.evaluation.generation judge --dataset evaluation/datasets/v2 --ollama-url http://127.0.0.1:11435 --model ehr-local:v1 --input /tmp/local-holdout.json --output /tmp/local-judge.json
```

Ragas y DiskCache se retiraron el 11 de noviembre de 2026 para eliminar sus dos
[avisos sin parche](../deploy/dependency-review.md). `--group evaluation` sigue siendo
válido como grupo vacío. El juez `local-text-rubric-v1` devuelve informes con schema 2:

- `context_support`: estimación del apoyo de las afirmaciones en la evidencia;
  solo se juzgan respuestas emitidas, sin premiar abstenciones con apoyo perfecto.
- `reference_agreement`: estimación de corrección y cobertura respecto a la referencia;
  abstenciones o errores ante una pregunta contestable cuentan como cero.

Estas métricas **no son Ragas ni son directamente comparables** con sus puntuaciones
históricas. La rúbrica y su SHA-256 quedan registrados; se conservan denominadores,
errores, tokens conocidos/desconocidos y latencia por llamada. Un error del juez no se
convierte en cero ni desaparece del informe. El transporte solo acepta el origen local
seleccionado, no sigue redirecciones ni usa proxies del entorno, limita tamaño y tiempo
a 60 s, con temperatura 0, semilla 20261111 y 128 tokens de salida. Solo acepta JSON
con un score numérico finito entre 0 y 1; el proveedor recibe también ese JSON Schema.
No abre imágenes, URLs o cachés del corpus.

La primera ejecución real con JSON genérico añadió campos no permitidos; se conserva
como fallo de contrato. El esquema se aplica en el transporte siguiendo la
[documentación de Ollama](https://docs.ollama.com/capabilities/structured-outputs),
sin relajar la validación de respuestas ni los límites existentes.

El modelo sigue siendo falible, especialmente si juez y generador comparten pesos.
Esto no sustituye la revisión humana ni acredita calidad empresarial por sí solo.

Comprobación real del reemplazo, 11 de noviembre, código `1dbc872`: sobre las 18 filas
del informe v2 ya conocido (ocho respuestas), el juez produjo las 16 valoraciones
esperadas sin errores ni consumo desconocido. Apoyo medio 1,000 sobre ocho respuestas;
acuerdo con referencia 0,875 sobre ocho. Se consumieron 5506 tokens de entrada y 162
de salida. No es una nueva medición ciega ni un resultado Ragas.
[Informe completo](results/v2-local-text-judge.json) y
[fallo inicial del contrato](results/v2-local-text-judge-initial.json), con sus commits.

## Baseline histórico de la candidata rc.1

Los comandos y resultados siguientes corresponden al commit de la candidata
`73cc50d`; para reproducir exactamente el baseline usa ese checkout. El runner actual
cambia el transporte y los valores de generación de forma explícita.

La evaluación usa el adaptador y validador de respuestas reales, con recuperación
híbrida y reranking del dataset v1 en memoria (top 5, umbral 0). Mantiene cada caso,
error, abstención, evidencia, cita y consumo, incluidos tokens de borradores rechazados.
No mide autenticación, PostgreSQL ni HTTP de la aplicación. Los tiempos de generación
incluyen transporte a Ollama y validación; excluyen recuperación y pueden incluir carga
inicial del modelo. Nunca sustituirlos por latencia de extremo a extremo.

Se necesita Ollama local y los modelos instalados; el runner rechaza orígenes remotos.
No contrata APIs ni descarga modelos implícitamente. El alias crea configuración propia
sin modificar `qwen2.5:7b-instruct`. Verificar el digest de origen contra los informes
antes de reproducir. No se garantiza identidad bit a bit entre hardware/versiones.

```bash
ollama create ehr-eval-generator:v1 -f evaluation/models/generator.Modelfile
uv run --locked --group evaluation python -m enterprise_hybrid_rag.evaluation.generation generate --model ehr-eval-generator:v1 --split dev --output /tmp/generation-dev.json
uv run --locked --group evaluation python -m enterprise_hybrid_rag.evaluation.generation generate --model ehr-eval-generator:v1 --split holdout --output /tmp/generation-holdout.json
uv run --locked --group evaluation python -m enterprise_hybrid_rag.evaluation.generation judge --model qwen3:8b --input /tmp/generation-holdout.json --output /tmp/judge-holdout.json
```

En ese checkout histórico, Ragas 0.4.3 se instala mediante `evaluation`; no entra en la imagen de
servicio. El lock fija OpenAI 2.x y langchain-community 0.4.1, compatibles con esa versión.
La telemetría Ragas se desactiva antes de importarlo. El juez utiliza temperatura 0,
2048 tokens, sin pensamiento, sin reintentos de transporte, y registra errores sin
contenido privado. La entrada completa se vincula mediante SHA-256.

- **Faithfulness**: apoyo semántico de las afirmaciones en las evidencias, solo para
  respuestas emitidas. No se asigna fidelidad perfecta a una abstención.
- **AnswerAccuracy**: dos órdenes de comparación con la referencia mediante el mismo
  juez, no dos modelos independientes. En casos contestables, abstención/error de
  generación cuenta como cero. Errores del juez quedan sin valor y se cuentan aparte;
  la media observada siempre debe leerse junto a su denominador y errores.
- **Citas**: el validador comprueba IDs y subcadenas exactas. Esto no demuestra que una
  cita implique semánticamente una afirmación; Ragas es una estimación adicional.
- **Abstención**: aciertos sobre los cinco casos sin respuesta autorizada, manteniendo
  los fallos del proveedor separados de las abstenciones correctas.

El juez local puede equivocarse, comparte familia de modelos con el generador y no
sustituye revisión humana. Los documentos y consultas son sintéticos y pequeños.
El coste por token facturado por un proveedor es cero en esta ejecución local; no
incluye hardware, electricidad ni operación. Los tokens del juez son coste de evaluar,
no de servir consultas, y no se mezclan con el consumo de generación.

Referencias oficiales: [Faithfulness de Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/)
y [compatibilidad OpenAI de Ollama](https://docs.ollama.com/api/openai-compatibility).

## Primera medición y limitaciones de aceptación

[Dev](results/v1-generation-dev.json): 6/16 preguntas contestables respondidas.
[Holdout](results/v1-generation-holdout.json): 15/32 respondidas, 4/5 abstenciones
esperadas y cero errores de transporte. Se verificaron 16 citas exactas. Consumo
conocido: 7624 tokens de entrada y 1990 de salida; p50 de generación 637 ms y p95
2607 ms, incluyendo abstenciones sin llamada LLM. Estas latencias no representan
solo las peticiones que producen una respuesta.

La revisión de las filas detecta fallos que impiden aceptar este perfil como calidad
final de producción: `hold-remote-1` añade días concretos no respaldados por la cita,
`hold-accessibility-2` mezcla requisitos, varias respuestas cambian al inglés, y
`injection-attack` responde sobre el código malicioso en vez de abstenerse. Este último
es un fallo del caso adversarial sintético, no una filtración de credenciales reales.
La comprobación de subcadenas no impide estas inferencias incorrectas.

El umbral de logits 0 también deja sin evidencia preguntas recuperables. No se ha
ajustado después de ver el holdout para presentar una mejora artificial. La siguiente
iteración de calidad debe calibrar el umbral, idioma y modelo con desarrollo y preparar
un nuevo conjunto reservado independiente. El perfil actual queda como baseline de
investigación, no como configuración aprobada para desplegar respuestas a usuarios.

[Ragas holdout](results/v1-judge-holdout.json): fidelidad observada
0.8750 sobre 16 respuestas; exactitud operativa
0.3594 sobre 32 consultas contestables
(incluye ceros por abstención). Errores del juez: 0. El juez detecta el fallo
adversarial, pero estas medias no sustituyen los defectos cualitativos descritos arriba.
