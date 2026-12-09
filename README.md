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

## Check "PR con issue" (AI-Brain#55)

Distinto del revisor: este **sí falla**. Es la puerta del paso 1.3 de la F1 (guillem-olalla/AI-Brain#55).

**Falla si:**
- el PR no cita una issue de AI-Brain como `guillem-olalla/AI-Brain#n`, en el título o en el cuerpo (en el propio AI-Brain vale también `#n`);
- esa issue no existe, o es un PR;
- algún commit del PR que no sea de merge no lleva `Issue`, `Actor` y `Sesion` con esta gramática:

| Trailer | Gramática |
|---|---|
| `Issue` | `^guillem-olalla/AI-Brain#[1-9][0-9]*$` |
| `Actor` | `^(persona/[A-Za-z0-9-]{1,39}\|agente/[a-z0-9][a-z0-9-]{0,62} \([A-Za-z0-9-]{1,39}\))$` |
| `Sesion` | `^(claude-code\|opencode\|codex\|antigravity\|actions\|mcp\|manual)/[A-Za-z0-9._:/-]{1,200}$` |

Las issues que salen en los trailers `Issue` también se comprueban. Los trailers se leen en los párrafos finales del mensaje, aunque haya una línea en blanco antes de `Co-Authored-By`.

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
    uses: guillem-olalla/revisor-action/.github/workflows/pr-con-issue.yml@v2
    secrets:
      issues-token: ${{ secrets.AIBRAIN_ISSUES_TOKEN }}
```

El check sale en GitHub como **`pr-con-issue / validar`**.

**El secreto `AIBRAIN_ISSUES_TOKEN`:**
- Es un token de grano fino con lectura de issues de guillem-olalla/AI-Brain, guardado como secreto de Actions en cada repo que no es AI-Brain.
- Sin él, el `GITHUB_TOKEN` del repo no puede leer las issues de otro repo privado, y el check falla diciéndolo.
- En AI-Brain no hace falta: basta su `GITHUB_TOKEN` con `issues: read`.
- Está en la lista de la rotación de tokens (AI-Brain#79).

**Repos públicos.** Igual que el revisor, un repo público no puede usar un workflow de este repo mientras sea privado. En `atlas` y `guillem-olalla.github.io` el check solo funciona cuando este repo sea público. Hasta entonces, **no** se pone como obligatorio en sus rulesets: si se exigiera un check que nunca llega, ningún PR podría fusionarse.

## Versionado

- Los consumidores fijan un tag (`@v1`), nunca `@main`.
- **Un tag publicado no se mueve.** Si `v1` se moviera, un cambio llegaria a los cinco repos a la vez sin que nadie lo pidiera, que es justo lo que el tag evita.
- Un cambio sale como tag nuevo (`v2`, `v3`...) cuando `test.yml` esta verde en `main`. Despues se sube el tag en cada consumidor con su propio PR, y su workflow lo prueba antes del merge.

## Desarrollo

```bash
python3 test_revisor.py       # gate test: determinista, sin red, menos de 1 s
python3 test_pr_con_issue.py  # gate test del check de la AI-Brain#55
```

`test.yml` corre el mismo test en cada push y PR a `main`, y ahi si falla el job.
