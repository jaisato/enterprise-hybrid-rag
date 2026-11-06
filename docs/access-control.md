# Identidad y permisos — fase 2

## Credenciales y autoridades

La API admite tokens Bearer opacos de 256 bits generados con `secrets`, con una duración predeterminada de una hora y un máximo de 24. PostgreSQL guarda exclusivamente su SHA-256, fecha de caducidad y revocación. La revocación, desactivación de usuarios y cambios de membresía se comprueban en cada petición; el token no contiene roles confiables.

Los comandos `rag-admin` usan `MIGRATION_DATABASE_URL`. La API recibe únicamente `DATABASE_URL`, que debe autenticar como `rag_app`, sin superusuario, `BYPASSRLS` ni pertenencia a `rag_migrator`. Readiness y los endpoints protegidos rechazan credenciales de administración. El provisionador de roles y el migrador son servicios separados, completados antes de iniciar la API.

La administración inicial es local y explícita. Esta fase no implementa contraseñas, un proveedor OIDC/SSO ni un selector público de identidades. La interfaz de demo pertenece a la fase 6.

## RBAC y aislamiento

| Rol en una empresa | Documentos visibles | Operaciones SQL permitidas |
|---|---|---|
| `viewer` | Nivel `viewer` | Lectura |
| `editor` | Niveles `viewer` y `editor` | Lectura, creación con nivel permitido y cambio de título |
| `admin` | Todos los niveles de esa empresa | Lo anterior y eliminación |

Cada documento pertenece a una empresa y declara un nivel mínimo. Un administrador de otra empresa no recibe acceso. Cambiar permisos, empresa o autor de un documento exige credenciales de administración; la cuenta de la API no puede modificar esas columnas.

La tabla `rag.documents` tiene RLS habilitado y forzado, con políticas independientes para lectura, inserción, actualización y borrado. Las pruebas consultan la tabla directamente sin filtro de empresa y verifican tanto lecturas como escrituras. Una consulta a un documento oculto y una consulta a uno inexistente devuelven el mismo 404.

El contexto usa `set_config(..., true)` dentro de una transacción. Contiene el digest de la credencial, que las funciones de PostgreSQL validan contra los tokens privados; no un UUID de usuario o rol elegido por el cliente. Al finalizar o revertir la transacción, el contexto desaparece. Las pruebas comprueban reutilización de conexiones y concurrencia.

`private` contiene usuarios, empresas, membresías, tokens y eventos. `rag_app` no tiene acceso a ese esquema. Solo puede ejecutar las funciones autorizadas de `rag`, definidas con `SECURITY DEFINER`, referencias cualificadas y `search_path = pg_catalog`; su ejecución está revocada a `PUBLIC`. El digest también es sensible: no se registra ni devuelve en respuestas.

## API actual

| Endpoint | Acceso |
|---|---|
| `GET /health/live` y `/health/ready` | Público; readiness verifica rol y esquema migrado |
| `GET /v1/me` | Identidad y membresías de la credencial |
| `GET /v1/tenants/{tenant_id}/documents` | Miembro; RLS filtra documentos, `limit` 1–100 y `offset` 0–10.000 |
| `GET /v1/tenants/{tenant_id}/documents/{id}` | Miembro con acceso al documento |
| `GET /v1/tenants/{tenant_id}/members` | Administrador de esa empresa |

Esta fase expone metadatos de documentos sintéticos. La carga de archivos, fragmentos y búsqueda se implementará a partir de la fase 3.

Las operaciones autenticadas permitidas y denegadas generan eventos con actor derivado de la credencial, fecha, identificador de petición, empresa, recurso, acción y resultado. Las denegaciones se guardan después de revertir la transacción del endpoint, usando la misma conexión. La API no puede leer, alterar ni eliminar eventos. Los fallos de autenticación no tienen actor y solo devuelven 401; la observabilidad y auditoría ampliada, retención y detección de alteraciones pertenecen a la fase 7. Los administradores de la base siguen siendo una autoridad privilegiada; esta entrega no afirma inmutabilidad ni certificación normativa.

## Administración y demo

Después de `make bootstrap` y con el stack iniciado:

```bash
uv run --locked rag-admin demo --output demo.token.json
```

El archivo contiene una empresa, tres identidades (`viewer`, `editor`, `admin`), un administrador de una segunda empresa y sus tokens. Se crea con permisos `600`, nunca sobrescribe un archivo existente y está excluido de Git y del contexto de construcción Docker. La salida del comando solo indica su ruta.

Para comprobar el acceso sin imprimir las credenciales:

```python
import json
import urllib.request

with open("demo.token.json") as source:
    demo = json.load(source)
for name in ("viewer", "editor", "admin"):
    request = urllib.request.Request(
        f"http://127.0.0.1:8000/v1/tenants/{demo['tenant_id']}/documents",
        headers={"Authorization": "Bearer " + demo["accounts"][name]["access_token"]},
    )
    with urllib.request.urlopen(request) as response:
        print(name, len(json.load(response)))  # 1, 2 y 3 respectivamente
```

Operaciones adicionales:

```bash
uv run --locked rag-admin tenant --name 'Mi empresa'
uv run --locked rag-admin user --name 'Usuario' --tenant TENANT_UUID --role viewer
uv run --locked rag-admin grant --user USER_UUID --tenant TENANT_UUID --role editor
uv run --locked rag-admin token --user USER_UUID --ttl-hours 1 --output usuario.token.json
uv run --locked rag-admin revoke --token TOKEN_UUID
uv run --locked rag-admin disable --user USER_UUID
```

Los UUID se obtienen de la salida de creación o del archivo de credenciales. No se pasan tokens por argumentos de terminal ni se incluyen en URLs. El tráfico de desarrollo está limitado a loopback; HTTPS corresponde al despliegue de producción de la fase 9.

## Migraciones y recuperación

`uv run --locked rag-migrate upgrade head` aplica la revisión `0001_access_control` y es idempotente. `current` consulta la versión. `downgrade` exige una revisión explícita: `downgrade base` elimina los esquemas de esta fase y sus datos, por lo que solo debe utilizarse en bases desechables; para conservar datos, restaura un backup probado.

El usuario `rag_migrator` crea y posee el esquema; no es superusuario ni tiene `BYPASSRLS`. El propietario sigue sujeto a RLS forzado al consultar documentos, aunque conserva autoridad para administrar el esquema. El provisionador requiere las credenciales de inicialización únicamente para crear/ajustar roles y permisos, y no se ejecuta dentro de la API.

Referencias: [RLS en PostgreSQL 17](https://www.postgresql.org/docs/17/ddl-rowsecurity.html), [funciones SECURITY DEFINER](https://www.postgresql.org/docs/17/sql-createfunction.html#SQL-CREATEFUNCTION-SECURITY), [Alembic con asyncio](https://alembic.sqlalchemy.org/en/latest/cookbook.html#using-asyncio-with-alembic).
