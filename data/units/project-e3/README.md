# Ejecución de E3

**Cierre experimental al 3 de diciembre.** Peteroa es la comparación principal. Su test y el respaldo RTX están completos. La RTX terminó el 3 de diciembre a las 04:07:54 con 7.200 respuestas. El híbrido obtuvo 74,03 % de pass@1 y 87,92 % de pass@3 en esa máquina, frente a 69,65 % y 84,65 % de GRPO directo. Las secciones de ejecución siguientes conservan la secuencia histórica. Los dictámenes de la muestra H100 (148 respuestas) siguen pendientes. [Test RTX](rtx-v1/test-summary.json) · [Registro RTX](rtx-v1/execution.log) · [Paper, póster y guion](../../../deliveries/project-3-final/README.md)

Peteroa confirma acceso SSH y siete H100 de 80 GB. Las GPU se asignan por Slurm en
`peteroa-default`, cuenta `curso-iagenerativa`, QOS `regular`. El 2 de diciembre
se preparó el entorno con el lockfile del repositorio.

| Job | Trabajo | Condición |
| --- | --- | --- |
| 11946 | Cuatro pasos DPO y evaluación de 36 tareas de validación para medir el flujo en H100. | Una H100 asignada por Slurm. |
| 11948 | Entrenamiento, sensibilidad, validación, test común y preparación de la muestra humana. | Inicia únicamente tras finalizar con éxito 11946. |

Directorio remoto de esta ejecución: `e3-20261202-yy94lt`. La ruta de resultados dentro de ese directorio es
`data/units/project-e3/peteroa-v1`. Los pesos y estados de optimizador quedan fuera de Git.
SFT, GRPO, DPO y ambos repartos híbridos se entrenan en una H100 bajo el mismo presupuesto
nominal. Los tres adaptadores de E2 quedan disponibles como respaldo histórico. El manifiesto
del test se escribe después de completar validación y registra datos, código, adaptadores y
el número común de muestras. Los artefactos de E2 se conservan en su ruta de origen.

## Resultados de Peteroa

El job 11948 terminó correctamente el 2 de diciembre a las 18:32 de Santiago.
Se copiaron las 14.400 respuestas, las métricas, los registros Slurm y los
adaptadores finales. Se recalcularon los puntajes y los intervalos pareados
desde los crudos. Coinciden con los archivos del servidor. El test usó 360
tareas con ocho intentos por tarea y ruta.

| Ruta | Pass@1 | Pass@3 |
| --- | ---: | ---: |
| Base | 68,37 % | 83,59 % |
| SFT | 74,97 % | 82,96 % |
| GRPO | 69,51 % | 84,24 % |
| SFT → GRPO | 76,70 % | 87,19 % |
| DPO | 2,01 % | 2,15 % |

El híbrido superó a GRPO en 7,19 puntos de pass@1 (IC 95 % de 4,48 a 9,90).
Frente a solo SFT, su diferencia fue de 1,74 puntos (IC de −0,21 a 3,54).
En validación, el cambio de reparto 50 % menos 25 % fue de 0,09 puntos de
pass@1 (IC de −2,50 a 2,59). Con el corte del 25 %, el cambio entre el SFT
inicial y el híbrido tras GRPO fue de −0,56 puntos (IC de −2,50 a 1,30).

En DPO hubo 2.805 errores numéricos, 17 respuestas no interpretadas y
58 aciertos. La mediana fue de 20 tokens de salida y 128 tareas tuvieron
ocho respuestas idénticas. El registro de entrenamiento muestra que la
log-probabilidad de las preferidas y las rechazadas cayó respecto de la
referencia, aunque el margen de preferencia creció. [Diagnóstico de DPO](diagnostico-dpo.md)

Los crudos de las cinco rutas de test, las ocho corridas de validación,
los logs y los adaptadores finales quedaron en `peteroa-v1/`. Para verificar
la copia desde esa carpeta, ejecutar `sha256sum --check SHA256SUMS.raw`.

Las 148 respuestas aceptadas de la muestra se copiaron a
`peteroa-v1/audit-reviewed/` para completar los dictámenes humanos.
[Resumen de test](peteroa-v1/test-summary.json) ·
[Contrastes del test](peteroa-v1/test-paired.json) ·
[Sensibilidad en validación](peteroa-v1/validation-paired.json)

