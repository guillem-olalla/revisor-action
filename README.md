# revisor-action

Revisor de PRs informativo, como composite action. Comenta en cada PR:

- referencias rotas en los `.md` (rutas del repo y nombres de documento que no existen),
- patrones prohibidos (por ejemplo `git add` indiscriminado),
- binarios fuera de su carpeta (por ejemplo, algo que no es PDF en `cvs/`),
- archivos que no ha podido leer (UTF-16, bytes no UTF-8). Un archivo que el revisor no lee es justo donde se esconderia algo.

Nunca bloquea el merge.

La logica vive aqui y solo aqui: `revisor.py` y su gate test `test_revisor.py`. Cada repo pone unicamente su `revisor/config.json` y un workflow que llama a esta action por tag.

## Aviso: si un repo consumidor se hace publico, esta action tiene que hacerse publica

Este repo es **privado**. GitHub solo deja usar una action privada desde **otros repos privados** del mismo usuario. Si alguno de los repos consumidores pasa a publico, ese repo **deja de poder usar la action** y su revisor falla hasta que este repo tambien sea publico.

Antes de hacer publico cualquier repo de la lista de abajo, haz publico este (Settings > General > Change visibility). No hay que tocar nada en los consumidores.

Referencias:
- [Managing GitHub Actions settings for a repository](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository), seccion de acceso desde repos privados: el acceso esta "allowed only from private repositories".
- [Set the level of access for workflows outside of the repository](https://docs.github.com/en/rest/actions/permissions#set-the-level-of-access-for-workflows-outside-of-the-repository): el endpoint "only applies to private repositories".

## Acceso desde los otros repos

Configurado por API, no por la web:

```bash
gh api -X PUT repos/guillem-olalla/revisor-action/actions/permissions/access -f access_level=user
gh api repos/guillem-olalla/revisor-action/actions/permissions/access   # {"access_level":"user"}
```

`user` significa: accesible desde workflows de repos privados del mismo usuario. Si se vuelve a `none`, los cinco consumidores dejan de poder cargar la action.

## Consumidores

| Repo | Config |
|---|---|
| guillem-olalla/CV-Agent | `revisor/config.json` |
| guillem-olalla/FundAImental-SaaS | `revisor/config.json` |
| guillem-olalla/polymarket-copytrader | `revisor/config.json` |
| guillem-olalla/agent-analisi-fonamental | `revisor/config.json` |
| guillem-olalla/mailagent | `revisor/config.json` |

## Uso

`.github/workflows/revisor.yml` en el repo consumidor:

```yaml
name: revisor

on:
  pull_request:
    branches: [main]

permissions:
  contents: read
  pull-requests: write

jobs:
  revisar:
    name: Revisor de PRs
    runs-on: ubuntu-latest
    steps:
      # fetch-depth 0: sin historia completa no hay merge-base que calcular.
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: guillem-olalla/revisor-action@v1
        continue-on-error: true
        with:
          github-token: ${{ secrets.GITHUB_TOKEN }}
          config: revisor/config.json
```

Inputs:

| input | obligatorio | por defecto | que es |
|---|---|---|---|
| `github-token` | si | | Token para comentar. `secrets.GITHUB_TOKEN` con `pull-requests: write`. |
| `config` | no | `revisor/config.json` | Ruta de la config, relativa a la raiz del repo. |

## Config

Todas las claves estan documentadas con notas `_nota_*` dentro de cada `config.json`. Resumen:

| clave | que hace |
|---|---|
| `patrones_prohibidos` | Regex de Python por linea, con etiqueta y motivo. Tambien dentro de bloques de codigo, a proposito. |
| `excluir_de_patrones` | Archivos que contienen los patrones de forma legitima. |
| `marca_permitido` | Una linea con esta marca se salta en patrones. |
| `placeholders` | Tokens que descartan una referencia (`DATE`, `TICKER`...). Lista corta: una palabra normal crea un punto ciego. |
| `marcadores_externos` | Si una linea nombra otro repo, sus nombres pelados no se comprueban. Sin mayusculas y con cualquier separador. Nunca el repo propio. |
| `ignorar_referencias` | Referencias citadas a proposito aunque no existan. |
| `carpetas_vigiladas` | Carpetas donde solo entran ciertas extensiones de binario. Opcional. |
| `extensiones_binarias` | Extensiones que no se leen como texto. |

## Check "PR con issue" y relevo (AI-Brain#55 y AI-Brain#173)

Distinto del revisor: este **sí falla**. Es la puerta del paso 1.3 de la F1 (guillem-olalla/AI-Brain#55) y exige el relevo (guillem-olalla/AI-Brain#173).

**Falla si:**
- el PR no cita una issue de AI-Brain como `guillem-olalla/AI-Brain#n`, en el título o en el cuerpo (en el propio AI-Brain vale también `#n`);
- algún commit del PR que no sea de merge no lleva `Issue`, `Actor` y `Sesion` con esta gramática:

| Trailer | Gramática |
|---|---|
| `Issue` | `^guillem-olalla/AI-Brain#[1-9][0-9]*$` |
| `Actor` | `^(persona/[A-Za-z0-9-]{1,39}\|agente/[a-z0-9][a-z0-9-]{0,62} \([A-Za-z0-9-]{1,39}\))$` |
| `Sesion` | `^(claude-code\|opencode\|codex\|antigravity\|actions\|mcp\|manual)/[A-Za-z0-9._:/-]{1,200}$` |

**Y falla si el cuerpo del PR no trae su relevo** (guillem-olalla/AI-Brain#173), que AI-Brain copia a la issue:
- una sola sección `## Relevo`, que acaba en el siguiente encabezado de nivel 1 o 2, en una línea `---` o al final. En un comentario HTML o en un bloque de código no cuenta;
- los siete campos con contenido: De, Para, Objetivo, Artefactos, Decisiones, Preguntas abiertas y Siguiente paso. El valor puede ir en las líneas siguientes y «ninguna» vale;
- la línea `Sesion: <motor>/<id>`, con la gramática de la tabla;
- fuera del relevo, `Parte de` o una palabra de cierre (`Closes`, `Fixes`, `Resolves`) con la issue de AI-Brain. En AI-Brain vale `#n`; en los demás, solo `guillem-olalla/AI-Brain#n`. `Refs` no vale;
- dentro del relevo, ninguna palabra de cierre seguida de una issue, porque GitHub la cerraría al fusionar.

Lo que el relevo cita no cuenta como issue del PR, tampoco para el fusionador ni para el detector. Si falta algo, el resumen del job dice qué y da esta plantilla, sin copiar nada del PR; al editar la descripción, el check se relanza:

```markdown
Parte de guillem-olalla/AI-Brain#<n>

## Relevo

- **De:** <quién lo deja: motor y sesión>
- **Para:** <quién sigue>
- **Objetivo:** <qué se quería conseguir>
- **Artefactos:** <PR, commits, archivos, runs>
- **Decisiones:** <qué se ha decidido, o «ninguna»>
- **Preguntas abiertas:** <qué falta por saber, o «ninguna»>
- **Siguiente paso:** <qué toca ahora y a quién>

Sesion: <motor>/<id>

---
```

**Que la issue exista y esté abierta: desde la S2.** Decisión del 2026-12-09:
- Hasta entonces el check valida solo el **formato** de la cita y de los trailers, y el resumen del job dice que la issue no se ha comprobado.
- La comprobación (issue citada y las de los trailers `Issue`: existe, no es un PR y está abierta) ya está escrita y probada en `pr_con_issue.py`.
- Se activa cuando el reutilizable genere el token de la GitHub App (AI-Brain#23) y lo pase en el input `issues-token` de la action.
- No se usa ningún secreto de los repos consumidores.

Los trailers se leen en los párrafos finales del mensaje, aunque haya una línea en blanco antes de `Co-Authored-By`.

**El testigo del turno: apagado** (guillem-olalla/AI-Brain#6). Si una sesión de AI-Brain ha tomado la issue con `scripts/turno.py`, sus commits llevan su número de turno, una línea por issue:

```text
Testigo: guillem-olalla/AI-Brain#6 3
Testigo: guillem-olalla/AI-Brain#61 1
```

- El testigo del PR para una issue es el mayor de todos sus commits. Vale si es el último que se ha dado para esa issue; si otra sesión la tomó después, se rechaza, y quien la tenga puede seguir el mismo PR con un commit que lleve el suyo.
- No se mira la hora: un turno vencido o soltado que nadie ha tomado después vale, así que un PR puede esperar días a un «Approve».
- Un PR sin testigo nunca se bloquea. Si tiene commits de un agente, se dice.
- El último testigo se lee de la rama `reclamaciones/<n>` de AI-Brain con el `GITHUB_TOKEN` del job. AI-Brain es privado, así que en los demás repos solo se comprueba el formato, y el resumen lo dice. No se usa ningún secreto.
- El check es la foto del momento en que corre: que otra sesión tome la issue después no lo relanza.

Se enciende en quien llama al workflow, en un SHA que ya traiga este input:

```yaml
  pr-con-issue:
    uses: guillem-olalla/revisor-action/.github/workflows/pr-con-issue.yml@<sha>
    with:
      testigo: aviso        # lo dice y no bloquea; `obligatorio` bloquea; sin esta línea, apagado
```

**Piezas:**
- `pr_con_issue.py`: la lógica, en funciones puras, con su gate test `test_pr_con_issue.py`, que corre en Linux y Windows;
- `pr-con-issue/action.yml`: la composite action;
- `.github/workflows/pr-con-issue.yml`: el workflow reutilizable.

Uso en cada repo, en `.github/workflows/pr-con-issue.yml`:

```yaml
name: pr-con-issue

on:
  pull_request:
    types: [opened, edited, synchronize, reopened]

permissions:
  contents: read
  pull-requests: read
  issues: read

jobs:
  pr-con-issue:
    uses: guillem-olalla/revisor-action/.github/workflows/pr-con-issue.yml@<sha completo de un commit de main>
```

Se fija por **SHA**, no por tag: `@v2` es la versión anterior al relevo. El workflow, a su vez, llama a la action en el SHA del commit que trae su código, y `test.yml` falla si `pr_con_issue.py` o `pr-con-issue/` difieren de ese SHA. Para cambiar el check: un commit con el código y otro, en el mismo PR, que ponga su SHA en `.github/workflows/pr-con-issue.yml`.

El check sale en GitHub como **`pr-con-issue / validar`**.

**Repos públicos.** Igual que el revisor, un repo público no puede usar un workflow de este repo mientras sea privado. En `atlas` y `guillem-olalla.github.io` el check solo funciona cuando este repo sea público. Hasta entonces, **no** se pone como obligatorio en sus rulesets: si se exigiera un check que nunca llega, ningún PR podría fusionarse.

## Detector de cambios sin registrar (AI-Brain#60)

`sin_registro.py` es el núcleo del detector nocturno: decide qué commits de la rama por defecto de cada repo entraron sin pasar por el registro y si la rama por defecto de cada repo público sigue protegida. No abre nada ni lee secretos: lo ejecuta, **fijado por SHA** y no por tag, el workflow `sin-registro.yml` de guillem-olalla/AI-Brain, que le da el token de lectura y escribe la issue `sin-registro` desde otro job.

**Un commit está registrado si** entró por un PR fusionado en esa rama que cita una issue de AI-Brain que existía abierta al fusionar, y lleva `Issue`, `Actor` y `Sesion` (los merge no). O si casa con una excepción de la configuración:

| Campo | Qué pide |
|---|---|
| `repo`, `rutas` | todos los archivos del commit dentro de las rutas: con `/` final, una carpeta; sin ella, un archivo exacto |
| `autores`, `committers` | logins de GitHub del autor y del committer (`web-flow` es la web de GitHub) |
| `motores` | el motor de su `Sesion` |
| `ningun_trailer` | que no lleve ni `Issue` ni `Actor` ni `Sesion` |
| `sin_trailers` | no se le piden los trailers |

Si el detalle del commit llega con 300 archivos (puede faltar alguno), no casa con ninguna excepción.

**Desde dónde.** `recolectar` recibe el sha que revisó la última pasada correcta y pide solo lo que entró después (`compare`), así que la fecha de un commit no lo esconde y una noche sin pasada la cubre la siguiente. Sin sha, desde una fecha. Si el sha ya no está en la rama, `reescrita` lo dice.

**Protección de los públicos.** Un ruleset activo de rama, con la rama por defecto, `pull_request`, `non_fast_forward` y `deletion` y sin actores con bypass. La API solo da `bypass_actors` a quien administra el repo: con un token de solo lectura, un ruleset que cumple lo demás queda **sin comprobar**, que no es un fallo (`revisar_proteccion` devuelve `(fallos, sin_comprobar)`).

Los hallazgos llevan repo, sha, autor, fecha y motivos; nunca mensajes de commit ni valores de trailers.

## Versionado

- El check `pr-con-issue` se fija por SHA (ver su sección). Lo que sigue es para el revisor.
- Los consumidores fijan un tag (`@v1`), nunca `@main`.
- **Un tag publicado no se mueve.** Si `v1` se moviera, un cambio llegaria a los cinco repos a la vez sin que nadie lo pidiera, que es justo lo que el tag evita.
- Un cambio sale como tag nuevo (`v2`, `v3`...) cuando `test.yml` esta verde en `main`. Despues se sube el tag en cada consumidor con su propio PR, y su workflow lo prueba antes del merge.

## Desarrollo

```bash
python3 test_revisor.py       # gate test: determinista, sin red, menos de 1 s
python3 test_pr_con_issue.py  # gate test del check de la AI-Brain#55 y del relevo (AI-Brain#173), y del testigo (AI-Brain#6)
python3 test_sin_registro.py  # núcleo del detector sin-registro (AI-Brain#60)
python3 test_fusionador.py    # fusionador en serie (AI-Brain#59)
```

`test.yml` corre el mismo test en cada push y PR a `main`, y ahi si falla el job.
