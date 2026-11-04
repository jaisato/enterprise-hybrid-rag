# Validación de la fase 1

## Entorno comprobado

- Ubuntu 24.04 en WSL2, Docker Engine nativo y Docker Compose.
- Python 3.12 y dependencias fijadas en `uv.lock`.
- PostgreSQL 17 con pgvector, imagen fijada por digest.

## Resultados locales

- Ruff: sin errores de lint ni formato.
- mypy estricto: cuatro módulos verificados, sin errores.
- pytest: **24 tests aprobados**, sin advertencias.
- Cobertura: **75/75 líneas y 2/2 ramas**, 100 % del código existente en esta fase; umbral mínimo configurado del 90 %.
- Integración: consulta real de PostgreSQL y distancia entre vectores con pgvector.
- Imagen Docker: construcción correcta, usuario sin privilegios y arranque saludable.
- Smoke HTTP: `/health/live` y `/health/ready` devuelven `200`.
- `.env` local generado con permisos `600` y excluido de Git y del contexto Docker.

La cobertura corresponde a la base de la aplicación, no al motor RAG futuro. Las funcionalidades de las fases 2–10 todavía no están implementadas.

## Verificación de entrega

- [x] Repetir el arranque y los controles desde un clon limpio.
- [x] Comprobar los dos jobs de GitHub Actions en la PR.

Comandos reproducibles: `make bootstrap`, `make check`, `make dev`, `make smoke`. Los tests usan una base efímera independiente y nunca utilizan el volumen de desarrollo.

### Clon limpio e aislamiento comprobados el 2026-11-04

Se clonó la rama `phase/01-foundation` en un directorio temporal sin `.env` ni entorno Python previos. `make bootstrap` instaló las dependencias bloqueadas y creó la configuración local; `make dev` construyó la imagen y arrancó ambos servicios saludables. `make smoke` confirmó HTTP 200 en liveness y readiness.

Con el stack de desarrollo activo y `COMPOSE_PROJECT_NAME` definido, se ejecutó `make check` con un `TEST_COMPOSE_PROJECT_NAME` diferente y puertos separados. Las 22 pruebas pasaron con cobertura del 100 %. Tras eliminar la base efímera de tests, la base de desarrollo conservaba su ID de contenedor, seguía en ejecución y ambos endpoints de salud continuaban respondiendo correctamente.

El clon no presentó cambios en archivos versionados. Los contenedores, redes y el volumen creados para esta comprobación se eliminaron al terminar.

### GitHub Actions comprobado el 2026-11-04

La [PR #1](https://github.com/jaisato/enterprise-hybrid-rag/pull/1) publica la fase 1 contra `main`. En la [ejecución de CI 41798234073](https://github.com/jaisato/enterprise-hybrid-rag/actions/runs/41798234073), correspondiente al código del commit `9139a9c`, terminaron correctamente ambos jobs:

- `Quality and coverage`: instalación bloqueada, `make check` y publicación del informe de cobertura.
- `Container build and smoke`: construcción y arranque con `make dev`, smoke HTTP y limpieza del stack.

La PR queda abierta para revisión. La fase 2 comenzará después de fusionarla.

### Corrección de conexiones rechazadas por PostgreSQL

La revisión automática detectó que algunos rechazos de conexión llegan como excepciones nativas de asyncpg, sin convertirse en `SQLAlchemyError`. Se reprodujo el fallo con dos pruebas contra PostgreSQL real: contraseña incorrecta y base de datos inexistente. Ambas fallaban antes de ampliar el manejador de readiness a `PostgresError`.

Tras la corrección, ambas devuelven el JSON de estado no disponible con HTTP 503, registran solo la advertencia sanitizada y mantienen liveness operativo. `make check` pasa con 24 pruebas y cobertura de líneas y ramas del 100 %.
