# Preparación y publicación de la candidata

La candidata `v0.1.0-rc.1` reúne las diez fases implementadas y sus ensayos. El formato
Python es `0.1.0rc1`; npm usa `0.1.0-rc.1`. OpenAPI obtiene la versión de los metadatos
del paquete, sin otro literal independiente.

La clasificación **prerelease** es deliberada: el informe de calidad no acepta el
perfil generativo y la puesta en servicio remota está pendiente. No se publica en PyPI
ni npm. La distribución completa (UI, modelos locales y backend) es la imagen GHCR.

## Evidencia necesaria

1. PR de cada feature revisada, sin hallazgos pendientes y fusionada por orden.
2. CI del commit exacto de `main` con seis trabajos correctos: calidad/cobertura,
   navegador, contenedores/TLS, recuperación, rollback y onboarding desde clon limpio.
3. Workflow manual `Publish tested image` sobre ese commit en `main`. El workflow
   vuelve a exigir esos seis resultados, construye/publica y conserva `image-release.txt`
   con `APP_IMAGE=...@sha256:...` y `COMMIT=...`.
4. Tag de candidata sobre el mismo commit y GitHub prerelease con changelog, enlaces
   a CI, límites y el artefacto de imagen. Revisar el SHA del workflow y del artefacto
   antes de crear el tag; si avanzó `main`, no mezclar revisiones.

El digest es la referencia de despliegue. Conservarlo fuera de la retención temporal
de Actions, adjuntándolo a la release. El checkout y los scripts operativos deben ser
del mismo tag. No cambiar la visibilidad del repositorio o paquete al publicar.
No hay despliegue automático ni compra de recursos en este procedimiento.

## Aceptación pendiente

[Calidad y carga](evaluation-report.md): revisar umbral, apoyo semántico, idioma,
abstención adversarial y capacidad/admisión del reranker; calibrar solo con desarrollo
y evaluar sobre un nuevo holdout. No reutilizar el v1 ya observado para justificar
una mejora independiente.

[Operación](../deploy/README.md): elegir servidor/Coolify, dominio, presupuesto y
custodio externo; configurar almacenamiento, claves y retención; ensayar recuperación
remota y definir RPO/RTO/servicio a partir de mediciones. Conservar la referencia a
[corrección de los avisos de evaluación](../deploy/dependency-review.md) y comprobar
que el lock y los entornos siguen libres de los paquetes retirados.
