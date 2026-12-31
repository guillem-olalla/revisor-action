"""Gate test de fusionador.py (AI-Brain#59): determinista, sin red, menos de 1 s.

    python3 test_fusionador.py
"""
import unittest

from fusionador import ok_de, pr_de_api, riesgo_de, riesgo_de_issue, riesgo_del_cuerpo, siguiente

REPO = "dueno/privado"
REQ = ["tests", "pr-con-issue / validar"]
VERDES = {"tests": "success", "pr-con-issue / validar": "success"}
ABIERTA = lambda n: "abierta"  # noqa: E731


def pr(n=1, checks=None, cuerpo="Closes guillem-olalla/AI-Brain#59", draft=False, base="main", conflicto=False,
       sha=None, riesgo="bajo", ok=False, auto_merge=True):
    return {"number": n, "title": "t", "body": cuerpo, "draft": draft, "base": base, "head_sha": sha or f"{n:040x}",
            "conflicto": conflicto, "checks": dict(VERDES) if checks is None else checks,
            "riesgo": riesgo, "ok": ok, "auto_merge": auto_merge}


class Siguiente(unittest.TestCase):
    def test_el_listo_se_prueba_con_su_sha(self):
        r = siguiente(REPO, [pr()], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["sha"], r["en_espera"]), ("probar", 1, f"{1:040x}", {}))

    def test_la_cola_es_la_fusion_automatica(self):
        r = siguiente(REPO, [pr(1, auto_merge=False), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["en_espera"]), ("probar", 2, {}))
        r = siguiente(REPO, [pr(1, auto_merge=False)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["sha"], r["motivo"]),
                         ("nada", None, None, "ningún PR con la fusión automática activa"))
        self.assertEqual(siguiente(REPO, [], REQ, ABIERTA)["accion"], "nada")

    def test_dos_verdes_a_la_vez_van_de_uno_en_uno(self):
        # Hecho cuando de la #59. El segundo se prueba con el mismo sha, sin tocar su rama, cuando el primero ya entró.
        self.assertEqual(siguiente(REPO, [pr(2), pr(1)], REQ, ABIERTA)["pr"], 1)
        r = siguiente(REPO, [pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["sha"]), ("probar", 2, f"{2:040x}"))

    def test_el_que_se_rompio_con_main_no_se_repite_ni_bloquea(self):
        # `en serie` en rojo es de ese sha: si se volviera a probar, la cola no avanzaría nunca.
        roto = pr(1, checks=dict(VERDES, **{"en serie": "failure"}))
        r = siguiente(REPO, [roto, pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], list(r["en_espera"])), ("probar", 2, [1]))
        self.assertIn("en rojo", r["en_espera"][1])
        # Tampoco se rechaza otra vez si el motivo fue el conflicto: comentaría lo mismo en cada pasada.
        r = siguiente(REPO, [dict(roto, conflicto=True), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"]), ("probar", 2))
        # Un push nuevo trae otro sha, sin `en serie`: vuelve a la cola y a su sitio.
        self.assertEqual(siguiente(REPO, [pr(1, sha="f" * 40), pr(2)], REQ, ABIERTA)["sha"], "f" * 40)

    def test_en_serie_no_se_espera_a_si_mismo(self):
        # Cuando el ruleset lo exija, estará en los obligatorios. Pendiente o en verde sin fusionar: se prueba otra vez.
        for estado in (None, "pendiente", "success"):
            with self.subTest(estado):
                checks = dict(VERDES, **({"en serie": estado} if estado else {}))
                self.assertEqual(siguiente(REPO, [pr(checks=checks)], REQ + ["en serie"], ABIERTA)["accion"], "probar")

    def test_checks_sin_terminar_o_en_rojo_esperan_sin_bloquear(self):
        r = siguiente(REPO, [pr(1, checks={"tests": "pendiente"}), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["en_espera"]),
                         ("probar", 2, {1: "checks sin terminar: pr-con-issue / validar, tests"}))
        r = siguiente(REPO, [pr(1, checks=dict(VERDES, tests="failure")), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["en_espera"]), ("probar", 2, {1: "fallan checks obligatorios: tests"}))

    def test_checks_que_no_son_obligatorios_no_cuentan(self):
        self.assertEqual(siguiente(REPO, [pr(checks=dict(VERDES, revisor="failure"))], REQ, ABIERTA)["accion"], "probar")

    def test_neutral_y_skipped_cuentan_como_verde(self):
        p = pr(checks={"tests": "neutral", "pr-con-issue / validar": "skipped"})
        self.assertEqual(siguiente(REPO, [p], REQ, ABIERTA)["accion"], "probar")

    def test_cancelado_o_timeout_es_fallo(self):
        for c in ("cancelled", "timed_out", "action_required", "failure", "error"):
            with self.subTest(c):
                r = siguiente(REPO, [pr(checks=dict(VERDES, tests=c))], REQ, ABIERTA)
                self.assertEqual((r["accion"], r["en_espera"]), ("nada", {1: "fallan checks obligatorios: tests"}))

    def test_lo_citado_en_el_relevo_no_es_la_issue_del_pr(self):
        # AI-Brain#173: el relevo cita otras tareas. Una abierta ahí no salva a un PR cuya issue está cerrada, y un PR
        # que solo cita issues en su relevo no cita ninguna.
        relevo = "\n\n## Relevo\n\n- **Siguiente paso:** guillem-olalla/AI-Brain#21\n"
        estado = {59: "cerrada", 21: "abierta"}.get
        r = siguiente(REPO, [pr(cuerpo="Closes guillem-olalla/AI-Brain#59" + relevo)], REQ, estado)
        self.assertEqual((r["accion"], r["motivo"]), ("rechazar", "ninguna de sus issues de AI-Brain está abierta (#59)"))
        r = siguiente(REPO, [pr(cuerpo="Algo" + relevo)], REQ, estado)
        self.assertEqual((r["accion"], r["motivo"]), ("rechazar", "no cita una issue de AI-Brain"))

    def test_conflicto_se_rechaza_con_su_sha_aunque_falten_checks(self):
        # Con conflicto, GitHub no lanza los checks del PR: esperarlos sería esperar para siempre.
        for checks in (None, {}):
            with self.subTest(checks):
                r = siguiente(REPO, [pr(conflicto=True, checks=checks)], REQ, ABIERTA)
                self.assertEqual((r["accion"], r["pr"], r["sha"], r["motivo"]),
                                 ("rechazar", 1, f"{1:040x}", "tiene conflictos con main"))

    def test_borrador_y_otra_rama_no_se_miran(self):
        for motivo, p in {"es un borrador": pr(draft=True), "va a otra, no a main": pr(base="otra")}.items():
            with self.subTest(motivo):
                r = siguiente(REPO, [dict(p, conflicto=True), pr(2)], REQ, ABIERTA)
                self.assertEqual((r["accion"], r["pr"], r["en_espera"]), ("probar", 2, {1: motivo}))

    def test_issue_cerrada_o_sin_cita_con_estado(self):
        cerradas = {59: "cerrada"}
        self.assertEqual(siguiente(REPO, [pr()], REQ, estado=lambda n: cerradas.get(n, "abierta"))["motivo"],
                         "ninguna de sus issues de AI-Brain está abierta (#59)")
        self.assertEqual(siguiente(REPO, [pr(cuerpo="arreglo")], REQ, estado=lambda n: "abierta")["motivo"],
                         "no cita una issue de AI-Brain")
        self.assertEqual(siguiente(REPO, [pr()], REQ, estado=lambda n: "abierta")["accion"], "probar")

    def test_sin_estado_de_las_issues_no_fusiona(self):
        # AI-Brain#55, decisión del 2026-12-14: la issue abierta la comprueba siempre el fusionador.
        with self.assertRaises(ValueError):
            siguiente(REPO, [pr()], REQ, None)

    def test_sin_checks_obligatorios_no_fusiona(self):
        for requeridos in ([], ["en serie"]):
            with self.subTest(requeridos), self.assertRaises(ValueError):
                siguiente(REPO, [pr()], requeridos, ABIERTA)

    def test_nunca_actualiza_ramas_ni_activa_la_fusion(self):
        # Decisión 1B (#59): actualizar la rama anularía el «Approve», y la fusión automática la activa la sesión.
        casos = [pr(), pr(conflicto=True), pr(checks={}), pr(auto_merge=False), pr(riesgo="alto"), pr(cuerpo="x")]
        acciones = {siguiente(REPO, [p], REQ, ABIERTA)["accion"] for p in casos}
        self.assertEqual(acciones, {"probar", "rechazar", "nada"})


class RiesgoYOk(unittest.TestCase):
    def test_alto_sin_ok_no_se_toca_ni_bloquea_la_cola(self):
        r = siguiente(REPO, [pr(1, riesgo="alto"), pr(2)], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], r["en_espera"]), ("probar", 2, {1: "riesgo alto sin el OK"}))
        r = siguiente(REPO, [pr(1, riesgo="alto")], REQ, ABIERTA)
        self.assertEqual((r["accion"], r["pr"], list(r["en_espera"])), ("nada", None, [1]))

    def test_alto_con_ok_sigue_el_camino_normal(self):
        self.assertEqual(siguiente(REPO, [pr(riesgo="alto", ok=True)], REQ, ABIERTA)["accion"], "probar")

    def test_sin_riesgo_cuenta_como_alto(self):
        p = pr()
        del p["riesgo"]
        self.assertEqual(list(siguiente(REPO, [p], REQ, ABIERTA)["en_espera"]), [1])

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
          "base": {"ref": "main"}, "head": {"sha": "c" * 40}}

    def test_traduce_pr_y_checks(self):
        runs = [{"name": "tests", "status": "completed", "conclusion": "success"},
                {"name": "lento", "status": "in_progress", "conclusion": None}]
        estados = [{"context": "pr-con-issue / validar", "state": "pending"}, {"context": "tests", "state": "failure"},
                   {"context": "en serie", "state": "failure"}]
        p = pr_de_api(self.PR, runs, estados)
        self.assertEqual(p["checks"], {"tests": "success", "lento": "pendiente", "pr-con-issue / validar": "pendiente",
                                       "en serie": "failure"})
        self.assertEqual((p["conflicto"], p["head_sha"], p["base"]), (False, "c" * 40, "main"))
        self.assertEqual((p["auto_merge"], p["riesgo"], p["ok"]), (False, "alto", False))
        p = pr_de_api(dict(self.PR, auto_merge={"merge_method": "merge"}), [], riesgo="bajo", ok=True)
        self.assertEqual((p["auto_merge"], p["riesgo"], p["ok"]), (True, "bajo", True))

    def test_de_un_check_repetido_cuenta_la_ultima_vez(self):
        # Editar el PR relanza pr-con-issue sobre el mismo sha y cancela la pasada anterior.
        viejo = {"id": 1, "name": "tests", "status": "completed", "conclusion": "cancelled"}
        nuevo = {"id": 2, "name": "tests", "status": "completed", "conclusion": "success"}
        for runs in ([viejo, nuevo], [nuevo, viejo]):
            with self.subTest([r["id"] for r in runs]):
                self.assertEqual(pr_de_api(self.PR, runs)["checks"], {"tests": "success"})

    def test_conflicto_solo_si_github_lo_dice(self):
        self.assertTrue(pr_de_api(dict(self.PR, mergeable=False), [])["conflicto"])
        # mergeable null (GitHub aún lo calcula) no es conflicto: si lo hay, lo encuentra la prueba con main.
        self.assertFalse(pr_de_api(dict(self.PR, mergeable=None), [])["conflicto"])


if __name__ == "__main__":
    unittest.main()
