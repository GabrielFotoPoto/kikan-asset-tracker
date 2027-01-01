# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Mistral AI).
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

"""Tests du branchement des evenements sortants (webhooks, lot P15b, issue #161).

Recepteur d'essai local sur 127.0.0.1 uniquement (aucun acces Internet) :
- depot apres commit seulement : rollback, point de sauvegarde annule, simulation -> rien ;
- exactement un evenement par fait et par chemin d'appel (interface et /v1 pour le depart),
  avec la bonne reference (decision D8 : alias HMAC non resoluble pour les departs) ;
- plafond de 50 evenements par action (restitution massive) ;
- desactive ou configuration refusee : aucun depot, aucune allocation de file ;
- requete metier jamais ralentie par un destinataire en panne ;
- cloisonnement : cinq champs fermes, aucune donnee nominative dans la charge ;
- non-fuite : ni l'URL (chemin secret), ni le secret, ni la charge dans les journaux ni l'audit.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import socket
import threading
import time
from datetime import date, datetime, timezone
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from sqlalchemy import event as sa_event, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import depart_api, depart_service, resultats, webhooks
from app.models import (
    Account,
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    EmployeeStatus,
    ExternalLink,
    Role,
    Setting,
    User,
)
from app.routers import api_v1, assignments, lifecycle
from app.scope import Scope

SECRET_ESSAI = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
CHEMIN_SECRET = "/webhook/essai-p15b-secret"
ALIAS = re.compile(r"^[0-9a-f]{64}$")


class RecepteurEssai:
    """Recepteur HTTP d'essai sur 127.0.0.1 : enregistre chaque requete puis repond 200.

    mode "muet" : accepte la connexion mais ne repond jamais (destinataire en panne).
    """

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.requetes = []
        self.muet = threading.Event()
        self._arret = threading.Event()
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()

    def _boucle(self):
        while not self._arret.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                self._traite(conn)
            except Exception:  # noqa: BLE001 (le recepteur d'essai ne doit jamais tuer le test)
                pass

    def _traite(self, conn):
        with conn:
            brut = b""
            while b"\r\n\r\n" not in brut:
                morceau = conn.recv(4096)
                if not morceau:
                    return
                brut += morceau
            tete, corps = brut.split(b"\r\n\r\n", 1)
            lignes = tete.decode("latin-1").split("\r\n")
            longueur = 0
            en_tetes = {}
            for ligne in lignes[1:]:
                if ":" in ligne:
                    cle, valeur = ligne.split(":", 1)
                    en_tetes[cle.strip().lower()] = valeur.strip()
                    if cle.strip().lower() == "content-length":
                        longueur = int(valeur.strip())
            while len(corps) < longueur:
                morceau = conn.recv(4096)
                if not morceau:
                    break
                corps += morceau
            self.requetes.append({"chemin": lignes[0].split(" ")[1], "en_tetes": en_tetes, "corps": corps})
            if not self.muet.is_set():
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK")

    def attendre(self, nombre, delai=6.0):
        limite = time.monotonic() + delai
        while len(self.requetes) < nombre and time.monotonic() < limite:
            time.sleep(0.05)
        return list(self.requetes)

    def fermer(self):
        self._arret.set()
        self.sock.close()


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    for cle in (
        "KIKAN_WEBHOOK_ACTIF", "KIKAN_WEBHOOK_URL", "KIKAN_WEBHOOK_SECRET",
        "KIKAN_WEBHOOK_HOTES_AUTORISES", "KIKAN_WEBHOOK_EVENEMENTS", "KIKAN_WEBHOOK_CA_BUNDLE",
        "KIKAN_WEBHOOK_TIMEOUT_SEC", "KIKAN_WEBHOOK_QUEUE_MAX", "KIKAN_WEBHOOK_TENTATIVES",
        "KIKAN_WEBHOOK_ALLOW_HTTP", "KIKAN_ENV",
    ):
        monkeypatch.delenv(cle, raising=False)
    monkeypatch.setenv("KIKAN_ENV", "development")
    webhooks.recharger(webhooks.ConfigWebhook())
    yield
    webhooks.recharger(webhooks.ConfigWebhook())


def _moteur_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @sa_event.listens_for(moteur, "connect")
    def _sqlite_translate(dbapi_conn, _rec):
        dbapi_conn.create_function("translate", 3, lambda s, src, dst: None if s is None else s.translate(str.maketrans(src, dst)))

    SQLModel.metadata.create_all(moteur)
    return moteur


@pytest.fixture
def rec():
    recepteur = RecepteurEssai()
    yield recepteur
    recepteur.fermer()


def _activer(rec, **surcharge):
    champs = dict(
        actif=True, refus="", hote="127.0.0.1", port=rec.port, chemin=CHEMIN_SECRET,
        https=False, secret=SECRET_ESSAI, evenements=frozenset(webhooks.TYPES_EVENEMENTS),
        ca_bundle="", timeout_sec=5.0, queue_max=500, tentatives=4,
    )
    champs.update(surcharge)
    return webhooks.recharger(webhooks.ConfigWebhook(**champs))


def _sans_delais(monkeypatch):
    monkeypatch.setattr(webhooks, "_dormir", lambda s: None)
    monkeypatch.setattr(webhooks, "_variation", lambda: 1.0)


def _verifier_signature(requete):
    """Verification du cadrage (4.4) : fenetre 300 s, HMAC sur le corps brut, comparaison en temps constant."""
    ts = int(requete["en_tetes"]["x-kikan-timestamp"])
    assert abs(time.time() - ts) <= 300
    attendu = "v1=" + hmac.new(SECRET_ESSAI.encode(), str(ts).encode("ascii") + b"." + requete["corps"], hashlib.sha256).hexdigest()
    assert hmac.compare_digest(attendu, requete["en_tetes"].get("x-kikan-signature", ""))


def _charge(requete):
    return json.loads(requete["corps"])


class _Requete:
    """Request factice : seul client_ip et l'en-tete user-agent sont lus."""

    headers = {"user-agent": "zz-test"}

    @property
    def client(self):
        return None


