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

"""Tests unitaires : PDF des detentions (meme fichier qu'avec un paragraphe par cellule, moins de decoupage de texte)."""
import io
import os
import secrets
from xml.sax.saxutils import escape

from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import polices_pdf
from app.models import Asset, AssetStatus, Assignment, AssignmentAsset, Entite, User
from app.pdf_balise import DocBalise, TableBalisee, ajouter_structure
from app.routers import reports
from app.scope import GLOBAL


def _reference(entetes, lignes, largeurs, taille=7):
    """Rendu de reference : un Paragraph neuf par cellule."""
    polices_pdf.enregistrer()
    corps = ParagraphStyle("cellule", fontName=polices_pdf.POLICE, fontSize=taille, leading=taille * 1.2, wordWrap="CJK")
    tete = ParagraphStyle("entete", parent=corps, textColor=colors.white)

    def cellule(valeur, style):
        texte = "" if valeur is None else str(valeur)
        if len(texte) > polices_pdf.CELLULE_MAX:
            texte = texte[:polices_pdf.CELLULE_MAX] + "[...]"
        return Paragraph(escape(texte), style)

    data = [[cellule(e, tete) for e in entetes]] + [[cellule(c, corps) for c in ligne] for ligne in lignes]
    return TableBalisee(data, repeatRows=1, colWidths=largeurs, hAlign="LEFT", splitInRow=1)


def _lignes(nombre: int) -> list[dict]:
    """Valeurs repetees et uniques, vides, balises a echapper, valeurs longues sur plusieurs lignes ou tronquees."""
    lignes = []
    for i in range(nombre):
        ligne = {cle: "" for cle, _ in reports.COLUMNS}
        ligne.update(entite=f"ZZ-E{i % 3}", service="IT", matricule=f"ZZ-TEST-{i:04d}", nom=f"Nom{i}", prenom="Demo",
                     statut_salarie="actif", type="PC portable", marque="<b>&Demo", modele="Modele tres long " * (1 + i % 4),
                     numero_serie=f"SN{i:06d}", date_remise=None if i % 7 == 0 else "2026-01-15")
        if i % 41 == 0:
            ligne["identifiant_interne"] = "X" * 900
        lignes.append(ligne)
    return lignes


def test_pdf_identique_au_rendu_de_reference(monkeypatch):
    monkeypatch.setattr(rl_config, "invariant", 1)
    lignes = _lignes(150)
    obtenu = reports._pdf(lignes, "2026-12-22")
    monkeypatch.setattr(reports, "tableau_ajuste", _reference)
    assert obtenu == reports._pdf(lignes, "2026-12-22")


def test_colonnes_de_largeurs_differentes_identiques_au_rendu_de_reference(monkeypatch):
    """La meme valeur dans deux colonnes de largeurs differentes garde son decoupage propre."""
    monkeypatch.setattr(rl_config, "invariant", 1)
    lignes = [["texte repete assez long pour passer a la ligne"] * 3 for _ in range(120)]
    lignes[60:60] = [["Y" * 500] * 3, ["Y" * 500] * 3]          # lignes plus hautes que la page : coupees en deux
    rendus = []
    for fabrique in (polices_pdf.tableau_ajuste, _reference):
        buf = io.BytesIO()
        doc = DocBalise(buf, title="ZZ")
        doc.build([fabrique(["a", "b", "c"], lignes, [14, 90, 200])])
        rendus.append(ajouter_structure(buf.getvalue(), doc.etat.racine, doc.title))
    assert rendus[0] == rendus[1]


def test_texte_decoupe_une_fois_par_valeur_et_par_colonne(monkeypatch):
    appels = []
    original = Paragraph.breakLinesCJK
    monkeypatch.setattr(Paragraph, "breakLinesCJK", lambda self, *a, **k: appels.append(1) or original(self, *a, **k))
    ligne = {cle: "identique" for cle, _ in reports.COLUMNS}
    reports._pdf([dict(ligne) for _ in range(200)], "2026-12-22")
    assert len(appels) <= 3 * len(reports.COLUMNS), len(appels)


def test_nombre_de_requetes_independant_du_nombre_de_lignes():
    comptes = []
    for n in (3, 30):
        eng = create_engine("sqlite:///:memory:")
        SQLModel.metadata.create_all(eng)
        with Session(eng) as s:
            entite = Entite(code="ZZ-E1", nom="Entite Une")
            s.add(entite)
            s.flush()
            for i in range(n):
                u = User(nom=f"Nom{i}", prenom="Demo", matricule=f"ZZ-TEST-{i}", entite_id=entite.id)
                a = Asset(identifiant_interne=f"ZZ-TEST-{i}", entite_id=entite.id, statut=AssetStatus.affecte)
                s.add_all([u, a])
                s.flush()
                aff = Assignment(user_id=u.id)
                s.add(aff)
                s.flush()
                s.add(AssignmentAsset(assignment_id=aff.id, asset_id=a.id))
            s.commit()
        requetes = []
        event.listen(eng, "before_cursor_execute", lambda *args: requetes.append(1))
        with Session(eng) as s:
            assert len(reports.lignes_detention(s, None, None, GLOBAL)) == n
        comptes.append(len(requetes))
    assert comptes[0] == comptes[1], comptes
