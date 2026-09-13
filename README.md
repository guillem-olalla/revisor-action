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

## Versionado

- Los consumidores fijan un tag (`@v1`), nunca `@main`.
- **Un tag publicado no se mueve.** Si `v1` se moviera, un cambio llegaria a los cinco repos a la vez sin que nadie lo pidiera, que es justo lo que el tag evita.
- Un cambio sale como tag nuevo (`v2`, `v3`...) cuando `test.yml` esta verde en `main`. Despues se sube el tag en cada consumidor con su propio PR, y su workflow lo prueba antes del merge.

## Desarrollo

```bash
python3 test_revisor.py   # gate test: determinista, sin red, menos de 1 s
```

`test.yml` corre el mismo test en cada push y PR a `main`, y ahi si falla el job.
