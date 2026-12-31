"""Gate test de pr_con_issue.py: determinista, sin red, unos segundos (las mutaciones del testigo lo corren varias veces).

    python3 test_pr_con_issue.py
"""
import contextlib
import io
import unittest

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest import mock

import pr_con_issue
from pr_con_issue import (CAMPOS_RELEVO, PLANTILLA, errores_commit, errores_relevo, informe, issues_citadas,
                          issues_enlazadas, lector_de_testigos, revisar_testigos, testigo_de_evento, trailers, validar)

BIEN = """Asunto del commit

Cuerpo con detalle.

Issue: guillem-olalla/AI-Brain#55
Actor: agente/claude-code (guillem-olalla)
Sesion: claude-code/ce2d1ff8-98d8-4da5-856c-7f86c21f0eab

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
"""

PERSONA = """Arreglo a mano

Issue: guillem-olalla/AI-Brain#7
Actor: persona/guillem-olalla
Sesion: manual/2026-12-09T13:07:00Z
"""


def commit(mensaje, sha="a" * 40, padres=1):
    return {"sha": sha, "mensaje": mensaje, "padres": padres}


def abiertas(n):
    return "abierta"


class Citas(unittest.TestCase):
    def test_forma_larga_en_cualquier_repo(self):
        self.assertEqual(issues_citadas("Refs guillem-olalla/AI-Brain#63", "guillem-olalla/vps-infra"), {63})

    def test_mayusculas_del_repo_indistintas(self):
        self.assertEqual(issues_citadas("guillem-olalla/ai-brain#5", "guillem-olalla/mcp-brain"), {5})

    def test_corta_solo_en_ai_brain(self):
        self.assertEqual(issues_citadas("Closes #67", "guillem-olalla/AI-Brain"), {67})
        self.assertEqual(issues_citadas("Closes #67", "guillem-olalla/mailagent"), set())

    def test_otro_repo_no_cuenta(self):
        self.assertEqual(issues_citadas("guillem-olalla/vps-infra#1", "guillem-olalla/AI-Brain"), set())
        self.assertEqual(issues_citadas("otro/AI-Brain#3", "guillem-olalla/atlas"), set())

    def test_sin_cita(self):
        self.assertEqual(issues_citadas("", "guillem-olalla/atlas"), set())
        self.assertEqual(issues_citadas(None, "guillem-olalla/atlas"), set())


class Trailers(unittest.TestCase):
    def test_dos_parrafos_de_trailers(self):
        t = trailers(BIEN)
        self.assertEqual(t["issue"], ["guillem-olalla/AI-Brain#55"])
        self.assertEqual(t["sesion"], ["claude-code/ce2d1ff8-98d8-4da5-856c-7f86c21f0eab"])
        self.assertIn("co-authored-by", t)

    def test_el_asunto_nunca_es_trailer(self):
        self.assertEqual(trailers("Issue: guillem-olalla/AI-Brain#1"), {})

    def test_cuerpo_que_parece_trailer_en_medio_no_cuenta(self):
        mensaje = "Asunto\n\nIssue: guillem-olalla/AI-Brain#1\n\nTexto normal al final."
        self.assertEqual(trailers(mensaje), {})


class Commits(unittest.TestCase):
    def test_commit_bien(self):
        self.assertEqual(errores_commit("a" * 40, BIEN), [])
        self.assertEqual(errores_commit("a" * 40, PERSONA), [])

    def test_falta_cada_trailer(self):
        for clave in ("Issue", "Actor", "Sesion"):
            mensaje = "\n".join(l for l in BIEN.splitlines() if not l.startswith(clave + ":"))
            with self.subTest(clave=clave):
                self.assertIn(f"aaaaaaa: falta el trailer {clave}", errores_commit("a" * 40, mensaje))

    def test_gramatica(self):
        malos = {
            "Issue": ["guillem-olalla/AI-Brain#0", "AI-Brain#5", "guillem-olalla/AI-Brain#5x", "#5"],
            "Actor": ["guillem", "persona/", "agente/Claude-Code (guillem-olalla)", "agente/claude-code",
                      "persona/un nombre", "persona/" + "x" * 40],
            "Sesion": ["claude/abc", "manual/", "manual/con espacio", "opencode"],
        }
        for clave, valores in malos.items():
            for valor in valores:
                mensaje = "\n".join(f"{clave}: {valor}" if l.startswith(clave + ":") else l
                                    for l in BIEN.splitlines())
                with self.subTest(clave=clave, valor=valor):
                    self.assertTrue(any("no cumple la gramática" in e for e in errores_commit("a" * 40, mensaje)))

    def test_trailer_repetido(self):
        mensaje = BIEN.replace("Actor: agente", "Actor: persona/guillem-olalla\nActor: agente")
        self.assertIn("aaaaaaa: Actor aparece 2 veces", errores_commit("a" * 40, mensaje))


