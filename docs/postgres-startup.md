# Readiness de PostgreSQL durante el primer arranque

La CI de la validación combinada reprodujo un fallo del aprovisionador:
`connection refused` contra el puerto TCP de PostgreSQL, aunque Compose había
observado el servicio de base como saludable.

La imagen oficial inicia primero un servidor temporal con socket Unix mientras
crea la base y ejecuta los scripts de inicialización. `pg_isready` sin host puede
comprobar ese socket y adelantarse al servidor TCP que utilizan los demás servicios.
La salud de producción, desarrollo/local y pruebas ahora especifica `-h 127.0.0.1`.
No publica puertos nuevos ni cambia credenciales, roles o datos persistentes.

`bash scripts/test-postgres-startup.sh` usa el Compose real de producción en un
proyecto aislado. Retarda diez segundos la inicialización, comprueba que todavía
no se anuncia salud y espera después al servidor TCP final. En la reproducción
del 11 de noviembre de 2026 falló antes de la corrección y pasó después. La CI de
contenedores ejecuta esta regresión sin LLM ni servicios remotos.

La corrección afecta a la comprobación de arranque; no sustituye las verificaciones
de esquema/rol de la API. Los volúmenes del ensayo son nuevos y se eliminan al salir;
no se modifica el stack ni los datos existentes del usuario.
