# Proyecto completo con Docker nativo en WSL

El stack local contiene interfaz, API, PostgreSQL/pgvector, worker PDF/DOCX/OCR,
indexador E5, reranker y Ollama con un modelo generativo local. No requiere Docker
Desktop ni instalar Python, Node, uv u Ollama en el host para ejecutar la aplicación.
Los workflows de desarrollo del host siguen disponibles por separado.

WSL **3.0.3.0** es la versión del paquete de WSL comprobada en esta máquina; la
distribución utiliza arquitectura/kernel **WSL2**. Docker Engine se ejecuta dentro de
Ubuntu x86-64. Requisitos de arranque: Bash, GNU Make y Docker Engine con Compose; acceso
legítimo a su socket. Mantén el repositorio en el filesystem Linux (`~/projects/...`).

## Arranque y acceso

```bash
make local-up
make local-demo
make local-check
```

Abre `http://localhost:8000/app/` y copia el `access_token` de una identidad de
`data/local/demo.token.json`. El fichero tiene permisos privados y no se imprime en
logs. La demo incluye `viewer`, `editor`, `admin` y una identidad de otra empresa;
las credenciales caducan en una hora. Los documentos de ejemplo están en
`data/local/documents/`: dos versiones DOCX de vacaciones, un DOCX reservado y un PDF
escaneado sin capa de texto. Súbelos desde la interfaz siguiendo la
[demo guiada](demo-walkthrough.md).

