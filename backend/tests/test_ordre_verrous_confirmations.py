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

"""Ordre strict des verrous entre comptes, jetons et confirmations (sans base de donnees).

Hierarchie imposee partout pour interdire tout interblocage SQL (40P01) entre confirmations.valider,
_fin_automatique_des_delegations et les routes de l'ecran :
  1. verrou consultatif de brique (4_100_831 pour comptes/jetons/entites) ;
  2. ligne ApiToken (FOR UPDATE, si revocation de jeton ou ouverture de delegation) ;
  3. lignes Account (FOR UPDATE, toujours en une requete par Account.id croissant) ;
  4. lignes Confirmation (FOR UPDATE, par Confirmation.id croissant lorsqu'il y en a plusieurs).
"""
from datetime import date, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app import confirmation_regles as regles
from app.models import Account, ApiDelegation, ApiToken, Confirmation, Role


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import comptes_entites_actions, confirmations
    from app.routers import auth as comptes_ui
    return confirmations, comptes_entites_actions, comptes_ui


def _sql_pg(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


class _ResultatListe:
    def __init__(self, elements):
        self._elements = list(elements)

    def all(self):
        return list(self._elements)

    def first(self):
        return self._elements[0] if self._elements else None

    def one(self):
        assert len(self._elements) == 1
        return self._elements[0]

    def scalars(self):
        return self


class _SessionEspionne:
    """Enregistre dans `journal` chaque requete SQL (avec/sans FOR UPDATE, ORDER BY, verrou consultatif) sans PostgreSQL."""

    def __init__(self, *, conf: Confirmation, account: Account, token: ApiToken, delegation: ApiDelegation,
                 delegants_jeton: list[int] | None = None, sur_verrou_comptes=None):
        self.conf = conf
        self.account = account
        self.token = token
        self.delegation = delegation
        self.delegants_jeton = delegants_jeton or []
        self.sur_verrou_comptes = sur_verrou_comptes
        self.journal: list[tuple] = []
        self.info: dict = {}

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "pg_advisory_xact_lock" in sql:
            self.journal.append(("advisory", int((params or {}).get("cle"))))
            return _ResultatListe([])
        return self.exec(stmt)

    def exec(self, stmt):
        sql = _sql_pg(stmt)
        verrou = "FOR UPDATE" in sql
        opts = stmt.get_execution_options()
        pop = bool(opts.get("populate_existing"))
        if "FROM confirmations" in sql:
            self.journal.append(("confirmations", verrou, "ORDER BY confirmations.id" in sql, pop))
            return _ResultatListe([self.conf] if self.conf is not None else [])
        if "FROM api_tokens" in sql:
            self.journal.append(("api_tokens", verrou, pop))
            return _ResultatListe([self.token])
        if "FROM api_delegations" in sql:
            self.journal.append(("api_delegations_lecture", verrou))
            return _ResultatListe(self.delegants_jeton)
        if "FROM accounts" in sql:
            self.journal.append(("accounts", verrou, "ORDER BY accounts.id" in sql, pop, sql))
            if verrou and self.sur_verrou_comptes is not None:
                self.sur_verrou_comptes(self)
            return _ResultatListe([self.account])
        raise AssertionError(f"Requete inattendue : {sql}")

    def get(self, modele, identifiant, **kw):
        if modele is Account:
            return self.account
        if modele is ApiToken:
            return self.token
        if modele is ApiDelegation:
            return self.delegation
        return None

    def add(self, _obj):
        pass

    def commit(self):
        self.journal.append(("commit",))

    def rollback(self):
        self.journal.append(("rollback",))


def _objets_test(operation: str, cible: str, contenu: dict):
    maintenant = datetime(2026, 12, 1, 12, 0, 0)
    account = Account(id=10, username="admin_a", role=Role.informatique, actif=True, hashed_password="x",
                      token_epoch=3, portee_globale=True)
    token = ApiToken(id=5, nom="Assistant IT", prefixe="kik_test", secret_hash="h", droits="comptes_ecriture,jetons_ecriture,users_ecriture",
                     portee_globale=True, confirmation_requise=True, roles_delegants="informatique",
                     expire_le=date.today() + timedelta(days=30), actif=True)
    delegation = ApiDelegation(id=7, secret_hash="s", token_id=5, account_id=10, jti="jti-1", token_epoch=3,
                               cree_le=maintenant - timedelta(minutes=1), expire_le=maintenant + timedelta(minutes=20))
    empreinte = regles.empreinte(operation, cible, contenu, "1.30.0")
    conf = Confirmation(id="a" * 32, token_id=5, delegation_id=7, account_id=10, jti="jti-1",
                        operation=operation, cible=cible, contenu=dict(contenu), empreinte=empreinte,
                        version_contrat="1.30.0", resultat="modifie", objet_id=25, statut="en_attente",
                        cree_le=maintenant - timedelta(seconds=10), expire_le=maintenant + timedelta(minutes=9))
    return account, token, delegation, conf


def test_valider_desactivation_compte_verrouille_4100831_et_comptes_avant_confirmation(modules, monkeypatch):
    confirmations, cea, _ = modules
    contenu = {"account_id": 25, "username": "admin_b", "role": "informatique", "etat_attendu": "e1"}
    account, token, delegation, conf = _objets_test("compte_desactivation.desactiver", "comptes/25", contenu)
    ecritures = []

    def simuler_annulation_concurrente(sess):
        # Pendant que valider attendait le verrou des comptes, une desactivation cote ecran a annule la confirmation.
        sess.conf.statut = "annulee"
        sess.conf.motif = "session_fermee"
        sess.conf.contenu = None
        sess.conf.cible = ""

    session = _SessionEspionne(conf=conf, account=account, token=token, delegation=delegation,
                               sur_verrou_comptes=simuler_annulation_concurrente)
    monkeypatch.setattr(confirmations, "_ecrire", lambda *_a, **_k: ecritures.append(True))

    with pytest.raises(HTTPException) as exc:
        confirmations.valider(session, conf.id, confirmations.Clic(account=account, jti="jti-1", empreinte=conf.empreinte))

    assert exc.value.status_code == 409
    assert ecritures == []
    etapes = [e[:4] if e[0] in ("confirmations", "accounts") else e for e in session.journal]
    assert etapes == [
        ("confirmations", False, False, False),       # 1. lecture sans verrou (existence et proprietaire)
        ("advisory", cea.VERROU),                     # 2. verrou consultatif 4_100_831
        ("accounts", True, True, True),               # 3. comptes FOR UPDATE ORDER BY accounts.id + populate_existing
        ("confirmations", True, False, True),         # 4. ligne Confirmation FOR UPDATE + populate_existing
    ]


def test_valider_revocation_jeton_verrouille_4100831_jeton_et_comptes_avant_confirmation(modules):
    confirmations, cea, _ = modules
    contenu = {"token_id": 9, "nom": "Autre jeton", "usage": "assistant", "droits": "users_lecture", "expire_le": "2027-01-01"}
    account, token, delegation, conf = _objets_test("jeton_revocation.revoquer", "jetons/9", contenu)
    conf.statut = "annulee"   # deja traitee : permet d'arreter proprement juste apres la sequence de verrouillage
    session = _SessionEspionne(conf=conf, account=account, token=token, delegation=delegation, delegants_jeton=[3, 22])

    with pytest.raises(HTTPException) as exc:
        confirmations.valider(session, conf.id, confirmations.Clic(account=account, jti="jti-1", empreinte=conf.empreinte))

    assert exc.value.status_code == 409
    noms = [e[0] for e in session.journal]
    assert noms == ["confirmations", "advisory", "api_tokens", "api_delegations_lecture", "accounts", "confirmations"]
    assert session.journal[0] == ("confirmations", False, False, False)
    assert session.journal[1] == ("advisory", cea.VERROU)
    assert session.journal[2] == ("api_tokens", True, True)
    assert session.journal[4][:4] == ("accounts", True, True, True)
    sql_comptes = session.journal[4][4]
    assert "3" in sql_comptes and "10" in sql_comptes and "22" in sql_comptes
    assert session.journal[5] == ("confirmations", True, False, True)


def test_valider_autre_genre_ne_verrouille_ni_4100831_ni_comptes(modules):
    confirmations, _, _ = modules
    contenu = {"id_externe": "sal-1", "nom": "FICTIF", "prenom": "Alice", "entite_code": "ENT"}
    account, token, delegation, conf = _objets_test("users.creer", "sal-1", contenu)
    conf.statut = "validee"
    session = _SessionEspionne(conf=conf, account=account, token=token, delegation=delegation)

    with pytest.raises(HTTPException) as exc:
        confirmations.valider(session, conf.id, confirmations.Clic(account=account, jti="jti-1", empreinte=conf.empreinte))

    assert exc.value.status_code == 409
    assert session.journal == [
        ("confirmations", False, False, False),
        ("confirmations", True, False, True),
    ]


def test_compte_verrouille_ordonne_en_une_seule_requete_meme_pour_cible_id_inferieur(modules):
    """Un compte RH d'id=2 vise par un admin d'id=10 est verrouille dans la meme requete ORDER BY accounts.id que les
    comptes informatique actifs : jamais Account(10) puis Account(2)."""
    _, _, comptes_ui = modules
    cible = Account(id=2, username="rh_2", role=Role.rh, actif=True, hashed_password="x", token_epoch=0)
    admin = Account(id=10, username="it_10", role=Role.informatique, actif=True, hashed_password="x", token_epoch=0)
    requetes_exec = []

    class _SessionCompte:
        def exec(self, stmt):
            requetes_exec.append((_sql_pg(stmt), bool(stmt.get_execution_options().get("populate_existing"))))
            return _ResultatListe([cible, admin])

        def get(self, _m, ident, **kw):
            assert kw.get("populate_existing") is True and "with_for_update" not in kw
            return cible if ident == 2 else None

    res = comptes_ui.compte_verrouille(_SessionCompte(), 2, acteur_id=10)
    assert res is cible
    assert len(requetes_exec) == 1
    sql, pop = requetes_exec[0]
    assert pop is True
    assert "FOR UPDATE" in sql and "ORDER BY accounts.id" in sql
    assert "2" in sql and "10" in sql


def test_terminer_delegation_ordonne_les_confirmations_par_identifiant(modules):
    confirmations, _, _ = modules
    maintenant = datetime(2026, 12, 1, 12, 0, 0)
    d = ApiDelegation(id=4, secret_hash="s", token_id=5, account_id=10, jti="j", token_epoch=0,
                      cree_le=maintenant, expire_le=maintenant + timedelta(minutes=10))
    sql_vus = []

    class _SessionDeleg:
        info = {}

        def add(self, _o):
            pass

        def execute(self, stmt):
            sql_vus.append(_sql_pg(stmt))
            return _ResultatListe([])

    assert confirmations._terminer_delegation(_SessionDeleg(), d, fin="terminee") == 0
    assert len(sql_vus) == 1
    assert "FROM confirmations" in sql_vus[0]
    assert "ORDER BY confirmations.id" in sql_vus[0]
    assert "FOR UPDATE" in sql_vus[0]


# --- Genres dont l'action desactive ou supprime le compte de connexion d'un salarie (departs, clotures, remises...) ---

class _SessionSalarie(_SessionEspionne):
    """Ajoute les salaries et les comptes de connexion a l'espion : seules les requetes de verrouillage sont enregistrees."""

    def __init__(self, *, ids_comptes_salarie=(), ids_comptes_apres=None, remise=None, lot=None, acces_user_ids=None, **kw):
        super().__init__(**kw)
        self.ids_comptes_salarie = list(ids_comptes_salarie)
        self.ids_comptes_apres = self.ids_comptes_salarie if ids_comptes_apres is None else list(ids_comptes_apres)
        self.remise = remise
        self.lot = lot
        self.acces_user_ids = list(acces_user_ids or [])
        self.lectures_comptes = 0

    def exec(self, stmt):
        sql = _sql_pg(stmt)
        if "FROM user_applications" in sql:
            self.journal.append(("user_applications", "FOR UPDATE" in sql))
            return _ResultatListe(self.acces_user_ids)
        if "FROM users" in sql:
            self.journal.append(("users", "FOR UPDATE" in sql, "ORDER BY users.id" in sql, sql))
            return _ResultatListe([])
        if "FROM accounts" in sql and "accounts.user_id IN" in sql and "FOR UPDATE" not in sql:
            self.lectures_comptes += 1
            self.journal.append(("comptes_du_salarie",))
            return _ResultatListe(self.ids_comptes_salarie if self.lectures_comptes == 1 else self.ids_comptes_apres)
        return super().exec(stmt)

    def get(self, modele, identifiant, **kw):
        from app.models import Assignment, ImportLot
        if modele is Assignment:
            return self.remise
        if modele is ImportLot:
            return self.lot
        return super().get(modele, identifiant, **kw)


def _ids_verrouilles(sql: str) -> set[int]:
    import re
    return {int(i) for i in re.search(r"accounts\.id IN \(([^)]*)\)", sql).group(1).split(",")}


@pytest.mark.parametrize("operation,cible,contenu", [
    ("departs.declarer", "users/25", {"id_externe": "sal-1", "date_sortie": "2027-01-31"}),
    ("clotures.cloturer", "users/25", {"id_externe": "sal-1"}),
])
def test_valider_depart_ou_cloture_verrouille_salarie_et_comptes_avant_confirmation(modules, operation, cible, contenu):
    confirmations, _, _ = modules
    account, token, delegation, conf = _objets_test(operation, cible, contenu)
    conf.statut = "annulee"   # arret propre juste apres la sequence de verrouillage
    session = _SessionSalarie(conf=conf, account=account, token=token, delegation=delegation, ids_comptes_salarie=[40])

    with pytest.raises(HTTPException) as exc:
        confirmations.valider(session, conf.id, confirmations.Clic(account=account, jti="jti-1", empreinte=conf.empreinte))

    assert exc.value.status_code == 409
    assert [e[0] for e in session.journal] == [
        "confirmations", "users", "comptes_du_salarie", "accounts", "comptes_du_salarie", "confirmations"]
    assert session.journal[0] == ("confirmations", False, False, False)   # lecture sans verrou
    assert session.journal[1][:3] == ("users", True, True)                  # le salarie, FOR UPDATE ORDER BY users.id
    assert session.journal[3][:4] == ("accounts", True, True, True)         # les comptes ensemble, ORDER BY accounts.id
    assert _ids_verrouilles(session.journal[3][4]) == {10, 40}              # le delegant ET le compte du salarie
    assert session.journal[5] == ("confirmations", True, False, True)       # la ligne Confirmation vient apres tout


def test_valider_depart_sans_compte_de_connexion_verrouille_quand_meme_le_delegant(modules):
    confirmations, _, _ = modules
    account, token, delegation, conf = _objets_test("clotures.cloturer", "users/25", {"id_externe": "sal-1"})
    conf.statut = "annulee"
    session = _SessionSalarie(conf=conf, account=account, token=token, delegation=delegation, ids_comptes_salarie=[])

    with pytest.raises(HTTPException):
        confirmations.valider(session, conf.id, confirmations.Clic(account=account, jti="jti-1", empreinte=conf.empreinte))

    comptes = [e for e in session.journal if e[0] == "accounts"]
    assert len(comptes) == 1 and _ids_verrouilles(comptes[0][4]) == {10}


def test_valider_retrait_anomalies_verrouille_salarie_avant_confirmation(modules):
    """BLOQUANT (revue PR #571) : le retrait direct depuis Anomalies verrouille les lignes User des acces vises
    (rang 3) AVANT la ligne Confirmation (rang 6), jamais l'inverse (ordre_verrous.py, point 3 puis 6)."""
    confirmations, _, _ = modules
    contenu = {"acces_ids": [501, 502], "etat_attendu": "e1"}
    account, token, delegation, conf = _objets_test("retrait_anomalies.retirer", "revues/anomalies", contenu)
    conf.statut = "annulee"   # arret propre juste apres la sequence de verrouillage
    session = _SessionSalarie(conf=conf, account=account, token=token, delegation=delegation,
                              ids_comptes_salarie=[40], acces_user_ids=[25])

    with pytest.raises(HTTPException) as exc:
        confirmations.valider(session, conf.id, confirmations.Clic(account=account, jti="jti-1", empreinte=conf.empreinte))

    assert exc.value.status_code == 409
    assert [e[0] for e in session.journal] == [
        "confirmations", "user_applications", "users", "comptes_du_salarie", "accounts", "comptes_du_salarie",
        "confirmations"]
    assert session.journal[0] == ("confirmations", False, False, False)   # lecture sans verrou
    assert session.journal[1] == ("user_applications", False)             # lecture sans verrou (resout les user_id)
    assert session.journal[2][:3] == ("users", True, True)                # le salarie, FOR UPDATE ORDER BY users.id
    assert session.journal[4][:4] == ("accounts", True, True, True)       # les comptes ensemble, ORDER BY accounts.id
    assert _ids_verrouilles(session.journal[4][4]) == {10, 40}            # le delegant ET le compte du salarie
    assert session.journal[6] == ("confirmations", True, False, True)     # la ligne Confirmation vient apres tout


def test_compte_rattache_pendant_l_attente_est_verrouille_a_son_tour(modules):
    confirmations, _, _ = modules
    from app import ordre_verrous
    session = _SessionSalarie(conf=None, account=Account(id=10, username="a", role=Role.rh, hashed_password="x"), token=None,
                              delegation=None, ids_comptes_salarie=[40], ids_comptes_apres=[40, 5])

    ordre_verrous.verrouiller_salaries_et_comptes(session, [25], comptes_ids=[10])

    verrous = [e for e in session.journal if e[0] == "accounts"]
    assert len(verrous) == 2
    assert _ids_verrouilles(verrous[0][4]) == {10, 40} and _ids_verrouilles(verrous[1][4]) == {5, 10, 40}
    assert all(v[1] and v[2] and v[3] for v in verrous)   # FOR UPDATE, ORDER BY accounts.id, populate_existing


def test_salaries_vises_par_genre(modules, monkeypatch):
    from app.models import Assignment, ImportLot
    confirmations, _, _ = modules
    account, token, delegation, conf = _objets_test("departs.declarer", "users/25", {})
    session = _SessionSalarie(conf=conf, account=account, token=token, delegation=delegation,
                              remise=Assignment(id=25, user_id=31),
                              lot=ImportLot(id=3, kind="salaries", elements={"ids": {"salarie": [7, 9], "actif": [1]}}),
                              acces_user_ids=[61, 62])

    def vises(genre, contenu=None, objet_id=25):
        conf.contenu, conf.objet_id = contenu or {}, objet_id
        return confirmations._salaries_vises(session, genre, conf)

    assert vises("departs") == [25] and vises("clotures") == [25]
    assert vises("departs", objet_id=None) == []
    assert vises("non_restitutions") == [31]
    monkeypatch.setattr(confirmations.integration, "get_link",
                        lambda _s, _systeme, _objet, ext: type("L", (), {"kikan_id": 44})() if ext == "sal-2" else None)
    assert vises("remises", {"salarie_id_externe": "sal-2"}) == [44]
    assert vises("remises", {"salarie_id_externe": "inconnu"}) == []
    assert vises("salarie_suppression", {"user_id": 12}) == [12]
    assert vises("salaries_suppression_lot", {"ids": [3, 5]}) == [3, 5]
    assert vises("import_annulation", {"lot_id": 3}) == [7, 9]
    assert vises("retrait_anomalies", {"acces_ids": [501, 502]}) == [61, 62]
    assert vises("retrait_anomalies", {"acces_ids": []}) == []
    assert vises("besoins") == [] and vises("statuts") == [] and vises("users_creation") == []


@pytest.mark.parametrize("lot", [False, True])
def test_suppression_de_salaries_a_l_ecran_verrouille_les_comptes_avant_les_tickets(monkeypatch, lot):
    """L'anonymisation des tickets prend des lignes Confirmation : tous les comptes d'abord, comme la purge et l'annulation d'import."""
    from types import SimpleNamespace

    from app import ordre_verrous
    from app.routers import users
    ordre = []
    salaries = [SimpleNamespace(id=i, entite_id=None, matricule="ZZ", nom="ZZ", prenom="Test") for i in (1, 2)]
    session = SimpleNamespace(exec=lambda _q: _ResultatListe(salaries), commit=lambda: None)
    monkeypatch.setattr(ordre_verrous, "verrouiller_salaries_et_comptes", lambda _s, ids: ordre.append(("verrous", list(ids))))
    monkeypatch.setattr(users, "supprimer_salarie_dans_transaction", lambda _s, u: ordre.append(("suppression", u.id)) or 0)
    monkeypatch.setattr(users, "_usages_user", lambda *_a: {})
    for ecriture in ("audit_scelle", "sceller"):
        monkeypatch.setattr(users, ecriture, lambda *_a, **_k: None)
    if lot:
        users.delete_users_batch(users.SuppressionLot(ids=[2, 1], simulation=False), session, SimpleNamespace(allows=lambda _e: True),
                                 SimpleNamespace(username="zz"))
        assert ordre == [("verrous", [2, 1]), ("suppression", 2), ("suppression", 1)]
    else:
        users.delete_user(1, session, SimpleNamespace(username="zz"))
        assert ordre == [("verrous", [1]), ("suppression", 1)]


def test_cloture_de_revue_depose_le_pdf_sans_verrou_puis_verrouille_dans_l_ordre(monkeypatch):
    """Rien n'est verrouille avant ni pendant le depot du PDF ; ensuite : salaries, comptes, auteur
    recontrole une fois son compte verrouille, revue, acces, chacun par identifiant."""
    from sqlalchemy import event
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine

    from app import revue_acces
    from app.models import Application, RevueAcces, RevueLigne, User, UserApplication
    ordre = []
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(revue_acces, "seal_pdf", lambda pdf, **_k: pdf)
    monkeypatch.setattr(revue_acces, "sceller", lambda *_a, **_k: None)
    monkeypatch.setattr(revue_acces, "store_document", lambda key, *_a: ordre.append("depot") or f"local:{key}")
    with Session(engine) as session:
        session.add_all([User(id=i, matricule=f"ZZ-TEST-{i}", nom="FICTIF", prenom="Test") for i in (1, 2)])
        session.add_all([Account(id=9, username="zz_demandeur", role=Role.demandeur, hashed_password="x", user_id=2),
                         Application(id=1, nom="ZZ-ERP"), RevueAcces(id=1, titre="ZZ revue")])
        session.flush()
        session.add_all([UserApplication(id=5, user_id=2, application_id=1), UserApplication(id=6, user_id=1, application_id=1)])
        session.add_all([RevueLigne(id=i, revue_id=1, user_id=u, user_application_id=a, application="ZZ-ERP", decision="a_retirer")
                         for i, u, a in ((1, 1, 6), (2, 2, 5))])
        session.commit()

        @event.listens_for(session, "do_orm_execute")
        def noter(etat):
            sql = _sql_pg(etat.statement) if etat.is_select else ""
            if "FOR UPDATE" in sql:
                ordre.append((etat.statement.get_final_froms()[0].name, sql.partition("ORDER BY ")[2].partition(" FOR UPDATE")[0].strip()))

        rapport = revue_acces.cloturer(session, Account(id=10, username="admin_a", role=Role.informatique, hashed_password="x"),
                                       session.get(RevueAcces, 1), lambda: ordre.append("auteur"))
    assert rapport["acces_retires"] == 2
    assert ordre == ["depot", ("users", "users.id"), ("accounts", "accounts.id"), "auteur", ("revues_acces", ""),
                     ("user_applications", "user_applications.id")]
