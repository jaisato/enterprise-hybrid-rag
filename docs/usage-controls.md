# Límites y actividad por empresa

Las consultas JSON y SSE consumen una admisión compartida por empresa antes de recuperar evidencia, también si la recuperación falla. El valor inicial es 30 consultas por ventana de 60 segundos, iniciada con la primera admisión. La generación dispone de dos plazas simultáneas por empresa, compartidas por todos los procesos de API; se conserva además el límite local del adaptador LLM. Una transacción breve bloquea la fila de la empresa para admitir o rechazar de forma atómica. Los límites no afectan a lectura/subida documental ni a los endpoints de búsqueda: no constituyen una protección global contra abuso HTTP.

El operador puede cambiar los valores usando su conexión de administración:

```bash
uv run --locked rag-admin limits --tenant UUID --requests-per-minute 30 --max-concurrent 2
```

Rangos: 1–600 consultas/minuto y 1–8 generaciones simultáneas. La API no permite a usuarios cambiar los límites. Las denegaciones devuelven 429 y `Retry-After` (60 s para admisión, 2 s para capacidad); después de abrir SSE, la falta de capacidad se comunica como evento `error` con estado 429. El navegador muestra un mensaje para reintentar, sin reintentos automáticos.

Las plazas se liberan al finalizar, fallar, cancelar o alcanzar el plazo de 70 segundos. Cada plaza tiene un UUID privado independiente del identificador público de petición, para liberarla incluso si se revocó la credencial. La API no mantiene conexiones de base de datos mientras espera al proveedor. La limpieza está limitada a dos segundos; una caducidad de 120 segundos recupera plazas tras una caída o una limpieza fallida. Reducir capacidad no cancela trabajos ya admitidos. Las filas de caducidades se recogen al siguiente intento de adquisición de esa empresa.

Los administradores pueden consultar:

- `GET /v1/tenants/{tenant}/observability`: agregados de las últimas 24 horas, consumo comunicado, tiempos p50/p95 de consultas y capacidad vigente.
- `GET /v1/tenants/{tenant}/audit?limit=50&before=UUID`: eventos en orden de inserción descendente, hasta 100 por página. El cursor es el UUID del último evento y solo se resuelve dentro de la empresa autorizada.
- La vista **Actividad** de la interfaz: resumen, límites y eventos recientes; conserva como máximo 500 eventos en memoria y los limpia al cambiar de espacio, cerrar sesión o perder permiso.

El backend y las funciones SQL vuelven a comprobar el rol de administrador y la empresa. No se publican secuencias/cabeceras de la cadena global ni contenido de documentos, preguntas o credenciales. Las lecturas administrativas también se auditan. La etiqueta de rol en la interfaz no concede permisos.

`reported_tokens` suma únicamente consumos recibidos del proveedor, incluyendo respuestas descartadas. `unknown_usage` cuenta generaciones intentadas sin consumo comunicado; una abstención sin evidencia o un rechazo por capacidad no añade consumo desconocido. Los eventos anteriores sin indicador de llamada ni motivo `no_evidence` se contabilizan conservadoramente como consumo desconocido. No es una estimación de coste monetario ni un presupuesto de tokens. Las consultas sin evento final pueden estar en curso, haberse iniciado antes del periodo o carecer de cierre por revocación/caída; la diferencia entre preparadas y completadas es orientativa. Los tiempos reflejan el procesamiento hasta la validación, no el tiempo de recepción de SSE por el navegador.