def _compte():
    return Account(username="ZZ-TEST-admin", role=Role.informatique)


def _salarie(session, matricule="ZZ-TEST-M1", statut=EmployeeStatus.actif):
    user = User(nom="ZZTEST-Nom", prenom="ZZTEST-Prenom", matricule=matricule,
                email=f"{matricule.lower()}@exemple.test", statut=statut,
                date_sortie=date(2026, 12, 31) if statut == EmployeeStatus.en_depart else None)
    session.add(user)
    session.flush()
    return user


def _remise(session, user, nb_actifs=1):
    """Affectation en cours avec nb_actifs actifs affectes : une remise signable (ou restituable)."""
    assignment = Assignment(user_id=user.id, statut="en_cours", type="remise", cree_par="ZZ-TEST-admin")
    session.add(assignment)
    session.flush()
    for _ in range(nb_actifs):
        asset = Asset(identifiant_interne=f"ZZ-TEST-A{assignment.id}-{_}", statut=AssetStatus.affecte)
        session.add(asset)
        session.flush()
        session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))
    session.flush()
    return assignment


def _recus_factices(monkeypatch):
    """PDF, scellement et rangement factices : le test vise le depot d'evenement, pas la generation de recu."""
    from app import preparations_service

    for module in (assignments, lifecycle):
        monkeypatch.setattr(module, "prepare_signature", lambda consent, image: (None, {}, "confirmation"))
    for module in (assignments, lifecycle, preparations_service):
        monkeypatch.setattr(module, "build_receipt", lambda **kw: b"%PDF-1.4 zz")
        monkeypatch.setattr(module, "seal_pdf", lambda pdf, reason=None, name=None: b"%PDF-1.4 scelle")
        monkeypatch.setattr(module, "store_document", lambda *a, **kw: "ZZ-TEST/2026/zz.pdf")


# --------------------------------------------------------------------------- depot apres commit


