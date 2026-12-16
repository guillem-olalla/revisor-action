"""Detector de cambios sin registrar (guillem-olalla/AI-Brain#60, paso 1.5 de la F1).

Revisa los commits nuevos de la rama por defecto de cada repo y la protección de los repos públicos, y
devuelve hallazgos para una issue `sin-registro`. Es la garantía de detección de los repos privados,
donde `main` no se puede proteger sin pago.

Un commit está registrado si:
  - entró por un PR fusionado en esa rama que cita una issue de AI-Brain (la misma regla que el check
    «PR con issue», `pr_con_issue.issues_citadas`), o si casa con una excepción de la configuración
    (rutas permitidas y, si se dan, autores, committers, motores o que no lleve ningún trailer: p. ej. un bot
    que solo toca un archivo generado);
  - y, salvo los commits de merge y las excepciones con `sin_trailers`, lleva los trailers Issue, Actor y
    Sesion con la gramática de `pr_con_issue.GRAMATICA`;
  - y, si se dan las issues (`recolectar_issues`), alguna de las issues citadas por su PR existía y estaba
    abierta cuando se fusionó. Decisión de Guillem del 2026-12-14 (AI-Brain#55): el check por PR solo valida
    el formato, y esto lo comprueban el fusionador (AI-Brain#59) antes de fusionar y este detector después.
    Se mira `closed_at`: una issue que se cerró y se reabrió antes de la fusión cuenta por su último cierre.

Un repo público está protegido si alguno de sus rulesets es de rama, está activo, incluye la rama por
defecto, tiene las reglas pull_request, non_fast_forward y deletion y no tiene actores con bypass. La API
solo devuelve `bypass_actors` a quien puede administrar el repo: con un token de solo lectura, un ruleset que
cumple todo lo demás queda «sin comprobar», que no es un fallo pero se dice (`revisar_proteccion`).

Desde qué commit se revisa: `recolectar` recibe el sha de la rama por defecto que dejó la última pasada
correcta (`revisado`) y pide solo lo que ha entrado después (`compare`), así que un commit con la fecha
cambiada no se escapa y una noche sin pasada la cubre la siguiente. Sin `revisado` (la primera pasada), los
commits desde la fecha `desde`. Si `revisado` ya no está en la rama, se reescribió la historia: lo dice
`reescrita`.

Los hallazgos llevan repo, sha, autor, fecha y motivos, nunca contenido: ni mensajes de commit ni
valores de trailers.

La lógica es pura (`revisar_commit`, `revisar_commits`, `revisar_proteccion`, `cuerpo_issue`). `recolectar`
hace las llamadas REST con una función `pedir(ruta)` que se le pasa, así que se prueba sin red. Sin
dependencias fuera de la biblioteca estándar. Lo ejecuta el workflow `sin-registro.yml` de AI-Brain, que
fija este módulo por SHA y le da el token; este módulo no lee secretos.
"""
from urllib.parse import quote

from pr_con_issue import AI_BRAIN, GRAMATICA, NOMBRES, issues_citadas, trailers

REGLAS_PROTECCION = ("pull_request", "non_fast_forward", "deletion")
SIN_BYPASS = "no se pueden leer sus actores con bypass"
# El detalle de un commit trae como mucho 300 archivos por página: con 300 puede faltar alguno, y entonces
# no se sabe si el commit sale de las rutas de una excepción.
MAX_ARCHIVOS = 300


# ---------- commits ----------

def motivos_trailers(mensaje):
    """Qué falla en los trailers, sin copiar sus valores."""
    t = trailers(mensaje)
    motivos = []
    for clave, patron in GRAMATICA.items():
        valores = t.get(clave, [])
        if not valores:
            motivos.append(f"falta el trailer {NOMBRES[clave]}")
        elif len(valores) > 1:
            motivos.append(f"{NOMBRES[clave]} aparece {len(valores)} veces")
        elif not patron.match(valores[0]):
            motivos.append(f"{NOMBRES[clave]} no cumple la gramática")
    return motivos


