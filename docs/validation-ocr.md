# Validación de la ampliación OCR

El 6 de noviembre de 2026 se amplió la ingesta fusionada en la PR #6, sobre `main` en `543335b` (incluida la actualización de mypy de la PR #3).

`make check`: **206 pruebas aprobadas, 97,44 % de cobertura de líneas y ramas**, Ruff y mypy estricto sin errores. Se probaron reconocimiento real de texto español/inglés en PDF escaneado, imágenes DOCX, ejecución en el subproceso con límites de recursos, preservación de texto PDF nativo, procedencia OCR, compatibilidad con locators antiguos y acceso HTTP/RLS a los fragmentos OCR.

Los modelos OCR se descargaron de `tessdata_fast` 4.1.0 y se fijaron por tamaño y SHA-256. Las pruebas verifican caché sin red, rechazo de contenido incorrecto y preservación del archivo previo ante una descarga fallida. No se instaló software global ni se modificaron credenciales. Las wheels de `tesserocr` incluyen la biblioteca nativa; `tesserocr 2.12.0` informa Tesseract 5.5.3 en este entorno.

Los ejemplos son imágenes limpias y sintéticas. Estos resultados prueban funcionamiento y aislamiento, no una tasa de precisión general en documentos reales. Los límites y los casos que requieren revisión están en [ingesta documental](document-ingestion.md).
