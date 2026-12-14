"""Fusionador en serie (guillem-olalla/AI-Brain#59, paso 1.14 de la F1): la decisión, sin red.

Regla de fusión: ADR 2026-12-14-fusion-automatica-por-riesgo de AI-Brain (#125), con el OK del riesgo alto del
ADR 2026-12-14-identidad-de-agentes-y-ok-por-revision (#132). Nadie pulsa «Merge»: la fusión la hace la fusión
automática de GitHub con merge commit, y el fusionador solo ordena la cola.

Cada pasada decide una sola acción sobre la cola de PR marcados para fusionar (etiqueta `fusionar` por
defecto), del más antiguo al más nuevo, y no pasa al siguiente mientras el primero no esté resuelto:

  - rechazar (con motivo, para comentarlo y quitar la etiqueta): un check obligatorio falla, hay conflicto
    con `main`, es borrador, va a otra rama o no cita una issue de AI-Brain que exista y esté abierta. Esa
    comprobación es del fusionador y del detector, no del check por PR (decisión del 2026-12-14, AI-Brain#55);
  - un PR de riesgo alto sin el OK vigente (`ok_de`: un Approve de la cuenta de Guillem, que no es la del
    autor, sobre el sha de cabeza) no se toca y no bloquea la cola: sale en `en_espera`;
  - actualizar: la rama no contiene el `main` de ahora. Se actualiza con la API y, como lo hace el token de
    una GitHub App y no el GITHUB_TOKEN, los checks vuelven a correr sobre el sha nuevo;
  - fusion_automatica: al día con `main` y sin checks obligatorios en rojo. Se activa la fusión automática
    con `mergeMethod: MERGE` y `expectedHeadOid` = ese sha: GitHub fusiona cuando todo está en verde y, si
    la rama cambia entre medias, no fusiona algo sin revisar;
  - esperar: la fusión automática ya está activa y falta algún check, o no ha terminado.

La cola de fusión de GitHub no se usa (cuerpo de la #59). `siguiente`, `riesgo_de`, `riesgo_de_issue` y `ok_de`
son puras;
`pr_de_api` traduce las respuestas REST. El workflow que lo ejecuta espera a la App (AI-Brain#23).
"""
import re

from pr_con_issue import issues_citadas

ETIQUETA = "fusionar"
EXITOS = {"success", "neutral", "skipped"}
NIVELES = ("bajo", "medio", "alto")
RIESGO_EN_ISSUE = re.compile(r"^\s*-\s*\*\*Riesgo:\*\*\s*(bajo|medio|alto)\b", re.IGNORECASE | re.MULTILINE)
# Regla de rutas (AI-Brain#21): sube a alto, nunca baja. Prefijos de carpeta o nombres de archivo.
CARPETAS_ALTAS = (".github/", "skills/", ".agents/", "hooks/", "git-hooks/", "empresa/proteccion/")
ARCHIVOS_ALTOS = {"AGENTS.md", "CLAUDE.md", "CODEOWNERS", "empresa/atlas/harness.yaml"}


def riesgo_del_cuerpo(cuerpo):
    """El «- **Riesgo:** x» de una issue, o None si no lo declara."""
    m = RIESGO_EN_ISSUE.search(cuerpo or "")
    return m.group(1).lower() if m else None


def riesgo_de_issue(cuerpo, eventos, quien_baja):
    """El riesgo de una issue, que solo baja quien está en `quien_baja` (AI-Brain#132, punto 3).

    Es el más alto entre el «Riesgo» de su cuerpo y las etiquetas `riesgo:*` que ha tenido. Una etiqueta quitada
    deja de contar solo si la quitó una cuenta de `quien_baja`: un agente puede subir el riesgo, no bajarlo.
    eventos: GET /repos/{r}/issues/{n}/events, de el más antiguo al más nuevo. None si no hay ningún riesgo."""
    etiquetas = set()
    for e in eventos:
        nombre = (e.get("label") or {}).get("name") or ""
        nivel = nombre.split(":", 1)[1] if nombre.startswith("riesgo:") else None
        if nivel not in NIVELES:
            continue
        if e.get("event") == "labeled":
            etiquetas.add(nivel)
        elif e.get("event") == "unlabeled" and (e.get("actor") or {}).get("login") in quien_baja:
            etiquetas.discard(nivel)
    niveles = etiquetas | {r for r in [riesgo_del_cuerpo(cuerpo)] if r}
    return max(niveles, key=NIVELES.index) if niveles else None


def ruta_alta(ruta):
    nombre = ruta.rsplit("/", 1)[-1]
    return ruta in ARCHIVOS_ALTOS or nombre in ARCHIVOS_ALTOS or any(
        ruta.startswith(c) or f"/{c}" in f"/{ruta}" for c in CARPETAS_ALTAS)


def riesgo_de(riesgos_de_issues, rutas):
    """El riesgo de un PR: el más alto de sus issues citadas y de la regla de rutas.

    riesgos_de_issues: el riesgo de cada issue citada ('bajo', 'medio', 'alto' o None si no lo declara).
    Sin issues, o con una sin riesgo, es alto: ante la duda, el más alto."""
    if not riesgos_de_issues or any(r not in NIVELES for r in riesgos_de_issues):
        return "alto"
    if any(ruta_alta(r) for r in rutas):
        return "alto"
    return max(riesgos_de_issues, key=NIVELES.index)