def test_depot_apres_commit_un_evenement_signe(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", 1234)
        s.commit()
    requetes = rec.attendre(1)
    assert len(requetes) == 1
    r = requetes[0]
    assert r["chemin"] == CHEMIN_SECRET
    assert r["en_tetes"]["x-kikan-event"] == "remise.signee"
    assert r["en_tetes"]["x-kikan-delivery"] == _charge(r)["id"]
    _verifier_signature(r)
    charge = _charge(r)
    assert set(charge) == {"version", "id", "type", "reference", "survenu_le"}
    assert charge["version"] == 1 and charge["type"] == "remise.signee" and charge["reference"] == "1234"
    assert charge["survenu_le"].endswith("Z")
    webhooks.obtenir_expediteur().arreter()


def test_rollback_savepoint_et_simulation_nenvoient_rien(rec, monkeypatch):
    _activer(rec)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", 1)
        s.rollback()
        assert rec.attendre(1, delai=0.5) == []

        sp = s.begin_nested()
        webhooks.declarer(s, "restitution.signee", 2)
        sp.rollback()
        assert rec.attendre(1, delai=0.5) == []
        s.commit()
        assert rec.attendre(1, delai=0.5) == []

        sp2 = s.begin_nested()
        webhooks.declarer(s, "restitution.signee", 3)
        sp2.commit()
        s.commit()
    requetes = rec.attendre(1)
    assert [ _charge(r)["reference"] for r in requetes ] == ["3"]
    webhooks.obtenir_expediteur().arreter()


def test_savepoint_annule_ne_perd_pas_les_evenements_d_avant(rec, monkeypatch):
    """Revue #437 : un point de sauvegarde annule ne retire que les evenements
    declares dans ce point ; ceux declares AVANT lui partent bien au commit."""
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", 1)  # avant le point : le fait reste commite
        sp = s.begin_nested()
        webhooks.declarer(s, "restitution.signee", 2)  # dans le point annule
        sp.rollback()  # ne doit annuler que l'evenement 2
        s.commit()
    requetes = rec.attendre(2, delai=1.0)  # l'evenement 2 ne doit jamais arriver
    assert [ _charge(r)["reference"] for r in requetes ] == ["1"]
    webhooks.obtenir_expediteur().arreter()


def _en_attente(session):
    """References des evenements en attente de commit (etat interne : le test cible le tri par point de sauvegarde)."""
    return [reference for _type, reference, _point in session.info.get("_webhooks_en_attente", [])]


def test_savepoints_imbriques_s2_annule_s1_conserve():
    """Revue #437 : annuler le sous-point S2 ne retire que ses evenements ; S1 et le fait d'avant restent."""
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", "e0")
        s1 = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "e1")
        s2 = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "e2")
        s2.rollback()
        assert _en_attente(s) == ["e0", "e1"]
        webhooks.declarer(s, "remise.signee", "e3")
        s1.commit()
        assert _en_attente(s) == ["e0", "e1", "e3"]


def test_savepoints_imbriques_s2_libere_puis_s1_annule():
    """Un sous-point libere (commit) reste attache a son parent : annuler S1 retire aussi les evenements de S2."""
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", "e0")
        s1 = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "e1")
        s2 = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "e2")
        s2.commit()
        webhooks.declarer(s, "remise.signee", "e3")
        s1.rollback()
        assert _en_attente(s) == ["e0"]


def test_savepoints_freres_un_libere_l_autre_annule():
    with Session(_moteur_memoire()) as s:
        a = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "a")
        a.commit()
        b = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "b")
        b.rollback()
        assert _en_attente(s) == ["a"]


def test_rollback_de_la_transaction_externe_avec_savepoints_ouverts():
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", "e0")
        s.begin_nested()
        webhooks.declarer(s, "remise.signee", "e1")
        s.begin_nested()
        webhooks.declarer(s, "remise.signee", "e2")
        s.get_transaction().rollback()
        assert _en_attente(s) == []
        s.commit()


def _lot_v1(session, items, dry_run=False):
    """Execute le vrai `_run` de /v1 (un begin_nested par element) avec une auth minimale et un audit neutre."""
    auth = SimpleNamespace(actor="ZZ-TEST-api", systeme="kikan", scope=Scope(globale=True),
                           token=SimpleNamespace(mode_strict=False), assistant=False)
    return api_v1._run(session, auth, "asset", items, dry_run)


def _faux_upsert(session, systeme, scope, item, strict=False):
    """Declare un evenement par element ; l'element "ko" echoue apres avoir declare, dans un sous-point deja libere."""
    webhooks.declarer(session, "remise.signee", item["id_externe"])
    if item["id_externe"] == "ko":
        with session.begin_nested():
            webhooks.declarer(session, "remise.signee", "ko-interne")
        raise RuntimeError("element non traitable")
    return {"id_externe": item["id_externe"], "resultat": resultats.CREE, "id": 1}