class Validar(unittest.TestCase):
    def test_todo_bien(self):
        self.assertEqual(validar("x", "Refs guillem-olalla/AI-Brain#55", "guillem-olalla/mcp-brain",
                                 [commit(BIEN)], abiertas), [])

    def test_sin_token_solo_formato(self):
        # Hasta la S2 (#23) no hay token: no se pregunta por la issue, solo el formato cuenta.
        self.assertEqual(validar("x", "guillem-olalla/AI-Brain#9999", "guillem-olalla/atlas",
                                 [commit(BIEN)]), [])
        self.assertTrue(validar("x", "", "guillem-olalla/atlas", [commit(BIEN)]))

    def test_sin_cita_falla(self):
        errores = validar("x", "sin nada", "guillem-olalla/mcp-brain", [commit(BIEN)], abiertas)
        self.assertTrue(any("no cita ninguna issue" in e for e in errores))

    def test_issue_inexistente_falla(self):
        errores = validar("x", "guillem-olalla/AI-Brain#9999", "guillem-olalla/atlas", [commit(BIEN)],
                          lambda n: "no existe" if n == 9999 else "abierta")
        self.assertIn("la issue guillem-olalla/AI-Brain#9999 no existe (o es un PR)", errores)

    def test_issue_cerrada_falla(self):
        errores = validar("x", "guillem-olalla/AI-Brain#7", "guillem-olalla/atlas", [commit(BIEN)],
                          lambda n: "cerrada" if n == 7 else "abierta")
        self.assertEqual(errores, ["la issue guillem-olalla/AI-Brain#7 está cerrada"])

    def test_issue_del_trailer_tambien_se_comprueba(self):
        errores = validar("x", "guillem-olalla/AI-Brain#1", "guillem-olalla/atlas", [commit(BIEN)],
                          lambda n: "cerrada" if n == 55 else "abierta")
        self.assertIn("la issue guillem-olalla/AI-Brain#55 está cerrada", errores)

    def test_sin_permiso_falla_con_motivo(self):
        errores = validar("x", "guillem-olalla/AI-Brain#55", "guillem-olalla/atlas", [commit(BIEN)],
                          lambda n: "HTTP 403")
        self.assertIn("no se ha podido comprobar guillem-olalla/AI-Brain#55: HTTP 403", errores)

    def test_merge_se_salta(self):
        self.assertEqual(validar("x", "guillem-olalla/AI-Brain#55", "guillem-olalla/atlas",
                                 [commit(BIEN), commit("Merge branch 'main'", "b" * 40, padres=2)],
                                 abiertas), [])

    def test_un_commit_malo_entre_buenos(self):
        errores = validar("x", "guillem-olalla/AI-Brain#55", "guillem-olalla/atlas",
                          [commit(BIEN), commit("Asunto\n\nsin trailers", "c" * 40)], abiertas)
        self.assertEqual(sorted(errores), ["ccccccc: falta el trailer Actor", "ccccccc: falta el trailer Issue",
                                           "ccccccc: falta el trailer Sesion"])

    def test_cita_en_el_titulo_vale(self):
        self.assertEqual(validar("Arreglo (guillem-olalla/AI-Brain#55)", "", "guillem-olalla/atlas",
                                 [commit(BIEN)], abiertas), [])


# ---------- relevo en el cuerpo del PR (AI-Brain#173) ----------

