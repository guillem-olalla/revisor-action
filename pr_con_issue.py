"""Check "PR con issue" (guillem-olalla/AI-Brain#55, paso 1.3 de la F1).

Falla si el PR no cita una issue de AI-Brain como guillem-olalla/AI-Brain#n o si algún commit del
PR (salvo los de merge) no lleva los trailers Issue, Actor y Sesion con la gramática aprobada. En el
propio AI-Brain también vale citar #n a secas.

Que la issue exista y esté abierta se comprueba solo si llega ISSUES_TOKEN: decisión de Guillem del
2026-12-09, se activa en la S2 con el token de la GitHub App (AI-Brain#23). Hasta entonces el
informe dice que no se ha comprobado.

La lógica son funciones puras (validar, trailers, issues_citadas); main() solo lee el evento,
pide los commits y, con token, el estado de las issues, con la librería estándar.

    python3 pr_con_issue.py        (en Actions: GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_TOKEN
                                    y, desde la S2, ISSUES_TOKEN)
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

AI_BRAIN = "guillem-olalla/AI-Brain"
GRAMATICA = {
    "issue": re.compile(r"^guillem-olalla/AI-Brain#([1-9][0-9]*)$"),
    "actor": re.compile(r"^(persona/[A-Za-z0-9-]{1,39}|agente/[a-z0-9][a-z0-9-]{0,62} \([A-Za-z0-9-]{1,39}\))$"),
    "sesion": re.compile(r"^(claude-code|opencode|codex|antigravity|actions|mcp|manual)/[A-Za-z0-9._:/-]{1,200}$"),
}
NOMBRES = {"issue": "Issue", "actor": "Actor", "sesion": "Sesion"}
LINEA_TRAILER = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*):[ \t]*(.*)$")
CITA = re.compile(r"(?<![\w.-])guillem-olalla/AI-Brain#([1-9][0-9]*)\b", re.IGNORECASE)
CITA_CORTA = re.compile(r"(?<![\w/#])#([1-9][0-9]*)\b")


def es_ai_brain(repo):
    return repo.lower() == AI_BRAIN.lower()


def issues_citadas(texto, repo):
    """Números de issue de AI-Brain citados en el título o el cuerpo del PR."""
    texto = texto or ""
    numeros = {int(n) for n in CITA.findall(texto)}
    if es_ai_brain(repo):
        numeros |= {int(n) for n in CITA_CORTA.findall(texto)}
    return numeros


def trailers(mensaje):
    """Trailers del final del mensaje: los párrafos finales hechos solo de líneas 'Clave: valor'.

    Admite varios párrafos seguidos (Issue/Actor/Sesion, línea en blanco, Co-Authored-By), que es
    el formato del harness; git interpret-trailers solo miraría el último. Devuelve
    {clave en minúsculas: [valores]}."""
    parrafos = [p for p in re.split(r"\n[ \t]*\n", (mensaje or "").strip()) if p.strip()]
    resultado = {}
    for parrafo in reversed(parrafos[1:]):            # el primero es el asunto: nunca es trailer
        lineas = parrafo.splitlines()
        if not all(LINEA_TRAILER.match(l) or l.startswith((" ", "\t")) for l in lineas):
            break
        if not LINEA_TRAILER.match(lineas[0]):
            break
        for linea in lineas:
            m = LINEA_TRAILER.match(linea)
            if m:
                resultado.setdefault(m.group(1).lower(), []).append(m.group(2).strip())
    return resultado


def errores_commit(sha, mensaje):
    """Errores de trailers de un commit; lista vacía si está bien."""
    t = trailers(mensaje)
    errores = []
    for clave, patron in GRAMATICA.items():
        valores = t.get(clave, [])
        if not valores:
            errores.append(f"{sha[:7]}: falta el trailer {NOMBRES[clave]}")
        elif len(valores) > 1:
            errores.append(f"{sha[:7]}: {NOMBRES[clave]} aparece {len(valores)} veces")
        elif not patron.match(valores[0]):
            errores.append(f"{sha[:7]}: {NOMBRES[clave]} no cumple la gramática: {valores[0]!r}")
    return errores


def issue_de_commit(mensaje):
    valores = trailers(mensaje).get("issue", [])
    m = GRAMATICA["issue"].match(valores[0]) if len(valores) == 1 else None
    return int(m.group(1)) if m else None


def validar(titulo, cuerpo, repo, commits, estado=None):
    """commits: [{'sha', 'mensaje', 'padres'}]. estado(n) -> 'abierta', 'cerrada', 'no existe' o un
    texto de error; None = no se comprueban las issues (hasta la S2).
    Devuelve la lista de errores; vacía = el check pasa."""
    errores = []
    citadas = issues_citadas(f"{titulo or ''}\n{cuerpo or ''}", repo)
    if not citadas:
        forma = "guillem-olalla/AI-Brain#n o #n" if es_ai_brain(repo) else "guillem-olalla/AI-Brain#n"
        errores.append(f"el PR no cita ninguna issue de AI-Brain ({forma}) en el título ni en el cuerpo")
    por_comprobar = set(citadas)
    for c in commits:
        if c["padres"] > 1:
            continue                                   # los merge no se escriben a mano
        errores.extend(errores_commit(c["sha"], c["mensaje"]))
        n = issue_de_commit(c["mensaje"])
        if n is not None:
            por_comprobar.add(n)
    if estado is None:
        return errores
    for n in sorted(por_comprobar):
        e = estado(n)
        if e == "cerrada":
            errores.append(f"la issue guillem-olalla/AI-Brain#{n} está cerrada")
        elif e == "no existe":
            errores.append(f"la issue guillem-olalla/AI-Brain#{n} no existe (o es un PR)")
        elif e != "abierta":
            errores.append(f"no se ha podido comprobar guillem-olalla/AI-Brain#{n}: {e}")
    return errores


# ---------- red: solo en main() ----------

def pedir(url, token):
    peticion = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
        "Authorization": f"Bearer {token}", "User-Agent": "pr-con-issue"})
    with urllib.request.urlopen(peticion, timeout=20) as r:
        return json.load(r)


def commits_del_pr(api, repo, numero, token):
    commits, pagina = [], 1
    while True:
        lote = pedir(f"{api}/repos/{repo}/pulls/{numero}/commits?per_page=100&page={pagina}", token)
        commits += [{"sha": c["sha"], "mensaje": c["commit"]["message"], "padres": len(c["parents"])}
                    for c in lote]
        if len(lote) < 100:
            return commits
        pagina += 1


def comprobador(api, token):
    cache = {}

    def estado(n):
        if n not in cache:
            try:
                datos = pedir(f"{api}/repos/{AI_BRAIN}/issues/{n}", token)
                if "pull_request" in datos:
                    cache[n] = "no existe"
                else:
                    cache[n] = "abierta" if datos.get("state") == "open" else "cerrada"
            except urllib.error.HTTPError as e:
                cache[n] = "no existe" if e.code == 404 else f"HTTP {e.code} con el token de issues"
        return cache[n]
    return estado


def main():
    evento = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))
    pr = evento["pull_request"]
    repo = os.environ["GITHUB_REPOSITORY"]
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    token = os.environ["GITHUB_TOKEN"]
    token_issues = os.environ.get("ISSUES_TOKEN")
    commits = commits_del_pr(api, repo, pr["number"], token)
    estado = comprobador(api, token_issues) if token_issues else None
    errores = validar(pr.get("title"), pr.get("body"), repo, commits, estado)
    informe = [f"PR #{pr['number']} de {repo}: {len(commits)} commits revisados."]
    informe += [f"- {e}" for e in errores] or ["- todo en orden: issue citada y trailers Issue, Actor y Sesion"]
    if estado is None:
        informe.append("- que la issue exista y esté abierta: sin comprobar hasta la S2 "
                       "(token de la GitHub App, guillem-olalla/AI-Brain#23)")
    texto = "\n".join(informe)
    print(texto)
    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        with open(resumen, "a", encoding="utf-8") as f:
            f.write(f"### PR con issue\n\n{texto}\n")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