def motor(mensaje):
    """El motor del trailer Sesion (`claude-code`, `mcp`...) si cumple la gramática; si no, None."""
    valores = trailers(mensaje).get("sesion", [])
    if len(valores) == 1 and GRAMATICA["sesion"].match(valores[0]):
        return valores[0].split("/", 1)[0]
    return None


def en_ruta(archivo, ruta):
    """Una ruta que acaba en «/» es una carpeta y cubre todo lo que hay debajo; si no, es un archivo exacto."""
    return archivo.startswith(ruta) if ruta.endswith("/") else archivo == ruta


def sin_ningun_trailer(mensaje):
    t = trailers(mensaje)
    return not any(t.get(clave) for clave in GRAMATICA)


def excepcion_que_casa(repo, commit, excepciones):
    """La primera excepción de `repo` que cubre el commit entero, o None.

    Una excepción: {"repo", "rutas": [carpetas con «/» final o archivos exactos], "autores": [logins]
    (opcional), "committers": [logins] (opcional), "motores": [motores de Sesion] (opcional),
    "ningun_trailer": bool (opcional: solo si el commit no lleva Issue, Actor ni Sesion),
    "sin_trailers": bool (opcional: no se le piden los trailers)}.
    Sin la lista de archivos (o si llegó truncada: `archivos` None) no casa ninguna."""
    archivos = commit.get("archivos") or []
    if not archivos:
        return None
    for e in excepciones:
        if e["repo"].lower() != repo.lower():
            continue
        if not all(any(en_ruta(a, r) for r in e["rutas"]) for a in archivos):
            continue
        if e.get("autores") is not None and commit.get("autor") not in e["autores"]:
            continue
        if e.get("committers") is not None and commit.get("committer") not in e["committers"]:
            continue
        if e.get("motores") is not None and motor(commit.get("mensaje")) not in e["motores"]:
            continue
        if e.get("ningun_trailer") and not sin_ningun_trailer(commit.get("mensaje")):
            continue
        return e
    return None


def abierta_al_fusionar(issue, fusionado_en):
    """issue: {"closed_at": ISO o None} de `recolectar_issues`, o None si no existe o es un PR."""
    if issue is None:
        return False
    return issue.get("closed_at") is None or issue["closed_at"] >= fusionado_en


def revisar_commit(repo, rama, commit, prs, excepciones=(), issues=None):
    """Motivos por los que el commit no está registrado; lista vacía si lo está.

    commit: {"sha", "autor", "committer" (opcional), "fecha", "mensaje", "padres", "archivos" (opcional)}.
    prs: los PR asociados al commit, [{"number", "merged_at", "base", "title", "body"}].
    issues: {n: issue o None} de `recolectar_issues`; None = no se mira si estaban abiertas."""
    motivos = []
    excepcion = excepcion_que_casa(repo, commit, excepciones)
    fusionados = sorted((p for p in prs if p.get("merged_at") and p.get("base") == rama), key=lambda p: p["number"])
    if excepcion is None:
        if not fusionados:
            motivos.append(f"no entró por un PR fusionado en {rama}")
        elif not any(issues_citadas(f"{p.get('title') or ''}\n{p.get('body') or ''}", repo) for p in fusionados):
            numeros = ", ".join(f"#{p['number']}" for p in fusionados)
            motivos.append(f"su PR ({numeros}) no cita una issue de AI-Brain")
        elif issues is not None and not any(
                abierta_al_fusionar(issues.get(n), p["merged_at"])
                for p in fusionados for n in issues_citadas(f"{p.get('title') or ''}\n{p.get('body') or ''}", repo)):
            numeros = ", ".join(f"#{p['number']}" for p in fusionados)
            motivos.append(f"ninguna issue citada por su PR ({numeros}) existía abierta al fusionar")
    exentos_de_trailers = commit.get("padres", 1) > 1 or (excepcion or {}).get("sin_trailers", False)
    if not exentos_de_trailers:
        motivos += motivos_trailers(commit.get("mensaje"))
    return motivos


