"""Check "PR con issue" (guillem-olalla/AI-Brain#55, paso 1.3 de la F1), relevo exigido (AI-Brain#173) y, si se
enciende, el testigo del turno (AI-Brain#6).

Falla si el PR no cita una issue de AI-Brain como guillem-olalla/AI-Brain#n o si algún commit del
PR (salvo los de merge) no lleva los trailers Issue, Actor y Sesion con la gramática aprobada. En el
propio AI-Brain también vale citar #n a secas.

Y falla si el cuerpo del PR no trae su relevo (AI-Brain#173), con lo que haya que copiar a la issue:
  - una sola sección «## Relevo», que acaba en el siguiente encabezado de nivel 1 o 2, en una línea «---» o al
    final. Lo que esté en comentarios HTML o en bloques de código no cuenta;
  - los siete campos de CAMPOS_RELEVO con contenido: el valor puede ir en las líneas siguientes, «ninguna» vale y
    los huecos <...> de la plantilla no;
  - una línea «Sesion: <motor>/<id>» con la gramática del trailer;
  - fuera del relevo, «Parte de» o una palabra de cierre (Closes, Fixes, Resolves) con la issue de AI-Brain: es a
    donde se copia. Lo citado dentro del relevo no cuenta como issue del PR (`issues_citadas`);
  - dentro del relevo, ninguna palabra de cierre seguida de una issue: GitHub la cerraría al fusionar.
El relevo va en el cuerpo y no en un comentario porque editar el cuerpo relanza el check y un comentario no. El
mensaje de error dice qué falta y da la plantilla; nunca copia el texto del PR. AI-Brain lee el relevo con la misma
gramática (scripts/relevos.py): si cambia aquí, cambia allí.

Que la issue exista y esté abierta se comprueba solo si llega ISSUES_TOKEN: decisión de Guillem del
2026-12-09, se activa en la S2 con el token de la GitHub App (AI-Brain#23). Hasta entonces el
informe dice que no se ha comprobado.

El testigo (AI-Brain#6) es el número de turno que da `scripts/turno.py tomar <n>` de AI-Brain y va en los commits:
`Testigo: guillem-olalla/AI-Brain#6 3`, una línea por issue y las que hagan falta por commit. Reglas:
  - el testigo del PR para una issue es el mayor de todos sus commits, también los de merge: así quien toma la issue
    después puede seguir el mismo PR con un commit suyo;
  - vale si es el último que se ha dado para esa issue. No se mira la hora: si el plazo venció o la sesión la soltó y
    nadie la ha tomado después, pasa. Un PR puede esperar días al OK de Guillem sin quedar bloqueado por eso;
  - si hay uno posterior, otra sesión tomó la issue y se rechaza. También uno mayor que el último, que no existe;
  - un PR sin testigo nunca se bloquea: las personas y los chats no lo llevan. Si es de un agente, se avisa.
TESTIGO_MODO lo enciende: vacío, apagado, y el check decide, pide y escribe lo mismo que sin esto; `aviso`, lo dice y no
bloquea; `obligatorio`, bloquea. El último testigo se lee de la rama reclamaciones/<n> de AI-Brain con el GITHUB_TOKEN, que
fuera de AI-Brain no la puede leer (es privado): en los demás repos solo se comprueba el formato, y se dice.
El check es la foto del momento en que corre: que otra sesión tome la issue después no lo relanza.

La lógica son funciones puras (validar, errores_relevo, revisar_testigos, trailers, issues_citadas); main() solo lee
el evento, pide los commits y, con token, el estado de las issues, con la librería estándar.

    python3 pr_con_issue.py        (en Actions: GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_TOKEN
                                    y, desde la S2, ISSUES_TOKEN; TESTIGO_MODO, opcional)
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

CAMPOS_RELEVO = ("De", "Para", "Objetivo", "Artefactos", "Decisiones", "Preguntas abiertas", "Siguiente paso")
PLANTILLA = """Parte de guillem-olalla/AI-Brain#<n>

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
"""
TITULO_RELEVO = re.compile(r"^ {0,3}##[ \t]+Relevo:?[ \t]*#*[ \t]*$", re.IGNORECASE)
FIN_RELEVO = re.compile(r"^ {0,3}(?:#{1,2}(?:[ \t]|$)|-{3,}[ \t]*$)")
ETIQUETA = re.compile(rf"^\s*[-*]?\s*(?:\*\*)?({'|'.join(CAMPOS_RELEVO)}|Sesion)(?::\*\*|\*\*:|:)[ \t]*(.*)$",
                      re.IGNORECASE)
ABRE_CODIGO = re.compile(r"^[ \t]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*(`{3,}(?=[^`]*$)|~{3,})")
EN_LINEA = re.compile(r"(?<![`\\])(`+)(?!`)(.+?)(?<!`)\1(?!`)")          # `código` dentro de una línea
HUECO = re.compile(r"<(?!https?://)[^<>\n]*>")                            # <hueco de la plantilla> o etiqueta HTML
CIERRE = r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b\s*:?\s*"
CIERRE_DE_ISSUE = re.compile(CIERRE + r"(?:(?:[\w.-]+/[\w.-]+)?#|GH-|https?://github\.com/[\w.-]+/[\w.-]+/(?:issues|pull)/)"
                             r"[1-9][0-9]*\b", re.IGNORECASE)
ENLACE_LARGO = re.compile(rf"(?:\bparte\s+de\s+|{CIERRE})guillem-olalla/AI-Brain#([1-9][0-9]*)\b", re.IGNORECASE)
ENLACE_CORTO = re.compile(rf"(?:\bparte\s+de\s+|{CIERRE})#([1-9][0-9]*)\b", re.IGNORECASE)


def es_ai_brain(repo):
    return repo.lower() == AI_BRAIN.lower()


# ---------- relevo en el cuerpo del PR (AI-Brain#173) ----------

def visible(texto, con_codigo=False):
    """El texto sin comentarios HTML y, salvo con_codigo, sin bloques de código. Conserva el número de líneas."""
    lineas = (texto or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    salida, valla, en_comentario = [], None, False
    for i, linea in enumerate(lineas):
        if valla:
            if re.match(rf"^[ \t]*{re.escape(valla[0])}{{{len(valla)},}}[ \t]*$", linea):
                valla = None
            salida.append(linea if con_codigo else "")
            continue
        limpia, resto = "", linea
        if en_comentario:
            if "-->" not in linea:
                salida.append("")
                continue
            en_comentario, resto = False, linea.split("-->", 1)[1]
        elif (m := ABRE_CODIGO.match(linea)):
            valla = m.group(1)
            salida.append(linea if con_codigo else "")
            continue
        while (abre := _comentario(resto)) is not None:
            tras = resto[abre + 4:]
            if "-->" in tras:
                limpia, resto = limpia + resto[:abre], tras.split("-->", 1)[1]
            elif _sin_cerrar_oculta(limpia + resto[:abre], lineas[i + 1:]):
                limpia, resto, en_comentario = limpia + resto[:abre], "", True
            else:                                       # GitHub lo enseña tal cual
                limpia, resto = limpia + resto[:abre + 4], tras
        # Lo que sigue a un comentario en su línea se ve, pero no abre un encabezado: con sangría, tampoco aquí.
        if limpia + resto != linea and not limpia.strip() and resto.strip():
            limpia = "    "
        salida.append(limpia + resto)
    return "\n".join(salida)


def _comentario(linea):
    """Dónde empieza el primer comentario HTML de la línea que no va dentro de `código`, o None."""
    codigo = [m.span() for m in EN_LINEA.finditer(linea)]
    for m in re.finditer("<!--", linea):
        if not any(a <= m.start() < b for a, b in codigo):
            return m.start()
    return None


def _sin_cerrar_oculta(antes, siguientes):
    """Un comentario que no se cierra en su línea: al principio de la línea oculta hasta que se cierre o hasta el
    final; en medio de un párrafo, solo si se cierra antes de la siguiente línea en blanco."""
    if len(antes) <= 3 and not antes.strip():
        return True
    for linea in siguientes:
        if not linea.strip():
            return False
        if "-->" in linea:
            return True
    return False


def tramos_relevo(texto):
    """[(primera línea, línea siguiente a la última)] de cada sección «## Relevo» del texto."""
    tramos, inicio = [], None
    lineas = visible(texto).split("\n")
    for i, linea in enumerate(lineas):
        if inicio is not None and FIN_RELEVO.match(linea):
            tramos.append((inicio, i))
            inicio = None
        if inicio is None and TITULO_RELEVO.match(linea):
            inicio = i
    return tramos + ([(inicio, len(lineas))] if inicio is not None else [])


