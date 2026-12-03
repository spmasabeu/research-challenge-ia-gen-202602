# Diagnóstico de DPO en E3

## Hallazgo

DPO directo desde Qwen3-1.7B cayó a **2,01 % de pass@1 y 2,15 % de pass@3** en el test de Peteroa. El modelo base obtuvo **68,37 % y 83,59 %** con el mismo protocolo. El deterioro ya estaba presente en validación. DPO obtuvo **1,11 % de pass@1 en H100** y **3,43 % en la RTX**. El modelo base obtuvo 69,44 % en ambos cierres de validación. Los resultados respaldan un fallo de la receta de DPO directo ejecutada en el proyecto. El diagnóstico no compara todas las variantes de DPO posibles. [Test H100](peteroa-v1/test-summary.json) · [Validación H100](peteroa-v1/validation.json) · [Validación DPO en RTX](rtx-v1/validation/dpo/scores/verifier-11/summary.json)

La evidencia más directa es que la pérdida de DPO mejoró a costa de reducir la probabilidad de **ambas** respuestas de los pares. La rechazada cayó más, de modo que el margen de preferencia creció mientras la política aprendía a asignar menos probabilidad que el modelo base a las soluciones preferidas. Esto es compatible con el desplazamiento de verosimilitud descrito por Pal et al. [Pal et al., *Smaug*](https://arxiv.org/abs/2402.13228)

## Qué cambió entre métodos

| Ruta | Inicio y señal de entrenamiento |
| --- | --- |
| Base | Qwen3-1.7B de la revisión fijada, sin adaptador entrenado. |
| SFT | Qwen3-1.7B, con máxima verosimilitud sobre 3.362 soluciones. La pérdida aumenta directamente la probabilidad de los tokens de la respuesta correcta. |
| GRPO | Qwen3-1.7B, con grupos de cuatro respuestas que el modelo genera durante el entrenamiento. Verifier-11 califica cada resultado y GRPO usa las diferencias de recompensa dentro del grupo. |
| SFT → GRPO | Parte de un checkpoint SFT y continúa con el mismo GRPO. Se cuentan ambas fases dentro del presupuesto. |
| DPO | Qwen3-1.7B con un adaptador nuevo, sin fase SFT. Optimiza un margen sobre 769 pares fijos. La referencia es el Qwen original con LoRA desactivado. Usa pérdida sigmoide, beta 0,1, AdamW, tasa constante de 5×10⁻⁵, un par por microbatch y cuatro por paso del optimizador. |

Se eligió DPO directo para comparar un ajuste exclusivamente por preferencias, con el mismo modelo inicial y el mismo presupuesto nominal que las demás rutas. TRL describe un flujo que parte de SFT para acercar la política de referencia a las respuestas preferidas. El arranque tras SFT sería una variante separada y debe cobrar ese tiempo al presupuesto total. El artículo original también usó una receta de optimización distinta en sus defaults (RMSprop, 10⁻⁶, batch 64 y calentamiento). Esa diferencia hace razonable probar una receta más conservadora, pero no identifica por sí sola cuál hiperparámetro provocó la caída. [Configuración congelada DPO](peteroa-v1/config/dpo.json) · [Entrenador](../../../src/challenge/train.py) · [TRL 0.24.0](https://huggingface.co/docs/trl/v0.24.0/en/dpo_trainer) · [Rafailov et al., apéndice B](https://arxiv.org/html/2305.18290#A2)

En H100, DPO completó **709 pasos en 1.201,59 s**, unos **2.836 usos de pares**, equivalentes a **3,69 pasadas** por el corpus. En RTX llegó a **147 pasos**, unos **588 usos de pares** o **0,76 pasadas**. El fallo en validación de la RTX muestra que ni la H100 ni las casi cuatro pasadas son condiciones necesarias para observarlo. El número de pasos, la tasa, el arranque desde base y la composición de los pares siguen confundidos en la comparación. [Resultado H100](peteroa-v1/runs/dpo/result.json) · [Resultado RTX](rtx-backup/dpo/result.json)

## Qué demuestran los crudos

**La pérdida optimiza una diferencia.** Para una respuesta \(y\) y prompt \(x\), TRL registra la recompensa implícita \(r=\beta[\log\pi_\theta(y|x)-\log\pi_{\mathrm{ref}}(y|x)]\). La pérdida sigmoide premia un margen positivo \(r_{\rm elegido}-r_{\rm rechazado}\). Una recompensa implícita negativa indica menor log-probabilidad que la referencia para la secuencia, aunque su margen respecto de la otra respuesta sea positivo. Las cifras siguientes son medias de los pasos registrados, con pares de entrenamiento que cambian entre ventanas. [Código de TRL v0.24.0](https://github.com/huggingface/trl/blob/v0.24.0/trl/trainer/dpo_trainer.py) · [Log crudo H100](peteroa-v1/runs/dpo/steps.jsonl) · [Log crudo RTX](rtx-backup/dpo/steps.jsonl)

| Corrida y pasos | Pérdida | Recompensa elegida | Recompensa rechazada | Margen | Exactitud de pares del lote |
| --- | ---: | ---: | ---: | ---: | ---: |
| H100, 1–30 | 0,4831 | +1,02 | +0,30 | +0,72 | 76,7 % |
| H100, 101–147 | 0,1261 | +2,19 | −3,69 | +5,88 | 95,7 % |
| H100, 301–500 | 0,0194 | −1,82 | −13,25 | +11,44 | 99,3 % |
| H100, 660–709 | 0,0012 | −5,10 | −18,77 | +13,67 | 100 % |
| RTX, 101–147 | 0,1309 | −0,44 | −6,30 | +5,86 | 94,7 % |

En la última ventana H100, dividir por beta da unos **−51 nats** para la solución elegida y **−188 nats** para la rechazada respecto del modelo base. Ese **100 % mide ordenamiento de pares usados durante el entrenamiento**. El pass@1 mide si una respuesta libre resuelve problemas nuevos. [Métricas registradas por TRL](https://huggingface.co/docs/trl/v0.24.0/en/dpo_trainer#logged-metrics)

**El error es numérico y la generación pierde diversidad.** En las 2.880 salidas libres de DPO hubo 58 aciertos, **2.805 errores numéricos y 17 salidas sin interpretar**. Ninguna fue truncada. La mediana fue **20 tokens**, frente a 143 en base, SFT y GRPO y 156 en el híbrido. **2.760 de 2.880** salidas DPO tuvieron menos de 32 tokens y **128 de 360 tareas** tuvieron las ocho salidas exactamente iguales. Para la tarea de velocidad `1bf7e9200a2cfd40a701-easy`, la referencia es 7.477 m / 99 s = 75,525… m/s. DPO devolvió ocho veces `{"value": 747.7, "unit": "m/s"}`. La unidad y el JSON eran interpretables. [Crudos DPO](peteroa-v1/test/dpo/responses.jsonl) · [Etiquetas](peteroa-v1/test/dpo/scores/verifier-11/labels.jsonl)

**El corpus no muestra una preferencia global por respuestas breves.** Tokenizamos los pares sin tokens especiales con el tokenizer congelado. Las elegidas tienen mediana 140 tokens y las rechazadas 145. En 378 pares la elegida es más corta, en 382 es más larga y en nueve tienen la misma longitud. Las 769 elegidas están en el corpus SFT. Todas vienen de Qwen3-8B. De las rechazadas, 330 provienen del mismo profesor y 439 del modelo objetivo. Las 769 son errores numéricos según el verificador. El origen y el estilo sí pueden actuar como señales accidentales. La diferencia de origen no está aislada experimentalmente. [Pares originales](../project-e2/derived/dpo.jsonl) · [Construcción de pares](../../../src/challenge/derive.py) · [Park et al., sesgos de longitud en DPO](https://aclanthology.org/2024.findings-acl.297/)

**Controles de implementación.** Verificamos los hashes del adaptador y del test, recalculamos las métricas desde los crudos e inspeccionamos el código exacto del entrenamiento. El cargador rechaza pares con prompt ajeno a train, etiqueta invertida o secuencia conjunta que se truncaría. El chat template usa el mismo renderizador con razonamiento explícito desactivado en entrenamiento y evaluación. TRL descarta el prompt y el padding al calcular la pérdida de respuesta. El modelo de referencia usa el mismo Qwen con el adaptador desactivado. Las cinco rutas usan el mismo muestreo, el mismo verificador y el mismo límite de generación. Estos controles descartan las explicaciones sencillas de inversión de etiquetas, truncamiento y mezclas de evaluador. [Snapshot del entrenador de Peteroa](peteroa-v1/runs/dpo/code/train.py) · [Manifiesto de test](peteroa-v1/test-manifest.json)

## Sonda de checkpoints con pares de validación fijos

El job Slurm 12026 tomó dos tareas por familia de la validación del modelo base, con semilla 7305. Cada tarea tenía al menos una respuesta correcta y una numéricamente incorrecta, ambas generadas por la misma política base. Se eligió la primera respuesta de cada tipo según el registro. Se puntuaron exactamente las mismas 24 continuaciones en todos los checkpoints. La sonda sumó la log-probabilidad de los tokens de respuesta, incluido EOS, y excluyó los tokens del prompt. Se ejecutó en la CPU de Peteroa con BF16 sin cuantización para todos los checkpoints y la referencia. La comparación principal usa generación con NF4 en H100. [Sonda reproducible](../../../scripts/probe_dpo_e3.py) · [Log Slurm](peteroa-v1/analysis/dpo-probe-12026.log) · [Log-probabilidades por secuencia](peteroa-v1/analysis/dpo-validation-probe.json)

| Paso | Cambio medio en correcta (nats) | Cambio medio en incorrecta (nats) | Bajan ambas | Sube el margen |
| --- | ---: | ---: | ---: | ---: |
| 10 | +0,15 | −0,29 | 4/12 | 10/12 |
| 40 | −1,64 | −6,20 | 7/12 | 11/12 |
| 100 | −8,26 | −22,30 | 11/12 | 12/12 |
| 150 | −18,31 | −41,06 | 12/12 | 12/12 |
| 300 | −40,66 | −72,99 | 12/12 | 10/12 |
| Final, 709 | −89,26 | −126,93 | 12/12 | 10/12 |

Ya en el paso 40 las dos log-probabilidades medias cayeron. En el checkpoint final, las 12 soluciones correctas del panel perdieron probabilidad frente al modelo sin adaptador. El patrón se observa fuera del corpus de entrenamiento y persiste al usar para ambos lados respuestas del mismo generador. Esto acredita el deterioro de la log-probabilidad condicionada en esta muestra. Sus tareas se eligieron por contener ambos tipos de respuesta y la sonda mide probabilidad de secuencias fijadas. Para localizar cuándo cae el pass@1 hacen falta generaciones de validación por checkpoint en el protocolo original. [Resumen numérico](peteroa-v1/analysis/dpo-validation-probe-summary.json)

## Magnitud y forma de la caída en los dos equipos

| Equipo | Muestras por tarea | Pass@1 base → DPO | Diferencia en puntos porcentuales (IC 95 %) | Pass@3 base → DPO |
| --- | ---: | ---: | ---: | ---: |
| Peteroa H100 | 8 | 68,37 % → 2,01 % | −66,35 [−69,48, −63,23] | 83,59 % → 2,15 % |
| RTX local | 4 | 69,51 % → 2,78 % | −66,74 [−69,86, −63,47] | 84,10 % → 3,19 % |

Cada evaluación comprende 360 tareas. Los intervalos usan 2.000 remuestreos pareados de los 120 problemas físicos, manteniendo juntas sus tres variantes y estratificando por familia y estructura. Cuantifican incertidumbre entre problemas. Las corridas comparten datos y semilla de entrenamiento, por lo que queda pendiente estimar la variabilidad entre semillas. Las diferencias se calculan antes del redondeo. [Comparaciones H100](peteroa-v1/test-paired.json) · [Comparaciones RTX](rtx-v1/test-paired.json)

**Concentración de los aciertos.** Al agrupar las etiquetas H100 por tarea, 351 de 360 tuvieron cero aciertos DPO en ocho intentos. Siete tuvieron ocho aciertos y dos tuvieron uno. Así se explican los 58 aciertos y la mejora de solo 0,14 puntos al pasar de pass@1 a pass@3. Con el modelo base, 38 tareas quedaron sin aciertos en ocho intentos. La mejor familia de DPO fue velocidad (6,88 % de pass@1 frente a 85,63 % base). Luminosidad y voltaje quedaron en cero, frente a 38,13 % y 77,50 % base, respectivamente. Incluso contando como correctas las 17 salidas sin interpretar, DPO alcanzaría solo 2,60 % en Peteroa. En la RTX, 348 tareas quedaron sin aciertos DPO en cuatro intentos. [Etiquetas H100](peteroa-v1/test/dpo/scores/verifier-11/labels.jsonl) · [Resultados H100 por familia](peteroa-v1/test-summary.json) · [Etiquetas RTX](rtx-v1/test/dpo/scores/verifier-11/labels.jsonl)

**Cambio de formato aprendido.** Contamos las respuestas cuyo texto completo, tras quitar espacios exteriores, se puede leer con `json.loads` como un objeto que contiene `value` y `unit`. En H100 cumplieron 2.865 de 2.880 respuestas DPO (99,48 %) y cero en cada una de las otras cuatro rutas. En RTX cumplieron 1.399 de 1.440 (97,15 %) y cero en cada una de las otras rutas. Ninguna de las 769 respuestas elegidas ni de las 769 rechazadas del corpus DPO cumple ese criterio. El prompt pide explicar los pasos y terminar con un resultado. El modelo ajustado genera casi siempre solo el objeto final. La métrica de acierto evalúa magnitud y unidad, de modo que omitir los pasos por sí solo no produce un error numérico. Este conteo describe el comportamiento observable y deja abierta la dirección causal entre abreviar y equivocarse. [Crudos H100](peteroa-v1/test/dpo/responses.jsonl) · [Crudos RTX](rtx-v1/test/dpo/responses.jsonl) · [Pares de entrenamiento](../project-e2/derived/dpo.jsonl)

## Qué faltaría para aislar la causa

El resultado oficial conserva el DPO ejecutado. Para aislar la causa en otra iteración, usar validación y medir pass@1 de generación, longitud y diversidad junto a las dos log-probabilidades. Comparar checkpoints intermedios en igual número de pasos, variar tasa o beta de a uno, y comparar DPO directo contra SFT → DPO con una referencia SFT fija. Controlar el origen de los negativos o usar pares de la misma política evalúa cuánto contribuyó el diseño del corpus. El test de E3 queda reservado como evidencia de la receta reportada.