def revisar_commits(repo, rama, commits, prs_de, excepciones=(), issues=None):
    """Hallazgos de los commits de un repo, en el orden recibido.

    prs_de: {sha: [PR]}. Devuelve [{"repo", "sha", "autor", "fecha", "motivos"}]."""
    hallazgos = []
    for c in commits:
        motivos = revisar_commit(repo, rama, c, prs_de.get(c["sha"], []), excepciones, issues)
        if motivos:
            hallazgos.append({"repo": repo, "sha": c["sha"], "autor": c.get("autor") or "desconocido",
                              "fecha": c.get("fecha") or "", "motivos": motivos})
    return hallazgos


# ---------- protección de los públicos ----------

def faltas_de_ruleset(rama, ruleset):
    faltas = []
    if ruleset.get("target") != "branch":
        faltas.append("no es de rama")
    if ruleset.get("enforcement") != "active":
        faltas.append("no está activo")
    ref = (ruleset.get("conditions") or {}).get("ref_name") or {}
    incluye = set(ref.get("include") or [])
    excluye = set(ref.get("exclude") or [])
    nombres = {"~DEFAULT_BRANCH", f"refs/heads/{rama}"}
    if not (incluye & (nombres | {"~ALL"})) or excluye & nombres:
        faltas.append(f"no incluye la rama por defecto ({rama})")
    tipos = {r.get("type") for r in ruleset.get("rules") or []}
    for regla in REGLAS_PROTECCION:
        if regla not in tipos:
            faltas.append(f"no tiene la regla {regla}")
    if "bypass_actors" not in ruleset or ruleset["bypass_actors"] is None:
        faltas.append(SIN_BYPASS)
    elif ruleset["bypass_actors"]:
        faltas.append("tiene actores con bypass")
    return faltas


def revisar_proteccion(repo, rama, rulesets):
    """(fallos, sin_comprobar) de la rama por defecto de un repo público; las dos vacías si está protegida.

    sin_comprobar: ningún ruleset cumple todo, pero alguno cumple todo menos que sus actores con bypass no se
    pueden leer (un token de solo lectura no los ve). No es un fallo: el que llama lo dice sin abrir nada."""
    if not rulesets:
        return ["no tiene ningún ruleset"], []
    motivos, dudosos = [], []
    for r in sorted(rulesets, key=lambda r: r.get("id", 0)):
        faltas = faltas_de_ruleset(rama, r)
        if not faltas:
            return [], []
        if faltas == [SIN_BYPASS]:
            dudosos.append(f"ruleset {r.get('id')}: {SIN_BYPASS}")
        motivos.append(f"ruleset {r.get('id')}: " + "; ".join(faltas))
    if dudosos:
        return [], dudosos
    return motivos, []


# ---------- issue ----------

def cuerpo_issue(hallazgos, proteccion, desde, hasta):
    """Markdown de la issue `sin-registro`. proteccion: {repo: [motivos]} (solo los que fallan)."""
    lineas = [f"Revisión del detector sin-registro (AI-Brain#60) de {desde} a {hasta}.", ""]
    if hallazgos:
        lineas += ["## Commits sin registrar", "", "| repo | sha | autor | fecha | motivo |", "|---|---|---|---|---|"]
        lineas += [f"| {h['repo']} | `{h['sha'][:7]}` | {h['autor']} | {h['fecha']} | {'; '.join(h['motivos'])} |"
                   for h in hallazgos]
        lineas.append("")
    if proteccion:
        lineas += ["## Repos públicos sin proteger", ""]
        lineas += [f"- {repo}: {'; '.join(m)}" for repo, m in sorted(proteccion.items())]
        lineas.append("")
    if not hallazgos and not proteccion:
        lineas += ["Nada sin registrar.", ""]
    return "\n".join(lineas)


# ---------- recolección (red inyectada) ----------

def paginado(pedir, ruta):
    sep = "&" if "?" in ruta else "?"
    todo, pagina = [], 1
    while True:
        lote = pedir(f"{ruta}{sep}per_page=100&page={pagina}")
        todo += lote
        if len(lote) < 100:
            return todo
        pagina += 1


