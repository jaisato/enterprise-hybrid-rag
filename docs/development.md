# Desarrollo en Ubuntu / WSL2

El daemon Docker debe ejecutarse dentro de Ubuntu. Este proyecto utiliza Docker Engine y el plugin Compose; no requiere Docker Desktop.

## Comprobaciones previas

```bash
uname -r
systemctl is-active docker
docker info
docker compose version
uv --version
```

Si Docker no está instalado, sigue la [guía oficial para Ubuntu](https://docs.docker.com/engine/install/ubuntu/). WSL admite [systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd). La cuenta debe tener acceso autorizado al socket del daemon; no cambies sus permisos a `666`.

Mantén el repositorio en el sistema Linux, por ejemplo `~/projects/enterprise-hybrid-rag`. `make bootstrap` crea `.env` solo si no existe y ejecuta `uv sync --locked`. No modifica instalaciones globales ni la configuración de WSL.

## Ciclo de desarrollo

`make dev` arranca los contenedores y espera a que estén saludables. `make logs` sigue sus logs y `make smoke` consulta ambas rutas de salud. El contenedor de la API usa un usuario sin privilegios, filesystem de solo lectura y un `/tmp` temporal.

Para recarga automática en el host, levanta solo PostgreSQL con `docker compose up -d --wait db` y ejecuta `make run`. Si cambias `DATABASE_PORT` o las credenciales de Compose, actualiza también `DATABASE_URL` en `.env`. Los caracteres reservados de contraseñas necesitan codificación URL; la interpolación sencilla de Compose está destinada únicamente a las credenciales locales del ejemplo.

`make down` conserva los datos. La imagen PostgreSQL ejecuta `docker/postgres/init.sql` solo al inicializar un volumen vacío. Los cambios de esquema posteriores utilizarán migraciones, previstas para la fase 2.

## Tests

`make test` no necesita servicios. `make coverage` levanta PostgreSQL en un proyecto Compose separado, con almacenamiento efímero, ejecuta unitarios e integración y elimina ese contenedor al terminar, incluso si un test falla.

El puerto de integración es `55433`; puede cambiarse con `TEST_DATABASE_PORT=55434 make coverage`. El nombre del proyecto de tests se fija explícitamente para no heredar `COMPOSE_PROJECT_NAME`; puede personalizarse mediante `TEST_COMPOSE_PROJECT_NAME`. Para suites simultáneas, usa nombres y puertos de tests distintos. La API y base de desarrollo usan `8000` y `55432`; se pueden configurar en `.env`.

## Configuración y secretos

La aplicación requiere `DATABASE_URL` con esquema `postgresql+asyncpg`. `APP_ENV` acepta `development`, `test` o `production`; las rutas de documentación solo se habilitan en desarrollo. El plazo total de readiness es configurable entre más de cero y 30 segundos.

La base local usa el usuario de inicialización para simplificar esta fase. La separación entre usuarios de migración y aplicación, los permisos y RLS son requisitos de la fase 2 antes de admitir documentos reales. Compose actual es exclusivamente de desarrollo; el despliegue de producción se implementará en la fase 9.