RELEVO = """## Relevo

- **De:** sesión de prueba
- **Para:** la siguiente
- **Objetivo:** probar el check
- **Artefactos:** guillem-olalla/atlas#4 y guillem-olalla/AI-Brain#8
- **Decisiones:** ninguna
- **Preguntas abiertas:** ninguna
- **Siguiente paso:** seguir con guillem-olalla/AI-Brain#21

Sesion: claude-code/abc-123
"""
CUERPO = f"Qué hace.\n\nParte de guillem-olalla/AI-Brain#173.\n\n{RELEVO}\n---\nPie.\n"
ATLAS = "guillem-olalla/atlas"
AB = "guillem-olalla/AI-Brain"

# Cuerpos de PR de ejemplo: nombre -> (repo, cuerpo, trozos que tienen que salir en los errores; [] = pasa).
EJEMPLOS = {
    "completo": (ATLAS, CUERPO, []),
    "completo en AI-Brain con la forma corta": (AB, CUERPO.replace("guillem-olalla/AI-Brain#173", "#173"), []),
    "relevo al final, sin «---»": (ATLAS, f"Closes guillem-olalla/AI-Brain#173\n\n{RELEVO}", []),
    "relevo que acaba en otro encabezado": (ATLAS, f"{RELEVO}\n# Enlaces\nFixes guillem-olalla/AI-Brain#173", []),
    "un encabezado de nivel 3 no lo acaba": (ATLAS, CUERPO.replace("- **Decisiones:**", "### Detalle\n- **Decisiones:**"), []),
    "etiquetas sin negrita": (ATLAS, CUERPO.replace("- **", "").replace(":**", ":"), []),
    "CRLF": (ATLAS, CUERPO.replace("\n", "\r\n"), []),
    "valores en las líneas siguientes": (ATLAS, CUERPO.replace(
        "- **Artefactos:** guillem-olalla/atlas#4 y guillem-olalla/AI-Brain#8",
        "- **Artefactos:**\n\n  - guillem-olalla/atlas#4\n  - un run"), []),
    "sin relevo": (ATLAS, "Parte de guillem-olalla/AI-Brain#173", ["falta la sección «## Relevo»"]),
    "cuerpo vacío": (ATLAS, None, ["falta la sección «## Relevo»", "falta, fuera del relevo"]),
    "campo vacío": (ATLAS, CUERPO.replace("**Decisiones:** ninguna", "**Decisiones:**"), ["«Decisiones» está vacío"]),
    "campo que falta": (ATLAS, CUERPO.replace("- **Para:** la siguiente\n", ""), ["falta el campo «Para»"]),
    "último campo vacío: la Sesion no lo llena": (ATLAS, CUERPO.replace(
        "**Siguiente paso:** seguir con guillem-olalla/AI-Brain#21", "**Siguiente paso:**"), ["«Siguiente paso» está vacío"]),
    "campo con solo signos": (ATLAS, CUERPO.replace("**Decisiones:** ninguna", "**Decisiones:** …"), ["«Decisiones» está vacío"]),
    "campo con solo un comentario": (ATLAS, CUERPO.replace("**Decisiones:** ninguna", "**Decisiones:** <!-- nada -->"),
                                     ["«Decisiones» está vacío"]),
    "plantilla sin rellenar": (ATLAS, PLANTILLA.replace("#<n>", "#173"),
                               [f"«{c}» está vacío" for c in CAMPOS_RELEVO] + ["«Sesion» no cumple la gramática"]),
    "dos relevos": (ATLAS, f"{CUERPO}\n{RELEVO}", ["hay 2 secciones «## Relevo»"]),
    "relevo en un bloque de código": (ATLAS, f"Parte de guillem-olalla/AI-Brain#173\n\n```\n{RELEVO}```\n",
                                      ["falta la sección «## Relevo»"]),
    "relevo en un bloque con ~~~ y etiqueta": (ATLAS, f"Parte de guillem-olalla/AI-Brain#173\n\n~~~~md\n~~~\n{RELEVO}~~~~\n",
                                               ["falta la sección «## Relevo»"]),
    "relevo en un comentario": (ATLAS, f"Parte de guillem-olalla/AI-Brain#173\n\n<!--\n{RELEVO}-->\n",
                                ["falta la sección «## Relevo»"]),
    "otro relevo en código no cuenta como segundo": (ATLAS, f"{CUERPO}\n```\n{RELEVO}```\n", []),
    "sin Sesion": (ATLAS, CUERPO.replace("Sesion: claude-code/abc-123\n", ""), ["falta la línea «Sesion"]),
    "Sesion con otro motor": (ATLAS, CUERPO.replace("claude-code/abc-123", "gpt/abc"), ["«Sesion» no cumple la gramática"]),
    "sin «Parte de»": (ATLAS, CUERPO.replace("Parte de ", "Refs "), ["falta, fuera del relevo"]),
    "«Parte de» solo dentro del relevo": (ATLAS, RELEVO.replace("probar el check", "Parte de guillem-olalla/AI-Brain#173"),
                                          ["falta, fuera del relevo"]),
    "forma corta fuera de AI-Brain": (ATLAS, CUERPO.replace("guillem-olalla/AI-Brain#173", "#173"), ["falta, fuera del relevo"]),
    "«Parte de» en un comentario": (ATLAS, CUERPO.replace("Parte de guillem-olalla/AI-Brain#173.",
                                                          "<!-- Parte de guillem-olalla/AI-Brain#173 -->"), ["falta, fuera del relevo"]),
}
for _cierre in ("Closes #21", "fixed guillem-olalla/AI-Brain#21", "Resolves: #21", "close GH-21",
                "Fixes https://github.com/guillem-olalla/AI-Brain/issues/21"):
    EJEMPLOS[f"palabra de cierre dentro del relevo: {_cierre}"] = (
        ATLAS, CUERPO.replace("probar el check", _cierre), ["hay una palabra de cierre"])
