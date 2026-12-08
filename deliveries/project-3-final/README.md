# Entrega 3 · IIC-3694

| Material | Estado al 7 de diciembre |
| --- | --- |
| [Paper a doble columna](paper.pdf) · [fuente](source/paper.tex) | Versión de presentación con la prueba principal en H100. El anexo reúne los resultados RTX y reproduce las respuestas de DPO a un mismo enunciado en ambos equipos. La sección sobre validez de los aciertos informa la cobertura de la auditoría humana. |
| [Póster A1](poster.pdf) · [fuente](source/poster.tex) | Versión de presentación. El gráfico compara el híbrido con GRPO y SFT en Peteroa y el texto contrasta la dirección del resultado en la RTX. La cobertura de auditoría se genera con los mismos dictámenes que el paper. |
| [Anexo de resultados y respuestas](anexo-resultados-prueba.zip) | Material complementario. Contiene 14.400 respuestas de Peteroa y 7.200 de la RTX, con el enunciado, la respuesta íntegra y la decisión del verificador. Cada GPU tiene su propia tabla global y por familia y dificultad. |
| [Presentación para grabar](presentacion-poster.pptx) · [base visual sin narración](base-visual-sin-narracion.mp4) | Seis diapositivas con notas y recorrido de tres minutos en 1080p. |
| [Guion oral](guion-video.md) | Guion actualizado con la auditoría. Faltan la narración del equipo y la revisión del video final. |

El paper usa el estilo original nips01e.sty del [ZIP del curso](../archivo/project-3-final/Paper-Templates/FormatoPaperLatex.zip), con ancho de texto adaptado a dos columnas en papel carta y logo UC. El póster recupera el azul, los subtítulos y el logo de la plantilla institucional. Los resultados experimentales están cerrados. La entrega final requiere los tres materiales revisados y autorización del equipo. [Enunciado oficial](../../ProyectoCurso-2026.pdf) · [Plan de redacción y cierre](../../docs/plans/2026-12-02_092315_entrega_3_proyecto.md)

## Auditoría humana

Auditoría consolidada el 7 de diciembre. Los tres revisores aceptaron 42 de 148 procedimientos y rechazaron 106. El artículo presenta los resultados ponderados por estrategia. El protocolo siguiente documenta el proceso.

Cada revisor completa los cinco archivos de su carpeta en [revision-equipo](../../data/units/project-e3/peteroa-v1/revision-equipo/). Fernando tiene 49 respuestas, Benjamín 49 y Rodrigo 50. Cada archivo corresponde a una sola estrategia, indicada por el nombre del archivo y por el campo `route` de cada ficha. Para consolidar, trasladar únicamente los campos `auditor`, `reviewer_type`, `judgment` y `reason` a la ficha con la misma estrategia e identificador en [audit-reviewed](../../data/units/project-e3/peteroa-v1/audit-reviewed/), que alimenta las tablas. Verificar que las 148 fichas coinciden una a una antes de regenerar los resultados. La [muestra original](../../data/units/project-e3/peteroa-v1/audit/) permite comprobar que se preservan enunciado, respuesta y selección. Desde la raíz, sustituir el identificador y los nombres de método por los asignados:

```bash
rtk proxy .venv/bin/python scripts/audit_review_server.py control dpo \
  --e3-reviewed data/units/project-e3/peteroa-v1/audit-reviewed \
  --reviewer IDENTIFICADOR_HUMANO
```

Comprobar los datos de entrada, las equivalencias, la fórmula, las operaciones y la conclusión. Registrar `keep`, `reject` o `uncertain` y el motivo específico. Una solución con número final correcto y pasos inválidos puede recibir `reject`. Una respuesta con solo el número y la unidad deja el procedimiento sin observar. Acordar el criterio para estos casos antes de repartir los archivos. Las comprobaciones que muestra la interfaz apoyan al revisor. Solo la persona emite el dictamen.

El generador calcula una proporción por método una vez cubiertas todas sus fichas y pondera cada estrato familia × dificultad por el número de éxitos automáticos que representa. El rango obtenido al tratar los inciertos como rechazo o aceptación mide la sensibilidad a ese dictamen. La incertidumbre de muestreo debe discutirse por separado, especialmente para las ocho respuestas DPO.

## Compilar desde la raíz

Se requieren el entorno del repositorio con el grupo `report`, pdfLaTeX, latexmk y los paquetes indicados por las fuentes. Los números y gráficos principales se regeneran únicamente con Peteroa. El artículo incorpora los contrastes y la tabla descriptiva de RTX desde sus respectivos JSON.

```bash
rtk proxy env PYTHONPATH=src uv run --locked --group report python scripts/render_e3.py \
  --run data/units/project-e3/peteroa-v1 \
  --out deliveries/project-3-final/source/results.tex
e3_build=$(rtk proxy mktemp -d)
rtk proxy latexmk -cd -pdf -interaction=nonstopmode -halt-on-error -outdir="$e3_build" \
  deliveries/project-3-final/source/paper.tex deliveries/project-3-final/source/poster.tex
rtk proxy pdfinfo "$e3_build/paper.pdf"
rtk proxy pdfinfo "$e3_build/poster.pdf"
```

Tras revisar los PDF, copiar las compilaciones a `paper.pdf` y `poster.pdf` en esta carpeta. Al incorporar los dictámenes humanos, regenerar las tablas y revisar la interpretación en el artículo, el póster y el guion. [Resultados H100](../../data/units/project-e3/peteroa-v1/test-paired.json) · [Sensibilidad](../../data/units/project-e3/peteroa-v1/validation-paired.json) · [Resultados RTX](../../data/units/project-e3/rtx-v1/test-paired.json)
