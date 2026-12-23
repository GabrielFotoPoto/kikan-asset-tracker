# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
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

"""Ecrit des PDF d'echantillon fictifs (DEMO-*) dans un dossier, pour le controle PDF/UA-1 par veraPDF (CI et verification manuelle).

Usage (depuis backend/) : python ../scripts/pdf_ua_echantillons.py DOSSIER
Controle : docker run --rm -v "$PWD/DOSSIER:/data" verapdf/cli --flavour ua1 /data/remise.pdf (voir docs/ACCESSIBILITE.md)."""
import hashlib
import os
import secrets
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

_DOSSIERS_TEMPORAIRES: list[str] = []
if "KIKAN_CERT_DIR" not in os.environ:
    _DOSSIERS_TEMPORAIRES.append(tempfile.mkdtemp(prefix="kikan-pdf-ua-"))                 # certificat de scellement jetable
    os.environ["KIKAN_CERT_DIR"] = _DOSSIERS_TEMPORAIRES[-1]
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))                        # requis a l'import des routeurs, jetable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

if "KIKAN_SIGN_KEY_PATH" not in os.environ and "KIKAN_SIGN_KEY_PASSPHRASE_FILE" not in os.environ:
    from app import cle_scellement
    dossier_secrets = Path(tempfile.mkdtemp(prefix="kikan-pdf-ua-secrets-"))
    _DOSSIERS_TEMPORAIRES.append(str(dossier_secrets))
    cle_scellement.generer_cle(dossier_secrets / "kikan-sign-key.pem", dossier_secrets / "kikan-sign-key-passphrase")
    os.environ["KIKAN_SIGN_KEY_PATH"] = str(dossier_secrets / "kikan-sign-key.pem")
    os.environ["KIKAN_SIGN_KEY_PASSPHRASE_FILE"] = str(dossier_secrets / "kikan-sign-key-passphrase")

from app import charte, revue_acces, signing  # noqa: E402
from app.pdfgen import build_receipt  # noqa: E402
from app.pdf_template import load_template  # noqa: E402
from app.routers import previsions, reports, stats  # noqa: E402

UTILISATEUR = {"nom": "DEMO-NOM", "prenom": "DEMO-PRENOM", "matricule": "DEMO-001"}
MATERIEL = [{"type": "Portable", "marque": "DEMO", "modele": f"M{i}", "numero_serie": f"DEMO-SN-{i}",
             "identifiant_interne": f"DEMO-INT-{i}"} for i in range(40)]
ACCES = [{"application": "DEMO-APP", "niveau": "lecture"}]
JOUR = "2026-12-01"


class _SessionSansReglage:
    """Session factice : aucun reglage en base, donc modele de PDF vide (pas de logo ni d'organisation)."""

    def get(self, *_args):
        return None


def _detentions() -> bytes:
    lignes = [{**{cle: f"DEMO-{cle}-{i}" for cle, _ in reports.COLUMNS}, "matricule": f"DEMO-{i:03d}",
               "date_remise": JOUR} for i in range(60)]
    return reports._pdf(lignes, JOUR)


def _previsions() -> bytes:
    def groupe(cle: str, valeur: str) -> dict:
        return {cle: valeur, "nombre": 2, "montant": 1500.0, "sans_estimation": 1}

    items = [{"echeance": "2027-01-15", "entite": "DEMO-ENTITE", "type": "Portable", "marque": "DEMO", "modele": f"M{i}",
              "identifiant_interne": f"DEMO-INT-{i}", "cout": None if i % 5 == 0 else 900.0} for i in range(40)]
    p = {"filtres": {"entite": "DEMO-ENTITE"}, "periode": {"du": "2027-01-01", "au": "2027-12-31"},
         "total": {"nombre": 40, "montant": 31500.0, "sans_estimation": 8},
         "par_mois": [groupe("mois", "2027-01")], "par_annee": [groupe("annee", "2027")],
         "par_type": [groupe("type", "Portable")], "par_entite": [groupe("entite", "DEMO-ENTITE")],
         "en_retard": {"nombre": 1, "montant": 900.0}, "items": items}
    return previsions._pdf(p, JOUR)


