# Dependencias de evaluación: revisión del 11 de noviembre de 2026

Se han vuelto a consultar los avisos de GitHub y las versiones publicadas en PyPI.
Ragas 0.4.3 y DiskCache 5.6.3 siguen sin versión corregida declarada. La corrección
del proyecto **elimina ambos paquetes del manifiesto, lock y entorno de evaluación**:

| Paquete | Aviso | Alcance en este proyecto |
| --- | --- | --- |
| Ragas 0.4.3 | [GHSA-95ww-475f-pr4f](https://github.com/advisories/GHSA-95ww-475f-pr4f), SSRF en la métrica multimodal | Retirado. El juez textual propio usa el transporte HTTP acotado existente; no interpreta URLs ni ficheros del corpus. |
| DiskCache 5.6.3 | [GHSA-w8v5-vhqr-4h9v](https://github.com/advisories/GHSA-w8v5-vhqr-4h9v), deserialización pickle | Retirado junto con Ragas. El evaluador no utiliza caché persistente ni deserialización pickle. |

También se retiran sus dependencias OpenAI/LangChain: el lock pasa de 133 a 66
paquetes sin cambiar las dependencias del servicio. `uv sync --locked` elimina los
paquetes antiguos del entorno. La CI comprueba su ausencia en **todos** los grupos
del lock y en el entorno instalado mediante `scripts/check-evaluation-dependencies.py`.
El smoke de la imagen de servicio conserva la comprobación de ausencia.

No se descartan avisos como falsos positivos ni se parchea el historial. GitHub debe
resolverlos al procesar el lock actualizado de `main`; su estado remoto se comprueba
tras integrar la entrega. Los informes Ragas anteriores permanecen ligados a sus
commits y no se recalculan ni renombran. El nuevo juez usa métricas propias y schema 2,
descritos en [evaluación de generación](../evaluation/generation.md).