def test_lot_v1_un_element_en_echec_n_envoie_que_les_elements_reussis(rec, monkeypatch):
    """Chemin reel `_run` : un begin_nested par element ; l'element en echec (et son sous-point libere) n'envoie rien."""
    _activer(rec)
    _sans_delais(monkeypatch)
    monkeypatch.setattr(api_v1, "audit", lambda *a, **kw: None)
    monkeypatch.setattr(api_v1.integration, "upsert_asset", _faux_upsert)
    with Session(_moteur_memoire()) as s:
        lot = _lot_v1(s, [{"id_externe": "ok1"}, {"id_externe": "ko"}, {"id_externe": "ok2"}])
    assert lot["resume"] == {"cree": 2, "refuse": 1}
    requetes = rec.attendre(3, delai=1.0)  # ko et ko-interne ne doivent jamais arriver
    assert sorted(_charge(r)["reference"] for r in requetes) == ["ok1", "ok2"]
    webhooks.obtenir_expediteur().arreter()


def test_lot_v1_simulation_avec_un_element_en_echec_n_envoie_rien(rec, monkeypatch):
    _activer(rec)
    monkeypatch.setattr(api_v1, "audit", lambda *a, **kw: None)
    monkeypatch.setattr(api_v1.integration, "upsert_asset", _faux_upsert)
    with Session(_moteur_memoire()) as s:
        lot = _lot_v1(s, [{"id_externe": "ok1"}, {"id_externe": "ko"}], dry_run=True)
        assert lot["resume"] == {"cree": 1, "refuse": 1}
    assert rec.attendre(1, delai=0.5) == []


def _flush_en_erreur_dans_un_point(session, avant_le_flush=None):
    """Point de sauvegarde dont le flush echoue (cle DEMO-CLE en double) : SQLAlchemy annule puis ferme le point."""
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            if avant_le_flush:
                avant_le_flush()
            session.add(Setting(key="DEMO-CLE", value="2"))
            session.flush()


def test_flush_en_erreur_dans_un_point_ne_perd_pas_les_evenements_d_avant(rec, monkeypatch):
    """Issue #480 : l'annulation interne du flush (non imbriquee) ne doit pas vider les faits deja commites."""
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        s.exec(insert(Setting).values(key="DEMO-CLE", value="1"))
        webhooks.declarer(s, "remise.signee", "DEMO-avant")
        _flush_en_erreur_dans_un_point(s)
        webhooks.declarer(s, "remise.signee", "DEMO-apres")
        s.commit()
    requetes = rec.attendre(2, delai=1.0)
    assert sorted(_charge(r)["reference"] for r in requetes) == ["DEMO-apres", "DEMO-avant"]
    webhooks.obtenir_expediteur().arreter()


def test_flush_en_erreur_dans_un_point_n_envoie_pas_l_evenement_du_point(rec, monkeypatch):
    """Revue #476 : un evenement declare dans le point annule par un flush en erreur ne part jamais."""
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        s.exec(insert(Setting).values(key="DEMO-CLE", value="1"))
        webhooks.declarer(s, "remise.signee", "DEMO-avant")
        _flush_en_erreur_dans_un_point(s, lambda: webhooks.declarer(s, "remise.signee", "DEMO-dans"))
        webhooks.declarer(s, "remise.signee", "DEMO-apres")
        s.commit()
    requetes = rec.attendre(3, delai=1.0)
    assert sorted(_charge(r)["reference"] for r in requetes) == ["DEMO-apres", "DEMO-avant"]
    webhooks.obtenir_expediteur().arreter()


