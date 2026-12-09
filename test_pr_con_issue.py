"""Gate test de pr_con_issue.py: determinista, sin red, menos de 1 s.

    python3 test_pr_con_issue.py
"""
import unittest

from pr_con_issue import errores_commit, issues_citadas, trailers, validar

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


if __name__ == "__main__":
    unittest.main(verbosity=1)
