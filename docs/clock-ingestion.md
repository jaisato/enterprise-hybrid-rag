# Ingesta ante retrocesos del reloj

Durante la validación local del 11 de noviembre de 2026 aparecieron fallos
intermitentes en la suite con cobertura: tras una subida HTTP 202, `claim()` no
encontraba trabajo. Una instrumentación temporal, sin datos ni credenciales,
observó una única tarea `pending`, cero intentos, ningún lease y `available_at`
**5,609798 segundos por delante** del `clock_timestamp()` de PostgreSQL.

Ese valor lo escribe el propio servidor al insertar la tarea. La observación es
compatible con un retroceso del reloj entre inserción y reclamación, y reproduce
por qué la condición temporal excluía un trabajo recién creado. La instrumentación
no forma parte de la aplicación ni de la suite publicada.

La primera ejecución ahora es elegible inmediatamente: las subidas no permiten
programar una fecha futura. Los reintentos conservan el backoff y respetan
`available_at`. El agotamiento de intentos invalida atómicamente el token y la
expiración del lease, además de marcar la versión fallida. Un lease terminal no
vuelve a ser válido por retroceder la hora.

La regresión reproduce una primera disponibilidad futura y comprueba que se
reclama, mientras que un reintento futuro permanece pendiente hasta hacerlo
elegible. Las pruebas de vencimiento usan `-infinity` como pasado explícito y
comprueban que el token agotado desaparece, sin depender de restar un segundo al
reloj de una máquina compartida. No se cambian el esquema, el número de intentos,
la duración de los leases ni la demora de reintentos.

Esto no sustituye la sincronización horaria del host. Fechas de auditoría,
expiración de credenciales, leases activos y cuotas temporales siguen necesitando
un reloj correcto. No se han cambiado el reloj, servicios de hora ni configuración
de WSL/Docker del usuario. Los resultados empresariales anteriores se conservan
con el commit que realmente se midió; esta corrección no acredita mejoras de calidad
o capacidad de búsqueda.
