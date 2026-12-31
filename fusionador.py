"""Fusionador en serie (guillem-olalla/AI-Brain#59, paso 1.14 de la F1): la decisión, sin red.

Regla de fusión: ADR 2026-12-14-fusion-automatica-por-riesgo de AI-Brain (#125), con el OK del riesgo alto del
ADR 2026-12-14-identidad-de-agentes-y-ok-por-revision (#132) y las decisiones de Guillem del 2026-12-31 en la #59:
cada PR se prueba junto con el `main` de ese momento y su rama no se toca, para que su «Approve» siga valiendo.
Nadie pulsa «Merge»: la sesión activa la fusión automática de GitHub al abrir el PR, y el PR espera al check
`en serie`, que se pone en verde solo al PR al que le toca.

La cola son los PR con la fusión automática activa, del más antiguo al más nuevo. Cada pasada decide una sola acción:

  - probar: el primero que está listo. El workflow junta ese sha con `main`, repite los checks y, si pasan, publica
    `en serie` en verde sobre ese sha: GitHub fusiona. Si fallan, lo publica en rojo y comenta el motivo;
  - rechazar (con motivo, para publicarlo en rojo y comentarlo): tiene conflictos con `main` o no cita una issue de
    AI-Brain que exista y esté abierta. Esa comprobación es del fusionador y del detector, no del check por PR
    (decisión del 2026-12-14, AI-Brain#55);
  - nada: no hay ninguno listo.

Un PR que todavía no está listo no bloquea la cola: sale en `en_espera` con su motivo. Es un borrador, va a otra
rama, ya tiene `en serie` en rojo en ese sha (un push nuevo lo devuelve a la cola), otro check obligatorio falla o no
ha terminado, o es de riesgo alto sin el OK vigente (`ok_de`: un Approve de la cuenta de Guillem, que no es la del
autor, sobre el sha de cabeza).

La cola de fusión de GitHub no se usa: solo la tienen los repos de organizaciones. `siguiente`, `riesgo_de`,
`riesgo_de_issue` y `ok_de` son puras; `pr_de_api` traduce las respuestas REST. Lo ejecutará el workflow de AI-Brain,
el único repo con fusionador (decisión 2A).
"""
import re

from pr_con_issue import issues_citadas

EN_SERIE = "en serie"  # el check que publica el fusionador: nunca se espera a sí mismo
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


def pr_de_api(pr, check_runs, estados=(), riesgo="alto", ok=False):
    """Un PR en la forma de `siguiente`.

    pr: GET /repos/{r}/pulls/{n}.
    check_runs: la lista `check_runs` de GET /repos/{r}/commits/{head_sha}/check-runs. Si un check corrió varias
    veces sobre ese sha, cuenta la última (la de `id` más alto), venga en el orden que venga.
    estados: la lista `statuses` de GET /repos/{r}/commits/{head_sha}/status (checks por estado de commit).
    riesgo: el de `riesgo_de`; ok: el de `ok_de`."""
    checks = {}
    for c in sorted(check_runs, key=lambda c: c.get("id", 0)):
        checks[c["name"]] = c.get("conclusion") if c.get("status") == "completed" else "pendiente"
    for s in estados:
        checks.setdefault(s["context"], {"success": "success", "pending": "pendiente"}.get(s["state"], s["state"]))
    return {"number": pr["number"], "title": pr.get("title"), "body": pr.get("body"), "draft": pr.get("draft", False),
            "base": pr["base"]["ref"], "head_sha": pr["head"]["sha"],
            "conflicto": pr.get("mergeable") is False, "checks": checks,
            "auto_merge": pr.get("auto_merge") is not None, "riesgo": riesgo, "ok": ok}


def motivo_para_no_mirarlo(pr, rama):
    """Lo que saca a un PR de esta pasada, ni para rechazarlo, o None."""
    if pr.get("draft"):
        return "es un borrador"
    if pr["base"] != rama:
        return f"va a {pr['base']}, no a {rama}"
    if pr["checks"].get(EN_SERIE) not in EXITOS | {None, "pendiente"}:
        return f"ya tiene «{EN_SERIE}» en rojo: vuelve a la cola con un push nuevo"
    return None


def motivo_de_espera(pr, requeridos):
    """Lo que le falta a un PR para poder probarlo, o None."""
    checks = {n: pr["checks"].get(n) or "pendiente" for n in requeridos}
    fallidos = sorted(n for n, c in checks.items() if c != "pendiente" and c not in EXITOS)
    if fallidos:
        return "fallan checks obligatorios: " + ", ".join(fallidos)
    faltan = sorted(n for n, c in checks.items() if c == "pendiente")
    if faltan:
        return "checks sin terminar: " + ", ".join(faltan)
    if pr.get("riesgo", "alto") == "alto" and not pr.get("ok"):
        return "riesgo alto sin el OK"
    return None


def motivo_de_la_issue(repo, pr, estado):
    citadas = sorted(issues_citadas(f"{pr.get('title') or ''}\n{pr.get('body') or ''}", repo))
    if not citadas:
        return "no cita una issue de AI-Brain"
    if not any(estado(n) == "abierta" for n in citadas):
        return "ninguna de sus issues de AI-Brain está abierta (" + ", ".join(f"#{n}" for n in citadas) + ")"
    return None


def siguiente(repo, prs, requeridos, estado, rama="main"):
    """La única acción de esta pasada: {"accion": "probar"|"rechazar"|"nada", "pr": n o None, "sha": head_sha o None,
    "motivo": texto, "en_espera": {n: motivo de cada PR de la cola saltado en esta pasada}}.

    prs: PR abiertos en la forma de `pr_de_api` (sin `riesgo`, cuentan como alto y sin OK).
    requeridos: nombres de los checks obligatorios. `en serie` puede estar o no: no se espera a sí mismo.
    estado(n): 'abierta', 'cerrada', 'no existe'... de cada issue citada. Es obligatorio (AI-Brain#55)."""
    if estado is None:
        raise ValueError("sin el estado de las issues no se fusiona nada (AI-Brain#55)")
    requeridos = [n for n in requeridos if n != EN_SERIE]
    if not requeridos:
        raise ValueError("sin checks obligatorios no se fusiona nada")
    en_espera = {}

    def decide(accion, pr, motivo):
        return {"accion": accion, "pr": pr["number"] if pr else None, "sha": pr["head_sha"] if pr else None,
                "motivo": motivo, "en_espera": en_espera}

    for pr in sorted((p for p in prs if p["auto_merge"]), key=lambda p: p["number"]):
        fuera = motivo_para_no_mirarlo(pr, rama)
        # El conflicto, antes que los checks: con conflicto, GitHub no los lanza, y el PR esperaría sin decir por qué.
        if not fuera and pr["conflicto"]:
            return decide("rechazar", pr, f"tiene conflictos con {rama}")
        fuera = fuera or motivo_de_espera(pr, requeridos)
        if fuera:
            en_espera[pr["number"]] = fuera
            continue
        motivo = motivo_de_la_issue(repo, pr, estado)
        if motivo:
            return decide("rechazar", pr, motivo)
        return decide("probar", pr, f"es el más antiguo que está listo: se prueba junto con {rama}")
    return decide("nada", None, "ningún PR de la cola está listo" if en_espera
                  else "ningún PR con la fusión automática activa")
