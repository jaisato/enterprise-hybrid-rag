# Proveedor de generación — fase 5b

El adaptador asíncrono llama a `POST {LLM_BASE_URL}/chat/completions` con dos mensajes (system/user). No tiene herramientas, navegación, reintentos automáticos ni proveedor implícito. También admite `LLM_API_STYLE=ollama`, que llama a `POST {LLM_BASE_URL}/chat` con la API nativa (base terminada en `/api`). El valor inicial `openai` mantiene Chat Completions.

En `.env`, configurar **ambos** `LLM_BASE_URL` (incluido el prefijo `/v1` del servidor) y `LLM_MODEL`. `LLM_API_KEY` es opcional para servidores locales y se envía solo como Bearer al destino configurado. Compose pasa estas variables únicamente a la API. El nombre del modelo lo decide el operador: no se descarga un LLM ni se usa una cuenta automáticamente. Los fragmentos recuperados se enviarán a ese proveedor al generar respuestas; elegir un destino adecuado para esos documentos. Usar HTTPS para servicios remotos; HTTP permite servidores de la red local. El destino no acepta credenciales incrustadas, query ni fragmento y no puede elegirlo el cliente de una consulta.

| Variable | Valor inicial | Límite |
|---|---|---|
| `LLM_TIMEOUT_SECONDS` | 30 | 1–60 segundos, plazo total |
| `LLM_MAX_OUTPUT_TOKENS` | 1024 | 128–4096 |
| `LLM_MAX_CONCURRENCY` | 2 | 1–8 por proceso API; saturación falla inmediatamente |
| `LLM_TOKEN_PARAMETER` | `max_completion_tokens` | También `max_tokens` para servidores locales compatibles |
| `LLM_JSON_MODE` | `true` | Envía `response_format: {type: json_object}`; desactivar si el servidor no lo admite |

Se limita la entrada a 32 000 caracteres y la respuesta HTTP a 256 KiB. Se rechazan respuestas comprimidas, redirecciones, contenido ausente, múltiples alternativas, salida truncada, refusals y llamadas a herramientas. Una cancelación cierra la respuesta HTTP y libera la capacidad local; el proveedor remoto podría seguir computando/cobrando según su implementación. El cliente se cierra al terminar la aplicación, incluso si después debe cerrarse la base de datos. Los errores de proveedor no incluyen cuerpo, clave ni texto de la consulta.

El contrato se basa en la [referencia oficial de Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create). JSON mode requiere una instrucción explícita para generar JSON y no garantiza un esquema: la etapa 5c debe validar el resultado antes de publicarlo. Los parámetros y modelos admitidos dependen del servidor; no se presupone compatibilidad universal con cualquier API de generación. El [stack local completo](local-docker.md) incluye un LLM real verificado por digest. Las pruebas unitarias de transporte usan un servidor simulado determinista, incluyendo timeout, cancelación, saturación, errores, redirecciones y cuerpos inválidos.


## Perfil Docker completo

`compose.local.yaml` configura Ollama nativo, `ehr-local:v1` derivado de Qwen3 4B,
`think=false`, temperatura 0,7, top_p 0,8, top_k 20, seed 20261110 y contexto 8192.
`OLLAMA_GO_TEMPLATE=1` obliga también al motor CPU de Ollama 0.32.6 a usar nuestra
plantilla (de lo contrario usa la Jinja del GGUF), según su
[configuración versionada](https://github.com/ollama/ollama/blob/v0.32.6/envconfig/config.go#L217). El provisionador fija una plantilla
ChatML sin razonamiento, con el bloque `<think>`
cerrado: en las pruebas locales la plantilla del modelo base dejaba ese bloque abierto
y la salida JSON repetía la entrada. El digest de pesos, parámetros y plantilla están
en `local_models.py`; el alias se reconstruye en cada arranque y los pesos se reutilizan.
[Guía oficial de Qwen3](https://huggingface.co/Qwen/Qwen3-4B).

`LLM_REASONING_EFFORT`, `LLM_TEMPERATURE` y `LLM_SEED` son controles opcionales para
otros proveedores. En Ollama, `none` se convierte en `think=false`; temperatura y seed
van en `options`, el límite de salida es `num_predict` y JSON mode usa `format=json`.
Ambos transportes aplican los mismos límites de tamaño, plazo, cancelación y validación.
El perfil local usa `ANSWER_MODE=extractive` y umbral -3, elegido con datos de desarrollo.
El umbral no detecta por sí solo documentos maliciosos ni hechos ausentes.