def _statistiques() -> bytes:
    s = {"filtres": {"entite": "DEMO-ENTITE", "du": "2026-01-01", "au": "2026-12-31"},
         "actifs_total": 120, "taux_equipement": {"salaries_actifs": 80, "equipes": 72, "pourcentage": 90.0},
         "age_moyen_annees": 2.5, "besoins_a_traiter": 3,
         "mouvements": {"remis": 30, "restitues": 10, "achetes": 20,
                        "par_mois": [{"mois": "2026-11", "remis": 5, "restitues": 2, "achetes": 4}]},
         "actifs_par_statut": {"affecte": 100, "stock": 20},
         "top_modeles": [{"type": "Portable", "marque": "DEMO", "modele": "M1", "count": 12}],
         "par_entite": [{"entite": "DEMO-ENTITE", "count": 120}],
         "par_service": [{"service": "DEMO-SERVICE", "count": 60}],
         "renouvellements": {"du": "2027-01-01", "au": "2027-12-31", "count": 40,
                             "items": [{"identifiant_interne": f"DEMO-INT-{i}", "type": "Portable", "marque": "DEMO",
                                        "modele": f"M{i}", "echeance": "2027-03-01"} for i in range(40)]}}
    return stats._pdf(s, JOUR)


def _revue_acces() -> bytes:
    lignes = [{"matricule": f"DEMO-{i:03d}", "user_id": i, "application": "DEMO-APP", "entite_id": 1,
               "anomalie": "DEMO anomalie" if i % 4 == 0 else None, "decision": "a_retirer" if i % 3 == 0 else "maintenu",
               "decide_par": "demo.informatique", "decide_le": datetime(2026, 12, 2), "commentaire": "DEMO commentaire"} for i in range(40)]
    contenu = {"modele": load_template(_SessionSansReglage()), "numero": 1, "titre": "Revue DEMO", "perimetre": [1],
               "cree_le": datetime(2026, 12, 1), "cree_par": "demo.informatique@exemple.test", "entites": {1: "DEMO-ENTITE"}, "lignes": lignes}
    return revue_acces._rapport_pdf(contenu, datetime(2026, 12, 3))


def main(dossier: Path) -> None:
    try:
        dossier.mkdir(parents=True, exist_ok=True)
        commun = dict(user=UTILISATEUR, entite_nom="DEMO-ENTITE", assets=MATERIEL, temoin="demo.informatique")
        cas = {
            "remise": dict(kind="remise", acces=ACCES, policy_text="DEMO charte\nSecond paragraphe de la charte DEMO."),
            "echange": dict(kind="echange", acces=ACCES, restitues=MATERIEL[:2], title="Accus\u00e9 d'\u00e9change de mat\u00e9riel"),
            "restitution": dict(kind="restitution", title="Accus\u00e9 de restitution de mat\u00e9riel"),
        }
        for nom, extra in cas.items():
            (dossier / f"{nom}.pdf").write_bytes(build_receipt(**commun, **extra))
        texte = "# Charte DEMO" + chr(10) * 2 + (chr(10) * 2).join(f"Article {i} DEMO." for i in range(60))
        pdf_charte, nb_pages = charte.markdown_to_pdf(texte.encode(), "Charte DEMO")
        info = {"titre": "Charte DEMO", "version": "v1", "sha256": hashlib.sha256(pdf_charte).hexdigest(), "nb_pages": nb_pages}
        avec_annexe = build_receipt(**commun, kind="remise", acces=ACCES, charte_info=info, charte_pdf=pdf_charte)
        (dossier / "remise_annexe.pdf").write_bytes(avec_annexe)
        (dossier / "remise_annexe_scellee.pdf").write_bytes(signing.seal_pdf(avec_annexe, reason="Remise de materiel DEMO"))
        rapports = {"rapport_detentions": _detentions, "rapport_previsions": _previsions,
                    "rapport_statistiques": _statistiques, "rapport_revue_acces": _revue_acces}
        for nom, produire in rapports.items():
            (dossier / f"{nom}.pdf").write_bytes(produire())
    finally:
        for chemin in _DOSSIERS_TEMPORAIRES:
            shutil.rmtree(chemin, ignore_errors=True)
        _DOSSIERS_TEMPORAIRES.clear()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
