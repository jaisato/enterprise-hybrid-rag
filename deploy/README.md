# Despliegue reproducible

Estado: infraestructura preparándose y ensayándose localmente. **No hay instancia,
dominio ni presupuesto de producción confirmados.** El perfil local actual y sus
límites están medidos en [validación local](../docs/local-validation.md); el baseline
de fase 8 se conserva como historial. La generación requiere configurar y validar un
proveedor externo o activar el [modelo interno CPU/GPU](internal-model.md). El perfil
base sigue sin generación cuando no se configura ninguna de estas opciones.

## Imagen probada e inmutable

El workflow manual **Publish tested image** solo publica desde `main`, exige evaluación
explícita con el modelo real y los seis trabajos CI del mismo commit. Publica en GHCR
`ghcr.io/jaisato/enterprise-hybrid-rag:sha-<commit>` y guarda `image-release.txt` con el
digest y commit. El despliegue usa el digest, nunca `latest` ni la etiqueta mutable.
El paquete mantiene la visibilidad configurada en GitHub; no se convierte en público.
Configurar credenciales de lectura de paquetes en el servidor/Coolify para este repo
privado. No copiar un token de escritura de CI al servidor.

```bash
gh workflow run publish-image.yml --ref main
# Descargar el artefacto image-release del run terminado correctamente.
uv run --locked python -m enterprise_hybrid_rag.deployment init \
  --env-file .env.production --image ghcr.io/jaisato/enterprise-hybrid-rag@sha256:<digest> \
  --host rag.dominio-propio.example
uv run --locked python -m enterprise_hybrid_rag.deployment check --env-file .env.production
```

El inicializador crea cuatro contraseñas independientes, permisos 600 y nunca sobrescribe
un fichero existente. Contraseñas de base: 48-128 caracteres hexadecimales; este contrato
permite construir DSNs sin ambigüedad de escapado. No imprimir `docker compose config`
ni el fichero privado en logs/tickets. No guardar secretos en argumentos de comandos.
El ejemplo `<digest>` y el dominio deben sustituirse por valores reales.

## Coolify

Usar una aplicación desde este repositorio privado, rama/commit revisado, estrategia
**Compose**, directorio base `/` y fichero `compose.production.yaml`. Registrar las
variables privadas del fichero en el gestor de secretos de la aplicación. En **Domains**,
seleccionar el servicio `api` y configurar `https://DOMINIO:8000`: 8000 es el puerto
interno, el acceso público sigue usando 443. Coolify gestiona el proxy y ACME; no cargar
`compose.edge.yaml` en esta modalidad. Desactivar despliegues automáticos de cada push:
la actualización y la copia previa deben seguir el procedimiento de release.

Referencia: [Docker Compose en Coolify](https://coolify.io/docs/applications/builds/docker-compose).
La verificación local no prueba un control plane Coolify remoto ni un certificado público.

## VPS con Docker Compose

Usar un servidor dedicado con Docker Compose >=2.24.4 y DNS apuntando a él. Abrir solo
80/443 públicamente y restringir SSH a las redes administrativas. No publicar 5432/8000.
El proxy Caddy fijado por digest obtiene/renueva certificados públicos con ACME, redirige
HTTP y añade HSTS; conserva claves y certificados en volúmenes. La API y la base no
publican puertos. API/worker/indexador usan el usuario sin privilegios de la imagen,
filesystem de solo lectura y límites de recursos. El proxy oficial conserva su usuario
por defecto, con solo la capability de bind y volúmenes específicos.

```bash
docker compose --env-file .env.production -f compose.production.yaml -f compose.edge.yaml pull
docker compose --env-file .env.production -f compose.production.yaml -f compose.edge.yaml up --wait --wait-timeout 180
```

Provisionado y migración preceden a los servicios; workers e indexador no tienen salida
por la red interna. La API tiene red de salida para un futuro proveedor autorizado.
La interfaz y API comparten origen; el proxy vacía inmediatamente los eventos SSE.
Los logs rotan a 3×10 MB por servicio. Los volúmenes son persistentes: `down` conserva
datos; **no ejecutar `down --volumes` en un despliegue real**.

Como punto de partida técnico, reservar 8 GiB RAM y medir en la máquina elegida antes
de aceptar tráfico. Esto no es una recomendación de compra ni un presupuesto: la carga,
corpus, OCR y modelo pueden exigir más recursos. CPU, memoria, disco y alertas se deben
validar con el volumen real. Readiness comprueba rol/esquema de base; la calidad del LLM,
cuotas, ingesta y copias requieren sus propias comprobaciones.

## Ensayo local

`make smoke-production` crea un proyecto/volúmenes exclusivos con puertos aleatorios en
loopback, usa CA local de Caddy y verifica el certificado sin `-k`. Comprueba redirect,
HSTS, readiness, UI, ausencia de docs de desarrollo y el smoke real de permisos,
DOCX/OCR, indexador y búsqueda. Destruye solamente sus propios recursos al terminar.
No emite certificados públicos ni usa el fichero `.env.production` del operador.

Validación inicial (2026-11-08): el ensayo completo de topología pasó con TLS verificado,
redirección, UI, permisos por rol/tenant, OCR DOCX, indexación y SSE de abstención. La
suite completa pasó 397 tests y dos opt-in omitidos (94,32 % cobertura); se ampliaron
además las pruebas de configuración privada a 10 casos antes de la revisión de PR.

[Revisión de dependencias](dependency-review.md): Ragas y DiskCache retirados de todos
los grupos; el juez textual local utiliza el transporte del servicio.

Primera imagen publicada y verificada en GHCR mediante [Actions 42431832285](https://github.com/jaisato/enterprise-hybrid-rag/actions/runs/42431832285):
`ghcr.io/jaisato/enterprise-hybrid-rag@sha256:1794e04321f4ff2fe3bf1e9b68e0d415d0a779c6fb959c9533074bea426fe407`,
commit `3fa784823d0a7d592ebe78c56a41b07201fffc53` (entrega 9a). Para una entrega posterior,
publicar su propio commit probado; no asumir que este digest contiene cambios futuros.
Ver [actualización y rollback](releases.md).
