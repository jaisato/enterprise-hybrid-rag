# Enterprise Hybrid RAG

Motor RAG empresarial con búsqueda híbrida, permisos por documento, OCR, respuestas
con citas y auditoría verificable. Python/FastAPI, PostgreSQL 17/pgvector y React.

**Versión candidata 0.1.0-rc.1: fases 1–10 implementadas, con evaluación y ensayos operativos.** El despliegue remoto está
pendiente. La evaluación detectó límites de calidad y concurrencia que deben
resolverse antes de aceptar el perfil de generación para producción.

[Demo guiada](docs/demo-walkthrough.md) · [Arquitectura](docs/architecture.md) ·
[Decisiones](docs/decisions.md) · [Resultados medidos](docs/evaluation-report.md) ·
[Plan y pendientes](docs/plan.md) · [Changelog](CHANGELOG.md)

![Biblioteca con identidad administrativa y documentos sintéticos](docs/screenshots/admin-library.png)

Captura de la interfaz contra API/PostgreSQL reales con identidades sintéticas.
Los adaptadores de modelos del recorrido de navegador son dobles deterministas;
las mediciones de calidad usan modelos reales y se publican por separado.

## Arranque local

Requisitos: Linux (validado en Ubuntu/WSL2), Docker Engine activo, plugin Docker
Compose, GNU Make y uv. Python 3.12 se selecciona mediante `.python-version`.
Clona este repositorio y ejecuta desde su raíz:

```bash
make bootstrap
make dev
make smoke
uv run --locked rag-admin demo --output demo.token.json
```

Abre http://localhost:8000/app/ y copia el `access_token` de una identidad del archivo
privado `demo.token.json`. La credencial vive solo en memoria del navegador; recargar
cierra la sesión. [Roles y administración](docs/access-control.md).

Bootstrap crea contraseñas aleatorias en `.env` con permisos `600`, conserva los
valores existentes e instala dependencias fijadas. Descarga unos 279 MB de modelos
OCR/embeddings/reranking; Docker también prepara esos recursos durante la construcción.
El servicio no descarga modelos al arrancar. Compose aplica roles y migraciones antes
de iniciar API, worker e indexador; los puertos se publican únicamente en loopback.

`make smoke` comprueba salud, UI, permisos, DOCX, OCR, búsqueda con modelos reales y
abstención/SSE sin proveedor. Limpia sus documentos e identidades temporales.
`make down` conserva los datos de desarrollo. API/OpenAPI: http://localhost:8000/docs.
Los endpoints de salud son `/health/live` y `/health/ready`.

El LLM está desactivado por defecto. La demo de documentos y búsqueda no necesita
claves; las respuestas generadas requieren un servidor y modelo explícitos. Consulta
[configuración del proveedor](docs/generation-provider.md) y la
[demo guiada](docs/demo-walkthrough.md). Verificar una cita literal no prueba que una
afirmación sea correcta.

## Funcionalidades

- PDF/DOCX, tablas y OCR español/inglés; originales y versiones con referencias al origen.
- Bearer opaco, roles por empresa y RLS forzado antes del ranking y las estadísticas BM25.
- E5 local, búsqueda vectorial exacta, BM25, RRF y cross-encoder multilingüe opcional.
- Respuestas estructuradas, comprobación de citas, abstención, SSE y cancelación.
- Biblioteca, subida, versiones, fuentes y panel de actividad en React/TypeScript.
- Auditoría encadenada, anclajes independientes y límites compartidos por empresa.
- Imágenes por digest, HTTPS, copias cifradas, restauración y rollback ensayados.

## Evidencia y límites

En 32 consultas contestables del holdout sintético, recall@5 fue 1,00 para denso y
para híbrido con reranker, frente a 0,9062 para híbrido sin reranker. No demuestra una
ventaja general de la búsqueda híbrida. El generador local respondió 15/32; el juez
estimó faithfulness 0,875 en 16 respuestas emitidas y accuracy operativa 0,3594/32.
El reranker rechazó 35/37 búsquedas con concurrencia 4 en la prueba HTTP.

[Informe con denominadores, alcance y limitaciones](docs/evaluation-report.md).
Los JSON incluyen resultados por consulta, parámetros, modelos y procedencia.
No se ha ajustado el sistema sobre el holdout para mejorar artificialmente la cifra.

## Desarrollo y validación

```bash
make check            # Ruff, mypy estricto, PostgreSQL aislado; cobertura con ramas >=90 %
make test             # Unitarios sin PostgreSQL
make ui-install
make ui-check         # Requiere Chromium: cd frontend && npx playwright install chromium
make test-browser     # Recorridos contra API/worker/PostgreSQL reales; modelos simulados
make smoke-production # HTTPS real con CA local, UI, límites de red y smoke funcional
make test-onboarding  # Arranque del commit actual desde un clon y una base nuevos
make test-recovery    # Requiere age; cifrado, manipulación, restauración y datos/RLS
bash scripts/test-release.sh /ruta/al/checkout-anterior # Ver deploy/releases.md
```

Cada PR ejecuta CI de backend, navegador, contenedores/TLS, recuperación, rollback y [onboarding independiente](docs/onboarding.md).
Las evaluaciones con modelos reales son explícitas: [recuperación](evaluation/README.md),
[generación](evaluation/generation.md) y [carga/coste](evaluation/system.md).

## Operación

[Despliegue Compose/Coolify](deploy/README.md), [copias y recuperación](deploy/recovery.md),
[actualización y rollback](deploy/releases.md), [revisión de dependencias](deploy/dependency-review.md).
La publicación GHCR exige CI correcta para el commit exacto. Los dos avisos sin parche
del grupo opcional de evaluación están documentados; esas dependencias no están en la
imagen del servicio.

No hay instancia remota contratada o desplegada, dominio ni custodia externa de copias
configurados. Los ensayos locales no acreditan disponibilidad, RPO/RTO o coste de un VPS.

Código en `src/enterprise_hybrid_rag/`, interfaz en `frontend/`, pruebas en `tests/`,
operación en `scripts/` y `deploy/`. [Guía de desarrollo](docs/development.md) e
[instrucciones de contribución](AGENTS.md).

[Preparación de la release candidata](docs/release-readiness.md).