EJEMPLOS["palabra de cierre sin issue, o en `código`, dentro del relevo"] = (
    ATLAS, CUERPO.replace("probar el check", "fixes varios; el PR lleva `Closes #21`"), [])


class Relevo(unittest.TestCase):
    def test_ejemplos(self):
        for nombre, (repo, cuerpo, esperado) in EJEMPLOS.items():
            with self.subTest(nombre):
                errores = errores_relevo("Un título", cuerpo, repo)
                self.assertEqual(len(errores), len(esperado), errores)
                for trozo in esperado:
                    self.assertTrue(any(trozo in e for e in errores), (trozo, errores))

    def test_la_cita_de_la_issue_puede_ir_en_el_titulo(self):
        self.assertEqual(errores_relevo("Algo (parte de guillem-olalla/AI-Brain#173)", RELEVO, ATLAS), [])

    def test_las_citas_del_relevo_no_son_issues_del_pr(self):
        self.assertEqual(issues_citadas(CUERPO, ATLAS), {173})
        self.assertEqual(issues_citadas(CUERPO, AB), {173})
        self.assertEqual(issues_citadas(RELEVO, ATLAS), set())
        self.assertEqual(issues_enlazadas(CUERPO, ATLAS), {173})
        # Un relevo en un bloque de código no es el relevo: sus citas cuentan como antes.
        self.assertEqual(issues_citadas(f"```\n{RELEVO}```", ATLAS), {8, 21})

    def test_issues_enlazadas_son_varias_y_no_las_citas_de_pasada(self):
        texto = "Parte de #1. Closes #2, como en #3. Fixes otro/repo#4. `Closes #5`"
        self.assertEqual(issues_enlazadas(texto, AB), {1, 2})
        self.assertEqual(issues_enlazadas(texto, ATLAS), set())