El modelo generativo es [Qwen3 4B, Apache-2.0](https://huggingface.co/Qwen/Qwen3-4B),
unos 2,5 GB de pesos cuantizados, además de imágenes Docker y modelos OCR/recuperación.
El primer arranque construye la aplicación, descarga modelos y crea `.env.local` con
cuatro contraseñas distintas. No utiliza ni sobrescribe `.env`, los modelos del Ollama
del host o los volúmenes de desarrollo de otro proyecto. Las credenciales y puertos
son los de `.env.local`; conserva ese fichero junto con su volumen PostgreSQL.

```bash
make local-status
make local-logs
make local-down
make local-up
```

`local-down` conserva documentos, versiones y modelos. No uses `down --volumes` ni
borres `.env.local` para actualizar. El nuevo arranque reutiliza el modelo verificado.
El provisionador rechaza un digest distinto al fijado en `local_models.py` antes de
habilitar la API. La descarga ocurre explícitamente en ese paso, no durante consultas.
Ollama tiene desactivadas las funciones cloud.

## CPU y GPU

`LOCAL_ACCELERATOR=auto` selecciona GPU si Docker anuncia el runtime NVIDIA, y CPU en
caso contrario. Puedes exigir una modalidad:

```bash
make local-up LOCAL_ACCELERATOR=cpu
make local-up LOCAL_ACCELERATOR=gpu
```

GPU requiere el driver NVIDIA de Windows compatible con WSL y NVIDIA Container Toolkit
en Docker nativo. El proyecto no instala drivers ni cambia/reinicia el daemon de la
máquina. Si Docker anuncia NVIDIA pero su instalación está incompleta, corrige el
runtime o selecciona CPU explícitamente. El arranque muestra la modalidad elegida;
`docker exec enterprise-hybrid-rag-local-ollama-1 ollama ps` permite comprobar dónde
está ejecutándose el modelo. CPU funciona con más latencia.

Ollama tiene límite de 8 GiB RAM y hasta cuatro CPU, ajustadas a las disponibles en
el daemon (también arranca en runners de dos CPU). Ejecuta una generación en CPU
y hasta dos en GPU; la cola es acotada. Antes de habilitar la API prepara el contexto
del prompt y comprueba una respuesta de calentamiento. El modelo permanece cargado
mientras el servicio está activo para evitar arranques en frío tras periodos de inactividad;
`make local-down` libera esos recursos. Deja RAM
adicional para PostgreSQL, API, workers y el resto de WSL. Los rechazos por cuota o una
cola saturada siguen siendo posibles; no es un servicio de concurrencia ilimitada.

## Puertos y aislamiento

La API publica `127.0.0.1:8000`, PostgreSQL `127.0.0.1:55432` y Ollama
`127.0.0.1:11435`. El Ollama del host en 11434 puede seguir instalado. La API habla con
`http://ollama:11434/api` por la red Compose; no depende de resolver el host Windows.

Si hay conflictos, elige puertos **antes del primer arranque**:

```bash
make local-up LOCAL_API_PORT=18080 LOCAL_DATABASE_PORT=15432 LOCAL_OLLAMA_PORT=11436
```

En instalaciones existentes, edita únicamente los puertos de `.env.local` y vuelve a
arrancar. `LOCAL_PROJECT` permite elegir otro nombre de proyecto; úsalo de manera
consistente en todos los comandos y con un checkout/configuración separados. El
nombre por defecto es `enterprise-hybrid-rag-local`.

## Respuestas y comprobaciones

El modo predeterminado es **extractivo**: el LLM selecciona evidencia y el servidor
publica el fragmento autorizado completo. Las condiciones y negaciones del fragmento
no se sustituyen por paráfrasis generadas. La UI lo indica con «Extractos literales».
Esto evita añadir hechos del borrador, pero no garantiza que el modelo seleccione la
fuente adecuada ni que el documento sea correcto; consulta la evidencia y la versión.
El modo `abstractive` queda como opción explícita para otros despliegues y exige su
propia evaluación semántica.

`local-check` crea datos sintéticos propios y verifica API/UI, versiones, OCR real,
cuatro búsquedas concurrentes, respuesta local, SSE con cita OCR, abstención y aislamiento.
Retira sus documentos y credenciales al terminar y conserva el registro de auditoría.
Las pruebas rutinarias con modelos simulados y el benchmark real siguen separados.

Esta configuración publica solo en loopback y está destinada al uso local. HTTPS,
custodia externa de backups y objetivos de disponibilidad remota pertenecen al
[despliegue operativo](../deploy/README.md), no son requisitos para usar este stack.

Referencias: [Ollama en Docker](https://docs.ollama.com/docker),
[compatibilidad de API](https://docs.ollama.com/api/openai-compatibility),
[ejecución sin cloud](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).

## Renovar una identidad

`make local-demo` conserva el fichero existente. Cuando caduque, toma el `user_id`
de la identidad deseada en ese fichero y emite otro token, sin crear otra empresa:

```bash
docker compose --env-file .env.local -p enterprise-hybrid-rag-local \
  -f compose.yaml -f compose.local.yaml run --rm --no-deps -T \
  --user "$(id -u):$(id -g)" -v "$PWD/data/local:/credentials" migrate \
  rag-admin token --user UUID_DE_LA_IDENTIDAD --output /credentials/renewed.token.json
```

Elige un nombre nuevo si el destino ya existe. Copia su `access_token` en la pantalla
de acceso; nunca publiques el archivo. Si personalizaste `LOCAL_PROJECT`, sustituye
el nombre del proyecto en este comando. El token anterior caduca por sí solo;
`rag-admin revoke --token UUID_DEL_TOKEN` permite revocarlo antes.


## Evaluación explícita en GitHub

La CI rutinaria conserva los contratos deterministas de generación. El workflow
`Local model evaluation` ejecuta el stack CPU con el modelo real de forma manual;
`Publish tested image` lo exige antes de publicar. Para evaluar una rama sin publicar:

```bash
gh workflow run publish-image.yml --ref NOMBRE_DE_RAMA -f evaluate_only=true
```

`evaluate_only=true` impide la publicación incluso en `main`; las ramas distintas
de `main` tampoco pueden publicar. Los resultados semánticos son evaluaciones del
modelo, no garantías de resultados idénticos en cualquier hardware.
