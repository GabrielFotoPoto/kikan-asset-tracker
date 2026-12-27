# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (DeepSeek)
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
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""Lot A25 : nombre maximal de pieces jointes par ticket (1 a 20, defaut 5).

ASCII strict : les accents sont ecrits en echappements unicode.
"""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, create_engine, select

from app import appsettings, attachments, confirmation_regles, parametrage_service, tickets
from app.audit import JournalOccupe
from app.arrivees import Refus
from app.models import AuditLog, Setting
from app.routers.api_v1 import ParametresTicketsIn
from app.routers.tickets import TicketsParametresUpdate


@pytest.fixture
def engine():
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _ecrire_brut(engine, cle, valeur):
    with Session(engine) as s:
        appsettings.put(s, cle, valeur)
        s.commit()


def test_defaut_et_valeur_illisible_en_base(engine):
    with Session(engine) as s:
        assert attachments.max_fichiers_par_ticket(s) == 5
    for brut in ("", "abc", "\u00b2", "0", "21", "999999", "8.5"):
        _ecrire_brut(engine, attachments.MAX_FICHIERS_KEY, brut)
        with Session(engine) as s:
            assert attachments.max_fichiers_par_ticket(s) == 5, brut
    for valeur, attendu in (("1", 1), ("5", 5), ("8", 8), ("20", 20)):
        _ecrire_brut(engine, attachments.MAX_FICHIERS_KEY, valeur)
        with Session(engine) as s:
            assert attachments.max_fichiers_par_ticket(s) == attendu


def test_modeles_refusent_invalides_et_champ_en_trop():
    for modele in (TicketsParametresUpdate, ParametresTicketsIn):
        assert modele().pj_max_par_ticket is None
        assert modele(pj_max_par_ticket=8).pj_max_par_ticket == 8
        for valeur in (0, 21, -1, "", "\u00b2", True, False, [], {}, 1.5):
            with pytest.raises(ValidationError):
                modele(pj_max_par_ticket=valeur)
        with pytest.raises(ValidationError):
            modele(pj_max_par_ticket=8, champ_inconnu=1)


def test_sauver_parametres_trace_et_champ_absent_inchange(engine):
    with Session(engine) as s:
        res = tickets.sauver_parametres(s, "admin.test", pj_max_par_ticket=8)
        assert res["pj_max_par_ticket"] == 8
    with Session(engine) as s:
        assert tickets.charger_parametres(s)["pj_max_par_ticket"] == 8
        traces = s.exec(select(AuditLog).where(AuditLog.action == "tickets_parametres_maj")
                        .order_by(AuditLog.id)).all()
        assert len(traces) == 1 and "pj_max_par_ticket=5->8" in (traces[0].detail or "")
    with Session(engine) as s:
        courant = tickets.charger_parametres(s)["cloture_auto_jours"]
        cible = 8 if courant != 8 else 9
        tickets.sauver_parametres(s, "admin.test", cloture_jours=cible)
    with Session(engine) as s:
        assert tickets.charger_parametres(s)["pj_max_par_ticket"] == 8
        traces = s.exec(select(AuditLog).where(AuditLog.action == "tickets_parametres_maj")
                        .order_by(AuditLog.id)).all()
        assert len(traces) == 2
        assert "pj_max_par_ticket" not in (traces[1].detail or "")
        assert "cloture_auto_jours" in (traces[1].detail or "")


@pytest.mark.parametrize("valeur", (0, 21, -1, "", "\u00b2", True, False))
def test_sauver_parametres_refuse_invalide_sans_ecriture(engine, valeur):
    with Session(engine) as s:
        with pytest.raises(HTTPException) as refus:
            tickets.sauver_parametres(s, "admin.test", pj_max_par_ticket=valeur)
        assert refus.value.status_code == 422
        s.rollback()
    with Session(engine) as s:
        assert appsettings.get(s, attachments.MAX_FICHIERS_KEY) is None


def test_sauver_parametres_journal_bloque_rien_ecrit(engine, monkeypatch):
    with Session(engine) as s:
        tickets.sauver_parametres(s, "admin.test", pj_max_par_ticket=7)
    def bloque(*args, **kwargs):
        raise JournalOccupe()
    monkeypatch.setattr(tickets, "audit_scelle", bloque)
    with Session(engine) as s:
        with pytest.raises(JournalOccupe):
            tickets.sauver_parametres(s, "admin.test", pj_max_par_ticket=12)
        s.rollback()
    with Session(engine) as s:
        assert tickets.charger_parametres(s)["pj_max_par_ticket"] == 7


def test_v1_service_verrouille_trace_et_refuse_role(engine):
    with Session(engine) as s:
        res = parametrage_service.modifier_parametres_tickets(
            s, None, None, None, None, pj_max_par_ticket=9, profil="informatique",
        )
        assert res["pj_max_par_ticket"] == 9
        assert "pj_max_par_ticket=5->9" in res["diffs"]
        s.commit()
    with Session(engine) as s:
        res = parametrage_service.modifier_parametres_tickets(
            s, 8, None, None, None, profil="informatique",
        )
        assert res["pj_max_par_ticket"] == 9
        assert "pj_max_par_ticket" not in res["diffs"]
        s.commit()
    with Session(engine) as s:
        with pytest.raises(Refus) as refus:
            parametrage_service.modifier_parametres_tickets(
                s, None, None, None, None, pj_max_par_ticket=10, profil="rh",
            )
        assert refus.value.code == 403
        for valeur in (0, 21, True, "\u00b2"):
            with pytest.raises(Refus) as refus:
                parametrage_service.modifier_parametres_tickets(
                    s, None, None, None, None, pj_max_par_ticket=valeur, profil="informatique",
                )
            assert refus.value.code == 422
    with Session(engine) as s:
        assert tickets.charger_parametres(s)["pj_max_par_ticket"] == 9


def test_confirmation_et_labels_exposent_le_champ():
    assert ("pj_max_par_ticket", "Nombre max de pi\u00e8ces jointes par ticket") in \
        confirmation_regles.CHAMPS["parametres_tickets"]
    assert "pj_max_par_ticket" in ParametresTicketsIn.model_fields
    assert "pj_max_par_ticket" in TicketsParametresUpdate.model_fields


def test_verrouiller_selectionne_les_cles_existantes(engine):
    _ecrire_brut(engine, attachments.MAX_FICHIERS_KEY, "8")
    _ecrire_brut(engine, attachments.TAILLE_MAX_KEY, "7")
    with Session(engine) as s:
        lignes = appsettings.verrouiller(
            s, [attachments.MAX_FICHIERS_KEY, attachments.TAILLE_MAX_KEY, "cle_absente"],
        )
        assert [(ligne.key, ligne.value) for ligne in lignes] == [
            (attachments.MAX_FICHIERS_KEY, "8"),
            (attachments.TAILLE_MAX_KEY, "7"),
        ] or [(ligne.key, ligne.value) for ligne in lignes] == [
            (attachments.TAILLE_MAX_KEY, "7"),
            (attachments.MAX_FICHIERS_KEY, "8"),
        ]
