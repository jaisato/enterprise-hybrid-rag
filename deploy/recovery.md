# Copias cifradas y recuperación

Estos scripts operan sobre el proyecto Compose indicado explícitamente. No descubren
ni modifican otros proyectos. Requieren Docker Compose, Python >=3.11 y `age`/`age-keygen`.
En Ubuntu: instalar el paquete `age` desde el repositorio de la distribución. No usar
claves de producción en las pruebas. El operador conserva la identidad privada fuera
del servidor; el servidor de copias solo necesita su destinatario público.

## Crear una copia

Desde el checkout del release, con la base y el servicio de migración configurados:

```bash
mkdir -m 700 /ruta/privada/backups
bash scripts/backup.sh /ruta/privada/.env.production enterprise-hybrid-rag-production \
  /ruta/privada/backups/2026-11-08T020000Z age1DESTINATARIO_PUBLICO
```

El directorio de destino debe ser nuevo. Primero se verifica y exporta un anclaje de
auditoría; después `pg_dump` obtiene un snapshot consistente que contiene ese prefijo.
Se cifra por streaming con age. La copia incluye originales PDF/DOCX, todas las
versiones, chunks, vectores, identidades/tokens revocables, roles de aplicación vía ACL,
cuotas y auditoría. No incluye contraseñas de roles del clúster ni certificados del
proxy: conservar la configuración privada, la identidad age y recuperación DNS/proxy
por separado. Las contraseñas del destino se provisionan de nuevo antes de restaurar.

El bundle contiene `database.dump.age`, `checkpoint.json`, imágenes configuradas y
manifiesto SHA-256. El manifiesto detecta corrupción accidental; no es una firma ni
una raíz de confianza. Copiar el bundle cifrado a almacenamiento externo y el checkpoint
a custodia independiente/inmutable con permisos diferentes de los del servidor.
Guardar también el manifiesto completo junto a ese checkpoint con el nombre
`checkpoint.json.manifest.json` (si el anclaje tiene otro nombre, añadir `.manifest.json`
a ese nombre completo). Ambos ficheros deben quedar fuera del bundle y sin permiso de
escritura para grupo/otros. La restauración exige que el manifiesto del bundle coincida
con esta copia de confianza antes de descifrar o ejecutar SQL. Age autentica el cifrado,
pero cualquiera que conozca la clave pública puede crear otro archivo cifrado válido:
el manifiesto retenido independientemente vincula **todo** el archivo original a la
custodia. El anclaje aislado solo protege el historial de auditoría.
La clave privada permite descifrar datos y tokens: no almacenarla junto a las copias.
Nunca tratar el checkpoint incluido en un bundle sustituible como custodia independiente.

Para Coolify, fijar `DEPLOY_COMPOSE_FILE` al Compose desplegable real del recurso y usar
su nombre de proyecto y fichero privado de variables. No asumir que los nombres de
volúmenes/redes del fichero fuente coinciden con los generados por Coolify.

## Restaurar sin sobrescribir datos

Provisionar un **nuevo proyecto/volumen vacío** con el mismo PostgreSQL mayor (17),
extensión pgvector e identidades de clúster (`rag`, `rag_app`, `rag_migrator`, `rag_worker`).
Arrancar únicamente `db`, sin migrar ni iniciar la API. Usar la imagen del release de la
copia. La restauración rechaza bases con esquema de aplicación existente.

```bash
docker compose --env-file /ruta/privada/restore.env --project-name ehr-restore \
  -f compose.production.yaml up --wait db
TMPDIR=/ruta/temporal-cifrada bash scripts/restore.sh /ruta/privada/restore.env ehr-restore \
  /ruta/copia /ruta/offline/age-identity /ruta/custodio/checkpoint.json
```

Se contrasta el manifiesto con la copia de confianza, se verifican hashes y se autentica **todo** el cifrado antes de pasar datos a PostgreSQL.
La identidad debe tener permisos 600. El descifrado usa un temporal privado eliminado
al salir: elegir tmpfs o disco cifrado con espacio suficiente; su borrado no garantiza
borrado forense. `pg_restore --single-transaction --exit-on-error` preserva propietarios
y ACL. No usa `--clean`, no hace downgrade y no arranca servicios. La verificación de la
cadena contra el anclaje externo es obligatoria. Un fallo posterior a restaurar deja
el destino aislado para inspección: no enrutar tráfico hacia él.

Después: comprobar byte a byte originales de muestra, versiones activas, permisos y
búsqueda; validar readiness y smoke del release antes de cambiar DNS/proxy. Las copias
contienen estado de cuotas/leases: al arrancar, los leases caducan según el tiempo del
servidor; mantener relojes sincronizados. Si hubo compromiso de tokens, revocarlos antes
de habilitar tráfico. No eliminar el despliegue anterior hasta terminar la verificación.

## Frecuencia, retención y custodia

Propuesta pendiente de presupuesto/SLA: copia diaria, retener 7 diarias/4 semanales,
anclajes externos al menos cada hora y ensayo mensual de restauración. Con copia diaria,
el RPO máximo teórico es 24 h; una copia fallida amplía esa pérdida. No hay RTO garantizado:
medir descarga, descifrado, restauración y smoke con el tamaño real del corpus.
Supervisar el exit code de los scripts y antigüedad de la última copia externa verificada;
alertar si se supera el intervalo acordado. Programar solo cuando el destino externo,
retención y propietario estén definidos. Este repositorio no configura un cron local
que aparente proteger un servidor remoto inexistente.

## Ensayo reproducible

`make test-recovery` crea dos proyectos/volúmenes exclusivos, carga DOCX sintéticos con
dos versiones y permisos diferentes, cifra, prueba una clave errónea, restaura en el
segundo, rechaza sobrescribir ese destino y verifica originales, RLS, versión activa,
búsqueda con modelos reales y cadena de auditoría. Limpia únicamente sus propios
recursos y credenciales. La custodia se simula en otra ruta del temporal; no se presenta
como almacenamiento externo real. El ensayo forma parte de CI.

Primer ensayo local (2026-11-08): restauración completa correcta, originales/versiones
y RLS verificados, y cadena de 51 eventos validada contra el anclaje retenido. Se amplía
el mismo ensayo con corrupción autenticada del cifrado antes de la revisión de PR.