def fuera_del_relevo(texto):
    """El texto sin sus secciones «## Relevo»."""
    lineas = (texto or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for a, b in reversed(tramos_relevo(texto)):
        del lineas[a:b]
    return "\n".join(lineas)


def campos_relevo(seccion):
    """{campo o «Sesion»: valor} de una sección ya `visible`, sin su encabezado. El valor sigue hasta la etiqueta
    siguiente; una etiqueta repetida es texto del campo en el que cae."""
    nombres = {c.lower(): c for c in CAMPOS_RELEVO + ("Sesion",)}
    campos, actual = {}, None
    for linea in seccion.split("\n"):
        m = ETIQUETA.match(linea)
        if m and nombres[m.group(1).lower()] not in campos:
            actual = nombres[m.group(1).lower()]
            campos[actual] = [m.group(2)]
        elif actual:
            campos[actual].append(linea)
    return {c: "\n".join(v).strip() for c, v in campos.items()}


def issues_enlazadas(texto, repo):
    """Issues de AI-Brain que el texto enlaza con «Parte de» o una palabra de cierre, fuera del relevo: a ellas va
    la copia. Lo que está en código o en comentarios no cuenta. En AI-Brain vale #n; en los demás, solo la forma larga."""
    texto = EN_LINEA.sub("", visible(fuera_del_relevo(texto)))
    numeros = {int(n) for n in ENLACE_LARGO.findall(texto)}
    if es_ai_brain(repo):
        numeros |= {int(n) for n in ENLACE_CORTO.findall(texto)}
    return numeros


def errores_relevo(titulo, cuerpo, repo):
    """Qué le falta al relevo del PR; lista vacía = está completo. Nunca copia el texto del PR."""
    errores = []
    if not issues_enlazadas(f"{titulo or ''}\n{cuerpo or ''}", repo):
        forma = "#n o guillem-olalla/AI-Brain#n" if es_ai_brain(repo) else "guillem-olalla/AI-Brain#n"
        errores.append(f"falta, fuera del relevo, «Parte de» o una palabra de cierre (Closes, Fixes, Resolves) con su "
                       f"issue de AI-Brain ({forma}); «Refs» no vale")
    tramos = tramos_relevo(cuerpo)
    if not tramos:
        return errores + ["falta la sección «## Relevo» en el cuerpo del PR (en un comentario HTML o en un bloque de "
                          "código no cuenta)"]
    if len(tramos) > 1:
        return errores + [f"hay {len(tramos)} secciones «## Relevo» y tiene que haber una sola"]
    a, b = tramos[0]
    seccion = "\n".join(visible(cuerpo).split("\n")[a + 1:b])
    campos = campos_relevo(seccion)
    for campo in CAMPOS_RELEVO:
        if campo not in campos:
            errores.append(f"relevo: falta el campo «{campo}»")
        elif not re.search(r"[^\W_]", HUECO.sub("", campos[campo])):
            errores.append(f"relevo: el campo «{campo}» está vacío o sin rellenar")
    if "Sesion" not in campos:
        errores.append("relevo: falta la línea «Sesion: <motor>/<id>»")
    elif not GRAMATICA["sesion"].match(campos["Sesion"].split("\n")[0].strip()):
        errores.append("relevo: la línea «Sesion» no cumple la gramática <motor>/<id>")
    if CIERRE_DE_ISSUE.search(EN_LINEA.sub("", seccion)):
        errores.append("relevo: hay una palabra de cierre (Closes, Fixes, Resolves) seguida de una issue, y GitHub la "
                       "cerraría al fusionar: sácala del relevo o escríbelo de otra forma")
    return errores


# ---------- issue y trailers (AI-Brain#55) ----------

def issues_citadas(texto, repo):
    """Números de issue de AI-Brain citados en el título o el cuerpo del PR, sin los de su relevo (AI-Brain#173): el
    relevo habla de otras tareas, y citarlas no las hace issue del PR."""
    texto = fuera_del_relevo(texto)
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


# ---------- testigo del turno (AI-Brain#6) ----------

MODOS_TESTIGO = ("", "aviso", "obligatorio")
TESTIGO = re.compile(r"^guillem-olalla/AI-Brain#([1-9][0-9]*) ([1-9][0-9]{0,8})$")


def testigos_del_pr(commits):
    """({issue: mayor testigo del PR}, [errores de formato]), de todos los commits, también los de merge."""
    testigos, errores = {}, []
    for c in commits:
        for valor in trailers(c["mensaje"]).get("testigo", []):
            m = TESTIGO.match(valor)
            if m:
                n = int(m.group(1))
                testigos[n] = max(testigos.get(n, 0), int(m.group(2)))
            else:
                errores.append(f"{c['sha'][:7]}: Testigo no cumple la gramática guillem-olalla/AI-Brain#<n> <número>")
    return testigos, errores


def testigo_de_evento(mensaje):
    """El testigo del evento que escribe scripts/reclamar.py de AI-Brain: el JSON tras la primera línea en blanco,
    con \\n o \\r\\n (AI-Brain#247 y AI-Brain#254)."""
    partes = (mensaje or "").replace("\r\n", "\n").split("\n\n", 1)
    if len(partes) != 2:
        raise ValueError("el commit no es un evento de reclamación")
    testigo = json.loads(partes[1])["testigo"]
    if type(testigo) is not int or testigo < 1:
        raise ValueError("testigo no válido")
    return testigo


def revisar_testigos(commits, ultimo=None):
    """(errores, notas). ultimo(n) -> el último testigo dado para la issue, None si no se ha tomado nunca, o el texto
    de por qué no se ha podido leer. Sin `ultimo`, solo el formato. Las notas nunca bloquean."""
    testigos, errores = testigos_del_pr(commits)
    notas = []
    for n, suyo in sorted(testigos.items()):
        issue = f"{AI_BRAIN}#{n}"
        if ultimo is None:
            notas.append(f"{issue}: lleva el testigo {suyo}; que sea el último no se puede comprobar en este repo")
            continue
        dado = ultimo(n)
        if isinstance(dado, str):
            errores.append(f"{issue}: no se ha podido comprobar el testigo ({dado}); relanza el check")
        elif dado is None:
            errores.append(f"{issue}: el PR lleva el testigo {suyo} y nadie ha tomado esa issue")
        elif suyo < dado:
            errores.append(f"{issue}: el PR lleva el testigo {suyo} y el último es el {dado}: otra sesión tomó la issue después. "
                           f"Quien la tenga puede seguir este PR con un commit que lleve «Testigo: {issue} {dado}»")
        elif suyo > dado:
            errores.append(f"{issue}: el PR lleva el testigo {suyo} y el último que se ha dado es el {dado}")
        else:
            notas.append(f"{issue}: el testigo {suyo} es el último")
    de_agente = {issue_de_commit(c["mensaje"]) for c in commits
                 if any(a.startswith("agente/") for a in trailers(c["mensaje"]).get("actor", []))}
    notas += [f"{AI_BRAIN}#{n}: hay commits de un agente y ninguno lleva Testigo" for n in sorted(de_agente - {None} - set(testigos))]
    return errores, notas


def informe(numero, repo, n_commits, errores, faltas_relevo, comprobadas, testigos=()):
    """El texto del job. Con faltas en el relevo, da la plantilla lista para copiar. `testigos`: líneas que no bloquean."""
    lineas = [f"PR #{numero} de {repo}: {n_commits} commits revisados."]
    lineas += [f"- {e}" for e in errores + faltas_relevo] or [
        "- todo en orden: issue citada, relevo completo y trailers Issue, Actor y Sesion"]
    if not comprobadas:
        lineas.append("- que la issue exista y esté abierta: sin comprobar hasta la S2 "
                      "(token de la GitHub App, guillem-olalla/AI-Brain#23)")
    lineas += [f"- testigo: {t}" for t in testigos]
    if faltas_relevo:
        lineas += ["", "Edita la descripción del PR (el check se relanza solo) con esta plantilla y rellena cada <hueco>:",
                   "", "```markdown", *PLANTILLA.rstrip("\n").split("\n"), "```"]
    return "\n".join(lineas)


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


def lector_de_testigos(api, token):
    """ultimo(n) para revisar_testigos: la punta de la rama reclamaciones/<n> de AI-Brain."""
    def ultimo(n):
        try:
            ref = pedir(f"{api}/repos/{AI_BRAIN}/git/ref/heads/reclamaciones/{n}", token)
        except OSError as e:                           # HTTPError también lo es
            if isinstance(e, urllib.error.HTTPError):
                return None if e.code == 404 else f"HTTP {e.code}"
            return type(e).__name__
        try:
            return testigo_de_evento(pedir(f"{api}/repos/{AI_BRAIN}/git/commits/{ref['object']['sha']}", token)["message"])
        except OSError as e:                           # HTTPError también lo es
            return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__
        except (ValueError, KeyError, TypeError):
            return "su rama no tiene un turno que se entienda"
    return ultimo


def main():
    modo = os.environ.get("TESTIGO_MODO", "")
    if modo not in MODOS_TESTIGO:
        print(f"::error::el input `testigo` solo admite vacío, aviso u obligatorio, y vale {modo[:20]!r}")
        return 1
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        evento = json.load(f)
    pr = evento["pull_request"]
    repo = os.environ["GITHUB_REPOSITORY"]
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    token = os.environ["GITHUB_TOKEN"]
    token_issues = os.environ.get("ISSUES_TOKEN")
    commits = commits_del_pr(api, repo, pr["number"], token)
    estado = comprobador(api, token_issues) if token_issues else None
    errores = validar(pr.get("title"), pr.get("body"), repo, commits, estado)
    faltas = errores_relevo(pr.get("title"), pr.get("body"), repo)
    notas = []
    if modo:
        mal, notas = revisar_testigos(commits, lector_de_testigos(api, token) if es_ai_brain(repo) else None)
        if modo == "obligatorio":
            errores += [f"testigo: {e}" for e in mal]
        else:
            notas = [f"AVISO, no bloquea: {e}" for e in mal] + notas
            for e in mal:
                print(f"::warning title=Testigo::{e}")
    texto = informe(pr["number"], repo, len(commits), errores, faltas, estado is not None, notas)
    print(texto)
    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        with open(resumen, "a", encoding="utf-8") as f:
            f.write(f"### PR con issue\n\n{texto}\n")
    return 1 if errores or faltas else 0


if __name__ == "__main__":
    sys.exit(main())
