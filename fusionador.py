"""Fusionador en serie (guillem-olalla/AI-Brain#59, paso 1.14 de la F1): la decisión, sin red.

Cada pasada decide una sola acción sobre la cola de PR marcados para fusionar (etiqueta `fusionar` por
defecto), del más antiguo al más nuevo, y no pasa al siguiente mientras el primero no esté resuelto:

  - actualizar: la rama no contiene el `main` de ahora. Se actualiza con la API y, como lo hace el token de
    la GitHub App y no el GITHUB_TOKEN, los checks vuelven a correr sobre el sha nuevo;
  - esperar: falta algún check obligatorio, o no ha terminado, sobre el sha actual de la rama;
  - rechazar (con motivo, para comentarlo y quitar la etiqueta): un check obligatorio falla, hay conflicto
    con `main`, es borrador, va a otra rama o, si se da `estado`, no cita una issue abierta de AI-Brain;
  - fusionar: está al día con `main` y todos los checks obligatorios pasan sobre ese mismo sha. La fusión
    se pide con ese sha (`PUT /pulls/{n}/merge` con `sha`), así que si la rama cambia entre medias GitHub
    la rechaza en vez de fusionar algo sin revisar.

La cola de fusión de GitHub no se usa (cuerpo de la #59). `siguiente` es pura; `pr_de_api` traduce las
respuestas REST de un PR, su comparación con `main` y sus check runs a la forma que usa `siguiente`. El
workflow que lo ejecuta, con el token de la App y `concurrency`, espera a la App (AI-Brain#23).
"""
from pr_con_issue import issues_citadas

ETIQUETA = "fusionar"
EXITOS = {"success", "neutral", "skipped"}


def pr_de_api(pr, comparacion, check_runs, estados=()):
    """Un PR en la forma de `siguiente`.

    pr: GET /repos/{r}/pulls/{n}. comparacion: GET /repos/{r}/compare/{base}...{head_sha}.
    check_runs: la lista `check_runs` de GET /repos/{r}/commits/{head_sha}/check-runs.
    estados: la lista `statuses` de GET /repos/{r}/commits/{head_sha}/status (checks por estado de commit)."""
    checks = {}
    for c in check_runs:
        checks[c["name"]] = c.get("conclusion") if c.get("status") == "completed" else "pendiente"
    for s in estados:
        checks.setdefault(s["context"], {"success": "success", "pending": "pendiente"}.get(s["state"], s["state"]))
    return {"number": pr["number"], "title": pr.get("title"), "body": pr.get("body"), "draft": pr.get("draft", False),
            "base": pr["base"]["ref"], "head_sha": pr["head"]["sha"],
            "etiquetas": [e["name"] for e in pr.get("labels", [])],
            "conflicto": pr.get("mergeable") is False,
            "al_dia": comparacion.get("behind_by", 1) == 0, "checks": checks}


def motivo_de_rechazo(repo, pr, rama, requeridos, estado):
    if pr.get("draft"):
        return "es un borrador"
    if pr["base"] != rama:
        return f"va a {pr['base']}, no a {rama}"
    if estado is not None:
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


def siguiente(repo, prs, requeridos, rama="main", estado=None, etiqueta=ETIQUETA):
    """La única acción de esta pasada: {"accion": "fusionar"|"actualizar"|"esperar"|"rechazar"|"nada",
    "pr": n o None, "motivo": texto, "sha": head_sha (solo al fusionar)}.

    prs: PR abiertos en la forma de `pr_de_api`. requeridos: nombres de los checks obligatorios.
    estado(n): 'abierta', 'cerrada', 'no existe'...; None = no se comprueban las issues."""
    if not requeridos:
        raise ValueError("sin checks obligatorios no se fusiona nada")
    cola = sorted((p for p in prs if etiqueta in p["etiquetas"]), key=lambda p: p["number"])
    if not cola:
        return {"accion": "nada", "pr": None, "motivo": f"ningún PR con la etiqueta {etiqueta}"}
    pr = cola[0]
    motivo = motivo_de_rechazo(repo, pr, rama, requeridos, estado)
    if motivo:
        return {"accion": "rechazar", "pr": pr["number"], "motivo": motivo}
    if not pr["al_dia"]:
        return {"accion": "actualizar", "pr": pr["number"], "motivo": f"la rama no contiene el {rama} de ahora"}
    faltan = sorted(n for n in requeridos if pr["checks"].get(n) in (None, "pendiente"))
    if faltan:
        return {"accion": "esperar", "pr": pr["number"], "motivo": "checks sin terminar: " + ", ".join(faltan)}
    return {"accion": "fusionar", "pr": pr["number"], "sha": pr["head_sha"],
            "motivo": f"al día con {rama} y con todos los checks obligatorios en verde"}
