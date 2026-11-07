# Respuestas por SSE — fase 5d

`POST /v1/tenants/{tenant_id}/answers/stream` recibe la misma credencial Bearer y el mismo JSON que [answers](answers.md). La autenticación, recuperación y preparación ocurren antes de abrir el flujo: errores de entrada, autorización e índice conservan su estado HTTP habitual.

Tras abrirlo, responde `200`, `Content-Type: text/event-stream`, `Cache-Control: no-store`, `X-Accel-Buffering: no` y `X-Request-ID`. La secuencia es:

1. `progress`: `{ "stage": "generating", "request_id": "…" }`.
2. Comentarios `: keepalive` cada 10 segundos mientras se espera.
3. `answer`: el objeto completo de respuesta, incluidas citas o abstención, después de validar salida y revalidar permisos.
4. `done`: final satisfactorio. Una abstención también finaliza así.

En caso de error posterior a las cabeceras, `error` sustituye a `answer`/`done`, con `request_id`, `status_code` y un detalle seguro. El estado HTTP sigue siendo 200; el consumidor debe manejar ese evento. No se emiten deltas de tokens del LLM: la respuesta se retiene hasta comprobar todas las citas. Los campos se serializan como JSON para impedir que saltos de línea del texto creen eventos SSE falsos. IDs de evento: `{request_id}:1`, `:2`, `:3`.

Usar `fetch` con POST y leer `response.body` incrementalmente, separando marcos por una línea vacía, o `curl -N` para diagnóstico. El `EventSource` nativo del navegador no permite este contrato POST/Bearer. El consumidor debe admitir fragmentos de transporte arbitrarios (un marco puede llegar en varios bloques) y comentarios sin `data`. Una conexión que termina sin `done` ni `error` está interrumpida; no se debe presentar una respuesta parcial como terminada. No hay historial ni reanudación por `Last-Event-ID`; un reintento explícito es una consulta nueva y puede generar coste.

Se escucha `http.disconnect` tanto en ASGI 2.3 como en 2.4. Desconexión, fallo de envío y cliente bloqueado cierran el iterador y cancelan la tarea de generación; el adaptador cierra la conexión HTTP al proveedor y libera su cupo. El cierre de recursos se protege de cancelaciones repetidas. Plazo de generación: 70 segundos; plazo total de respuesta SSE (incluido envío a un cliente lento): 90 segundos. El timeout normal del proveedor sigue siendo 30 segundos por defecto. El proveedor remoto podría continuar computando tras cerrar TCP; no se puede garantizar cancelación de su trabajo interno.

Las pruebas incluyen secuencia de eventos, abstención, errores seguros, salida no verificada, framing, heartbeat, timeout, desconexión en ambas versiones ASGI y backpressure. Una integración levanta Uvicorn y un proveedor HTTP simulado en puertos efímeros y comprueba que cerrar el cliente cancela también la conexión al proveedor antes del timeout. No se utiliza un LLM externo ni credenciales reales.
