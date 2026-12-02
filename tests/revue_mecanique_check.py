# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Tests unitaires de scripts/revue_mecanique.py (stdlib seule, ASCII strict).

Couvre les cas vrais positifs et faux positifs pour chaque controle (a) a (i),
ainsi que la sortie Markdown et les codes de retour de la ligne de commande.

  python3 tests/revue_mecanique_check.py
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "revue_mecanique.py"

spec = importlib.util.spec_from_file_location("revue_mecanique", SCRIPT)
assert spec is not None and spec.loader is not None
rm = importlib.util.module_from_spec(spec)
import sys
sys.modules["revue_mecanique"] = rm
spec.loader.exec_module(rm)


def _diff_fichier(chemin: str, ajouts: list[str], suppressions: list[str] | None = None, nouveau: bool = False) -> str:
    """Fabrique un diff unifie minimal pour tester les controles de maniere isolee."""
    suppr = suppressions or []
    entete = [f"diff --git a/{chemin} b/{chemin}"]
    if nouveau:
        entete.append("new file mode 100644")
        entete.append("--- /dev/null")
    else:
        entete.append(f"--- a/{chemin}")
    entete.append(f"+++ b/{chemin}")
    entete.append(f"@@ -1,{len(suppr)} +1,{len(ajouts)} @@")
    lignes = [f"-{s}" for s in suppr] + [f"+{a}" for a in ajouts]
    return "\n".join(entete + lignes) + "\n"


class TestControleTiretsLongs(unittest.TestCase):
    """Controle (a) : tirets cadratins (U+2014) et demi-cadratins (U+2013)."""

    def test_vrai_positif_cadratin_et_demi_cadratin(self) -> None:
        em = chr(0x2014)
        en = chr(0x2013)
        diff = _diff_fichier("docs/NOTE.md", [f"Texte {em} bloque", f"Plage 1{en}2"])
        rap = rm.analyser_pr(diff)
        self.assertEqual(len(rap.blocages), 2)
        self.assertTrue(all(c.controle == "(a) tirets-longs" for c in rap.blocages))

    def test_faux_positif_evite_suppression_trait_union_et_exclusions(self) -> None:
        em = chr(0x2014)
        diff = (
            _diff_fichier("docs/NOTE.md", ["Texte - propre"], suppressions=[f"Ancien {em} texte"])
            + _diff_fichier("LICENSE", [f"Texte {em} licence"])
            + _diff_fichier("frontend/package-lock.json", [f'"note": "a {em} b"'])
        )
        rap = rm.analyser_pr(diff)
        self.assertEqual(rap.blocages, [])


class TestControleSecrets(unittest.TestCase):
    """Controle (b) : motifs de secrets evidents ajoutes."""

    def test_vrais_positifs_cles_jetons_auth_et_mot_de_passe(self) -> None:
        # Construits par concatenation pour ne jamais contenir de secret literal dans ce fichier.
        pem = "-----BEGIN " + "RSA PRIVATE KEY-----"
        gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        aws = "AKIA" + "0123456789ABCDEF"
        kik = "kik_" + "aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2yZ3"
        bearer = "Bearer " + "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig"
        diff = _diff_fichier(
            "backend/app/demo_bad.py",
            [
                f'CLE = "{pem}"',
                f'GH = "{gh}"',
                f'AWS = "{aws}"',
                f'KIK = "{kik}"',
                f'HEADERS = {{"Authorization": "{bearer}"}}',
                'smtp_password = "Pr0d!S3cr3t987654"',
            ],
        )
        rap = rm.analyser_pr(diff)
        bloc_secrets = [c for c in rap.blocages if c.controle == "(b) secrets"]
        self.assertEqual(len(bloc_secrets), 6)

    def test_faux_positifs_evites_placeholders_tests_et_env_example(self) -> None:
        diff = (
            _diff_fichier(
                "backend/app/config.py",
                [
                    'smtp_password = os.getenv("KIKAN_SMTP_PASSWORD", "")',
                    '# password = "ne_pas_bloquer_un_commentaire_long"',
                    'client_secret = "change-me-in-production"',
                    'HEADERS = {"Authorization": "Bearer ${TOKEN}"}',
                    'HEADERS2 = {"Authorization": "Bearer exemple-jeton-fictif-doc"}',
                ],
            )
            + _diff_fichier("tests/demo_check.py", ['password = "MotDePasseFictif12345!"'])
            + _diff_fichier(".env.example", ['KIKAN_SMTP_PASSWORD="change-me-long-value"'])
            + _diff_fichier("CHANGELOG.md", ["- Ajout de test"])
        )
        rap = rm.analyser_pr(diff, vars_connues={"KIKAN_SMTP_PASSWORD"})
        self.assertEqual([c for c in rap.blocages if c.controle == "(b) secrets"], [])


