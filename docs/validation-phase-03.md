# Validación de fase 3 — ingesta documental

Validación local del 6 de noviembre de 2026, en Docker Engine nativo sobre WSL2. La rama parte de `ca0083749dffcf45019346099fdc59c1fdd9dc26`, fusión de la PR #5.

## Calidad y pruebas

`make check` completado: Ruff y formato correctos, mypy estricto sin errores en 19 archivos fuente, **195 pruebas aprobadas** y **98,20 % de cobertura conjunta de líneas y ramas** (920 sentencias, 190 ramas; umbral del repositorio 90 %). PostgreSQL 17/pgvector se ejecutó en un proyecto Compose efímero; no se usaron datos de desarrollo ni claves de modelos.

La suite incluye:

- PDF sintéticos de varias páginas con tablas, DOCX con encabezados, tablas y referencias, orden de bloques, coordenadas, columnas vacías y fragmentación determinista con solapamiento.
- PDFs cifrados, archivos inválidos, documentos sin texto, tablas DOCX anidadas, ZIP sospechosos, límites de páginas, caracteres, fragmentos y tamaño, y solicitudes sin `Content-Length`.
- Subproceso parser real: éxito, error sanitizado, timeout y cancelación. Salidas inválidas o terminaciones anormales no publican resultados ni mensajes internos.
- Ingesta por HTTP con procesamiento real, estados, metadatos, SHA-256, paginación y consulta de versiones históricas.
- Idempotencia, conflictos de clave, seis subidas simultáneas con la misma clave y numeración concurrente de nuevas versiones.
- Worker CLI `--once`, healthcheck con marcas ausentes/invalidas/caducadas/futuras/vigentes, recuperación tras fallos de base, reclamaciones concurrentes, caducidad de leases, rechazo de resultados de intentos antiguos y agotamiento de intentos. Los fallos de base no renuevan la marca de actividad.
- Publicación atómica: un fallo de inserción deja cero fragmentos visibles; una versión nueva fallida conserva la anterior; terminar trabajos fuera de orden no hace retroceder la versión activa.
- Autorización HTTP y RLS SQL sobre versiones, originales y fragmentos; el worker no puede administrar identidades ni cambiar permisos y la API no puede fabricar estados o resultados. Ambos rechazan credenciales de otros roles.
- Migración inicial, ejecución repetida, downgrade/upgrade en la base efímera y todas las pruebas previas de identidad y permisos.

## Docker y actualización conservando datos

Se creó una instalación aislada de la fase 2 desde el commit fusionado, con su `.env`, credenciales aleatorias y volumen PostgreSQL. Se insertó un registro testigo, se aplicaron los archivos de la fase 3 y se ejecutaron `make bootstrap`, `make dev` y `make smoke`.

Resultados:

1. Bootstrap incorporó las credenciales del worker manteniendo la configuración anterior.
2. `provision` creó el rol limitado en el volumen existente y Alembic aplicó `0002_document_ingestion`.
3. API, worker y PostgreSQL alcanzaron estado saludable, con límites de recursos en el worker.
4. El smoke HTTP mantuvo los conteos de visibilidad de la demo, subió un DOCX con tabla, esperó su publicación por el worker real y comprobó referencias y denegaciones de acceso a fragmentos.
5. El registro testigo de la fase 2 conservó su valor. Los datos de la demo smoke se eliminaron y se retiraron únicamente los contenedores, red y volumen del proyecto de validación.

## Alcance de la evidencia

Las pruebas usan documentos pequeños y sintéticos; no representan un benchmark de precisión de extracción sobre documentos empresariales reales. Los límites de OCR, maquetación PDF, componentes DOCX y almacenamiento se documentan en [ingesta documental](document-ingestion.md). No se han implementado embeddings, búsqueda, generación, UI ni despliegue público en esta fase.

La CI de la PR repite `make check`, construye la imagen de producción sin dependencias de desarrollo y ejecuta el smoke HTTP de autorización e ingesta contra el worker de Compose. Su resultado se consulta en los checks de la PR.

La primera ejecución de CI detectó que su versión de Compose exige un healthcheck explícito para el worker con `up --wait`. Se añadió `rag-worker --healthcheck`, basado en progreso reciente, y se repitieron `make check` y la actualización Docker completa con resultado correcto.