class Informe(unittest.TestCase):
    def test_con_faltas_da_la_plantilla_y_no_copia_el_pr(self):
        cuerpo = CUERPO.replace("**Decisiones:** ninguna", "**Decisiones:**").replace("la siguiente", "dato-privado")
        texto = informe(4, ATLAS, 1, [], errores_relevo("titulo-privado", cuerpo, ATLAS), False)
        self.assertIn("«Decisiones» está vacío", texto)
        self.assertIn(PLANTILLA.strip(), texto)
        self.assertNotIn("privado", texto)

    def test_el_readme_da_la_misma_plantilla(self):
        self.assertIn(f"```markdown\n{PLANTILLA}```", (Path(__file__).parent / "README.md").read_text(encoding="utf-8"))

    def test_sin_faltas_no_hay_plantilla(self):
        texto = informe(4, ATLAS, 1, [], [], False)
        self.assertIn("todo en orden", texto)
        self.assertNotIn("## Relevo", texto)

    def test_la_plantilla_rellena_pasa(self):
        relleno = re.sub(r"<motor>/<id>", "manual/1", PLANTILLA.replace("#<n>", "#173"))
        self.assertEqual(errores_relevo("x", re.sub(r"<[^>]+>", "algo", relleno), ATLAS), [])

    def test_main_falla_sin_relevo_y_pasa_con_el(self):
        for cuerpo, codigo in (("Parte de guillem-olalla/AI-Brain#173", 1), (CUERPO, 0)):
            with self.subTest(codigo=codigo), tempfile.TemporaryDirectory() as t:
                evento, resumen = Path(t) / "evento.json", Path(t) / "resumen.md"
                evento.write_text(json.dumps({"pull_request": {"number": 4, "title": "x", "body": cuerpo}}), encoding="utf-8")
                entorno = {"GITHUB_EVENT_PATH": str(evento), "GITHUB_REPOSITORY": ATLAS, "GITHUB_TOKEN": "x",
                           "GITHUB_STEP_SUMMARY": str(resumen), "ISSUES_TOKEN": ""}
                with mock.patch.dict(os.environ, entorno), mock.patch("builtins.print"), \
                        mock.patch.object(pr_con_issue, "commits_del_pr", return_value=[commit(BIEN)]):
                    self.assertEqual(pr_con_issue.main(), codigo)
                self.assertEqual("## Relevo" in resumen.read_text(encoding="utf-8"), bool(codigo))


# ---------- testigo del turno (AI-Brain#6) ----------

def con_testigo(*lineas, base=BIEN):
    return commit(base.replace("Actor:", "".join(f"Testigo: {l}\n" for l in lineas) + "Actor:", 1))


T6 = "guillem-olalla/AI-Brain#6"
T61 = "guillem-olalla/AI-Brain#61"


