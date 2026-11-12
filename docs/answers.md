# Respuestas con fuentes — fase 5c

`POST /v1/tenants/{tenant_id}/answers`, con la credencial Bearer habitual:

```json
{"query": "¿Cuántos días de vacaciones corresponden?", "top_k": 5}
```

`document_ids` permite restringir documentos. `query` admite 1–1000 caracteres; `top_k`, 1–8. La API aplica recuperación híbrida y reranking local obligatorios sobre hasta 20 candidatos. Solo envía al LLM los fragmentos autorizados de las versiones activas cuya puntuación de reranking alcanza `ANSWER_MIN_RERANK_SCORE` (0 por defecto). Este logit no es una probabilidad ni demuestra que el fragmento responda a la pregunta; el umbral necesita calibración sobre el corpus real. El proveedor se configura como describe [generation-provider.md](generation-provider.md).

Una respuesta `answered` incluye `request_id`, `mode`, `answer`, `claims`, `model` y, si el proveedor los informa, `usage`. Cada afirmación tiene citas con `source_id` (fragmento), `document_id`, `version_id`, número de versión, título, localizador original (página, párrafo, tabla u OCR) y cita textual. El servidor deriva esos metadatos de los fragmentos recuperados. Los marcadores `[1]`, `[2]` de `answer` remiten a las afirmaciones en orden; un cliente puede mostrar sus citas y abrir el origen.

En el modo inicial `ANSWER_MODE=extractive`, el LLM devuelve solamente
`{"abstain": false, "sources": ["S1"]}`: selecciona hasta cuatro etiquetas distintas
entre `S1`…`S8`, locales a esa petición. El transporte envía el JSON Schema y el
servidor vuelve a validar estructura, tipos, cardinalidad y pertenencia. Rechaza
etiquetas inexistentes, repetidas, texto añadido y combinaciones contradictorias.
La abstención exige `{"abstain": true, "sources": []}`. El servidor construye cada
afirmación y cita con el fragmento original completo, sin pedir al modelo que lo
copie, y resuelve UUID, versión y localizador desde las fuentes autorizadas.
La respuesta HTTP/SSE y la etiqueta «Extractos literales» no cambian.

`ANSWER_MODE=abstractive` mantiene explícitamente el contrato de afirmaciones y citas
textuales. Rechaza IDs ajenos y citas que no sean subcadenas exactas. Los JSON históricos
sin `mode` se interpretan como abstractive. Proveedores con JSON desactivado reciben
el mismo prompt; la validación del servidor sigue siendo obligatoria.

Sin evidencia no se llama al LLM. Si el modelo se abstiene o su salida no valida,
devuelve `status: "abstained"`, una frase fija y
`reason: no_evidence | model_abstained | unverified_output`. Los errores del proveedor
siguen siendo `503`, sin convertirlos en falta de evidencia.

**Alcance de la verificación:** existencia, autorización, versión y literalidad.
El modo extractivo evita añadir hechos del borrador, pero no prueba relevancia ni
veracidad del documento y no elimina toda inyección. El modo abstractivo tampoco
prueba que una cita implique la afirmación. [Resultados medidos](local-validation.md).
Pregunta y documentos son datos no confiables; el modelo no tiene herramientas.
La UI representa respuesta y fuentes como texto, sin ejecutar HTML ni recursos remotos.

La recuperación y la comprobación final usan transacciones cortas separadas: no se reserva una conexión mientras responde el LLM. Antes de publicar, se vuelven a verificar credencial, pertenencia, permisos, versión activa y contenido de **todos** los fragmentos enviados. Una revocación devuelve `401`/`403`; un cambio de fuentes devuelve `409` sin respuesta ni citas. Esta comprobación refleja el estado al consultar la base de datos; no puede retirar datos que ya se enviaron al proveedor antes de una revocación posterior.

La migración `0004_answer_audit` añade eventos `answers.request` (preparación autorizada/denegada) y `answers.complete` (comprobación final), correlacionados por `request_id`. No guardan pregunta, contexto ni salida. Si la generación falla o se cancela, queda la preparación sin finalización; el registro detallado de fallos corresponde a fase 7. Una credencial ya inválida no puede insertar una auditoría como ese actor. El downgrade a `0003_hybrid_retrieval` conserva los eventos históricos.

Pruebas deterministas cubren permisos antes de construir contexto, abstención, citas inventadas, salida de instrucciones maliciosas, errores, revocación de token/miembro/documento y cambio de versión durante la generación, además de liberar el pool durante la espera.