def test_point_ferme_sans_commit_n_envoie_pas_son_evenement(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", "DEMO-avant")
        point = s.begin_nested()
        webhooks.declarer(s, "remise.signee", "DEMO-dans")
        point.close()
        s.commit()
    requetes = rec.attendre(2, delai=1.0)
    assert [_charge(r)["reference"] for r in requetes] == ["DEMO-avant"]
    webhooks.obtenir_expediteur().arreter()


def test_session_fermee_sans_commit_puis_reutilisee_n_envoie_pas_l_abandonne(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", "DEMO-abandonne")
        s.close()
        webhooks.declarer(s, "remise.signee", "DEMO-valide")
        s.commit()
    requetes = rec.attendre(2, delai=1.0)
    assert [_charge(r)["reference"] for r in requetes] == ["DEMO-valide"]
    webhooks.obtenir_expediteur().arreter()


def test_plafond_de_50_evenements_par_action(rec, monkeypatch, caplog):
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        for i in range(55):
            webhooks.declarer(s, "restitution.signee", i)
        s.commit()
    requetes = rec.attendre(50)
    assert len(requetes) == 50
    assert "plafond" in " ".join(r.message for r in caplog.records).lower()
    webhooks.obtenir_expediteur().arreter()


def test_desactive_aucun_depot_ni_file():
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", 1)
        webhooks.declarer(s, "depart.declare", webhooks.alias_depart(1))
        s.commit()
    exp = webhooks.obtenir_expediteur()
    etat = exp.etat()
    assert etat["actif"] is False and etat["file"] == 0  # aucun depot, la file reste vide
    assert exp._worker is None  # aucun fil d'envoi demarre
    exp.arreter()


def test_configuration_refusee_nenvoie_rien(rec):
    _activer(rec, refus="hote_hors_liste_blanche")
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", 1)
        s.commit()
    assert rec.attendre(1, delai=1.0) == []
    assert webhooks.etat()["etat"] == "configuration_refusee"


def test_reference_invalide_nest_pas_envoyee(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "remise.signee", "ab cd")  # espace : hors expression
        s.commit()
    assert rec.attendre(1, delai=1.0) == []
    assert webhooks.etat()["refuses"] >= 1
    webhooks.obtenir_expediteur().arreter()


# --------------------------------------------------------------------------- departs (interface et /v1)


def test_depart_declare_un_evenement_par_chemin(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    moteur = _moteur_memoire()
    # chemin interface : routers/lifecycle.py appelle depart_service.declarer puis commit
    with Session(moteur) as s:
        user = _salarie(s, "ZZ-TEST-D1")
        depart_service.declarer(s, user, date(2026, 12, 24), "informatique")
        user_id = user.id
        s.commit()
    # chemin /v1 : depart_api.declarer_depart (le commit de _appliquer suit)
    with Session(moteur) as s:
        user = s.get(User, user_id)
        s.add(ExternalLink(systeme="kikan", objet="user", externe_id="ZZ-TEST-EXT1", kikan_id=user_id))
        s.commit()
        depart_api.declarer_depart(s, "kikan", Scope(globale=True), "ZZ-TEST-EXT1", date(2026, 12, 24), profil="informatique")
        s.commit()
    requetes = rec.attendre(1)
    charges = [ _charge(r) for r in requetes ]
    assert len(charges) == 1  # la declaration /v1 a la meme date : "inchange", aucun evenement
    assert charges[0]["type"] == "depart.declare"
    assert ALIAS.fullmatch(charges[0]["reference"])
    webhooks.obtenir_expediteur().arreter()


def test_depart_alias_stable_pour_un_meme_salarie_et_distinct_entre_salaries(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    moteur = _moteur_memoire()
    with Session(moteur) as s:
        u1 = _salarie(s, "ZZ-TEST-D2")
        u2 = _salarie(s, "ZZ-TEST-D3")
        s.commit()
        u1_id, u2_id = u1.id, u2.id
        a1 = webhooks.alias_depart(u1_id)
        assert webhooks.alias_depart(u1_id) == a1
        assert webhooks.alias_depart(u2_id) != a1
        assert a1 != str(u1_id) and ALIAS.fullmatch(a1)
    # correction de la date de sortie : deux evenements, meme alias (correlation D8)
    with Session(moteur) as s:
        u1 = s.get(User, u1_id)
        depart_service.declarer(s, u1, date(2027, 1, 15), "informatique")
        s.commit()
    with Session(moteur) as s:
        u1 = s.get(User, u1_id)
        depart_service.declarer(s, u1, date(2027, 2, 1), "informatique")
        s.commit()
    requetes = rec.attendre(2)
    charges = [ _charge(r) for r in requetes ]
    assert [ c["type"] for c in charges ] == ["depart.declare", "depart.declare"]
    assert charges[0]["reference"] == charges[1]["reference"]
    webhooks.obtenir_expediteur().arreter()


def test_depart_inchange_ou_refus_nenvoie_rien(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-D4")
        depart_service.declarer(s, user, date(2026, 12, 24), "informatique")
        s.commit()
        # meme date : inchange, aucun evenement supplementaire
        assert depart_service.declarer(s, user, date(2026, 12, 24), "informatique") == "inchange"
        s.commit()
        user.statut = EmployeeStatus.sorti
        s.add(user)
        s.commit()
        with pytest.raises(Exception):
            depart_service.declarer(s, user, date(2026, 12, 25), "informatique")
        s.rollback()
    requetes = rec.attendre(2, delai=1.0)  # attend un doublon qui ne doit jamais venir
    assert len(requetes) == 1
    assert [ _charge(r)["type"] for r in requetes ] == ["depart.declare"]
    webhooks.obtenir_expediteur().arreter()


def test_depart_cloture_manuelle_et_automatique(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    moteur = _moteur_memoire()
    # cloture manuelle (interface : lifecycle.cloturer_depart ; /v1 : depart_api.cloturer_depart)
    with Session(moteur) as s:
        u1 = _salarie(s, "ZZ-TEST-D5", statut=EmployeeStatus.en_depart)
        depart_service.cloturer(s, u1, "informatique")
        s.commit()
    # cloture automatique : cloturer_si_vide apres restitution complete
    with Session(moteur) as s:
        u2 = _salarie(s, "ZZ-TEST-D6", statut=EmployeeStatus.en_depart)
        s.commit()
        assert depart_service.cloturer_si_vide(s, u2) is True
        s.commit()
        assert depart_service.cloturer_si_vide(s, u2) is False  # deja sorti : pas de nouvel evenement
        s.commit()
    requetes = rec.attendre(3, delai=1.0)  # attend un troisieme evenement qui ne doit jamais venir
    assert len(requetes) == 2
    charges = [ _charge(r) for r in requetes ]
    assert [ c["type"] for c in charges ] == ["depart.cloture", "depart.cloture"]
    assert charges[0]["reference"] != charges[1]["reference"]
    webhooks.obtenir_expediteur().arreter()


def test_depart_simulation_annulee_nenvoie_rien(rec, monkeypatch):
    """Le dry_run de /v1 annule toute la transaction : meme chemin que _appliquer(..., dry_run=True)."""
    _activer(rec)
    _sans_delais(monkeypatch)
    moteur = _moteur_memoire()
    with Session(moteur) as s:
        user = _salarie(s, "ZZ-TEST-D7")
        s.add(ExternalLink(systeme="kikan", objet="user", externe_id="ZZ-TEST-EXT7", kikan_id=user.id))
        s.commit()
    with Session(moteur) as s:
        depart_api.declarer_depart(s, "kikan", Scope(globale=True), "ZZ-TEST-EXT7", date(2026, 12, 24), profil="informatique")
        s.rollback()
    assert rec.attendre(1, delai=1.0) == []


# --------------------------------------------------------------------------- remise, restitution, echange


def test_remise_signee_un_seul_evenement(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-R1")
        assignment = _remise(s, user)
        s.commit()
        assignments.sign_assignment(
            assignment.id, assignments.SignRequest(consent=True), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
        assignment_id = assignment.id
    requetes = rec.attendre(2, delai=1.0)  # attend un doublon qui ne doit jamais venir
    charges = [ _charge(r) for r in requetes ]
    assert len(charges) == 1
    assert charges[0]["type"] == "remise.signee"
    assert charges[0]["reference"] == str(assignment_id)
    webhooks.obtenir_expediteur().arreter()


def test_restitution_un_evenement_par_remise_concernee(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-R2")
        ids = sorted(a.id for a in (_remise(s, user), _remise(s, user)))
        s.commit()
        lifecycle.restituer(
            lifecycle.RestitutionRequest(user_id=user.id), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
    requetes = rec.attendre(2)
    charges = [ _charge(r) for r in requetes ]
    assert sorted(c["reference"] for c in charges) == [str(i) for i in ids]
    assert all(c["type"] == "restitution.signee" for c in charges)
    webhooks.obtenir_expediteur().arreter()


def test_restitution_partielle_puis_cloture_automatique(rec, monkeypatch):
    """Restitution partielle : une seule remise concernee ; le salarie en depart repasse vide -> cloture."""
    _activer(rec)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-R3", statut=EmployeeStatus.en_depart)
        a1 = _remise(s, user, nb_actifs=2)
        a1_id = a1.id
        s.commit()
        asset = s.get(AssignmentAsset, (a1_id, _premier_actif(s, a1_id)))
        lifecycle.restituer(
            lifecycle.RestitutionRequest(user_id=user.id, asset_ids=[asset.asset_id]), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
        requetes = rec.attendre(1)
        charges = [ _charge(r) for r in requetes ]
        assert [ c["type"] for c in charges ] == ["restitution.signee"]
        assert charges[0]["reference"] == str(a1_id)
    # un actif reste detenu : pas de cloture automatique, aucun autre evenement (meme pas un doublon)
    requetes = rec.attendre(2, delai=1.0)
    assert len(requetes) == 1
    assert _charge(requetes[-1])["type"] == "restitution.signee"
    webhooks.obtenir_expediteur().arreter()


def test_echange_remise_et_restitution(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-R4")
        ancienne = _remise(s, user)
        ancienne_id = ancienne.id
        s.commit()
        neuf = Asset(identifiant_interne="ZZ-TEST-A-NEUF", statut=AssetStatus.stock)
        s.add(neuf)
        s.commit()
        assignments.echange(
            assignments.EchangeRequest(
                user_id=user.id, nouveaux_ids=[neuf.id],
                anciens=[{"asset_id": _premier_actif(s, ancienne.id), "destination": "rendu"}],
            ),
            _Requete(), session=s, account=_compte(), scope=Scope(globale=True),
        )
    requetes = rec.attendre(2)
    charges = [ _charge(r) for r in requetes ]
    assert sorted(c["type"] for c in charges) == ["remise.signee", "restitution.signee"]
    par_type = {c["type"]: c["reference"] for c in charges}
    assert par_type["restitution.signee"] == str(ancienne_id)
    assert par_type["remise.signee"] != str(ancienne_id)
    webhooks.obtenir_expediteur().arreter()


def test_restitution_massive_plafonnee_a_50(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-R5")
        for _ in range(55):
            _remise(s, user)
        s.commit()
        lifecycle.restituer(
            lifecycle.RestitutionRequest(user_id=user.id), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
    requetes = rec.attendre(50)
    charges = [ _charge(r) for r in requetes ]
    assert len(charges) == 50
    assert all(c["type"] == "restitution.signee" for c in charges)
    assert len({c["reference"] for c in charges}) == 50
    webhooks.obtenir_expediteur().arreter()


def test_requete_rapide_malgre_destinataire_en_panne(rec, monkeypatch):
    """Le depot ne doit jamais dependre du destinataire : la requete metier reste rapide."""
    expediteur = _activer(rec, timeout_sec=2.0, tentatives=1)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    rec.muet.set()
    debut = time.monotonic()
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-R6")
        assignment = _remise(s, user)
        s.commit()
        assignments.sign_assignment(
            assignment.id, assignments.SignRequest(consent=True), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
    duree = time.monotonic() - debut
    assert duree < 1.5, f"la requete metier a attendu le destinataire ({duree:.2f} s)"
    webhooks.obtenir_expediteur().arreter()


def test_panne_du_depot_apres_commit_sans_effet_metier(rec, monkeypatch):
    """Une exception dans le depot apres commit (ex. Thread.start de _assurer_fil) est avalee,
    comptee (exposee par etat()["incidents_depot"]) et journalisee par type et origine du code
    seulement : un commit reussi ne devient jamais une erreur metier."""
    _activer(rec)
    _sans_delais(monkeypatch)
    avant = webhooks.incidents_depot()

    def _enfiler_brisse(evenement):
        raise RuntimeError("panne simulee du depot")

    monkeypatch.setattr(webhooks.obtenir_expediteur(), "enfiler", _enfiler_brisse)
    with Session(_moteur_memoire()) as s:
        webhooks.declarer(s, "depart.declare", "ZZ-TEST-P9")
        s.commit()  # ne doit pas lever malgre la panne du depot
    assert webhooks.incidents_depot() == avant + 1
    assert webhooks.etat()["incidents_depot"] == avant + 1
    assert rec.attendre(1, delai=1.0) == []
    webhooks.obtenir_expediteur().arreter()


def test_evenement_perdu_file_pleine_compte_sans_effet_metier(rec, monkeypatch):
    """File pleine : l'evenement perdu est compte (abandon, audit), la requete metier suivante
    reussit quand meme, et le fil d'envoi ne survit pas a la vidange. L'entree d'audit
    webhook_abandon est differee au fil d'envoi : rien n'est ecrit dans le fil de la requete."""
    audits = []

    def _audit(actor, action, target=None, status=None, ip=None, detail=None, confirme_par=None):
        audits.append({"actor": actor, "action": action, "target": target, "detail": detail})

    _activer(rec, queue_max=10)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    monkeypatch.setattr(webhooks, "audit", _audit)
    # fil d'envoi bloque sur un envoi long (deterministe) : la file se remplit derriere lui
    occupe = threading.Event()
    liberer = threading.Event()

    def _envoyer_long(self, corps, en_tetes):
        occupe.set()
        liberer.wait(10.0)
        return 200, None

    monkeypatch.setattr(webhooks.ExpediteurWebhook, "_envoyer", _envoyer_long)
    with Session(_moteur_memoire()) as s:
        user = _salarie(s, "ZZ-TEST-F1")
        assignment = _remise(s, user)
        s.commit()
        assignments.sign_assignment(
            assignment.id, assignments.SignRequest(consent=True), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
        assert occupe.wait(5.0)  # le fil d'envoi tient le premier evenement
        for _ in range(11):  # file de 10 : le 11e depasse la borne
            webhooks.enfiler(webhooks.EvenementWebhook(type="remise.signee", reference="1234"))
        assert webhooks.etat()["abandonnes"] == 1  # l'evenement perdu est compte

        # la requete metier suivante reussit malgre la file pleine, son evenement est perdu et compte
        assignment2 = _remise(s, user)
        signature = assignments.sign_assignment(
            assignment2.id, assignments.SignRequest(consent=True), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
        assert signature.assignment_id == assignment2.id
        etat = webhooks.etat()
        assert etat["abandonnes"] == 2
        assert etat["file"] == 10  # rien n'a ete retire : le fil est toujours occupe
        # l'audit d'abandon est differe au fil d'envoi (bloque) : aucune ecriture dans le fil de la requete
        assert not [a for a in audits if a["action"] == "webhook_abandon"]
    liberer.set()
    expediteur = webhooks.obtenir_expediteur()
    assert expediteur.vider(10.0)  # le fil d'envoi ne doit pas survivre avec une file non vide
    expediteur.arreter()
    abandons = [a for a in audits if a["action"] == "webhook_abandon"]
    assert len(abandons) == 1  # plafonne a une entree par minute, la suivante comptee en +N
    assert "abandonnes=" in str(abandons[0]["detail"])


def _premier_actif(session, assignment_id):
    lien = session.exec(
        select(AssignmentAsset).where(AssignmentAsset.assignment_id == assignment_id)
    ).first()
    return lien.asset_id


# --------------------------------------------------------------------------- cloisonnement et non-fuite


def test_charge_fermee_sans_donnee_nominative(rec, monkeypatch):
    _activer(rec)
    _sans_delais(monkeypatch)
    _recus_factices(monkeypatch)
    moteur = _moteur_memoire()
    with Session(moteur) as s:
        user = _salarie(s, "ZZ-TEST-C1", statut=EmployeeStatus.en_depart)
        _remise(s, user)
        user_id = user.id
        s.commit()
        lifecycle.restituer(
            lifecycle.RestitutionRequest(user_id=user.id), _Requete(), session=s,
            account=_compte(), scope=Scope(globale=True),
        )
    requetes = rec.attendre(2)
    assert len(requetes) == 2  # restitution.signee + depart.cloture (cloture automatique)
    for r in requetes:
        charge = _charge(r)
        assert set(charge) == {"version", "id", "type", "reference", "survenu_le"}
        brut = r["corps"].decode("utf-8")
        for interdit in ("ZZTEST", "ZZ-TEST", "exemple.test"):
            assert interdit not in brut
    webhooks.obtenir_expediteur().arreter()


def test_aucune_fuite_url_secret_ni_charge(rec, monkeypatch, caplog):
    """Ni l'URL (chemin secret), ni le secret, ni la charge ne passent dans les journaux ou l'audit."""
    audits = []

    def _audit(actor, action, target=None, status=None, ip=None, detail=None, confirme_par=None):
        audits.append({"actor": actor, "action": action, "target": target, "detail": detail})

    _activer(rec)
    _sans_delais(monkeypatch)
    monkeypatch.setattr(webhooks, "audit", _audit)
    with caplog.at_level(logging.WARNING, logger="kikan.webhook"):
        with Session(_moteur_memoire()) as s:
            webhooks.declarer(s, "remise.signee", 1234)
            s.commit()
        requetes = rec.attendre(1)
        assert len(requetes) == 1
    plats = json.dumps([ {k: str(v) for k, v in a.items()} for a in audits ]) + " ".join(r.message for r in caplog.records)
    assert SECRET_ESSAI not in plats
    assert CHEMIN_SECRET not in plats
    assert '"type":"remise.signee"' not in plats  # la charge utile elle-meme
    assert "1234" not in plats
    webhooks.obtenir_expediteur().arreter()