class Testigo(unittest.TestCase):
    def mira(self, commits, **dados):
        return revisar_testigos(commits, lambda n: dados.get(f"n{n}"))

    def test_vigente_pasa(self):
        self.assertEqual(self.mira([con_testigo(f"{T6} 3")], n6=3)[0], [])

    def test_caducado_se_rechaza_y_dice_como_seguir(self):
        errores, _ = self.mira([con_testigo(f"{T6} 1")], n6=2)
        self.assertEqual(len(errores), 1)
        self.assertIn("lleva el testigo 1 y el último es el 2", errores[0])
        self.assertIn(f"«Testigo: {T6} 2»", errores[0])

    def test_uno_que_no_se_ha_dado_se_rechaza(self):
        self.assertIn("el último que se ha dado es el 2", self.mira([con_testigo(f"{T6} 3")], n6=2)[0][0])
        self.assertIn("nadie ha tomado esa issue", self.mira([con_testigo(f"{T6} 1")])[0][0])

    def test_el_del_pr_es_el_mayor_de_sus_commits(self):
        # Quien toma la issue después sigue el mismo PR con un commit suyo, aunque sea un merge.
        viejo, nuevo = con_testigo(f"{T6} 1"), con_testigo(f"{T6} 2")
        for commits in ([viejo, nuevo], [nuevo, viejo], [viejo, {**nuevo, "padres": 2}]):
            with self.subTest(commits=commits):
                self.assertEqual(self.mira(commits, n6=2)[0], [])
                self.assertEqual(len(self.mira(commits, n6=3)[0]), 1)

    def test_diez_es_mayor_que_nueve(self):
        self.assertEqual(self.mira([con_testigo(f"{T6} 9"), con_testigo(f"{T6} 10")], n6=10)[0], [])

    def test_varias_issues_cada_una_con_el_suyo(self):
        c = con_testigo(f"{T6} 3", f"{T61} 1")
        self.assertEqual(errores_commit(c["sha"], c["mensaje"]), [])
        self.assertEqual(self.mira([c], n6=3, n61=1)[0], [])
        errores, _ = self.mira([c], n6=3, n61=2)
        self.assertEqual(len(errores), 1)
        self.assertTrue(errores[0].startswith(f"{T61}:"))

    def test_gramatica(self):
        for malo in ("3", "#6 3", f"{T6}", f"{T6} 0", f"{T6} 03", f"{T6} tres", f"{T6} 3 4", f"{T6}#3", f"{T6} 1234567890"):
            with self.subTest(malo=malo):
                errores, _ = revisar_testigos([con_testigo(malo)])
                self.assertEqual(errores, ["aaaaaaa: Testigo no cumple la gramática guillem-olalla/AI-Brain#<n> <número>"])

    def test_sin_testigo_no_se_bloquea_a_nadie(self):
        self.assertEqual(self.mira([commit(PERSONA)], n7=4), ([], []))
        errores, notas = self.mira([commit(BIEN)], n55=4)
        self.assertEqual(errores, [])
        self.assertIn("ninguno lleva Testigo", notas[0])

    def test_si_no_se_puede_leer_no_se_da_por_bueno(self):
        errores, _ = self.mira([con_testigo(f"{T6} 1")], n6="HTTP 502")
        self.assertIn("no se ha podido comprobar el testigo (HTTP 502)", errores[0])

    def test_en_otro_repo_solo_el_formato_y_se_dice(self):
        errores, notas = revisar_testigos([con_testigo(f"{T6} 1")])
        self.assertEqual(errores, [])
        self.assertIn("no se puede comprobar en este repo", notas[0])

    def test_no_se_mira_la_hora(self):
        # Venció hace años o la soltó: el testigo de la punta es el mismo, y con eso basta.
        for accion in ("reclamada", "renovada", "liberada"):
            ev = {"accion": accion, "issue": 6, "quien": "codex/1", "testigo": 3, "hasta": 1}
            self.assertEqual(testigo_de_evento(f"{accion} #6 testigo 3\n\n{json.dumps(ev)}\n"), 3)

    def test_evento_con_saltos_de_windows(self):
        # Ramas reclamaciones/** guardadas desde Windows antes de AI-Brain#253 llevan \r\n (AI-Brain#254).
        for accion in ("reclamada", "renovada", "liberada"):
            ev = {"accion": accion, "issue": 6, "quien": "codex/1", "testigo": 3, "hasta": 1}
            with self.subTest(accion=accion):
                self.assertEqual(testigo_de_evento(f"{accion} #6 testigo 3\r\n\r\n{json.dumps(ev)}\r\n"), 3)
        with self.assertRaises(ValueError):
            testigo_de_evento('{"testigo": 3}')
        ref = "x/repos/guillem-olalla/AI-Brain/git/ref/heads/reclamaciones/6"
        con = "x/repos/guillem-olalla/AI-Brain/git/commits/abc"
        respuestas = {
            ref: {"object": {"sha": "abc"}},
            con: {"message": 'reclamada #6 testigo 3\r\n\r\n{"accion": "reclamada", "testigo": 3}\r\n'},
        }
        with mock.patch.object(pr_con_issue, "pedir", lambda url, token: respuestas[url]):
            self.assertEqual(lector_de_testigos("x", "t")(6), 3)

    def test_leer_la_rama_del_turno(self):
        ref = "x/repos/guillem-olalla/AI-Brain/git/ref/heads/reclamaciones/6"
        con = "x/repos/guillem-olalla/AI-Brain/git/commits/abc"
        punta = {ref: {"object": {"sha": "abc"}}}

        def http(codigo):
            return urllib.error.HTTPError("u", codigo, "m", {}, None)
        casos = [({**punta, con: {"message": 'a\n\n{"testigo": 3}\n'}}, 3), ({ref: http(404)}, None), ({ref: http(403)}, "HTTP 403"),
                 ({ref: urllib.error.URLError("dato")}, "URLError"), ({**punta, con: http(404)}, "HTTP 404"),
                 ({**punta, con: TimeoutError()}, "TimeoutError")]
        casos += [({**punta, con: {"message": m}}, "su rama no tiene un turno que se entienda")
                  for m in ("", "a\n\nb", "a\n\n[]", 'a\n\n{"testigo": 0}', 'a\n\n{"testigo": true}', 'a\n\n{}')]
        for respuestas, esperado in casos:
            def pedir(url, token):
                if isinstance(respuestas[url], Exception):
                    raise respuestas[url]
                return respuestas[url]
            with self.subTest(esperado=esperado), mock.patch.object(pr_con_issue, "pedir", pedir):
                self.assertEqual(lector_de_testigos("x", "t")(6), esperado)


