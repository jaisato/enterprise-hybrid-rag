# Producción con modelo incluido

El perfil opcional `compose.model.yaml` añade Ollama y el aprovisionado del modelo
Qwen3 4B fijado por digest. El servicio no publica puertos al host: API y modelo se
comunican dentro de Docker. Ollama dispone de salida para descargar pesos; los
documentos y preguntas se procesan en el servidor. Se desactivan sus modelos cloud.
Esto prepara una topología desplegable; no acredita calidad empresarial, capacidad
de un VPS ni una puesta en servicio remota.

## Arranque

Crear el entorno privado con una imagen inmutable probada y el dominio real según
[la guía de despliegue](README.md). Configurar previamente DNS y acceso al registro.
Desde el checkout del mismo commit que la imagen:

```bash
docker compose --env-file .env.production -p ehr-production \
  -f compose.production.yaml -f compose.edge.yaml -f compose.model.yaml pull
docker compose --env-file .env.production -p ehr-production \
  -f compose.production.yaml -f compose.edge.yaml -f compose.model.yaml \
  up --wait --wait-timeout 1800
```

El primer arranque descarga los pesos en `production-models`, verifica su digest,
crea la plantilla revisada y calienta el modelo antes de iniciar la API. El volumen
persiste entre reinicios. Un digest inesperado impide el arranque. No usar
`down --volumes` en producción. La imagen de aplicación no incluye Ragas, DiskCache
ni herramientas de pruebas.

Para NVIDIA, el servidor debe tener ya configurado NVIDIA Container Toolkit y una
GPU compatible. Añadir `-f compose.model-gpu.yaml` a ambos comandos. El perfil CPU
es la base; el overlay GPU solicita `gpus: all` y permite dos inferencias paralelas.
No modifica controladores ni la configuración del daemon. No cambiar el perfil en
una actualización de aplicación: tratarlo como cambio separado de configuración.

Ollama tiene un límite de 8 GiB y dos CPU por defecto (`OLLAMA_CPUS` permite ajustar
CPU); API, PostgreSQL, worker e indexador tienen límites adicionales. Dimensionar
el host a partir de la suma, del sistema operativo y de mediciones propias; los
8 GiB orientativos de la topología sin LLM no bastan para reservar todos estos
límites. La GPU no sustituye la RAM del host. El tiempo de descarga inicial depende
de la red. Este perfil fija modelo, plantilla y parámetros: no combina valores
`LLM_*` de un proveedor externo con la configuración interna.

En Coolify, usar Compose de producción más el overlay de modelo, sin el proxy
`compose.edge.yaml`; el proxy lo proporciona Coolify. La configuración concreta del
control plane debe comprobarse en el destino y todavía no se ha ensayado remotamente.

## Copias y actualización

Los scripts de operación aceptan `DEPLOY_MODEL=cpu` o `DEPLOY_MODEL=gpu` para cargar
los mismos overlays. Mantener este valor en cada invocación; por defecto siguen
usando el proveedor externo. Por ejemplo:

```bash
DEPLOY_MODEL=cpu bash scripts/backup.sh .env.production ehr-production \
  /ruta/a/nueva-copia age1DESTINATARIO_PUBLICO
DEPLOY_MODEL=cpu bash scripts/switch-release.sh .env.production ehr-production \
  ghcr.io/jaisato/enterprise-hybrid-rag@sha256:DIGEST_CANDIDATO \
  /ruta/a/copia /ruta/a/anclaje-confiable.json
```

Sustituir los marcadores por valores reales. La restauración usa el mismo selector
y conserva las garantías de destino vacío de [recuperación](recovery.md). Las copias
cifradas incluyen datos de aplicación; los pesos son reproducibles por digest y se
descargan de nuevo si se pierde su volumen. Las claves, certificados y custodia de
anclajes requieren el procedimiento operativo descrito en las guías.

`switch-release.sh` sigue limitado a imágenes compatibles con el mismo esquema y
la misma configuración. Actualiza API/worker/indexador y deja el modelo verificado
en ejecución. Una modificación de pesos, plantilla o `model-init` exige un ensayo
y una intervención de configuración independientes; no es un rollback de aplicación.

## Ensayo explícito

```bash
SMOKE_LOCAL_MODEL=1 make smoke-production
```

Construye una imagen local en un proyecto aislado, descarga sus propios pesos CPU
y usa las restricciones de producción: filesystem de solo lectura, redes internas,
límites y capacidades reducidas. Verifica TLS con CA local, redirección/HSTS/UI,
OCR, ingesta, búsqueda, versiones, citas, generación real y SSE. Los recorridos de
generación llaman a la API por la red interna; TLS se comprueba por separado en el
proxy. No prueba certificados públicos ni conectividad desde Internet. Limpia solo
los recursos de este ensayo.

El workflow manual `Local model evaluation` ejecuta este ensayo junto al stack
local CPU. `Publish tested image` exige ambos y la CI del commit exacto. Las PR
ordinarias mantienen su smoke determinista sin descargar un LLM.

Ensayo local del 11 de noviembre de 2026 sobre `9942c8b`: correcto con CPU y volumen
de pesos nuevo, incluyendo TLS verificado, OCR, publicación de versiones, cuatro
búsquedas concurrentes, generación real, cita vigente, SSE con fuente OCR y permisos.
Se eliminaron sus recursos aislados al terminar. Esto no acredita un despliegue
remoto; la calidad y capacidad empresarial deben evaluarse por separado.
