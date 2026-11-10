# Dependencias de evaluación: revisión del 10 de noviembre de 2026

GitHub señala dos avisos abiertos sin versión corregida declarada tras volver a consultar los avisos y versiones de PyPI el 10 de noviembre:

| Paquete | Aviso | Alcance en este proyecto |
| --- | --- | --- |
| Ragas 0.4.3 | [GHSA-95ww-475f-pr4f](https://github.com/advisories/GHSA-95ww-475f-pr4f), SSRF en la métrica multimodal | Solo grupo opcional `evaluation`; se utilizan Faithfulness textual y AnswerAccuracy. No se ejecuta la métrica multimodal ni se cargan imágenes/URLs. |
| DiskCache 5.6.3 | [GHSA-w8v5-vhqr-4h9v](https://github.com/advisories/GHSA-w8v5-vhqr-4h9v), deserialización pickle | Dependencia transitiva de Ragas; no se crea ni abre una caché persistente. `llm_factory` recibe `cache=None` por defecto. |

No se ocultan ni cierran los avisos. La imagen de servicio instala `--no-dev` y no
incluye ninguno de estos paquetes; el smoke verifica esa ausencia. El evaluador es
una herramienta local con corpus sintético propio, no un endpoint público. No usar
cachés aportadas por terceros ni habilitar métricas multimodales con entradas no
confiables. Antes de ampliar ese alcance, resolver los avisos o aislar esa ejecución
sin credenciales ni acceso a redes internas. Revisar actualizaciones de upstream;
los resultados medidos siguen ligados al lock y commit originales.
