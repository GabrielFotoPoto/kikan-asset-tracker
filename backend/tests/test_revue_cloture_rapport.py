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

"""Cloture d'une revue des acces : le PDF scelle dit la meme chose, a la meme heure, que ce que la base enregistre (sans PostgreSQL ;
la concurrence reelle est dans tests/revue_cloture_concurrence_check.py)."""
import io
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pypdf import PdfReader
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("KIKAN_ENV", "development")

from app import pdf_template, revue_acces  # noqa: E402
from app.models import Application, Entite, RevueAcces, RevueLigne, Setting, User, UserApplication  # noqa: E402

DEBUT = datetime(2026, 12, 31, 23, 59, 58)
AUTEUR = SimpleNamespace(id=None, username="zz-auteur")


class HorlogeQuiAvance(datetime):
    """Chaque lecture de l'heure tombe un jour plus tard : deux lectures pendant une cloture donnent deux dates."""
    lectures = 0

    @classmethod
    def utcnow(cls):
        cls.lectures += 1
        return DEBUT + timedelta(days=cls.lectures - 1)


@pytest.fixture
def base(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(revue_acces, "seal_pdf", lambda pdf, **_k: pdf)
    monkeypatch.setattr(revue_acces, "sceller", lambda *_a, **_k: None)
    with Session(engine) as session:
        session.add_all([Entite(id=1, code="ZZ1", nom="ZZ entite"), Entite(id=2, code="ZZ2", nom="ZZ perimetre")])
        session.flush()
        session.add_all([User(id=1, matricule="ZZ-TEST-1", nom="FICTIF", prenom="Test", entite_id=1), Application(id=1, nom="ZZ-ERP"),
                         RevueAcces(id=1, titre="ZZ revue", cree_par="zz-lanceur", cree_le=datetime(2026, 1, 2), perimetre={"entites": [2]})])
        session.flush()
        session.add(UserApplication(id=1, user_id=1, application_id=1))
        session.add_all([RevueLigne(id=i, revue_id=1, user_id=1, user_application_id=1, entite_id=1, matricule="ZZ-TEST-1", application="ZZ-ERP",
                                    anomalie="ZZ anomalie", commentaire="ZZ commentaire", decide_par="zz-relecteur",
                                    decide_le=datetime(2026, 1, 3), decision=d) for i, d in ((1, "maintenu"), (2, "a_retirer"))])
        session.commit()
    return engine


def _cloturer(engine, monkeypatch, pendant_le_depot=lambda: None):
    depots, ecartes = [], []

    def deposer(key, pdf, _meta):
        depots.append((key, pdf))
        pendant_le_depot()
        return f"local:{key}"

    monkeypatch.setattr(revue_acces, "store_document", deposer)
    monkeypatch.setattr(revue_acces, "ecarter_copie_inutile", lambda _s, _col, ref, *_a: ecartes.append(ref))
    with Session(engine) as session:
        try:
            revue_acces.cloturer(session, AUTEUR, session.get(RevueAcces, 1), lambda: None)
            statut = 200
        except HTTPException as exc:
            statut = exc.status_code
    return statut, depots, ecartes


def test_une_seule_heure_pour_le_pdf_son_nom_et_la_base(base, monkeypatch):
    HorlogeQuiAvance.lectures = 0
    monkeypatch.setattr(revue_acces, "datetime", HorlogeQuiAvance)
    statut, [(key, pdf)], _ = _cloturer(base, monkeypatch)
    assert statut == 200
    texte = " ".join(PdfReader(io.BytesIO(pdf)).pages[0].extract_text().split())
    assert "cl\xf4tur\xe9e le 31/12/2026" in texte
    assert key.startswith("2026/2026_12_31_REVUE-ACCES_001_")
    with Session(base) as session:
        assert session.get(RevueAcces, 1).cloture_le == session.get(UserApplication, 1).date_maj == DEBUT


def test_sans_changement_la_cloture_aboutit(base, monkeypatch):
    statut, depots, ecartes = _cloturer(base, monkeypatch)
    assert (statut, len(depots), ecartes) == (200, 1, [])
    with Session(base) as session:
        assert [session.get(RevueLigne, i).retrait for i in (1, 2)] == [None, "a_faire"]
        assert session.get(UserApplication, 1).acces is False


@pytest.mark.parametrize("modele, champ, valeur", [
    (RevueAcces, "titre", "ZZ autre"), (RevueAcces, "perimetre", {"entites": [1]}), (RevueAcces, "cree_par", "zz-autre"),
    (RevueAcces, "cree_le", datetime(2026, 2, 2)), (Entite, "nom", "ZZ autre"),
    (RevueLigne, "matricule", "ZZ-TEST-9"), (RevueLigne, "user_id", 9), (RevueLigne, "application", "ZZ-AUTRE"),
    (RevueLigne, "entite_id", None), (RevueLigne, "anomalie", None), (RevueLigne, "decision", "a_retirer"),
    (RevueLigne, "decide_par", "zz-autre"), (RevueLigne, "decide_le", datetime(2026, 2, 3)), (RevueLigne, "commentaire", None),
    (RevueLigne, None, None), *((Setting, cle, "ZZ autre") for cle in pdf_template.TEXT_KEYS.values()), (Setting, pdf_template.LOGO_KEY, "WlM="),
])
def test_un_changement_de_ce_que_le_pdf_imprime_refuse_la_cloture(base, monkeypatch, modele, champ, valeur):
    """Un cas par donnee imprimee (champ None : ligne effacee, comme par la purge d'un salarie)."""
    def modifier():
        with Session(base) as autre:
            if modele is Setting:
                autre.add(Setting(key=champ, value=valeur))
            elif champ is None:
                autre.delete(autre.get(modele, 1))
            else:
                setattr(autre.get(modele, 1), champ, valeur)
            autre.commit()

    statut, [(key, _)], ecartes = _cloturer(base, monkeypatch, modifier)
    assert (statut, ecartes) == (409, [f"local:{key}"])
    with Session(base) as session:
        revue = session.get(RevueAcces, 1)
        assert (revue.statut, revue.cloture_le, revue.rapport_ref) == ("en_cours", None, None)
        assert session.get(UserApplication, 1).acces is True


def test_entite_du_perimetre_renommee_refuse_et_entite_etrangere_non(base, monkeypatch):
    def renommer(entite_id):
        with Session(base) as autre:
            autre.merge(Entite(id=entite_id, code=f"ZZ{entite_id}", nom=f"ZZ renommee {entite_id}"))
            autre.commit()

    assert _cloturer(base, monkeypatch, lambda: renommer(2))[0] == 409
    assert _cloturer(base, monkeypatch, lambda: renommer(3))[0] == 200
