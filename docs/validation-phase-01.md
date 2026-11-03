# Validación de la fase 1

## Entorno comprobado

- Ubuntu 24.04 en WSL2, Docker Engine nativo y Docker Compose.
- Python 3.12 y dependencias fijadas en `uv.lock`.
- PostgreSQL 17 con pgvector, imagen fijada por digest.

## Resultados locales

- Ruff: sin errores de lint ni formato.
- mypy estricto: cuatro módulos verificados, sin errores.
- pytest: **22 tests aprobados**, sin advertencias.
- Cobertura: **74/74 líneas y 2/2 ramas**, 100 % del código existente en esta fase; umbral mínimo configurado del 90 %.
- Integración: consulta real de PostgreSQL y distancia entre vectores con pgvector.
- Imagen Docker: construcción correcta, usuario sin privilegios y arranque saludable.
- Smoke HTTP: `/health/live` y `/health/ready` devuelven `200`.
- `.env` local generado con permisos `600` y excluido de Git y del contexto Docker.

La cobertura corresponde a la base de la aplicación, no al motor RAG futuro. Las funcionalidades de las fases 2–10 todavía no están implementadas.

## Verificación de entrega

- [ ] Repetir el arranque y los controles desde un clon limpio.
- [ ] Comprobar los dos jobs de GitHub Actions en la PR.

Comandos reproducibles: `make bootstrap`, `make check`, `make dev`, `make smoke`. Los tests usan una base efímera independiente y nunca utilizan el volumen de desarrollo.