class ModoDelTestigo(unittest.TestCase):
    """main() con el evento y la red falsos: qué hace cada modo."""

    def corre(self, commits, modo=None, repo=AB, dado=None):
        pedidas = []

        def pedir(url, token):
            pedidas.append(url.split("/repos/")[1])
            if "/pulls/" in url:
                return [{"sha": c["sha"], "commit": {"message": c["mensaje"]}, "parents": [{}] * c["padres"]} for c in commits]
            if "/git/ref/" in url:
                if dado is None:
                    raise urllib.error.HTTPError(url, 404, "m", {}, None)
                return {"object": {"sha": "abc"}}
            return {"message": f'x\n\n{{"testigo": {dado}}}'}
        with tempfile.TemporaryDirectory() as t:
            evento = Path(t) / "evento.json"
            evento.write_text(json.dumps({"pull_request": {"number": 4, "title": "x", "body": CUERPO}}), encoding="utf-8")
            entorno = {"GITHUB_EVENT_PATH": str(evento), "GITHUB_REPOSITORY": repo, "GITHUB_TOKEN": "x", "ISSUES_TOKEN": "",
                       "GITHUB_STEP_SUMMARY": "", **({} if modo is None else {"TESTIGO_MODO": modo})}
            with mock.patch.dict(os.environ, entorno), mock.patch.object(pr_con_issue, "pedir", pedir), \
                    contextlib.redirect_stdout(io.StringIO()) as salida:
                if modo is None:
                    os.environ.pop("TESTIGO_MODO", None)
                codigo = pr_con_issue.main()
        return codigo, salida.getvalue(), pedidas

    def test_apagado_decide_pide_y_escribe_lo_mismo_que_hoy(self):
        hoy = ("PR #4 de guillem-olalla/AI-Brain: 1 commits revisados.\n"
               "- todo en orden: issue citada, relevo completo y trailers Issue, Actor y Sesion\n"
               "- que la issue exista y esté abierta: sin comprobar hasta la S2 (token de la GitHub App, guillem-olalla/AI-Brain#23)\n")
        for modo in (None, ""):
            for c in (commit(BIEN), con_testigo(f"{T6} 1"), con_testigo("cualquier cosa")):
                with self.subTest(modo=modo, c=c["mensaje"][:60]):
                    self.assertEqual(self.corre([c], modo, dado=2),
                                     (0, hoy, ["guillem-olalla/AI-Brain/pulls/4/commits?per_page=100&page=1"]))

    def test_aviso_lo_dice_y_no_bloquea(self):
        for c, dado in ((con_testigo(f"{T6} 1"), 2), (con_testigo("cualquier cosa"), 2), (con_testigo(f"{T6} 1"), None)):
            with self.subTest(dado=dado):
                codigo, texto, _ = self.corre([c], "aviso", dado=dado)
                self.assertEqual(codigo, 0)
                self.assertIn("::warning title=Testigo::", texto)
                self.assertIn("- testigo: AVISO, no bloquea:", texto)

    def test_obligatorio(self):
        self.assertEqual(self.corre([con_testigo(f"{T6} 2")], "obligatorio", dado=2)[0], 0)
        codigo, texto, _ = self.corre([con_testigo(f"{T6} 1")], "obligatorio", dado=2)
        self.assertEqual(codigo, 1)
        self.assertNotIn("todo en orden", texto)
        self.assertEqual(self.corre([commit(PERSONA)], "obligatorio", dado=2)[0], 0)
        self.assertEqual(self.corre([commit(BIEN)], "obligatorio", dado=2)[0], 0, "un agente sin testigo: solo se avisa")

    def test_fuera_de_ai_brain_no_se_pide_nada_mas(self):
        codigo, texto, pedidas = self.corre([con_testigo(f"{T6} 1")], "obligatorio", repo=ATLAS, dado=2)
        self.assertEqual((codigo, len(pedidas)), (0, 1))
        self.assertIn("no se puede comprobar en este repo", texto)

    def test_un_modo_mal_escrito_falla_y_no_se_toma_por_apagado(self):
        for modo in ("Aviso", "si", "off"):
            codigo, texto, pedidas = self.corre([commit(BIEN)], modo)
            self.assertEqual((codigo, pedidas), (1, []))
            self.assertIn("solo admite", texto)

    def test_el_workflow_lo_deja_apagado_y_lo_pasa_a_la_action(self):
        aqui = Path(__file__).parent
        action = (aqui / "pr-con-issue" / "action.yml").read_text(encoding="utf-8")
        flujo = (aqui / ".github" / "workflows" / "pr-con-issue.yml").read_text(encoding="utf-8")
        self.assertRegex(action, r'(?s)\n  testigo:\n    description: [^\n]+\n    required: false\n    default: ""\n')
        self.assertIn("TESTIGO_MODO: ${{ inputs.testigo }}", action)
        self.assertRegex(flujo, r'(?s)\n      testigo:\n        description: [^\n]+\n        type: string\n        required: false\n        default: ""\n')
        self.assertIn("testigo: ${{ inputs.testigo }}", flujo)