def ok_de(revisiones, head_sha, aprobadores, autor=None):
    """El OK para el riesgo alto: la última revisión de alguna cuenta de `aprobadores` es APPROVED y es
    sobre el sha de cabeza. Un push posterior, o una revisión posterior que no aprueba, lo anulan.

    aprobadores: la cuenta de Guillem (AI-Brain#132). autor: quien abrió el PR. Si el autor es un aprobador, no
    hay OK: los agentes actúan aún con esa cuenta y su aprobación la podría dar un agente. Así, mientras no
    exista la cuenta de máquina, un PR de riesgo alto espera a Guillem.

    revisiones: GET /repos/{r}/pulls/{n}/reviews, en el orden de la API (de la más antigua a la más nueva).
    Los comentarios sueltos (COMMENTED) no cambian la última decisión."""
    if autor in aprobadores:
        return False
    ultima = {}
    for r in revisiones:
        quien = (r.get("user") or {}).get("login")
        if quien in aprobadores and r.get("state") != "COMMENTED":
            ultima[quien] = r
    return any(r.get("state") == "APPROVED" and r.get("commit_id") == head_sha for r in ultima.values())


def pr_de_api(pr, comparacion, check_runs, estados=(), riesgo="alto", ok=False):
    """Un PR en la forma de `siguiente`.

    pr: GET /repos/{r}/pulls/{n}. comparacion: GET /repos/{r}/compare/{base}...{head_sha}.
    check_runs: la lista `check_runs` de GET /repos/{r}/commits/{head_sha}/check-runs.
    estados: la lista `statuses` de GET /repos/{r}/commits/{head_sha}/status (checks por estado de commit).
    riesgo: el de `riesgo_de`; ok: el de `ok_de`."""
    checks = {}
    for c in check_runs:
        checks[c["name"]] = c.get("conclusion") if c.get("status") == "completed" else "pendiente"
    for s in estados:
        checks.setdefault(s["context"], {"success": "success", "pending": "pendiente"}.get(s["state"], s["state"]))
    return {"number": pr["number"], "title": pr.get("title"), "body": pr.get("body"), "draft": pr.get("draft", False),
            "base": pr["base"]["ref"], "head_sha": pr["head"]["sha"],
            "etiquetas": [e["name"] for e in pr.get("labels", [])],
            "conflicto": pr.get("mergeable") is False,
            "al_dia": comparacion.get("behind_by", 1) == 0, "checks": checks,
            "auto_merge": pr.get("auto_merge") is not None, "riesgo": riesgo, "ok": ok}


def motivo_de_rechazo(repo, pr, rama, requeridos, estado):
    if pr.get("draft"):
        return "es un borrador"
    if pr["base"] != rama:
        return f"va a {pr['base']}, no a {rama}"
    citadas = sorted(issues_citadas(f"{pr.get('title') or ''}\n{pr.get('body') or ''}", repo))
    if not citadas:
        return "no cita una issue de AI-Brain"
    if not any(estado(n) == "abierta" for n in citadas):
        return "ninguna de sus issues de AI-Brain está abierta (" + ", ".join(f"#{n}" for n in citadas) + ")"
    if pr["conflicto"]:
        return f"tiene conflictos con {rama}"
    fallidos = sorted(n for n in requeridos if pr["checks"].get(n) not in (None, "pendiente") and pr["checks"][n] not in EXITOS)
    if fallidos:
        return "fallan checks obligatorios: " + ", ".join(fallidos)
    return None


def siguiente(repo, prs, requeridos, estado, rama="main", etiqueta=ETIQUETA):
    """La única acción de esta pasada: {"accion": "fusion_automatica"|"actualizar"|"esperar"|"rechazar"|"nada",
    "pr": n o None, "motivo": texto, "sha": head_sha (solo en fusion_automatica), "metodo": "MERGE" (ídem),
    "en_espera": [PR de riesgo alto sin OK, saltados en esta pasada]}.

    prs: PR abiertos en la forma de `pr_de_api` (sin `riesgo`, cuentan como alto y sin OK).
    requeridos: nombres de los checks obligatorios.
    estado(n): 'abierta', 'cerrada', 'no existe'... de cada issue citada. Es obligatorio (AI-Brain#55)."""
    if estado is None:
        raise ValueError("sin el estado de las issues no se fusiona nada (AI-Brain#55)")
    if not requeridos:
        raise ValueError("sin checks obligatorios no se fusiona nada")
    cola = sorted((p for p in prs if etiqueta in p["etiquetas"]), key=lambda p: p["number"])
    en_espera = []
    for pr in cola:
        motivo = motivo_de_rechazo(repo, pr, rama, requeridos, estado)
        if motivo:
            return {"accion": "rechazar", "pr": pr["number"], "motivo": motivo, "en_espera": en_espera}
        if pr.get("riesgo", "alto") == "alto" and not pr.get("ok"):
            en_espera.append(pr["number"])
            continue
        if not pr["al_dia"]:
            return {"accion": "actualizar", "pr": pr["number"], "en_espera": en_espera,
                    "motivo": f"la rama no contiene el {rama} de ahora"}
        if not pr.get("auto_merge"):
            return {"accion": "fusion_automatica", "pr": pr["number"], "sha": pr["head_sha"], "metodo": "MERGE",
                    "en_espera": en_espera,
                    "motivo": f"al día con {rama} y sin checks obligatorios en rojo: GitHub fusiona al ponerse en verde"}
        faltan = sorted(n for n in requeridos if pr["checks"].get(n) in (None, "pendiente"))
        motivo = ("checks sin terminar: " + ", ".join(faltan)) if faltan else "todo en verde: lo fusiona GitHub"
        return {"accion": "esperar", "pr": pr["number"], "motivo": motivo, "en_espera": en_espera}
    if en_espera:
        return {"accion": "nada", "pr": None, "en_espera": en_espera,
                "motivo": "solo quedan PR de riesgo alto sin el OK: " + ", ".join(f"#{n}" for n in en_espera)}
    return {"accion": "nada", "pr": None, "motivo": f"ningún PR con la etiqueta {etiqueta}", "en_espera": []}
