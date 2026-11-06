# Validación de la fase 2

Comprobado el 2026-11-04 en Ubuntu/WSL2 con Docker Engine nativo, después de fusionar la PR #1 (`3f2e8ea`). La entrega usa `phase/02-access-control` y mantiene las fases posteriores pendientes.

## Calidad local

- `make check`: Ruff, formato y mypy estricto correctos.
- **112 pruebas aprobadas**, sin advertencias.
- **100 % de cobertura de líneas y ramas**: 419 sentencias y 68 ramas medidas.
- La medición incluye las revisiones Alembic cargadas dinámicamente y configura tanto threads como greenlets de SQLAlchemy; no omite módulos de migraciones ni reduce el umbral del 90 %.

## Límites de acceso verificados

- Bearer ausente, mal formado, desconocido, caducado o revocado: 401 con challenge; desactivar un usuario invalida su acceso.
- Visibilidad por rol: 1 documento para `viewer`, 2 para `editor`, 3 para `admin` en los datos sintéticos. Un administrador de otra empresa recibe 403.
- Un documento oculto, inexistente o de otra empresa consultado dentro del tenant actual produce el mismo 404.
- Las cabeceras con rol o UUID de usuario no elevan privilegios. Las consultas SQL directas sin filtro siguen limitadas por RLS.
- Inserciones entre empresas, suplantación del autor y creación por debajo del rol necesario están denegadas. La API no puede modificar empresa, autor o nivel de seguridad; solo los administradores de empresa pueden borrar documentos mediante el rol de aplicación.
- La cuenta de aplicación no puede consultar identidades, membresías, digests o auditoría privados, crear tablas ni tablas temporales, desactivar RLS, truncar documentos o adoptar el rol de migración. `row_security=off` tampoco permite saltarse las políticas.
- El contexto desaparece tanto al confirmar como al revertir la transacción. Las peticiones concurrentes mantienen la identidad correcta.
- Los eventos permitidos y denegados persisten con el actor validado y no contienen tokens ni digests. La API no puede leer, editar o eliminar esos registros.
- Readiness y las rutas protegidas rechazan credenciales privilegiadas. Una versión de migración ausente devuelve 503, conservando liveness, y recupera readiness al restaurarla.

## Administración y migraciones

Se verifican creación de empresa e identidad, cambio de rol, emisión de credenciales, revocación y desactivación. Las credenciales salen a archivos `600`, sin sobrescribir archivos o seguir enlaces simbólicos y sin aparecer en stdout. Si el archivo ya existe, la transacción no deja un token nuevo en la base.

La revisión `0001_access_control` se aplica con Alembic, un segundo upgrade no produce cambios y el ciclo downgrade/upgrade funciona en la base efímera de pruebas. Los downgrades destructivos no se ejecutan contra datos de desarrollo.

## Docker y actualización desde la fase 1

Se preparó una copia sin `.env` ni entorno Python previos y se ejecutó `make bootstrap`. Se inició primero la base de la fase 1, sin roles de aplicación o migración, y se añadió una fila testigo a su volumen. Después:

1. `make dev` provisionó los roles, aplicó la migración y arrancó la API saludable.
2. `make smoke` comprobó HTTP de salud y autorizaciones reales de viewer/editor/admin y de un administrador ajeno.
3. La fila testigo original seguía presente; las identidades y eventos temporales del smoke se habían eliminado.
4. Se eliminaron exclusivamente los contenedores, red y volumen creados para esta comprobación.

La construcción usa las dependencias bloqueadas y entrega las migraciones dentro del paquete instalado en la imagen. Los proyectos Compose identifican su imagen de API por el nombre del proyecto para permitir stacks independientes.

## Credenciales de desarrollo y pruebas

Se sustituyeron los valores literales de los ejemplos y Compose por credenciales generadas al arrancar y variables requeridas. Las pruebas generan contraseñas efímeras diferentes en cada ejecución. GitGuardian había señalado los valores de desarrollo iniciales; la versión entregada no los utiliza.

Se repitió la actualización con el `.env` de la fase 1: bootstrap conservó su contraseña de inicialización, comentarios y valores existentes, añadió las credenciales nuevas y permitió aplicar la migración sobre el volumen anterior. La administración desde el host generó el archivo privado de demo correctamente. Las pruebas adicionales verifican configuración nueva, idempotencia, preservación de valores, rechazo de enlaces y limpieza ante un fallo de escritura atómica.

## Alcance

La API entrega metadatos sintéticos y control de acceso. Los archivos PDF/DOCX, workers y fragmentos corresponden a la fase 3. OIDC/SSO, interfaz y despliegue público no se presentan como implementados. Los administradores de base conservan autoridad sobre los datos; la detección de alteraciones y auditoría ampliada se desarrollarán en la fase 7.

## Evidencia en GitHub

La entrega está publicada en la [PR #5](https://github.com/jaisato/enterprise-hybrid-rag/pull/5). En la [ejecución 41811524044](https://github.com/jaisato/enterprise-hybrid-rag/actions/runs/41811524044), sobre el commit `832042f`, finalizaron correctamente `Quality and coverage` y `Container build and smoke`, con las 112 pruebas y el arranque desde checkout limpio. La revisión automática de ese código no señaló hallazgos. Los checks del último commit se consultan en la propia PR.
