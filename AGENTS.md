# AGENTS.md: revisor-action

Dos piezas que usan los demás repos de Guillem: el revisor informativo de PRs (composite action, `revisor.py`), fijado por tag, y el check obligatorio `pr-con-issue / validar` (workflow reutilizable `.github/workflows/pr-con-issue.yml`, lógica en `pr_con_issue.py`), fijado por SHA. Un error aquí llega a todos los consumidores en cuanto suben de versión, y un check obligatorio roto bloquea los merges de los repos con ruleset.

## Cómo se testea

```bash
python3 test_revisor.py
python3 test_pr_con_issue.py
python3 test_sin_registro.py
python3 test_fusionador.py
```

- Son deterministas, sin red y de menos de 1 s, salvo `test_pr_con_issue.py`, que tarda unos 2 s porque rompe a propósito cada control del testigo.
- El testigo del turno (guillem-olalla/AI-Brain#6) está escrito en `pr_con_issue.py` y **apagado**: sin el input `testigo`, el check decide, pide y escribe lo mismo que antes, y un test lo comprueba. Encenderlo (`aviso`, y después `obligatorio`) lo decide Guillem, en el PR de cada repo que llama al workflow. El evento que lee lo escribe `scripts/reclamar.py` de AI-Brain: si cambia allí su JSON o el nombre de la rama, cambia aquí.
- `pr_con_issue.py` pide también el relevo en el cuerpo del PR (guillem-olalla/AI-Brain#173): las reglas, en su cabecera. AI-Brain copia ese relevo a su issue con la misma gramática (`scripts/relevos.py`): si cambia aquí, cambia allí. Lo citado dentro del relevo no cuenta en `issues_citadas`, que usan también `fusionador.py` y `sin_registro.py`.
- `sin_registro.py` es el núcleo del detector nocturno de cambios sin registrar (guillem-olalla/AI-Brain#60): usa la gramática de `pr_con_issue.py`, revisa commits, rulesets y, si se le dan, si la issue citada estaba abierta al fusionar, con respuestas de la API que se le pasan, y nunca copia contenido a sus hallazgos. Revisa desde el sha de la última pasada correcta (`compare`), no desde una fecha, y separa la protección «sin comprobar» (un token de solo lectura no ve `bypass_actors`) de la que falla. Lo ejecuta el workflow `sin-registro.yml` de AI-Brain, que lo fija por SHA: un cambio aquí no le llega hasta que AI-Brain sube ese SHA con su PR, y su forma (`recolectar` devuelve un dict, `revisar_proteccion` un par) es la que usa `scripts/detector_sin_registro.py` de AI-Brain.
- `fusionador.py` decide la acción de cada pasada del fusionador en serie (guillem-olalla/AI-Brain#59), con la regla de fusión de guillem-olalla/AI-Brain#125, el OK de guillem-olalla/AI-Brain#132 y las decisiones de Guillem del 2026-12-31 en guillem-olalla/AI-Brain#59. La cola son los PR con la fusión automática activa, del más antiguo al más nuevo, y la acción es una: probar el primero que está listo junto con el `main` de ese momento, rechazarlo con motivo (conflicto, o sin una issue abierta) o nada. Nunca actualiza una rama, porque anularía el «Approve». El workflow de AI-Brain publica el resultado en el check `en serie`, sobre el sha probado; en rojo, ese sha no se vuelve a probar. Un PR que no está listo no bloquea la cola: checks sin terminar o en rojo, borrador, o riesgo alto sin el OK (`ok_de`: un Approve vigente de la cuenta de Guillem sobre el sha de cabeza, que no vale si el PR lo abrió esa misma cuenta). `riesgo_de` da el riesgo de un PR (sus issues y la regla de rutas, que solo sube) y `riesgo_de_issue` el de una issue (sus etiquetas `riesgo:*` y su cuerpo; solo lo baja Guillem); son las mismas que usará el check `riesgo`. Nadie fusiona con la API. Todavía no lo ejecuta ningún workflow: será el de AI-Brain, que lo fija por SHA. Si cambia la forma de `siguiente` o de `pr_de_api`, cambia allí.
- CI: `test.yml` los corre en cada push y PR a `main` (`test_pr_con_issue.py` también en Windows) y falla si el código del check no es el del SHA que llama su workflow, y `pr-con-issue-propio.yml` pasa el check sobre los PR de este repo.

## Qué no se toca

- **El check `pr-con-issue` se fija por SHA** (guillem-olalla/AI-Brain#173): cada consumidor llama al workflow en un SHA de `main`, y el workflow llama a su action en el SHA del commit que trae el código. Si cambias `pr_con_issue.py` o `pr-con-issue/`, haz un commit con el código y, en el mismo PR, otro que ponga el SHA del primero en `pr-con-issue.yml`: `test.yml` falla si no coinciden. Tiene que entrar con commit de merge, que conserva ese SHA. Después, cada consumidor sube el suyo con su PR. `@v2` es la versión anterior al relevo y no se mueve.
- **Un tag publicado no se mueve.** El revisor se fija por tag (`@v1`), nunca por `@main`. Un cambio suyo sale como tag nuevo cuando `test.yml` está verde en `main`, y cada consumidor sube de tag con su propio PR. Publicar un tag lo decide Guillem.
- **El nombre del check** (`pr-con-issue / validar`): los rulesets lo exigen por nombre exacto. Cambiarlo deja los PR de esos repos esperando un check que no llega.
- **El revisor nunca bloquea el merge:** comenta, y su job termina en success.
- **Sin secretos en el workflow reutilizable.** El check por PR solo valida el formato. Que la issue citada exista y esté abierta lo comprueban el fusionador antes de fusionar y el detector después (`sin_registro.recolectar_issues`), por decisión de Guillem del 2026-12-14 (guillem-olalla/AI-Brain#55). El input `issues-token` del workflow sigue ahí para no romper la interfaz publicada, pero ningún consumidor lo usa.
- El repo es público: nada de datos, IPs ni nombres de máquinas en el código, los tests ni los ejemplos.

## Issues

Las issues viven en guillem-olalla/AI-Brain: rama `<n>-slug` y trailers `Issue`, `Actor` y `Sesion` en cada commit. Las de este repo: guillem-olalla/AI-Brain#55 (check «PR con issue» y trailers), guillem-olalla/AI-Brain#173 (relevo exigido en el PR), guillem-olalla/AI-Brain#60 (detector sin-registro), guillem-olalla/AI-Brain#59 (fusionador en serie), guillem-olalla/AI-Brain#15 (revisor y check del mapa como checks obligatorios), guillem-olalla/AI-Brain#6 (testigo del turno, apagado) y guillem-olalla/AI-Brain#36 (repos públicos y escaneo del historial).
