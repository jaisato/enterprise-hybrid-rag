# Calidad de generación local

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

Ragas 0.4.3 se instala solo mediante el grupo `evaluation`; no entra en la imagen de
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