@unittest.skipIf(os.environ.get("MUTANTE"), "dentro de una mutación")
class MutacionesDelTestigo(unittest.TestCase):
    """Cada control del testigo, roto a propósito, tumba al menos un test."""

    CASOS = {
        "un testigo caducado pasa": ("elif suyo < dado:", "elif False:"),
        "un testigo inventado pasa": ("elif suyo > dado:", "elif False:"),
        "una issue sin tomar pasa": ("elif dado is None:", "elif dado is None and False:"),
        "lo que no se puede leer pasa": ("if isinstance(dado, str):", "if False:"),
        "cuenta el primer testigo y no el mayor": ("testigos[n] = max(testigos.get(n, 0), int(m.group(2)))",
                                                    "testigos.setdefault(n, int(m.group(2)))"),
        "el aviso bloquea": ('if modo == "obligatorio":', "if modo:"),
        "obligatorio no bloquea": ('if modo == "obligatorio":', "if False:"),
        "encendido por defecto": ("    if modo:\n", "    if True:\n"),
        "un modo mal escrito se toma por apagado": ("if modo not in MODOS_TESTIGO:", "if False:"),
        "pide AI-Brain desde otro repo": ("lector_de_testigos(api, token) if es_ai_brain(repo) else None", "lector_de_testigos(api, token)"),
        "un 403 como si no se hubiera tomado": ("return None if e.code == 404 else", "return None if e.code else"),
        "no lee un evento con CRLF": ('partes = (mensaje or "").replace("\\r\\n", "\\n").split("\\n\\n", 1)',
                                      'partes = (mensaje or "").split("\\n\\n", 1)'),
    }

    def test_cada_control_roto_tumba_su_test(self):
        aqui = Path(__file__).parent
        original = (aqui / "pr_con_issue.py").read_text(encoding="utf-8")
        for nombre, (antes, despues) in self.CASOS.items():
            with self.subTest(nombre), tempfile.TemporaryDirectory() as t:
                self.assertEqual(original.count(antes), 1, "la mutación ya no casa con pr_con_issue.py")
                (Path(t) / "pr_con_issue.py").write_text(original.replace(antes, despues), encoding="utf-8")
                (Path(t) / "test_pr_con_issue.py").write_text(Path(__file__).read_text(encoding="utf-8"), encoding="utf-8")
                x = subprocess.run([sys.executable, "test_pr_con_issue.py", "Testigo", "ModoDelTestigo"], cwd=t, text=True,
                                   encoding="utf-8", capture_output=True, env={**os.environ, "MUTANTE": "1", "PYTHONIOENCODING": "utf-8"})
                rotos = re.findall(r"^(?:FAIL|ERROR): (\w+)", x.stderr, re.MULTILINE)
                self.assertTrue(set(rotos) - {"test_el_workflow_lo_deja_apagado_y_lo_pasa_a_la_action"}, "ningún test lo nota")


if __name__ == "__main__":
    unittest.main(verbosity=1)