El piloto local de DPO verificó los 769 pares, completó cuatro pasos, actualizó 112 tensores
y recargó exactamente los pesos y logits. Fue una comprobación de implementación en la RTX
3050. Los resultados reportables provendrán de la asignación en Peteroa.

Mientras Slurm espera una H100, se lanzó un DPO de respaldo en la RTX 3050
con el presupuesto completo de 1.200 s. Queda en `rtx-backup/dpo` con su log
en `rtx-backup/dpo.log`. Sus pesos se mantienen separados de las corridas de
Peteroa y sirven para la alternativa del plan que reutiliza los adaptadores E2.
La primera ejecución local encontró un error CUDA por falta de memoria tras
guardar el paso 100 (814 s acumulados). Se verificaron los hashes del
checkpoint y se reanudó con `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`.
La receta y el presupuesto se conservaron. El nuevo log es
`rtx-backup/dpo-resume.log`.
La reanudación finalizó en el paso 147 con 1.204,34 s de entrenamiento
acumulado. Los 112 tensores del adaptador cambiaron, quedaron finitos y
se verificaron los hashes y la igualdad de pesos y logits al recargar.
El adaptador está en `rtx-backup/dpo/final/`.

## Ejecución independiente en la RTX

La corrida `rtx-v1` reutiliza los adaptadores SFT, GRPO e híbrido del 25 %
de E2 y el DPO de respaldo. Se verificaron los hashes y se recalcularon los
cuatro cierres de validación E2. Para sensibilidad, el híbrido al 50 %
parte del checkpoint SFT 190 (612,40 s de SFT) y destina el resto del
presupuesto a GRPO. Antes de abrir test, la RTX completa la validación de
DPO y de los checkpoints SFT e híbrido que faltan. El test local tiene
cuatro intentos por cada una de las 360 tareas de las cinco rutas.

La cola local escribe en `rtx-v1/execution.log`. Sus manifiestos, resultados
y muestras de auditoría quedan en `rtx-v1/`; los de H100 quedan en
`peteroa-v1/`. Se usan los mismos problemas y verificador. Si se publican
ambas corridas, identificarlas por hardware y tamaño de muestra. La corrida
principal será la H100 si completa el protocolo a tiempo para auditarla. Si
no, se usará la RTX completa. Esta decisión se toma sin mirar qué modelo
obtuvo la mejor puntuación. Los contrastes de eficiencia se hacen dentro de
cada GPU.

Para reanudar la RTX tras una interrupción, desde la raíz del repo y sin
otra instancia en la GPU local:

```bash
PYTHONPATH=src HF_HUB_OFFLINE=1 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True \
  flock -n data/units/project-e3/rtx-v1/.execution.lock \
  .venv/bin/python -u scripts/run_e3.py --root data/units/project-e3/rtx-v1 --rtx-backup
```

## Reproducir calificaciones y revisar trazas

Desde la raíz, con el entorno Python 3.12 de `uv.lock`, este comando recalcula las
etiquetas y métricas desde respuestas ya guardadas. Opera en CPU y verifica el hash del test.

```bash
PYTHONPATH=src uv run --locked python -m challenge.evaluate_hf \
  --score-only --tasks data/units/project-e2/dataset/private/test.jsonl \
  --out data/units/project-e3/peteroa-v1/test/control
```

Después de recibir las muestras en `peteroa-v1/audit/`, copiar los JSONL a
`peteroa-v1/audit-reviewed/` sin reemplazar copias ya revisadas. Cada persona puede abrir la
interfaz local para las rutas que tiene asignadas. El servidor registra el identificador
del revisor, el dictamen y un motivo. El revisor comprueba datos, fórmula, conversiones,
operaciones y conclusión, y conserva el texto original.

```bash
uv run --locked python scripts/audit_review_server.py control dpo \
  --e3-reviewed data/units/project-e3/peteroa-v1/audit-reviewed \
  --reviewer IDENTIFICADOR
```

Los [casos de desarrollo](development-cases.json) registran salidas esperadas y observadas
sin usar tareas del test. El [plan E3](../../../docs/plans/2026-12-02_092315_entrega_3_proyecto.md)
incluye el procedimiento para incorporar feedback de E2 si llega.