class TestSecretsNonAffiches(unittest.TestCase):
    """La sortie (journaux publics de CI) ne reprend jamais la valeur d'un secret detecte."""

    def test_valeur_du_secret_absente_du_markdown(self) -> None:
        gh = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
        mdp = "Pr0d!S3cr3t987654"
        diff = _diff_fichier("backend/app/demo_bad.py", [f'GH = "{gh}"', f'smtp_password = "{mdp}"'])
        rap = rm.analyser_pr(diff)
        self.assertEqual(len(rap.blocages), 2)
        md = rm.formater_markdown(rap)
        self.assertNotIn(gh, md)
        self.assertNotIn(mdp, md)
        self.assertIn("backend/app/demo_bad.py:1", md)


class TestAnalyseDuDiff(unittest.TestCase):
    """Un contenu ajoute qui ressemble a un en-tete de diff ne doit pas changer de fichier."""

    def test_ligne_ajoutee_commencant_par_deux_plus_reste_du_contenu(self) -> None:
        em = chr(0x2014)
        diff = _diff_fichier("docs/NOTE.md", ["++ b/ailleurs.md", f"Tiret {em} apres"])
        fichiers = rm.analyser_diff_unifie(diff)
        self.assertEqual([f.chemin for f in fichiers], ["docs/NOTE.md"])
        self.assertEqual(len(fichiers[0].ajouts), 2)
        self.assertEqual(len(rm.analyser_pr(diff).blocages), 1)


class TestControleVariablesKikan(unittest.TestCase):
    """Controle (c) : nouvelles variables KIKAN_* absentes de .env.example et de la doc."""

    def test_vrai_positif_variable_non_documentee(self) -> None:
        diff = _diff_fichier(
            "backend/app/config.py",
            ['VAL = os.getenv("KIKAN_NOUVEAU_SEUIL_INCONNU", "10")'],
        )
        rap = rm.analyser_pr(diff, vars_connues={"KIKAN_SECRET_KEY"})
        constats = [c for c in rap.a_relire if c.controle == "(c) variables-env"]
        self.assertEqual(len(constats), 1)
        self.assertIn("KIKAN_NOUVEAU_SEUIL_INCONNU", constats[0].message)

    def test_faux_positif_evite_documentee_ou_ajoutee_dans_env_example(self) -> None:
        diff = (
            _diff_fichier(
                "backend/app/config.py",
                [
                    'A = os.getenv("KIKAN_SECRET_KEY")',
                    'B = os.environ.get("KIKAN_NOUVELLE_OPTION", "false")',
                    'C = os.getenv("KIKAN_TEST_TMP_FLAG", "1")',
                ],
            )
            + _diff_fichier(".env.example", ["# KIKAN_NOUVELLE_OPTION=false"])
        )
        rap = rm.analyser_pr(diff, vars_connues={"KIKAN_SECRET_KEY"})
        self.assertEqual([c for c in rap.a_relire if c.controle == "(c) variables-env"], [])


