# Integridad del registro

La migración 0006 encadena todos los eventos existentes por fecha/UUID y añade una secuencia contigua, hash previo y SHA-256 del sobre canónico. Las nuevas inserciones bloquean una única fila de cabecera dentro de su transacción: evento y cabecera se confirman o revierten juntos. La serialización puede limitar el caudal; se medirá con carga en fase 8. La aplicación no recibe acceso a tablas privadas ni capacidad de elegir actor, secuencia o hash.

El hash cubre formato, secuencia, UUID, fecha UTC con microsegundos, actor, petición, empresa, recurso, acción, resultado y metadatos. Se utiliza JSONB canónico y UTF-8, con [SHA-256 nativo de PostgreSQL 17](https://www.postgresql.org/docs/17/functions-binarystring.html). Un trigger rechaza UPDATE, DELETE y TRUNCATE ordinarios, incluso desde el rol de migración. No se purga historia automáticamente. El smoke elimina las credenciales y datos de sus cuentas sintéticas, pero conserva los actores desactivados que referencia la auditoría.

Verificación local con credenciales de administración, nunca cargadas por la API:

```bash
uv run --locked rag-audit verify
uv run --locked rag-audit checkpoint --output /ruta-segura/anclaje-2026-11-07.json
uv run --locked rag-audit verify --checkpoint /ruta-independiente/anclaje-anterior.json
uv run --locked rag-audit checkpoint --checkpoint /ruta-independiente/anclaje-anterior.json --output /ruta-segura/nuevo.json
```

El comando usa una transacción READ ONLY / REPEATABLE READ, lee el historial en lotes y recalcula SHA-256 en Python. Verifica continuidad, hashes, cabecera y, si se aporta, pertenencia del anclaje a la misma cadena. Devuelve código 1 ante cualquier inconsistencia. La exportación primero verifica y crea un fichero nuevo con permisos 0600; no sobrescribe ni sigue enlaces simbólicos. El fichero contiene únicamente versión de formato, UUID de cadena, secuencia y hash.

**Límite de confianza:** un propietario o superusuario puede desactivar triggers, reescribir el historial y recalcular la cabecera. Una verificación interna por sí sola no lo detecta. Hay que conservar periódicamente anclajes fuera del control de ese propietario y verificarlos para detectar cambios o truncamientos del prefijo anclado. Un anclaje no protege eventos posteriores a su secuencia y no certifica que se registraran todas las acciones reales. El verificador presupone servidor/funciones de serialización confiables; no detecta un servidor malicioso que fabrique respuestas de lectura. Esta entrega ofrece detección de alteraciones, no inmutabilidad certificada ni almacenamiento WORM. La custodia y automatización externa se concretarán en producción.
