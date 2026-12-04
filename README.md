# Enterprise Hybrid RAG

Motor RAG empresarial con búsqueda híbrida, permisos por documento, OCR, respuestas
con citas y auditoría verificable. Python/FastAPI, PostgreSQL 17/pgvector y React.

**Fases 1–10 implementadas.** El stack completo se ejecuta con Docker nativo en WSL,
incluida la generación local. Los cambios de esta rama principal son posteriores a la
candidata `v0.1.0-rc.1`: usa el build local para disponer de ellos. La calidad de las
respuestas tiene límites medidos y no hay un despliegue remoto activo.

[Demo guiada](docs/demo-walkthrough.md) · [Arquitectura](docs/architecture.md) ·
[Decisiones](docs/decisions.md) · [Resultados medidos](docs/evaluation-report.md) ·
[Plan y pendientes](docs/plan.md) · [Changelog](CHANGELOG.md)

![Biblioteca con identidad administrativa y documentos sintéticos](docs/screenshots/admin-library.png)

Captura de la interfaz contra API/PostgreSQL reales con identidades sintéticas.
Los adaptadores de modelos del recorrido de navegador son dobles deterministas;
las mediciones de calidad usan modelos reales y se publican por separado.

## Arranque local

Requisitos: Bash, GNU Make y Docker Engine nativo con Compose. Validado en Ubuntu
sobre el paquete **WSL 3.0.3.0**, que sigue utilizando arquitectura **WSL2**. No requiere
Docker Desktop ni Python, Node, uv u Ollama instalados en el host para usar la aplicación.

```bash
make local-up
make local-demo
make local-check
```

Abre http://localhost:8000/app/ y usa una identidad de `data/local/demo.token.json`
(archivo privado, tokens válidos una hora). Los documentos de ejemplo quedan en
`data/local/documents/`. La credencial vive solo en memoria del navegador; recargar
cierra la sesión. [Guía completa de Docker/WSL, CPU/GPU y puertos](docs/local-docker.md).

El arranque construye UI/API, levanta PostgreSQL, worker OCR, indexador, reranker y
Ollama con un modelo local fijado por digest. Descarga modelos la primera vez y crea
`.env.local` con contraseñas privadas. `make local-down` conserva datos y modelos.
Los puertos se publican en loopback. `LOCAL_ACCELERATOR=cpu` fuerza CPU; `gpu` exige
NVIDIA Container Toolkit ya configurado. No se modifica el daemon ni los drivers.

Las respuestas muestran **extractos literales** de fuentes autorizadas y actuales.
Esto impide publicar paráfrasis inventadas por el LLM, pero la selección de evidencia
puede equivocarse y los documentos pueden contener errores. Consulta las citas.
La [configuración de otros proveedores](docs/generation-provider.md) y el
[desarrollo en el host](docs/development.md) siguen disponibles. El Compose base
(`make bootstrap && make dev`) deja el LLM desactivado si no se configura expresamente.

## Funcionalidades

- PDF/DOCX, tablas y OCR español/inglés; originales y versiones con referencias al origen.
- Bearer opaco, roles por empresa y RLS forzado antes del ranking y las estadísticas BM25.
- E5 local, búsqueda vectorial exacta, BM25, RRF y cross-encoder multilingüe opcional.
- Respuestas estructuradas, comprobación de citas, abstención, SSE y cancelación.
- Biblioteca, subida, versiones, fuentes y panel de actividad en React/TypeScript.
- Auditoría encadenada, anclajes independientes y límites compartidos por empresa.
- Imágenes por digest, HTTPS, copias cifradas, restauración y rollback ensayados.

## Evidencia y límites

La [validación local actualizada](docs/local-validation.md) recoge el nuevo perfil
Docker, CPU/GPU, regresión, conjunto reservado y concurrencia.

El **baseline histórico de rc.1** obtuvo estos resultados: en 32 consultas contestables del holdout sintético, recall@5 fue 1,00 para denso y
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

Cada PR ejecuta CI de backend, navegador, contenedores/TLS, recuperación, rollback,
[onboarding independiente](docs/onboarding.md). El stack completo con LLM en CPU
se evalúa explícitamente y antes de publicar una imagen.
Las evaluaciones con modelos reales son explícitas: [recuperación](evaluation/README.md),
[generación](evaluation/generation.md) y [carga/coste](evaluation/system.md).
La [validación con documentos empresariales públicos](docs/enterprise-validation.md)
conserva el protocolo previo, los fallos de calidad y las mediciones de carga sostenida.

## Operación

[Despliegue Compose/Coolify](deploy/README.md), [copias y recuperación](deploy/recovery.md),
[actualización y rollback](deploy/releases.md), [revisión de dependencias](deploy/dependency-review.md).
El [perfil con modelo interno](deploy/internal-model.md) incluye Ollama CPU/GPU sin
publicar su puerto y permite ejecutar el stack completo también con la topología de producción.
La publicación GHCR exige CI correcta para el commit exacto y evaluación explícita.
Ragas y DiskCache se han retirado de todos los grupos para resolver los dos avisos de
evaluación. El juez textual local no necesita dependencias opcionales; las métricas
históricas Ragas se conservan con su procedencia.

No hay instancia remota contratada o desplegada, dominio ni custodia externa de copias
configurados. Los ensayos locales no acreditan disponibilidad, RPO/RTO o coste de un VPS.

Código en `src/enterprise_hybrid_rag/`, interfaz en `frontend/`, pruebas en `tests/`,
operación en `scripts/` y `deploy/`. [Guía de desarrollo](docs/development.md) e
[instrucciones de contribución](AGENTS.md).

[Preparación de la release candidata](docs/release-readiness.md).

## Licencia

[MIT](LICENSE).