class TestControleRoutesFastAPI(unittest.TestCase):
    """Controle (d) : nouvelles routes FastAPI sans garde ou sans test."""

    def test_vrai_positif_route_sans_garde_et_sans_test(self) -> None:
        diff = _diff_fichier(
            "backend/app/routers/nouveau.py",
            [
                '@router.get("/secret-items")',
                "def lister_items(session: Session = Depends(get_session)):",
                "    return []",
            ],
            nouveau=True,
        )
        rap = rm.analyser_pr(diff)
        constats = [c for c in rap.a_relire if c.controle == "(d) routes-fastapi"]
        self.assertEqual(len(constats), 2)
        self.assertTrue(any("sans garde" in c.message for c in constats))
        self.assertTrue(any("sans fichier de test" in c.message for c in constats))

    def test_faux_positif_evite_route_protegee_avec_test_et_routeur_protege(self) -> None:
        diff_route = (
            _diff_fichier(
                "backend/app/routers/nouveau.py",
                [
                    '@router.post("/items")',
                    "def creer_item(",
                    '    account: Account = Depends(require_roles("informatique")),',
                    "    session: Session = Depends(get_session),",
                    "):",
                    "    return {}",
                ],
                nouveau=True,
            )
            + _diff_fichier("tests/security_check.py", ['# test 401/403 pour /items'])
        )
        rap1 = rm.analyser_pr(diff_route)
        self.assertEqual([c for c in rap1.a_relire if c.controle == "(d) routes-fastapi"], [])

        # Routeur deja protege globalement (ex. backend/app/routers/audit_log.py sur disque).
        diff_routeur_global = (
            _diff_fichier(
                "backend/app/routers/audit_log.py",
                ['@router.get("/resume")', "def resume(session: Session = Depends(get_session)):", "    return {}"],
            )
            + _diff_fichier("tests/security_check.py", ['# test /audit/resume'])
        )
        rap2 = rm.analyser_pr(diff_routeur_global, racine=ROOT)
        self.assertEqual([c for c in rap2.a_relire if c.controle == "(d) routes-fastapi"], [])


class TestControleVerrous(unittest.TestCase):
    """Controle (e) : with_for_update / pg_advisory hors backend/app/ordre_verrous.py."""

    def test_vrai_positif_verrou_hors_ordre_verrous(self) -> None:
        diff = _diff_fichier(
            "backend/app/routers/users.py",
            [
                "stmt = select(User).where(User.id == uid).with_for_update()",
                "session.exec(text('SELECT pg_advisory_xact_lock(4100831)'))",
            ],
        )
        rap = rm.analyser_pr(diff)
        constats = [c for c in rap.a_relire if c.controle == "(e) ordre-verrous"]
        self.assertEqual(len(constats), 2)

    def test_faux_positif_evite_ordre_verrous_commentaire_et_tests(self) -> None:
        diff = (
            _diff_fichier(
                "backend/app/ordre_verrous.py",
                ["session.exec(select(User).with_for_update()).all()"],
            )
            + _diff_fichier(
                "backend/app/routers/users.py",
                ["# Ne pas utiliser with_for_update ici sans verifier l'ordre"],
            )
            + _diff_fichier(
                "backend/tests/test_ordre.py",
                ["assert 'with_for_update' in sql"],
            )
        )
        rap = rm.analyser_pr(diff)
        self.assertEqual([c for c in rap.a_relire if c.controle == "(e) ordre-verrous"], [])


