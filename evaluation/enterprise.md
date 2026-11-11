# Documentos corporativos públicos y carga sostenida

[Resultados y límites de la medición](../docs/enterprise-validation.md).

El protocolo `enterprise-public-v1` se congeló en `5a64c10` antes de ejecutar inferencia.
Incluye cuatro PDF oficiales de Telefónica/Repsol (73 páginas) y una rasterización
controlada de una portada (una página) para probar OCR. Las fuentes, tamaños y SHA-256
están en [manifest.json](datasets/enterprise-public-v1/manifest.json). Se descargan
localmente; los PDF originales no se redistribuyen en Git. Si una fuente cambia,
la descarga falla y requiere revisar una nueva versión del corpus.

Son documentos empresariales públicos, no un corpus interno representativo del usuario
ni una evaluación jurídica. Las empresas no participan en esta validación. Los roles
y la separación en empresas son escenarios artificiales de permisos. El PDF OCR es
una transformación controlada, no un escaneo original de la organización.

## Ejecución

```bash
make local-up
make eval-enterprise
# Solo recorrido documental, sin afirmar capacidad sostenida:
VALIDATION_PROFILE=quality make eval-enterprise
```

Requiere Git, Bash, GNU Make y Docker/Compose. El código debe estar confirmado para
vincular las mediciones a un commit. Construye una imagen propia y crea un proyecto
Docker aleatorio con PostgreSQL, API, migrador, worker, indexador y runner exclusivos.
No publica puertos. Reutiliza únicamente el Ollama ya iniciado, a través de su red
Docker (`VALIDATION_MODEL_NETWORK` permite indicar otro nombre). No modifica documentos,
credenciales, cuotas ni volúmenes del stack local. Las inferencias sí comparten GPU y
caché de contexto: evitar otras consultas si se quiere reducir esa interferencia.

El script elimina solamente su proyecto y volumen de evaluación al terminar, incluso
si falla. Conserva informes, estado y logs en una carpeta privada nueva de
`data/enterprise-runs/`; no sobrescribe mediciones. No imprime credenciales.
`report.json` contiene métricas, hashes y localizadores; `answers.private.json` permite
revisar las respuestas completas localmente y no se publica. `resources.jsonl` guarda
muestras de recursos de los contenedores de evaluación aproximadamente cada minuto.

## Controles y objetivos fijados

- Subida HTTP de los PDF completos, extracción e indexación reales; la política de
  privacidad se publica dos veces para comprobar que solo se devuelve la versión 2.
  Son dos versiones técnicas del mismo PDF, no dos ediciones reales de esa política.
- Trece preguntas contestables y cinco controles de abstención: datos ausentes,
  documento restringido e instrucción adversarial. Se comprueban términos esperados,
  documento/página de la cita y procedencia OCR. Es una comprobación automática
  conservadora de hechos/localizadores, no una puntuación Ragas ni veredicto humano.
- Cada resultado y cita debe corresponder a un fragmento vigente de una empresa y rol
  autorizados; además se prueba el rechazo HTTP 403 entre empresas.
- Diez minutos con llegadas abiertas: 0,8 búsquedas rerankeadas/s y 0,2 respuestas/s;
  un minuto de sobrecarga a 8 y 0,5/s; dos minutos de recuperación a 0,4 y 0,1/s.
  Se mantienen las cuotas predeterminadas: 30 respuestas/minuto y dos concurrentes
  por empresa. El cliente admite como máximo 16 peticiones en vuelo por endpoint.
- Se cuentan todas las llegadas ofrecidas, errores HTTP/transporte, descartes del
  cliente y retrasos de planificación, sin reintentos que oculten rechazos. Se conserva
  p50/p95 de respuestas exitosas y de todas las peticiones, consumo y ventanas por minuto.
  HTTP 200 puede contener una abstención y no equivale a una respuesta correcta.
- Objetivos exploratorios: al menos 80 % de hechos con cita esperada, todas las
  abstenciones correctas, cero fuentes no autorizadas/obsoletas; error <=1 % en carga
  normal/recuperación, p95 exitoso <=10 s en búsqueda y <=30 s en respuestas. Los rechazos
  en sobrecarga se miden por separado. Un incumplimiento conserva el informe y devuelve
  código de salida 1; no se ajustan los objetivos después de observar el resultado.

La máquina es un portátil compartido WSL, con un único proceso API limitado a dos CPU
y 1536 MiB. Esto no mide WAN, HTTPS, réplica, disponibilidad prolongada ni capacidad del
servidor remoto. El destino definitivo debe repetir su propia prueba.
