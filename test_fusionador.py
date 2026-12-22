"""Gate test de fusionador.py (AI-Brain#59): determinista, sin red, menos de 1 s.

    python3 test_fusionador.py
"""
import unittest

from fusionador import ok_de, pr_de_api, riesgo_de, riesgo_de_issue, riesgo_del_cuerpo, siguiente

REPO = "dueno/privado"
REQ = ["tests", "pr-con-issue / validar"]
ABIERTA = lambda n: "abierta"  # noqa: E731


def pr(n=1, al_dia=True, checks=None, etiquetas=("fusionar",), cuerpo="Closes guillem-olalla/AI-Brain#59",
       draft=False, base="main", conflicto=False, sha=None, riesgo="bajo", ok=False, auto_merge=False):
    return {"number": n, "title": "t", "body": cuerpo, "draft": draft, "base": base, "head_sha": sha or f"{n:040x}",
            "etiquetas": list(etiquetas), "conflicto": conflicto, "al_dia": al_dia,
            "checks": {"tests": "success", "pr-con-issue / validar": "success"} if checks is None else checks,
            "riesgo": riesgo, "ok": ok, "auto_merge": auto_merge}


class Siguiente(unittest.TestCase):
    def test_al_dia_activa_la_fusion_automatica_con_merge_commit_y_su_sha(self):
        r = siguiente(REPO, [pr()], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["sha"], r["metodo"]), ("fusion_automatica", 1, f"{1:040x}", "MERGE"))

    def test_con_checks_pendientes_tambien_la_activa_y_luego_espera(self):
        # GitHub fusiona cuando se ponen en verde; con la fusión automática ya activa, el fusionador espera.
        self.assertEqual(siguiente(REPO, [pr(checks={"tests": "pendiente"})], REQ, ABIERTA)["accion"], "fusion_automatica")
        r = siguiente(REPO, [pr(checks={"tests": "pendiente"}, auto_merge=True), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["motivo"]), ("esperar", 1, "checks sin terminar: pr-con-issue / validar, tests"))

    def test_dos_verdes_a_la_vez_van_de_uno_en_uno(self):
        # Hecho cuando de la #59: el primero se fusiona; el segundo, que ya no contiene main, se actualiza
        # y espera a sus checks sobre el sha nuevo antes de fusionarse.
        self.assertEqual(siguiente(REPO, [pr(2), pr(1)], REQ, ABIERTA)["pr"], 1)
        segundo = pr(2, al_dia=False)
        self.assertEqual(siguiente(REPO, [segundo], REQ, ABIERTA)["accion"], "actualizar")
        actualizado = pr(2, sha="f" * 40, checks={"tests": "pendiente"})
        self.assertEqual(siguiente(REPO, [actualizado], REQ, ABIERTA)["sha"], "f" * 40)
        self.assertEqual(siguiente(REPO, [dict(actualizado, auto_merge=True)], REQ, ABIERTA)["accion"], "esperar")

    def test_si_se_rompe_al_actualizar_se_rechaza_con_motivo(self):
        roto = pr(2, sha="f" * 40, checks={"tests": "failure", "pr-con-issue / validar": "success"})
        self.assertEqual(siguiente(REPO, [roto], REQ, ABIERTA),
                         {"accion": "rechazar", "pr": 2, "motivo": "fallan checks obligatorios: tests", "en_espera": []})

    def test_en_serie_no_salta_al_siguiente_mientras_el_primero_espera(self):
        r = siguiente(REPO, [pr(1, checks={}, auto_merge=True), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"]), ("esperar", 1))
        r = siguiente(REPO, [pr(1, al_dia=False), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"]), ("actualizar", 1))

    def test_sin_etiqueta_no_entra_en_la_cola(self):
        self.assertEqual(siguiente(REPO, [pr(etiquetas=())], REQ, ABIERTA)["accion"], "nada")

    def test_checks_que_no_son_obligatorios_no_cuentan(self):
        p = pr(checks={"tests": "success", "pr-con-issue / validar": "success", "revisor": "failure"})
        self.assertEqual(siguiente(REPO, [p], REQ, ABIERTA)["accion"], "fusion_automatica")

    def test_neutral_y_skipped_cuentan_como_verde(self):
        p = pr(checks={"tests": "neutral", "pr-con-issue / validar": "skipped"})
        self.assertEqual(siguiente(REPO, [p], REQ, ABIERTA)["accion"], "fusion_automatica")

    def test_cancelado_o_timeout_es_fallo(self):
        for c in ("cancelled", "timed_out", "action_required", "failure", "error"):
            with self.subTest(c):
                p = pr(checks={"tests": c, "pr-con-issue / validar": "success"})
                self.assertEqual(siguiente(REPO, [p], REQ, ABIERTA)["accion"], "rechazar")

    def test_lo_citado_en_el_relevo_no_es_la_issue_del_pr(self):
        # AI-Brain#173: el relevo cita otras tareas. Una abierta ahí no salva a un PR cuya issue está cerrada, y un PR
        # que solo cita issues en su relevo no cita ninguna.
        relevo = "\n\n## Relevo\n\n- **Siguiente paso:** guillem-olalla/AI-Brain#21\n"
        estado = {59: "cerrada", 21: "abierta"}.get
        r = siguiente(REPO, [pr(cuerpo="Closes guillem-olalla/AI-Brain#59" + relevo)], REQ, estado)
        self.assertEqual((r["accion"], r["motivo"]), ("rechazar", "ninguna de sus issues de AI-Brain está abierta (#59)"))
        r = siguiente(REPO, [pr(cuerpo="Algo" + relevo)], REQ, estado)
        self.assertEqual((r["accion"], r["motivo"]), ("rechazar", "no cita una issue de AI-Brain"))

    def test_rechazos(self):
        casos = {"es un borrador": pr(draft=True), "va a otra, no a main": pr(base="otra"),
                 "tiene conflictos con main": pr(conflicto=True)}
        for motivo, p in casos.items():
            with self.subTest(motivo):
                self.assertEqual(siguiente(REPO, [p], REQ, ABIERTA)["motivo"], motivo)

    def test_issue_cerrada_o_sin_cita_con_estado(self):
        cerradas = {59: "cerrada"}
        self.assertEqual(siguiente(REPO, [pr()], REQ, estado=lambda n: cerradas.get(n, "abierta"))["motivo"],
                         "ninguna de sus issues de AI-Brain está abierta (#59)")
        self.assertEqual(siguiente(REPO, [pr(cuerpo="arreglo")], REQ, estado=lambda n: "abierta")["motivo"],
                         "no cita una issue de AI-Brain")
        self.assertEqual(siguiente(REPO, [pr()], REQ, estado=lambda n: "abierta")["accion"], "fusion_automatica")

    def test_sin_estado_de_las_issues_no_fusiona(self):
        # AI-Brain#55, decisión del 2026-12-14: la issue abierta la comprueba siempre el fusionador.
        with self.assertRaises(ValueError):
            siguiente(REPO, [pr()], REQ, None)
        self.assertEqual(siguiente(REPO, [pr(cuerpo="arreglo")], REQ, ABIERTA)["motivo"], "no cita una issue de AI-Brain")

    def test_sin_checks_obligatorios_no_fusiona(self):
        with self.assertRaises(ValueError):
            siguiente(REPO, [pr()], [], ABIERTA)


class RiesgoYOk(unittest.TestCase):
    def test_alto_sin_ok_no_se_toca_ni_bloquea_la_cola(self):
        r = siguiente(REPO, [pr(1, riesgo="alto"), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["en_espera"]), ("fusion_automatica", 2, [1]))
        r = siguiente(REPO, [pr(1, riesgo="alto")], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["en_espera"]), ("nada", None, [1]))

    def test_alto_con_ok_sigue_el_camino_normal(self):
        self.assertEqual(siguiente(REPO, [pr(riesgo="alto", ok=True)], REQ, ABIERTA)["accion"], "fusion_automatica")
        self.assertEqual(siguiente(REPO, [pr(riesgo="alto", ok=True, al_dia=False)], REQ, ABIERTA)["accion"], "actualizar")

    def test_sin_riesgo_cuenta_como_alto(self):
        p = pr()
        del p["riesgo"]
        self.assertEqual(siguiente(REPO, [p], REQ, ABIERTA)["en_espera"], [1])

    def test_un_alto_roto_se_rechaza_aunque_espere_el_ok(self):
        roto = pr(riesgo="alto", conflicto=True)
        self.assertEqual(siguiente(REPO, [roto], REQ, ABIERTA)["accion"], "rechazar")

    def test_riesgo_de_issues_y_rutas(self):
        self.assertEqual(riesgo_de(["bajo"], ["README.md", "src/a.py"]), "bajo")
        self.assertEqual(riesgo_de(["bajo", "medio"], []), "medio")
        self.assertEqual(riesgo_de(["medio", "alto"], []), "alto")
        self.assertEqual(riesgo_de([], ["README.md"]), "alto")
        self.assertEqual(riesgo_de(["bajo", None], []), "alto")
        for ruta in (".github/workflows/x.yml", "AGENTS.md", "sub/CLAUDE.md", "skills/a/SKILL.md", ".agents/skills/b.md",
                     "git-hooks/pre-push", "hooks/hooks.json", "empresa/atlas/harness.yaml", "empresa/proteccion/x.json",
                     "CODEOWNERS", "sub/hooks/x.py"):
            with self.subTest(ruta):
                self.assertEqual(riesgo_de(["bajo"], ["README.md", ruta]), "alto")
        for ruta in ("docs/AGENTS.md.bak", "src/skills_utils.py", "empresa/atlas/otro.yaml", "mis-hooks.py"):
            with self.subTest(ruta):
                self.assertEqual(riesgo_de(["bajo"], [ruta]), "bajo")

    def test_riesgo_del_cuerpo_de_la_issue(self):
        self.assertEqual(riesgo_del_cuerpo("x\n\n- **Fase:** F1\n- **Riesgo:** medio\n"), "medio")
        self.assertEqual(riesgo_del_cuerpo("- **Riesgo:** alto (agente autónomo)"), "alto")
        self.assertIsNone(riesgo_del_cuerpo("El riesgo es bajo"))
        self.assertIsNone(riesgo_del_cuerpo(None))

    def test_ok_solo_de_guillem_sobre_el_sha_de_cabeza(self):
        cab = "c" * 40
        aprueba = {"user": {"login": "guillem"}, "state": "APPROVED", "commit_id": cab}
        self.assertTrue(ok_de([aprueba], cab, {"guillem"}, autor="maquina"))
        self.assertTrue(ok_de([aprueba], cab, {"guillem"}))
        # La cuenta de máquina, que abre los PR, no vale aunque apruebe.
        self.assertFalse(ok_de([dict(aprueba, user={"login": "maquina"})], cab, {"guillem"}, autor="maquina"))
        aprobador = {"guillem"}
        # Un push posterior lo anula: la aprobación es de otro sha.
        self.assertFalse(ok_de([dict(aprueba, commit_id="a" * 40)], cab, aprobador))
        # Una revisión posterior que no aprueba lo anula; un comentario suelto, no.
        self.assertFalse(ok_de([aprueba, dict(aprueba, state="CHANGES_REQUESTED")], cab, aprobador))
        self.assertFalse(ok_de([aprueba, dict(aprueba, state="DISMISSED")], cab, aprobador))
        self.assertTrue(ok_de([aprueba, dict(aprueba, state="COMMENTED")], cab, aprobador))
        self.assertFalse(ok_de([], cab, aprobador))
        self.assertFalse(ok_de([dict(aprueba, user=None)], cab, aprobador))

    def test_sin_cuenta_de_maquina_no_hay_ok(self):
        # AI-Brain#132: mientras los agentes actúen con la cuenta de Guillem, el PR es suyo y su aprobación la podría
        # dar un agente. No cuenta: el PR de riesgo alto espera a que lo fusione Guillem.
        cab = "c" * 40
        aprueba = {"user": {"login": "guillem"}, "state": "APPROVED", "commit_id": cab}
        self.assertFalse(ok_de([aprueba], cab, {"guillem"}, autor="guillem"))

    def test_el_riesgo_de_una_issue_solo_lo_baja_guillem(self):
        def ev(evento, nivel, quien):
            return {"event": evento, "label": {"name": f"riesgo:{nivel}"}, "actor": {"login": quien}}
        cuerpo = "- **Riesgo:** bajo"
        g = {"guillem"}
        self.assertEqual(riesgo_de_issue(cuerpo, [], g), "bajo")
        self.assertEqual(riesgo_de_issue("", [ev("labeled", "medio", "maquina")], g), "medio")
        # Un agente sube el riesgo: cuenta.
        self.assertEqual(riesgo_de_issue(cuerpo, [ev("labeled", "bajo", "guillem"), ev("labeled", "alto", "maquina")], g), "alto")
        # Un agente quita «alto» y pone «bajo»: sigue alto.
        quitada = [ev("labeled", "alto", "guillem"), ev("unlabeled", "alto", "maquina"), ev("labeled", "bajo", "maquina")]
        self.assertEqual(riesgo_de_issue("", quitada, g), "alto")
        # Guillem lo baja: cuenta.
        bajada = [ev("labeled", "alto", "maquina"), ev("unlabeled", "alto", "guillem"), ev("labeled", "bajo", "guillem")]
        self.assertEqual(riesgo_de_issue("", bajada, g), "bajo")
        # Editar el cuerpo no deshace una etiqueta, y el cuerpo también cuenta.
        self.assertEqual(riesgo_de_issue("- **Riesgo:** bajo", [ev("labeled", "alto", "guillem")], g), "alto")
        self.assertEqual(riesgo_de_issue("- **Riesgo:** alto", bajada, g), "alto")
        # Otras etiquetas y niveles que no existen no cuentan; sin nada, None (riesgo_de lo trata como alto).
        otras = [{"event": "labeled", "label": {"name": "fase:F1"}, "actor": {"login": "maquina"}},
                 ev("labeled", "altísimo", "maquina"), {"event": "assigned", "actor": {"login": "maquina"}}]
        self.assertIsNone(riesgo_de_issue("", otras, g))
        self.assertEqual(riesgo_de([riesgo_de_issue("", otras, g)], []), "alto")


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
        self.assertEqual((p["auto_merge"], p["riesgo"], p["ok"]), (False, "alto", False))
        p = pr_de_api(dict(self.PR, auto_merge={"merge_method": "merge"}), {"behind_by": 0}, [], riesgo="bajo", ok=True)
        self.assertEqual((p["auto_merge"], p["riesgo"], p["ok"]), (True, "bajo", True))

    def test_detras_de_main_o_con_conflicto(self):
        p = pr_de_api(dict(self.PR, mergeable=False), {"behind_by": 3}, [])
        self.assertEqual((p["al_dia"], p["conflicto"]), (False, True))
        # mergeable null (GitHub aún lo calcula) no es conflicto; sin behind_by, no está al día.
        p = pr_de_api(dict(self.PR, mergeable=None), {}, [])
        self.assertEqual((p["al_dia"], p["conflicto"]), (False, False))


if __name__ == "__main__":
    unittest.main()
