# Lectura y selección de evidencia — 12 de noviembre de 2026

Los siete rechazos `unverified_output` del corpus empresarial se reprodujeron con
sus contextos originales. Tres casos alteraban espacios/saltos; cuatro también
reescribían palabras. El contrato extractivo ahora pide solo etiquetas de fuente,
con JSON Schema, y el servidor compone citas y texto desde el original completo.
No se aceptan paráfrasis mediante comparación aproximada. El contrato abstractivo
sigue exigiendo subcadenas exactas. Se mantiene la revocación/versionado final.

El PDF de principios, página 7, mezclaba líneas de columnas de fiscalidad y política.
Se utiliza el orden del flujo de texto del PDF también después de excluir tablas.
Los fragmentos prefieren finales de frase en la segunda mitad de la ventana y,
si no hay, espacios; el solapamiento comienza en un límite de palabra cuando existe.
Los offsets siguen referidos al texto normalizado original y el máximo sigue en
1200 caracteres. Una regresión con dos columnas reproduce la mezcla anterior.

Estos cambios afectan a nuevas ingestas/versiones. Los documentos ya procesados
conservan su texto y trazabilidad; para aplicar la extracción nueva hay que subir
una versión nueva y esperar su indexación. No se reescriben fuentes históricas.
El orden del flujo depende de cómo se creó el PDF; no reconstruye todos los diseños
arbitrarios. OCR y tablas conservan sus contratos y límites.

La verificación literal evita inventar texto, pero no garantiza que la selección
responda al hecho solicitado. La aceptación se medirá con el corpus anterior como
regresión de desarrollo y un documento independiente con preguntas congeladas.

La primera repetición HTTP sobre `0f3fd29` obtuvo 10/13 positivos y 5/5 negativos;
se conserva como resultado intermedio, todavía por debajo del 80 %. El diagnóstico
restante identificó párrafos en cajas clasificados como tablas de una sola columna,
variantes morfológicas ausentes del BM25 y evidencia literal relegada por el reranker.
Ahora se exige una fila con al menos dos celdas no vacías para extraer una tabla.

BM25 combina coincidencia exacta (75 %) y formas españolas (25 %) con Snowball 3.1.1 (BSD-3-Clause), aplicando la misma
normalización a consulta y recuentos ya indexados. La caché de raíces está acotada a
32768 palabras y el objeto del stemmer se protege frente a llamadas concurrentes.
No cambian los embeddings ni los textos/citas. Se omiten palabras funcionales de la
consulta, conservando negaciones, cantidades y términos del dominio.
[API y licencia oficiales](https://pypi.org/project/snowballstemmer/).

Con reranking híbrido y top_k >= 3, se reserva la última plaza para el mejor candidato
léxico dentro de los ya puntuados si no estaba incluido. Se conservan el resto de los
mejores candidatos semánticos y los logits originales; el umbral de evidencia también
se aplica a esa plaza. El modelo aún debe decidir si existe el dato solicitado.
Las búsquedas puramente densas/léxicas y top_k de uno o dos no cambian esa selección.

La segunda medición (`538a67d`) conservó 10/13 positivos y 5/5 negativos: el
cross-encoder seguía priorizando el nombre repetido del documento sobre el dato
pedido. Para consultas largas con al menos dos términos discriminativos presentes,
la consulta léxica y del reranker conserva esos términos (frecuencia documental
<=5 %, mínimo dos fragmentos), negaciones y los tres últimos términos coincidentes
como contexto. Las frecuencias proceden exclusivamente del corpus autorizado.
Si no hay coincidencia suficiente, se conserva la consulta original, también para
búsquedas semánticas entre idiomas. El embedding y la pregunta enviada al generador
siempre conservan la pregunta original. No contiene términos ni reglas por empresa.
La mezcla exacta evita que la raíz de «política» sustituya a la coincidencia «político».


La tercera repetición con 50 candidatos (`efb6a73`) pasó 12/13 positivos y 5/5
negativos. El caso restante seleccionaba el inicio de una lista y omitía su
continuación, aunque ambos fragmentos estaban recuperados. Una primera ejecución
con 20 candidatos reprodujo 12/13; se interrumpió expresamente su carga y se conserva
como diagnóstico incompleto, sin resultado de capacidad.

La respuesta extractiva incorpora ahora continuaciones ya recuperadas y autorizadas
cuando comparten versión, localizador de bloque y al menos 32 caracteres de
solapamiento literal verificado por offsets. Se mantienen como máximo cuatro
fragmentos, conservando primero las selecciones del modelo. No busca vecinos nuevos,
no cruza páginas/bloques/versiones ni amplía una abstención. Puede añadir contexto
circundante; no garantiza exhaustividad de listas que no quepan en la evidencia.
La revisión también asigna `pdfplumber-docx-ocr-v3` a las nuevas extracciones para
identificar el cambio de lectura y fragmentación; los registros históricos siguen
con su identificador original.


La regresión sintética v2 con el contrato de selección obtuvo inicialmente 7/8
positivos y 10/10 abstenciones en desarrollo; el conjunto previamente observado
`holdout` mantuvo 8/8 y 10/10. La abstención de desarrollo correspondía a una
responsabilidad explícita expresada con un verbo distinto al de la pregunta.
Se aclara al selector que debe reconocer expresiones equivalentes y obligaciones
explícitas, conservando la prohibición de inferir datos ausentes. Esta calibración
usa exclusivamente el caso de desarrollo; el documento adicional permanece sin
inferir hasta terminarla. No se altera la validación literal de fuentes/citas.

La primera aclaración genérica mantuvo 7/8 en desarrollo y se conserva como intento
intermedio. Un ejemplo genérico de responsabilidad explícita, sin nombres, datos ni
identificadores del corpus, corrige el diagnóstico; se repiten todos los casos antes
de aceptar el cambio. Las abstenciones y la evidencia literal siguen siendo obligatorias.


El primer documento reservado (`enterprise-independent-v1`, informe de 2017)
falló con 5/8 positivos y 5/5 negativos en `a722cc3`. Se conserva ese resultado.
Desde este diagnóstico pasa a ser corpus de regresión; no se presenta su repetición
como aceptación independiente. Los tres fallos perdían el predicado de la pregunta
y priorizaban la referencia al documento/año en el reranking, aunque la extracción
incluía el texto correcto. Se conservan intactos el predicado y la estructura de la
pregunta antes de atribuciones finales breves como «según», «mencionado en» o
«descrito en» (también en inglés). Se excluyen prefijos demasiado cortos, negaciones
y preguntas compuestas. La pregunta original se conserva en embedding y generación.
El diagnóstico sitúa ahora los tres fragmentos correctos en primer lugar, sin bajar
el umbral, aumentar candidatos ni añadir una segunda inferencia por fragmento.


La primera regla de atribución recuperó 8/8 positivos en el informe de 2017, pero
redujo el corpus original a 12/13: al quitar una referencia no fechada a una política
se perdía contexto necesario para interpretar «consentimiento». Se conserva ese
intento fallido. La normalización queda restringida a referencias finales con un
año explícito; las referencias no fechadas mantienen el tratamiento anterior.
No se añaden nombres de empresas, documentos o preguntas concretas a la regla.
