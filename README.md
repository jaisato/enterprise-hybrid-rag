# Enterprise Hybrid RAG

Motor RAG empresarial con búsqueda híbrida, permisos por documento, respuestas con citas y auditoría verificable.

**Estado: fase 3 — ingesta documental.** Subida de PDF/DOCX, versiones, extracción de texto y tablas, fragmentos con referencias al origen y worker con reintentos. Los tokens Bearer, roles y políticas RLS protegen también versiones, originales y fragmentos. Docker nativo en WSL2, tests y CI verifican la entrega. La búsqueda, generación e interfaz pertenecen a las siguientes fases.

## Arranque local

Requisitos: Ubuntu en WSL2 con Docker Engine activo, plugin Docker Compose, GNU Make y uv. Python 3.12 se selecciona mediante `.python-version`.

```bash
make bootstrap
make dev
make smoke
```

- API: http://localhost:8000
- OpenAPI de desarrollo: http://localhost:8000/docs
- `GET /health/live`: proceso activo, sin consultar dependencias.
- `GET /health/ready`: comprueba PostgreSQL; devuelve `503` si no está disponible.

Compose provisiona los roles y aplica las migraciones antes de iniciar la API y el worker. `make smoke` verifica salud, autorización y una ingesta DOCX completa por HTTP, con identidades temporales cuyos datos elimina al terminar. Para crear tu propia demo: `uv run --locked rag-admin demo --output demo.token.json`; consulta [identidad, roles y administración](docs/access-control.md) y [subida, versiones y fragmentos](docs/document-ingestion.md).

`make bootstrap` genera contraseñas locales aleatorias en `.env` con permisos `600`, completa las variables nuevas y conserva los valores existentes. Los puertos se publican en `127.0.0.1`. `make down` conserva el volumen de desarrollo.

## Calidad

```bash
make test              # Unitarios, sin Docker ni proveedores externos
make test-integration  # PostgreSQL/pgvector efímero e independiente
make coverage          # Suite completa; umbral del 90 %, incluidas ramas
make lint              # Ruff: estilo e imports
make typecheck         # mypy estricto
make check             # Todos los controles anteriores salvo test unitario duplicado
```

Cada PR ejecuta los mismos controles y verifica la imagen Docker. `coverage.xml` queda disponible como artefacto de CI. No se necesitan claves de modelos para esta fase.

## Organización

```text
src/enterprise_hybrid_rag/  API, configuración y conexión a PostgreSQL
tests/unit/                Configuración, fallos, timeouts y contrato HTTP
tests/integration/         PostgreSQL y extensión vector reales
docker/                    Inicialización de servicios
scripts/                   Arranque, integración y smoke tests
docs/                      Plan, desarrollo y decisiones de arquitectura
.github/workflows/         Integración continua
```

Consulta [el plan por fases](docs/plan.md), [la guía WSL2](docs/development.md), [la arquitectura](docs/architecture.md) y [las instrucciones de contribución](AGENTS.md).