class TestControleChangelogEtContrat(unittest.TestCase):
    """Controle (f) : CHANGELOG et version du contrat /v1."""

    def test_vrais_positifs_changelog_manquant_et_contrat_sans_version(self) -> None:
        diff1 = _diff_fichier("backend/app/rules.py", ["X = 1"])
        rap1 = rm.analyser_pr(diff1)
        constats1 = [c for c in rap1.a_relire if c.controle == "(f) changelog-contrat"]
        self.assertEqual(len(constats1), 1)
        self.assertIn("CHANGELOG.md", constats1[0].message)

        diff2 = (
            _diff_fichier("docs/api/openapi-v1.json", ['    "/v1/nouveau": {}'])
            + _diff_fichier("CHANGELOG.md", ["- Ajout route v1"])
        )
        rap2 = rm.analyser_pr(diff2)
        constats2 = [c for c in rap2.a_relire if c.controle == "(f) changelog-contrat"]
        self.assertEqual(len(constats2), 1)
        self.assertIn("API_V1_VERSION", constats2[0].message)

    def test_faux_positif_evite_changelog_et_version_mis_a_jour(self) -> None:
        diff = (
            _diff_fichier(
                "backend/app/routers/api_v1.py",
                ['API_V1_VERSION = "1.32.0"', '@router.get("/nouveau")'],
            )
            + _diff_fichier("docs/api/openapi-v1.json", ['  "version": "1.32.0",'])
            + _diff_fichier("CHANGELOG.md", ["- Ajout route v1 (1.32.0)"])
            + _diff_fichier("tests/security_check.py", ["# test"])
        )
        rap = rm.analyser_pr(diff)
        self.assertEqual([c for c in rap.a_relire if c.controle == "(f) changelog-contrat"], [])


class TestControleMigrationsAlembic(unittest.TestCase):
    """Controle (g) : migration Alembic sans downgrade effectif."""

    def test_vrais_positifs_sans_downgrade_ou_pass(self) -> None:
        diff_absent = _diff_fichier(
            "backend/migrations/versions/0041_test.py",
            ["def upgrade() -> None:", '    op.add_column("t", sa.Column("c", sa.String()))'],
            nouveau=True,
        )
        rap1 = rm.analyser_pr(diff_absent)
        self.assertEqual(len([c for c in rap1.a_relire if c.controle == "(g) migration-alembic"]), 1)

        diff_pass = _diff_fichier(
            "backend/migrations/versions/0042_test.py",
            [
                "def upgrade() -> None:",
                '    op.add_column("t", sa.Column("c", sa.String()))',
                "def downgrade() -> None:",
                "    pass",
            ],
            nouveau=True,
        )
        rap2 = rm.analyser_pr(diff_pass)
        self.assertEqual(len([c for c in rap2.a_relire if c.controle == "(g) migration-alembic"]), 1)

    def test_faux_positif_evite_migration_avec_downgrade_reel(self) -> None:
        diff_ok = _diff_fichier(
            "backend/migrations/versions/0041_test.py",
            [
                "def upgrade() -> None:",
                '    op.add_column("t", sa.Column("c", sa.String()))',
                "def downgrade() -> None:",
                '    op.drop_column("t", "c")',
            ],
            nouveau=True,
        )
        rap = rm.analyser_pr(diff_ok)
        self.assertEqual([c for c in rap.a_relire if c.controle == "(g) migration-alembic"], [])


class TestControleEmailsTestsCaptures(unittest.TestCase):
    """Controle (h) : adresses e-mail reelles dans tests/captures."""

    def test_vrai_positif_email_domaine_reel(self) -> None:
        diff = _diff_fichier(
            "tests/demo_check.py",
            [
                'EMAIL = "prenom.nom@entreprise.fr"',
                'SPOOF = "bob@evil-users.noreply.github.com"',
            ],
        )
        rap = rm.analyser_pr(diff)
        constats = [c for c in rap.a_relire if c.controle == "(h) emails-fictifs"]
        self.assertEqual(len(constats), 2)
        self.assertIn("entreprise.fr", constats[0].message)
        self.assertIn("evil-users.noreply.github.com", constats[1].message)
        # Seul le domaine est cite : la sortie va dans des journaux de CI publics.
        self.assertNotIn("prenom.nom", constats[0].message)
        self.assertNotIn("bob@", constats[1].message)

    def test_faux_positif_evite_exemple_test_et_invalid(self) -> None:
        diff = (
            _diff_fichier(
                "tests/demo_check.py",
                [
                    'A = "alice@exemple.test"',
                    'B = "bob@example.invalid"',
                    'C = "sous@equipe.exemple.test"',
                ],
            )
            + _diff_fichier("backend/app/doc.py", ['EMAIL = "contact@organisation.fr"'])
        )
        rap = rm.analyser_pr(diff)
        self.assertEqual([c for c in rap.a_relire if c.controle == "(h) emails-fictifs"], [])


