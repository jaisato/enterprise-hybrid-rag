# Actualización y rollback de aplicación

El contrato `enterprise_hybrid_rag.schema_contract` declara esquema objetivo y revisiones
legibles/escribibles. Readiness verifica ese contrato y el rol seguro. Un test contrasta
el objetivo con las migraciones empaquetadas para evitar publicar una política desfasada.
La versión actual solo acepta `0007_usage_controls`.

## Preparar y activar

Requisitos del host operador: checkout del release, uv/Python 3.12, Docker Compose,
`flock`, credenciales privadas de la aplicación y lectura GHCR. Primero comprobar CI,
publicar la imagen, preparar una copia fresca y confirmar su custodia externa según
[recovery.md](recovery.md). No reutilizar una copia antigua como si fuera previa al
cambio. Conservar el digest anterior y su configuración privada. El servicio existente
debe estar operativo y la imagen de su API debe coincidir con `APP_IMAGE` del fichero.

```bash
bash scripts/switch-release.sh /ruta/privada/.env.production enterprise-hybrid-rag-production \
  ghcr.io/jaisato/enterprise-hybrid-rag@sha256:DIGEST_NUEVO \
  /ruta/copia-fresca /ruta/custodia/checkpoint.json
```

El controlador cambia solo la imagen: rechaza diferencias entre la configuración de
API/worker/indexador y migrador existentes y la del fichero, usando el hash de servicio
de Docker Compose y normalizando únicamente la imagen. Esto incluye comandos,
entrypoint, variables, mounts, puertos, healthchecks y recursos declarados. Usar la misma
versión de Compose que creó los contenedores; no se soportan cambios manuales con
`docker update` ni sustitución de etiquetas de gestión. Cambios de secretos/proveedor/límites
requieren su propio procedimiento y copia de configuración.

El script serializa actualizaciones con un lock, valida configuración e imagen, comprueba
el esquema vivo con la identidad de runtime, inspecciona el contrato de la candidata sin
red y verifica bundle/anclaje contra la cadena actual. Exige que el objetivo de migración
sea **igual al esquema instalado**. Ejecuta entonces `upgrade head` idempotente, sustituye
solo API/worker/indexador y espera salud. El smoke comprueba permisos, OCR, recuperación,
SSE y después readiness/UI por HTTPS público con validación de certificado. Solo tras
pasar guarda el nuevo digest atómicamente, conservando permisos privados del fichero.

El script exige anclaje y su manifiesto compañero `.manifest.json` fuera del bundle
y contrasta todos los hashes con esa copia de confianza; no puede demostrar que
una ruta local tenga custodia externa. Esa custodia y la antigüedad aceptable de la copia
son responsabilidades operativas explícitas. En Coolify usar el Compose desplegable real
mediante `DEPLOY_COMPOSE_FILE`; no ejecutar simultáneamente un deploy desde su panel.
Actualizar allí el digest persistido después de la operación para evitar que el panel
vuelva a aplicar el anterior. No activar webhooks de despliegue automático paralelos.

## Fallos y rollback

Si falla el arranque o smoke, vuelve automáticamente a la imagen anterior y espera que
API/worker/indexador estén saludables. También lo intenta ante INT/TERM. No puede actuar
ante SIGKILL, caída del host o del daemon Docker; revisar la imagen efectiva y el fichero
privado al recuperar el host. Nunca ejecuta downgrade, borra volúmenes ni restaura la base
sobre datos actuales. Una avería de rollback se informa como fallo y requiere intervención.

Para volver manualmente a una revisión anterior compatible, usar el mismo procedimiento
con una imagen que incluya contrato. La revisión inicial anterior al contrato puede
restablecerse con `APP_IMAGE=... docker compose ... up --no-deps --wait api worker indexer`,
solo tras comprobar que aún funciona con el esquema instalado, repetir smoke y guardar
su digest en el fichero privado. La base conserva documentos y auditoría producidos desde
la actualización. Recuperación de datos dañados es otra operación sobre una base vacía,
con pérdida limitada por el punto de la copia y custodia, no un rollback de imagen.

## Cambios de esquema futuros

No se automatiza un cambio de esquema desconocido. Seguir expand/contract en PR separadas:

1. Diseñar la expansión aditiva y compatibilidad de lectura/escritura de ambas aplicaciones;
   probarla con sus dos imágenes, ingesta, RLS, auditoría y rollback.
2. Publicar una versión puente cuyo contrato acepte ambas revisiones. Obtener copia y
   anclaje externos; aplicar explícitamente la expansión revisada.
3. Actualizar la aplicación y observar. Mantener columnas/contratos anteriores durante la
   ventana de rollback y después retirar compatibilidad en otra release revisada.
4. Una eliminación o transformación irreversible requiere un plan específico de recuperación;
   no suponer que un `alembic downgrade` recupera datos borrados.

El controlador actual rechaza candidatos cuyo esquema objetivo cambia. Es una política
conservadora comprobada para esta release, no una afirmación de compatibilidad con futuras
migraciones aún inexistentes.

## Ensayo de dos revisiones

`scripts/test-release.sh CHECKOUT_ANTERIOR` usa dos imágenes reales: revisión de despliegue
`3fa784823d0a7d592ebe78c56a41b07201fffc53` y código actual. En un proyecto efímero carga
originales/versiones, crea copia cifrada y anclaje, rechaza un contrato incompatible,
provoca un candidato sin servidor HTTP y comprueba rollback a la revisión anterior.
Después activa la candidata válida y verifica datos, RLS y auditoría. Solo el ensayo
permite etiquetas locales y omite el endpoint público; HTTPS se prueba separadamente
con `make smoke-production`. CI reproduce el checkout anterior por SHA fijo.
