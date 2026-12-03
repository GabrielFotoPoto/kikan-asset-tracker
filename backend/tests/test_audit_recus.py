# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

"""Recus des demandes d'assistant (lot E3) : filtre `assistant` de GET /audit.

Le panneau Recus ne cree ni route ni donnee : il relit le journal chaine existant. Ces tests fixent le perimetre du
filtre (identites `api:<nom>`, cycle `confirmation_*`, ligne systeme d'expiration) et les echappements SQL.
"""
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app.models import AuditLog
from app.routers import audit_log
from app.routers.audit_log import _est_demande_assistant, lire_journal


def _sqlite_session():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _rec):
        dbapi_conn.create_function(
            "translate", 3,
            lambda s, frm, to: s.translate(str.maketrans(frm, to)) if s is not None else None,
        )

    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _journal():
    return [
        AuditLog(actor="alice", action="POST /users", status=200),
        AuditLog(actor="api:Assistant parc", action="api_fiche_materiel_lue", status=200, target="assets/12"),
        AuditLog(actor="api:Assistant RH", action="api_user_simulation", status=200),
        AuditLog(actor="api:Assistant parc", action="confirmation_creee", status=201),
        AuditLog(actor="alice", action="confirmation_validee", status=200, confirme_par="alice"),
        AuditLog(actor="systeme", action="confirmation_expiree"),
        AuditLog(actor="api", action="confirmation_refusee", status=200, confirme_par="bob"),
        # Pieges d'echappement : underscore litteral et prefixe d'acteur tronque.
        AuditLog(actor="apiXAssistant", action="apiXfiche_lue", status=200),
        AuditLog(actor="alice", action="confirmationXcreee", status=200),
    ]


def _lire(session, **kw):
    params = dict(actor=None, action=None, confirme_par=None, confirmees=False,
                  limit=50, offset=0, tri="id", sens="asc")
    params.update(kw)
    return lire_journal(session, **params)


def test_filtre_assistant_garde_les_demandes_et_leur_suite():
    with _sqlite_session() as s:
        s.add_all(_journal())
        s.commit()

        total, lignes = _lire(s, assistant=True)
        actions = sorted(x.action for x in lignes)
        assert total == len(lignes) == 6
        assert actions == [
            "api_fiche_materiel_lue",
            "api_user_simulation",
            "confirmation_creee",
            "confirmation_expiree",
            "confirmation_refusee",
            "confirmation_validee",
        ]
        # Les acteurs lus sont des identites techniques (pseudonymes), jamais une donnee de salarie ajoutee.
        assert {x.actor for x in lignes} == {"api:Assistant parc", "api:Assistant RH", "systeme", "api", "alice"}


def test_filtre_assistant_ecarte_les_lignes_humaines_et_les_pieges():
    with _sqlite_session() as s:
        s.add_all(_journal())
        s.commit()

        _, lignes = _lire(s, assistant=True)
        actions = {x.action for x in lignes}
        assert "POST /users" not in actions          # ecriture d'un compte humain
        assert "confirmation_validee" in actions      # la validation d'une demande reste un recu
        assert "apiXfiche_lue" not in actions         # acteur `apiX` : pas le prefixe `api:`
        assert "confirmationXcreee" not in actions    # underscore litteral, pas un joker


def test_filtre_assistant_se_combine_avec_les_autres_filtres_et_la_pagination():
    with _sqlite_session() as s:
        s.add_all(_journal())
        s.commit()

        total, lignes = _lire(s, assistant=True, limit=2, offset=0)
        assert total == 6 and len(lignes) == 2
        _, page2 = _lire(s, assistant=True, limit=2, offset=5)
        assert len(page2) == 1
        # Un filtre d'action reste applique par-dessus.
        total_parc, lignes_parc = _lire(s, assistant=True, action="api_fiche")
        assert total_parc == 1 and [x.action for x in lignes_parc] == ["api_fiche_materiel_lue"]


def test_filtre_assistant_absent_rend_tout_le_journal():
    with _sqlite_session() as s:
        s.add_all(_journal())
        s.commit()

        total, lignes = _lire(s)
        assert total == len(lignes) == 9


def test_predicat_assistant_est_un_ou_non_exclusif_des_deux_familles():
    # La condition SQL est construite sans evaluation : on verifie seulement qu'elle porte l'acteur et l'action.
    condition = _est_demande_assistant()
    texte = str(condition.compile(compile_kwargs={"literal_binds": True}))
    assert "api:" in texte
    assert "confirmation" in texte
    assert " OR " in texte.upper()
    assert audit_log.ACTEUR_ASSISTANT == "api:"
