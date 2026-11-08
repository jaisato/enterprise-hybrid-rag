# Validación desde un clon independiente

`make test-onboarding` valida el **commit actual**, no los cambios sin commit. Crea un
clon local sin hardlinks en un directorio temporal privado. Comprueba que no contenga
`.env`, `.venv`, `node_modules` ni `data`, y usa un proyecto Compose, dos puertos loopback
y un volumen nuevos. No utiliza las credenciales ni los proveedores configurados en
la sesión original.

```bash
make test-onboarding
```

Requiere los mismos prerrequisitos que el README: Linux, Git, Python 3 del sistema,
GNU Make, uv, Docker Engine y Compose. Necesita red para dependencias, imágenes y modelos.
Puede reutilizar las cachés de descarga y construcción del host; la prueba no acredita
funcionamiento offline ni equivale a validación por una persona externa. En CI se
repite en un runner independiente.

El ensayo ejecuta el flujo documentado: bootstrap dos veces (contraseñas privadas e
idempotencia), build y arranque, salud/UI, smoke HTTP con OCR/modelos reales y creación
de credenciales de demo. Comprueba la visibilidad de lector/editor/admin y que la
versión OpenAPI coincida con el paquete. La generación permanece desactivada.

Al terminar, incluso ante error normal, retira únicamente su proyecto, volumen, tag
de imagen y clon temporales. No hace `docker system prune`, no borra la base de
trabajo y no imprime tokens o contraseñas. Un cierre forzado del host/SIGKILL puede
dejar recursos `ehr-onboarding-*` que requieren inspección antes de limpiar.

Los puertos se eligen entre los disponibles; si otro proceso los ocupa entre la
selección y el arranque, la prueba falla sin detener ese proceso. Se puede repetir
una vez resuelto el conflicto. Para depurar el arranque habitual, sigue
[desarrollo](development.md); para producción, [despliegue](../deploy/README.md).
