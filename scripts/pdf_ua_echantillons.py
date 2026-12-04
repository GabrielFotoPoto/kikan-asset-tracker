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
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("KIKAN_CERT_DIR", tempfile.mkdtemp(prefix="kikan-pdf-ua-"))          # certificat de scellement jetable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import charte, signing  # noqa: E402
from app.pdfgen import build_receipt  # noqa: E402

UTILISATEUR = {"nom": "DEMO-NOM", "prenom": "DEMO-PRENOM", "matricule": "DEMO-001"}
MATERIEL = [{"type": "Portable", "marque": "DEMO", "modele": f"M{i}", "numero_serie": f"DEMO-SN-{i}",
             "identifiant_interne": f"DEMO-INT-{i}"} for i in range(40)]
ACCES = [{"application": "DEMO-APP", "niveau": "lecture"}]


def main(dossier: Path) -> None:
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


if __name__ == "__main__":
    main(Path(sys.argv[1]))
