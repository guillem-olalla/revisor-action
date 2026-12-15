"""Gate test de sin_registro.py (AI-Brain#60): determinista, sin red, menos de 1 s.

    python3 test_sin_registro.py

Historiales fijos y respuestas de la API fijas. El ruleset de PROTEGIDO tiene la forma de uno real de
un repo público (reglas, condiciones y bypass vacío), con el nombre y el id cambiados.
"""
import copy
import unittest

from sin_registro import (abierta_al_fusionar, cuerpo_issue, recolectar, recolectar_issues, revisar_commit,
                          revisar_commits, revisar_proteccion)

REPO = "dueno/privado"
BIEN = """Asunto

Issue: guillem-olalla/AI-Brain#60
Actor: agente/claude-code (dueno)
Sesion: claude-code/abc123
"""
MCP = """Nota del cerebro

Issue: guillem-olalla/AI-Brain#7
Actor: agente/servidor-mcp (dueno)
Sesion: mcp/servidor/42
"""
SIN_TRAILERS = "Arreglo directo\n\nsin nada más\n"


def commit(sha="a" * 40, mensaje=BIEN, padres=1, autor="dueno", archivos=None):
    c = {"sha": sha, "autor": autor, "fecha": "2026-12-01T10:00:00Z", "mensaje": mensaje, "padres": padres}
    if archivos is not None:
        c["archivos"] = archivos
    return c


def pr(n=5, cuerpo="Closes guillem-olalla/AI-Brain#60", merged="2026-12-01T10:00:00Z", base="main"):
    return {"number": n, "merged_at": merged, "base": base, "title": "algo", "body": cuerpo}


EXC = [{"repo": REPO, "rutas": ["identidad/", "agentes/"], "motores": ["mcp"]},
       {"repo": REPO, "rutas": ["catalogo.md"], "autores": ["github-actions[bot]"], "sin_trailers": True}]

