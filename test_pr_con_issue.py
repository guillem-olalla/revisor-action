"""Gate test de pr_con_issue.py: determinista, sin red, menos de 1 s.

    python3 test_pr_con_issue.py
"""
import unittest

import json
import os
import re
import tempfile
from pathlib import Path
from unittest import mock

import pr_con_issue
from pr_con_issue import (CAMPOS_RELEVO, PLANTILLA, errores_commit, errores_relevo, informe, issues_citadas,
                          issues_enlazadas, trailers, validar)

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


if __name__ == "__main__":
    unittest.main(verbosity=1)