class TestClassementRisqueEtCli(unittest.TestCase):
    """Controle (i) : classement T0/T1/T2 et interface CLI."""

    def test_classement_t0_t1_t2(self) -> None:
        rap_t0 = rm.analyser_pr(
            _diff_fichier("docs/GUIDE-UTILISATEUR.md", ["Maj doc"])
            + _diff_fichier(".github/pull_request_template.md", ["Maj modele"])
        )
        self.assertEqual(rap_t0.niveau_risque, "T0")

        rap_captures = rm.analyser_pr(
            _diff_fichier("tests/e2e/captures/catalogue.js", ["// capture"])
            + _diff_fichier("tests/e2e/README.md", ["Maj"])
        )
        self.assertEqual(rap_captures.niveau_risque, "T0")
        rap_test_securite = rm.analyser_pr(_diff_fichier("tests/security_check.py", ["# test"]))
        self.assertEqual(rap_test_securite.niveau_risque, "T1")

        rap_t1 = rm.analyser_pr(
            _diff_fichier("frontend/src/pages/Assets.jsx", ["// ui"])
            + _diff_fichier("CHANGELOG.md", ["- ui"])
        )
        self.assertEqual(rap_t1.niveau_risque, "T1")

        for chemin_t2 in (
            "backend/app/auth.py",
            "backend/app/ordre_verrous.py",
            "backend/app/routers/rgpd.py",
            "backend/app/purge.py",
            "backend/migrations/versions/0041_x.py",
            "docs/api/openapi-v1.json",
            "SECURITY.md",
        ):
            rap_t2 = rm.analyser_pr(_diff_fichier(chemin_t2, ["# modif"]))
            self.assertEqual(rap_t2.niveau_risque, "T2", f"attendu T2 pour {chemin_t2}")

    def test_cli_codes_retour_et_sortie_markdown(self) -> None:
        em = chr(0x2014)
        with tempfile.TemporaryDirectory() as tmp:
            p_ok = Path(tmp) / "ok.diff"
            p_warn = Path(tmp) / "warn.diff"
            p_block = Path(tmp) / "block.diff"
            p_md = Path(tmp) / "out.md"

            p_ok.write_text(_diff_fichier("docs/NOTE.md", ["Ligne propre - ok"]), encoding="utf-8")
            p_warn.write_text(_diff_fichier("backend/app/rules.py", ["X = 1"]), encoding="utf-8")
            p_block.write_text(_diff_fichier("docs/NOTE.md", [f"Tiret {em} interdit"]), encoding="utf-8")

            self.assertEqual(rm.main(["--diff-fichier", str(p_ok), "--sortie-md", str(p_md)]), 0)
            contenu_md = p_md.read_text(encoding="utf-8")
            self.assertIn("`T0`", contenu_md)
            self.assertIn("0 blocage(s)", contenu_md)

            # Avertissement seul (CHANGELOG manquant) : code de retour 0 (non bloquant).
            self.assertEqual(rm.main(["--diff-fichier", str(p_warn)]), 0)

            # Blocage (tiret long) : code de retour 1.
            self.assertEqual(rm.main(["--diff-fichier", str(p_block)]), 1)

            # Fichier absent : code de retour 2.
            self.assertEqual(rm.main(["--diff-fichier", str(Path(tmp) / "absent.diff")]), 2)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    resultat = runner.run(suite)
    sys.exit(0 if resultat.wasSuccessful() else 1)
