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