def comparar(pedir, repo, base, cabeza):
    """(status, commits) de `compare/base...cabeza`, todas las páginas; None si la API no conoce `base` (404)."""
    commits, pagina = [], 1
    while True:
        d = pedir(f"/repos/{repo}/compare/{base}...{cabeza}?per_page=100&page={pagina}")
        if d is None:
            return None
        lote = d.get("commits") or []
        commits += lote
        if len(lote) < 100 or len(commits) >= d.get("total_commits", 0):
            return d.get("status"), commits
        pagina += 1


def recolectar(pedir, repo, desde, excepciones=(), revisado=None):
    """Lo que hay que revisar de un repo: {"rama", "cabeza", "commits", "prs_de", "publico", "rulesets",
    "reescrita"}.

    pedir(ruta) hace un GET a la API REST (ruta sin dominio) y devuelve el JSON, o None si responde 404.
    `revisado`: el sha de la rama por defecto que revisó la última pasada correcta. Con él, solo los commits
    que han entrado después (`compare`); si ya no está en la rama (`diverged`, `behind` o 404), `reescrita`
    es True y, si la API no lo conoce, se revisa desde la fecha ISO `desde`. Sin él, los commits desde
    `desde`. `cabeza` es el sha que se ha revisado: el `revisado` de la pasada siguiente. Los archivos de
    cada commit solo se piden si el repo tiene excepciones."""
    info = pedir(f"/repos/{repo}")
    if info is None:
        raise LookupError(f"{repo}: el token no ve el repo (404)")
    rama = info["default_branch"]
    publico = info.get("visibility") == "public" or info.get("private") is False
    cabeza = pedir(f"/repos/{repo}/commits/{quote(rama, safe='')}")["sha"]
    con_excepciones = any(e["repo"].lower() == repo.lower() for e in excepciones)
    crudos, reescrita = None, False
    if revisado == cabeza:
        crudos = []
    elif revisado:
        comparacion = comparar(pedir, repo, revisado, cabeza)
        if comparacion is None:
            reescrita = True
        else:
            status, crudos = comparacion
            reescrita = status not in ("ahead", "identical")
    if crudos is None:
        crudos = paginado(pedir, f"/repos/{repo}/commits?sha={cabeza}&since={desde}")
    commits, prs_de = [], {}
    for c in crudos:
        commit = {"sha": c["sha"], "autor": (c.get("author") or {}).get("login"),
                  "committer": (c.get("committer") or {}).get("login"),
                  "fecha": c["commit"]["author"]["date"], "mensaje": c["commit"]["message"],
                  "padres": len(c["parents"])}
        if con_excepciones:
            archivos = [f["filename"] for f in (pedir(f"/repos/{repo}/commits/{c['sha']}") or {}).get("files", [])]
            commit["archivos"] = archivos if len(archivos) < MAX_ARCHIVOS else None
        commits.append(commit)
        prs_de[c["sha"]] = [{"number": p["number"], "merged_at": p.get("merged_at"), "base": p["base"]["ref"],
                             "title": p.get("title"), "body": p.get("body")}
                            for p in pedir(f"/repos/{repo}/commits/{c['sha']}/pulls") or []]
    rulesets = None
    if publico:
        rulesets = [pedir(f"/repos/{repo}/rulesets/{r['id']}") for r in paginado(pedir, f"/repos/{repo}/rulesets")]
    return {"rama": rama, "cabeza": cabeza, "commits": commits, "prs_de": prs_de, "publico": publico,
            "rulesets": rulesets, "reescrita": reescrita}


def recolectar_issues(pedir, repo, prs_de, repo_issues=AI_BRAIN):
    """{n: {"closed_at"} o None} de cada issue citada por un PR fusionado de `prs_de`.

    pedir(ruta) devuelve el JSON, o None si la API responde 404. Un número que es un PR cuenta como no
    existente: no es una issue."""
    numeros = sorted({n for prs in prs_de.values() for p in prs if p.get("merged_at")
                      for n in issues_citadas(f"{p.get('title') or ''}\n{p.get('body') or ''}", repo)})
    issues = {}
    for n in numeros:
        d = pedir(f"/repos/{repo_issues}/issues/{n}")
        issues[n] = None if d is None or "pull_request" in d else {"closed_at": d.get("closed_at")}
    return issues
