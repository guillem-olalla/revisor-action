"""Gate test de fusionador.py (AI-Brain#59): determinista, sin red, menos de 1 s.

    python3 test_fusionador.py
"""
import unittest

from fusionador import pr_de_api, siguiente

REPO = "dueno/privado"
REQ = ["tests", "pr-con-issue / validar"]


def pr(n=1, al_dia=True, checks=None, etiquetas=("fusionar",), cuerpo="Closes guillem-olalla/AI-Brain#59",
       draft=False, base="main", conflicto=False, sha=None):
    return {"number": n, "title": "t", "body": cuerpo, "draft": draft, "base": base, "head_sha": sha or f"{n:040x}",
            "etiquetas": list(etiquetas), "conflicto": conflicto, "al_dia": al_dia,
            "checks": {"tests": "success", "pr-con-issue / validar": "success"} if checks is None else checks}


class Siguiente(unittest.TestCase):
    def test_verde_y_al_dia_se_fusiona_con_su_sha(self):
        r = siguiente(REPO, [pr()], REQ)
        self.assertEqual((r["accion"], r["pr"], r["sha"]), ("fusionar", 1, f"{1:040x}"))

    def test_dos_verdes_a_la_vez_van_de_uno_en_uno(self):
        # Hecho cuando de la #59: el primero se fusiona; el segundo, que ya no contiene main, se actualiza
        # y espera a sus checks sobre el sha nuevo antes de fusionarse.
        self.assertEqual(siguiente(REPO, [pr(2), pr(1)], REQ)["pr"], 1)
        segundo = pr(2, al_dia=False)
        self.assertEqual(siguiente(REPO, [segundo], REQ)["accion"], "actualizar")
        actualizado = pr(2, sha="f" * 40, checks={"tests": "pendiente"})
        self.assertEqual(siguiente(REPO, [actualizado], REQ),
                         {"accion": "esperar", "pr": 2, "motivo": "checks sin terminar: pr-con-issue / validar, tests"})
        verde = pr(2, sha="f" * 40)
        self.assertEqual(siguiente(REPO, [verde], REQ)["sha"], "f" * 40)

    def test_si_se_rompe_al_actualizar_se_rechaza_con_motivo(self):
        roto = pr(2, sha="f" * 40, checks={"tests": "failure", "pr-con-issue / validar": "success"})
        self.assertEqual(siguiente(REPO, [roto], REQ),
                         {"accion": "rechazar", "pr": 2, "motivo": "fallan checks obligatorios: tests"})

    def test_en_serie_no_salta_al_siguiente_mientras_el_primero_espera(self):
        r = siguiente(REPO, [pr(1, checks={}), pr(2)], REQ)
        self.assertEqual((r["accion"], r["pr"]), ("esperar", 1))

    def test_sin_etiqueta_no_entra_en_la_cola(self):
        self.assertEqual(siguiente(REPO, [pr(etiquetas=())], REQ)["accion"], "nada")

    def test_checks_que_no_son_obligatorios_no_cuentan(self):
        p = pr(checks={"tests": "success", "pr-con-issue / validar": "success", "revisor": "failure"})
        self.assertEqual(siguiente(REPO, [p], REQ)["accion"], "fusionar")

    def test_neutral_y_skipped_cuentan_como_verde(self):
        p = pr(checks={"tests": "neutral", "pr-con-issue / validar": "skipped"})
        self.assertEqual(siguiente(REPO, [p], REQ)["accion"], "fusionar")

    def test_cancelado_o_timeout_es_fallo(self):
        for c in ("cancelled", "timed_out", "action_required", "failure", "error"):
            with self.subTest(c):
                p = pr(checks={"tests": c, "pr-con-issue / validar": "success"})
                self.assertEqual(siguiente(REPO, [p], REQ)["accion"], "rechazar")

    def test_rechazos(self):
        casos = {"es un borrador": pr(draft=True), "va a otra, no a main": pr(base="otra"),
                 "tiene conflictos con main": pr(conflicto=True)}
        for motivo, p in casos.items():
            with self.subTest(motivo):
                self.assertEqual(siguiente(REPO, [p], REQ)["motivo"], motivo)

    def test_issue_cerrada_o_sin_cita_con_estado(self):
        cerradas = {59: "cerrada"}
        self.assertEqual(siguiente(REPO, [pr()], REQ, estado=lambda n: cerradas.get(n, "abierta"))["motivo"],
                         "ninguna de sus issues de AI-Brain está abierta (#59)")
        self.assertEqual(siguiente(REPO, [pr(cuerpo="arreglo")], REQ, estado=lambda n: "abierta")["motivo"],
                         "no cita una issue de AI-Brain")
        self.assertEqual(siguiente(REPO, [pr()], REQ, estado=lambda n: "abierta")["accion"], "fusionar")

    def test_sin_estado_no_mira_las_issues(self):
        self.assertEqual(siguiente(REPO, [pr(cuerpo="arreglo")], REQ)["accion"], "fusionar")

    def test_sin_checks_obligatorios_no_fusiona(self):
        with self.assertRaises(ValueError):
            siguiente(REPO, [pr()], [])


class DesdeLaApi(unittest.TestCase):
    PR = {"number": 7, "title": "t", "body": "b", "draft": False, "mergeable": True,
          "base": {"ref": "main"}, "head": {"sha": "c" * 40}, "labels": [{"name": "fusionar"}]}

    def test_traduce_pr_comparacion_y_checks(self):
        runs = [{"name": "tests", "status": "completed", "conclusion": "success"},
                {"name": "lento", "status": "in_progress", "conclusion": None}]
        estados = [{"context": "pr-con-issue / validar", "state": "pending"}, {"context": "tests", "state": "failure"}]
        p = pr_de_api(self.PR, {"behind_by": 0, "ahead_by": 2}, runs, estados)
        self.assertEqual(p["checks"], {"tests": "success", "lento": "pendiente", "pr-con-issue / validar": "pendiente"})
        self.assertEqual((p["al_dia"], p["conflicto"], p["etiquetas"], p["head_sha"]), (True, False, ["fusionar"], "c" * 40))

    def test_detras_de_main_o_con_conflicto(self):
        p = pr_de_api(dict(self.PR, mergeable=False), {"behind_by": 3}, [])
        self.assertEqual((p["al_dia"], p["conflicto"]), (False, True))
        # mergeable null (GitHub aún lo calcula) no es conflicto; sin behind_by, no está al día.
        p = pr_de_api(dict(self.PR, mergeable=None), {}, [])
        self.assertEqual((p["al_dia"], p["conflicto"]), (False, False))


if __name__ == "__main__":
    unittest.main()