PROTEGIDO = {"id": 1, "name": "main protegida", "target": "branch", "enforcement": "active",
             "conditions": {"ref_name": {"exclude": [], "include": ["~DEFAULT_BRANCH"]}},
             "rules": [{"type": "deletion"}, {"type": "non_fast_forward"},
                       {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
                       {"type": "required_status_checks", "parameters": {"required_status_checks": []}}],
             "bypass_actors": []}


class Commits(unittest.TestCase):
    def test_por_pr_con_issue_y_trailers_no_genera_nada(self):
        self.assertEqual(revisar_commit(REPO, "main", commit(), [pr()]), [])

    def test_push_directo_sin_pr(self):
        self.assertEqual(revisar_commit(REPO, "main", commit(), []), ["no entró por un PR fusionado en main"])

    def test_pr_abierto_o_de_otra_rama_no_cuenta(self):
        for p in (pr(merged=None), pr(base="desarrollo")):
            with self.subTest(p=p):
                self.assertEqual(revisar_commit(REPO, "main", commit(), [p]), ["no entró por un PR fusionado en main"])

    def test_pr_sin_issue(self):
        self.assertEqual(revisar_commit(REPO, "main", commit(), [pr(cuerpo="arreglo")]),
                         ["su PR (#5) no cita una issue de AI-Brain"])

    def test_cita_corta_solo_vale_en_ai_brain(self):
        self.assertEqual(revisar_commit("guillem-olalla/AI-Brain", "main", commit(), [pr(cuerpo="Closes #60")]), [])
        self.assertTrue(revisar_commit(REPO, "main", commit(), [pr(cuerpo="Closes #60")]))

    def test_sin_trailers_aunque_venga_por_pr(self):
        motivos = revisar_commit(REPO, "main", commit(mensaje=SIN_TRAILERS), [pr()])
        self.assertEqual(motivos, ["falta el trailer Issue", "falta el trailer Actor", "falta el trailer Sesion"])

    def test_los_motivos_no_copian_valores(self):
        malo = BIEN.replace("agente/claude-code (dueno)", "secreto-de-alguien")
        motivos = revisar_commit(REPO, "main", commit(mensaje=malo), [pr()])
        self.assertEqual(motivos, ["Actor no cumple la gramática"])
        self.assertNotIn("secreto", " ".join(motivos))

    def test_merge_hereda_los_trailers_del_pr(self):
        self.assertEqual(revisar_commit(REPO, "main", commit(mensaje="Merge pull request #5", padres=2), [pr()]), [])
        self.assertEqual(revisar_commit(REPO, "main", commit(mensaje="Merge branch x", padres=2), []),
                         ["no entró por un PR fusionado en main"])

    def test_excepcion_del_mcp_solo_con_sus_rutas_y_su_motor(self):
        self.assertEqual(revisar_commit(REPO, "main", commit(mensaje=MCP, archivos=["identidad/a.md"]), [], EXC), [])
        # Una ruta fuera de las permitidas, otro motor o sin archivos: ya no es excepción.
        for c in (commit(mensaje=MCP, archivos=["identidad/a.md", "scripts/x.py"]),
                  commit(mensaje=BIEN, archivos=["identidad/a.md"]),
                  commit(mensaje=MCP)):
            with self.subTest(c=c):
                self.assertIn("no entró por un PR fusionado en main", revisar_commit(REPO, "main", c, [], EXC))

    def test_excepcion_del_bot_sin_trailers_solo_con_su_autor(self):
        bot = commit(mensaje="catálogo: regenerado", autor="github-actions[bot]", archivos=["catalogo.md"])
        self.assertEqual(revisar_commit(REPO, "main", bot, [], EXC), [])
        otro = dict(bot, autor="dueno")
        self.assertIn("no entró por un PR fusionado en main", revisar_commit(REPO, "main", otro, [], EXC))

    def test_excepcion_de_otro_repo_no_vale(self):
        c = commit(mensaje=MCP, archivos=["identidad/a.md"])
        self.assertTrue(revisar_commit("dueno/otro", "main", c, [], EXC))

    def test_excepcion_con_trailers_obligatorios(self):
        mcp_sin = "Nota\n\nIssue: guillem-olalla/AI-Brain#7\nSesion: mcp/servidor/42\n"
        motivos = revisar_commit(REPO, "main", commit(mensaje=mcp_sin, archivos=["agentes/x.md"]), [], EXC)
        self.assertEqual(motivos, ["falta el trailer Actor"])

    def test_historial_fijo(self):
        commits = [commit("1" * 40), commit("2" * 40, SIN_TRAILERS), commit("3" * 40, padres=2, mensaje="Merge"),
                   commit("4" * 40, MCP, archivos=["agentes/x.md"]), commit("5" * 40)]
        prs_de = {"1" * 40: [pr(1)], "3" * 40: [pr(3)], "5" * 40: [pr(5, cuerpo="sin cita")]}
        hallazgos = revisar_commits(REPO, "main", commits, prs_de, EXC)
        self.assertEqual([h["sha"][0] for h in hallazgos], ["2", "5"])
        self.assertEqual(hallazgos[0]["motivos"][0], "no entró por un PR fusionado en main")
        self.assertEqual(set(hallazgos[0]), {"repo", "sha", "autor", "fecha", "motivos"})


class IssueAbiertaAlFusionar(unittest.TestCase):
    # Decisión del 2026-12-14 (AI-Brain#55): lo comprueba el detector después de fusionar.
    FUSION = "2026-12-01T10:00:00Z"

    def test_abierta_o_cerrada_por_la_propia_fusion_vale(self):
        for issues in ({60: {"closed_at": None}}, {60: {"closed_at": "2026-12-01T10:00:02Z"}},
                       {60: {"closed_at": self.FUSION}}):
            with self.subTest(issues):
                self.assertEqual(revisar_commit(REPO, "main", commit(), [pr()], issues=issues), [])

    def test_cerrada_antes_o_inexistente_es_hallazgo_sin_contenido(self):
        for issues in ({60: {"closed_at": "2026-11-30T09:00:00Z"}}, {60: None}, {}):
            with self.subTest(issues):
                self.assertEqual(revisar_commit(REPO, "main", commit(), [pr()], issues=issues),
                                 ["ninguna issue citada por su PR (#5) existía abierta al fusionar"])

    def test_basta_una_abierta_entre_varias(self):
        p = pr(cuerpo="Closes guillem-olalla/AI-Brain#60 y guillem-olalla/AI-Brain#61")
        issues = {60: {"closed_at": "2026-11-30T09:00:00Z"}, 61: {"closed_at": None}}
        self.assertEqual(revisar_commit(REPO, "main", commit(), [p], issues=issues), [])

    def test_sin_issues_no_se_mira_y_llega_a_revisar_commits(self):
        self.assertEqual(revisar_commit(REPO, "main", commit(), [pr()]), [])
        h = revisar_commits(REPO, "main", [commit()], {"a" * 40: [pr()]}, issues={60: None})
        self.assertEqual(h[0]["motivos"], ["ninguna issue citada por su PR (#5) existía abierta al fusionar"])

    def test_abierta_al_fusionar(self):
        self.assertFalse(abierta_al_fusionar(None, self.FUSION))
        self.assertTrue(abierta_al_fusionar({"closed_at": None}, self.FUSION))
        self.assertFalse(abierta_al_fusionar({"closed_at": "2026-12-01T09:59:59Z"}, self.FUSION))

    def test_recolectar_issues_solo_de_pr_fusionados_y_un_pr_no_es_issue(self):
        prs_de = {"a": [pr(cuerpo="guillem-olalla/AI-Brain#60 guillem-olalla/AI-Brain#7")],
                  "b": [pr(cuerpo="guillem-olalla/AI-Brain#99", merged=None)],
                  "c": [pr(cuerpo="guillem-olalla/AI-Brain#8")]}
        respuestas = {"/repos/guillem-olalla/AI-Brain/issues/60": {"closed_at": None, "title": "no se copia"},
                      "/repos/guillem-olalla/AI-Brain/issues/7": {"closed_at": "x", "pull_request": {}},
                      "/repos/guillem-olalla/AI-Brain/issues/8": None}
        pedidas = []

        def pedir(ruta):
            pedidas.append(ruta)
            return respuestas[ruta]
        self.assertEqual(recolectar_issues(pedir, REPO, prs_de), {7: None, 8: None, 60: {"closed_at": None}})
        self.assertNotIn("/repos/guillem-olalla/AI-Brain/issues/99", pedidas)


class Proteccion(unittest.TestCase):
    def test_el_ruleset_bueno_no_genera_nada(self):
        self.assertEqual(revisar_proteccion("dueno/publico", "main", [PROTEGIDO]), [])

    def test_por_nombre_de_rama_tambien_vale(self):
        r = copy.deepcopy(PROTEGIDO)
        r["conditions"]["ref_name"]["include"] = ["refs/heads/main"]
        self.assertEqual(revisar_proteccion("dueno/publico", "main", [r]), [])

    def test_cada_fallo_abre(self):
        casos = {
            "desactivado": ("enforcement", "disabled", "no está activo"),
            "evaluate": ("enforcement", "evaluate", "no está activo"),
            "de tag": ("target", "tag", "no es de rama"),
            "con bypass": ("bypass_actors", [{"actor_id": 5, "actor_type": "RepositoryRole"}], "tiene actores con bypass"),
        }
        for nombre, (campo, valor, motivo) in casos.items():
            with self.subTest(nombre):
                r = copy.deepcopy(PROTEGIDO)
                r[campo] = valor
                self.assertEqual(revisar_proteccion("dueno/publico", "main", [r]), [f"ruleset 1: {motivo}"])
        for regla in ("pull_request", "non_fast_forward", "deletion"):
            with self.subTest(regla):
                r = copy.deepcopy(PROTEGIDO)
                r["rules"] = [x for x in r["rules"] if x["type"] != regla]
                self.assertEqual(revisar_proteccion("dueno/publico", "main", [r]),
                                 [f"ruleset 1: no tiene la regla {regla}"])

    def test_sin_la_rama_por_defecto_o_excluida(self):
        for incluye, excluye in ((["refs/heads/otra"], []), (["~ALL"], ["~DEFAULT_BRANCH"])):
            with self.subTest(incluye=incluye, excluye=excluye):
                r = copy.deepcopy(PROTEGIDO)
                r["conditions"]["ref_name"] = {"include": incluye, "exclude": excluye}
                self.assertEqual(revisar_proteccion("dueno/publico", "main", [r]),
                                 ["ruleset 1: no incluye la rama por defecto (main)"])

    def test_sin_bypass_legible_falla_cerrado(self):
        r = copy.deepcopy(PROTEGIDO)
        del r["bypass_actors"]
        self.assertEqual(revisar_proteccion("dueno/publico", "main", [r]),
                         ["ruleset 1: no se pueden leer sus actores con bypass"])

    def test_sin_rulesets_o_con_uno_bueno_entre_varios(self):
        self.assertEqual(revisar_proteccion("dueno/publico", "main", []), ["no tiene ningún ruleset"])
        malo = dict(copy.deepcopy(PROTEGIDO), id=2, enforcement="disabled")
        self.assertEqual(revisar_proteccion("dueno/publico", "main", [malo, PROTEGIDO]), [])


class Issue(unittest.TestCase):
    def test_tabla_sin_contenido(self):
        h = revisar_commits(REPO, "main", [commit("2" * 40, SIN_TRAILERS)], {})
        texto = cuerpo_issue(h, {"dueno/publico": ["no tiene ningún ruleset"]}, "2026-12-01", "2026-12-02")
        self.assertIn("| dueno/privado | `2222222` | dueno | 2026-12-01T10:00:00Z | no entró por un PR", texto)
        self.assertIn("- dueno/publico: no tiene ningún ruleset", texto)
        self.assertNotIn("Arreglo directo", texto)

    def test_sin_nada(self):
        self.assertIn("Nada sin registrar.", cuerpo_issue([], {}, "a", "b"))


class Recolectar(unittest.TestCase):
    def api(self, publico=False, paginas=1):
        lista = [{"sha": f"{n:040x}", "author": {"login": "dueno"}, "parents": [{}],
                  "commit": {"author": {"date": "2026-12-01T10:00:00Z"}, "message": BIEN}} for n in range(150)]
        respuestas = {
            f"/repos/{REPO}": {"default_branch": "main", "private": not publico,
                               "visibility": "public" if publico else "private"},
            f"/repos/{REPO}/commits?sha=main&since=2026-12-01T00:00:00Z&per_page=100&page=1": lista[:100],
            f"/repos/{REPO}/commits?sha=main&since=2026-12-01T00:00:00Z&per_page=100&page=2": lista[100:],
            f"/repos/{REPO}/rulesets?per_page=100&page=1": [{"id": 1}],
            f"/repos/{REPO}/rulesets/1": PROTEGIDO,
        }
        for c in lista:
            respuestas[f"/repos/{REPO}/commits/{c['sha']}/pulls"] = [
                {"number": 9, "merged_at": "x", "base": {"ref": "main"}, "title": "t", "body": "b"}]
            respuestas[f"/repos/{REPO}/commits/{c['sha']}"] = {"files": [{"filename": "identidad/a.md"}]}
        pedidas = []

        def pedir(ruta):
            pedidas.append(ruta)
            return respuestas[ruta]
        return pedir, pedidas

    def test_pagina_y_no_pide_archivos_sin_excepciones(self):
        pedir, pedidas = self.api()
        rama, commits, prs_de, publico, rulesets = recolectar(pedir, REPO, "2026-12-01T00:00:00Z")
        self.assertEqual((rama, len(commits), publico, rulesets), ("main", 150, False, None))
        self.assertEqual(prs_de[commits[0]["sha"]][0]["base"], "main")
        self.assertNotIn("archivos", commits[0])
        self.assertFalse(any(p.endswith(commits[0]["sha"]) for p in pedidas))

    def test_con_excepciones_pide_archivos_y_en_publicos_los_rulesets(self):
        pedir, _ = self.api(publico=True)
        _, commits, _, publico, rulesets = recolectar(pedir, REPO, "2026-12-01T00:00:00Z", EXC)
        self.assertEqual(commits[0]["archivos"], ["identidad/a.md"])
        self.assertTrue(publico)
        self.assertEqual(rulesets, [PROTEGIDO])


if __name__ == "__main__":
    unittest.main()
