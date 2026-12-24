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
"""Veille CERT-FR, partie 2 : activation par reglage, adresse reglee, ticket cree depuis un avis propose, audit.
Criteres 9.2, 9.3, 9.5, 9.7 a 9.10, 9.15 et 9.24. SQLite memoire et transport factice : aucun appel reseau. ASCII strict.
"""
from datetime import date, timedelta
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException, Response  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import anti_flood, appsettings, arrivees, certfr, certfr_veille, certfr_veille_service as service  # noqa: E402
from app import correctifs_import, parametrage_api, parametrage_regles  # noqa: E402
from app import tickets as svc  # noqa: E402
from app.models import Account, CertfrAvisPropose, Role, Ticket, TicketCorrectif, TicketNature  # noqa: E402
from app.routers import certfr_veille as routes  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_certfr import _payload_avis_valide  # noqa: E402
from tests.test_certfr_veille_service import (  # noqa: F401  (fixtures partagees)
    LE_22, Session, Sources, _item, _lire, _lister, _references, _rss, engine, sources,
)

REF = "CERTFR-2026-AVI-9001"
HOTE = "certfr.exemple.org"


@pytest.fixture
def base(engine, monkeypatch):
    """Natures, un technicien, journal d'audit et horloge du 22/12 sur la base de la veille."""
    traces: list[tuple] = []

    def faux_audit(acteur, action, target=None, ip=None, detail=None):
        traces.append((acteur, action, target, detail))

    numeros = iter(range(1, 1000))
    for module in (svc, correctifs_import, routes):
        monkeypatch.setattr(module, "audit", faux_audit)
    monkeypatch.setattr(svc, "audit_scelle", lambda _session, *a, **k: faux_audit(*a, **k))
    monkeypatch.setattr(anti_flood, "audit", faux_audit)
    monkeypatch.setattr(anti_flood, "engine_annexe", engine)
    monkeypatch.setattr(svc, "prochaine_reference", lambda _s, annee: f"TKT-{annee}-{next(numeros):04d}")
    for module in (svc, correctifs_import, service):
        monkeypatch.setattr(module, "utcnow", lambda: LE_22)
    # Le verrou consultatif de PostgreSQL n'existe pas sous SQLite (voie /v1 des reglages).
    connexion = engine.raw_connection()
    connexion.driver_connection.create_function("pg_advisory_xact_lock", 1, lambda _cle: None)
    connexion.close()
    with Session(engine) as s:
        s.add(TicketNature(code="correctif_securite", libelle="Correctif", suivi_correctif=True, actif=True, ordre=10))
        compte = Account(username="tech.test", password_hash="x", role=Role.informatique, actif=True)
        s.add(compte)
        s.commit()
        s.refresh(compte)
    return engine, compte, traces


class AvisDistant:
    """Remplace le telechargement d'un avis seul (creation du ticket) ; les flux restent servis par Sources."""

    def __init__(self, flux):
        self.flux = flux
        self.reponse = _payload_avis_valide(REF)

    async def telecharger(self, url, **options):
        if url.endswith("/feed/"):
            return await self.flux.telecharger(url, **options)
        self.flux.appels.append(url)
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return json.dumps(self.reponse).encode()


@pytest.fixture
def avis_distant(sources, monkeypatch):
    distant = AvisDistant(sources)
    monkeypatch.setattr(certfr, "telecharger_octets", distant.telecharger)
    return distant


def _regler(engine, **champs):
    with Session(engine) as s:
        return svc.sauver_parametres(s, "tech.test", **champs)


def _activer(engine, **champs):
    return _regler(engine, correctif_import_certfr=True, correctif_veille_certfr=True, **champs)


def _enregistre(engine, cle):
    with Session(engine) as s:
        return appsettings.get(s, cle)


def _etat(engine) -> dict:
    return json.loads(_enregistre(engine, service.CLE_ETAT) or "{}")


def _avis(engine, reference=REF) -> CertfrAvisPropose:
    with Session(engine) as s:
        return s.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == reference)).one()


def _tickets(engine) -> list[Ticket]:
    with Session(engine) as s:
        return list(s.exec(select(Ticket)).all())


def _proposer(engine, sources, avis_distant=None, **items):
    """Veille activee, un avis lu le 22/12."""
    _activer(engine)
    sources.avis = _rss(_item(REF, **items))
    assert _lire() is True


def _creer(engine, compte, reference=REF):
    reponse = Response(status_code=201)
    with Session(engine) as s:
        corps = routes.creer_ticket_avis(response=reponse, reference=reference, account=s.merge(compte), session=s)
    return reponse.status_code, corps


def _creer_a_la_main(engine, compte, reference=REF):
    with Session(engine) as s:
        preparation = correctifs_import.preparer(s, reference, cle="compte:1")
        ticket = correctifs_import.creer_ticket_certfr(s, s.merge(compte), preparation)
        s.commit()
        s.refresh(ticket)
        correctifs_import.tracer_creation("tech.test", ticket, preparation)
        return ticket


def _refus(appel, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        appel(*args, **kwargs)
    return exc.value.status_code, exc.value.detail


# --- Reglage d'activation (9.2, 9.3) ---

def test_9_2_activer_sans_import_422_et_rien_ne_change(base):
    engine, _, _ = base
    avant = _regler(engine)
    code, detail = _refus(_regler, engine, correctif_veille_certfr=True, cloture_jours=3)
    assert code == 422 and detail == "L'import des avis CERT-FR est d\u00e9sactiv\u00e9"
    assert _regler(engine) == avant and _enregistre(engine, service.CLE_VEILLE) != "1"


def test_9_2_couper_l_import_et_activer_la_veille_dans_la_meme_demande_422(base):
    engine, _, _ = base
    _regler(engine, correctif_import_certfr=True)
    assert _refus(_regler, engine, correctif_import_certfr=False, correctif_veille_certfr=True)[0] == 422
    assert _regler(engine)["correctif_import_certfr"] is True


def test_activation_avec_l_import_dans_la_meme_demande_tracee(base):
    engine, _, traces = base
    apres = _activer(engine)
    assert apres["correctif_veille_certfr"] is True
    assert "correctif_veille_certfr=False->True" in traces[-1][3] and traces[-1][0] == "tech.test"


def test_9_3_couper_l_import_coupe_la_veille_et_l_audit_le_dit(base):
    engine, _, traces = base
    _activer(engine)
    apres = _regler(engine, correctif_import_certfr=False)
    assert apres["correctif_veille_certfr"] is False and _enregistre(engine, service.CLE_VEILLE) == "0"
    assert "correctif_veille_certfr=True->False" in traces[-1][3]
    assert _regler(engine, correctif_import_certfr=True)["correctif_veille_certfr"] is False


def test_9_2_9_3_meme_regle_par_v1(base):
    engine, _, _ = base
    profil = parametrage_regles.PROFILS_ADMIN[0]

    def regler(item):
        with Session(engine) as s:
            resultat = parametrage_api.modifier_parametres_tickets(s, Scope(GLOBAL), item, profil=profil)
            s.commit()
            return resultat

    with pytest.raises(arrivees.Refus) as refus:
        regler({"correctif_veille_certfr": True})
    assert refus.value.code == 422
    assert regler({"correctif_import_certfr": True, "correctif_veille_certfr": True})["correctif_veille_certfr"] is True
    coupe = regler({"correctif_import_certfr": False})
    assert coupe["correctif_veille_certfr"] is False and "correctif_veille_certfr=True->False" in coupe["diffs"]


def test_chaque_activation_repart_de_zero_une_demande_identique_non(base, sources, monkeypatch):
    engine, _, _ = base
    _activer(engine)
    _lire()
    lu = _etat(engine)
    _regler(engine, correctif_veille_certfr=True)
    assert _etat(engine) == lu
    _regler(engine, correctif_veille_certfr=False)
    plus_tard = LE_22 + timedelta(days=2)
    monkeypatch.setattr(service, "utcnow", lambda: plus_tard)
    _regler(engine, correctif_veille_certfr=True)
    assert _etat(engine) == {"activee_le": plus_tard.isoformat()}


# --- Adresse reglee (9.15) et references deja sur un ticket (9.5) ---

def test_9_15_la_veille_lit_et_lie_sur_l_adresse_reglee(base, sources):
    engine, _, _ = base
    _activer(engine, correctif_certfr_hote=HOTE)
    sources.avis = _rss(_item(REF, lien=f"https://autre.exemple.test/avis/{REF}/"))
    _lire()
    assert sorted(sources.appels) == [f"https://{HOTE}/alerte/feed/", f"https://{HOTE}/avis/feed/"]
    assert _lister(engine)["lignes"][0]["lien"] == f"https://{HOTE}/avis/{REF}/"
    sources.avis = _rss(_item("CERTFR-2026-AVI-9005"))
    _lire(LE_22 + timedelta(hours=7))
    assert _lister(engine, quand=LE_22 + timedelta(hours=7))["veille"]["non_lus"]["url_liste"] == f"https://{HOTE}/avis/"


def test_9_5_reference_deja_sur_un_ticket_jamais_proposee(base, sources, avis_distant):
    engine, compte, _ = base
    _activer(engine)
    _creer_a_la_main(engine, compte)
    sources.avis = _rss(_item(REF), _item("CERTFR-2026-AVI-9002"))
    _lire()
    assert _references(engine) == ["CERTFR-2026-AVI-9002"]


def test_9_5_un_avis_insere_entre_temps_ne_fait_pas_echouer_la_lecture(base, sources, monkeypatch):
    engine, _, _ = base
    _proposer(engine, sources)
    monkeypatch.setattr(certfr_veille, "selectionner_nouvelles_entrees", lambda entrees, **_o: tuple(entrees))
    assert _lire(LE_22 + timedelta(hours=7)) is True
    assert sorted(_references(engine)) == ["CERTFR-2026-ALE-001", REF]


# --- Passage automatique a ticket_cree ---

def test_ticket_cree_a_la_main_passe_la_proposition_a_ticket_cree(base, sources, avis_distant):
    engine, compte, traces = base
    _proposer(engine, sources)
    ticket = _creer_a_la_main(engine, compte)
    avis = _avis(engine)
    assert (avis.statut, avis.ticket_id, avis.traite_par_account_id, avis.traite_le) == (
        "ticket_cree", ticket.id, compte.id, LE_22)


def test_un_avis_ecarte_reste_ecarte_quand_le_ticket_est_cree_a_la_main(base, sources, avis_distant):
    engine, compte, _ = base
    _proposer(engine, sources)
    with Session(engine) as s:
        service.ecarter(s, [REF], compte.id, maintenant=LE_22)
        s.commit()
    _creer_a_la_main(engine, compte)
    assert (_avis(engine).statut, _avis(engine).ticket_id) == ("ecarte", None)


# --- Creer le ticket (9.7 a 9.9) ---

def test_creation_depuis_l_avis(base, sources, avis_distant):
    engine, compte, _ = base
    _proposer(engine, sources)
    code, corps = _creer(engine, compte)
    ticket = _tickets(engine)[0]
    assert code == 201 and corps == {"ticket_id": ticket.id, "reference": ticket.reference,
                                     "echeance": date(2027, 1, 5), "avis_importe": True,
                                     "statut": "nouveau", "suivi_actif": True}
    assert ticket.nature_code == "correctif_securite" and _avis(engine).statut == "ticket_cree"
    assert _references(engine) == []


def test_9_7_le_delai_court_depuis_l_ouverture_pas_la_publication(base, sources, avis_distant, monkeypatch):
    engine, compte, _ = base
    _activer(engine)
    with Session(engine) as s:
        s.add(CertfrAvisPropose(reference=REF, type="avis", titre="DEMO", publie_le=date(2026, 12, 10), lu_le=LE_22))
        s.commit()
    assert _creer(engine, compte)[1]["echeance"] == date(2027, 1, 5)


def test_9_8_second_clic_409_un_seul_ticket(base, sources, avis_distant):
    engine, compte, _ = base
    _proposer(engine, sources)
    _creer(engine, compte)
    assert _refus(_creer, engine, compte) == (409, "Cet avis a d\u00e9j\u00e0 \u00e9t\u00e9 trait\u00e9")
    assert len(_tickets(engine)) == 1


def test_9_8_avis_traite_pendant_la_lecture_de_l_avis_409_sans_second_ticket(base, sources, avis_distant, monkeypatch):
    engine, compte, _ = base
    _proposer(engine, sources)
    preparer = correctifs_import.preparer

    def preparer_puis_clic_concurrent(*args, **kwargs):
        preparation = preparer(*args, **kwargs)
        monkeypatch.setattr(correctifs_import, "preparer", preparer)
        _creer(engine, compte)
        return preparation

    monkeypatch.setattr(correctifs_import, "preparer", preparer_puis_clic_concurrent)
    assert _refus(_creer, engine, compte)[0] == 409
    assert len(_tickets(engine)) == 1


def test_9_9_avis_injoignable_ticket_cree_avec_le_lien(base, sources, avis_distant):
    engine, compte, _ = base
    _proposer(engine, sources)
    avis_distant.reponse = certfr.CertFrInjoignableError()
    code, corps = _creer(engine, compte)
    assert code == 201 and corps["avis_importe"] is False
    with Session(engine) as s:
        fiche = s.exec(select(TicketCorrectif).where(TicketCorrectif.ticket_id == corps["ticket_id"])).one()
    assert fiche.lien == f"https://cert.cyber.gouv.fr/avis/{REF}/" and fiche.reference_certfr == REF


def test_creation_refusee_avis_inconnu_ecarte_ou_sans_nature(base, sources, avis_distant):
    engine, compte, _ = base
    _proposer(engine, sources)
    assert _refus(_creer, engine, compte, "CERTFR-2026-AVI-8000") == (404, "Avis introuvable")
    with Session(engine) as s:
        nature = s.exec(select(TicketNature)).one()
        nature.actif = False
        s.add(nature)
        s.commit()
    assert _refus(_creer, engine, compte)[0] == 409 and _avis(engine).statut == "a_valider"
    with Session(engine) as s:
        service.ecarter(s, [REF], compte.id, maintenant=LE_22)
        s.commit()
    assert _refus(_creer, engine, compte) == (409, "Cet avis a d\u00e9j\u00e0 \u00e9t\u00e9 trait\u00e9")
    assert _tickets(engine) == []


def test_ecarte_ticket_a_la_main_retabli_puis_creer_rend_le_ticket_existant(base, sources, avis_distant):
    engine, compte, traces = base
    _proposer(engine, sources)
    with Session(engine) as s:
        service.ecarter(s, [REF], compte.id, maintenant=LE_22)
        s.commit()
    existant = _creer_a_la_main(engine, compte)
    with Session(engine) as s:
        service.retablir(s, [REF])
        s.commit()
    appels = len(sources.appels)
    code, corps = _creer(engine, compte)
    assert code == 200 and (corps["ticket_id"], corps["reference"]) == (existant.id, existant.reference)
    assert len(_tickets(engine)) == 1 and len(sources.appels) == appels
    assert (_avis(engine).statut, _avis(engine).ticket_id) == ("ticket_cree", existant.id)
    assert traces[-1] == ("tech.test", "certfr_avis_ticket_existant", REF, existant.reference)


# --- Droits (9.10) et audit (9.24) ---

@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_9_10_creation_404_pour_les_autres_roles(role):
    route = next(r for r in routes.router.routes if r.path == "/correctifs/avis/{reference}/ticket")
    garde = next(d.call for d in route.dependant.dependencies if d.name == "account")
    assert route.methods == {"POST"}
    assert _refus(garde, Account(username="demo", password_hash="x", role=Role(role))) == (404, "Not Found")


def test_9_24_ticket_cree_audit_avec_auteur_et_reference_sans_titre(base, sources, avis_distant):
    engine, compte, traces = base
    _proposer(engine, sources, titre="DEMO-TITRE")
    avis_distant.reponse = certfr.CertFrInjoignableError()
    _, corps = _creer(engine, compte)
    creation = next(t for t in traces if t[1] == "ticket_creation")
    assert creation[0] == "tech.test" and creation[2] == corps["reference"] and f"avis={REF}" in creation[3]
    assert "DEMO-TITRE" not in repr(traces)


# --- Ticket deja existant pour la reference : annule, ferme ou sorti du suivi (relecture T2) ---

def _ticket_puis_etat(engine, compte, *, statut=None, suivi_actif=None):
    """Avis ecarte, saisi a la main, mis dans l'etat voulu, puis retabli : la proposition est de nouveau a valider."""
    with Session(engine) as s:
        service.ecarter(s, [REF], compte.id, maintenant=LE_22)
        s.commit()
    ticket = _creer_a_la_main(engine, compte)
    with Session(engine) as s:
        if statut:
            s.get(Ticket, ticket.id).statut = statut
        if suivi_actif is not None:
            s.get(TicketCorrectif, ticket.id).actif = suivi_actif
        s.commit()
        service.retablir(s, [REF])
        s.commit()
    return ticket


def test_seul_ticket_annule_un_nouveau_ticket_est_cree(base, sources, avis_distant):
    engine, compte, _ = base
    _proposer(engine, sources)
    annule = _ticket_puis_etat(engine, compte, statut="annule")
    code, corps = _creer(engine, compte)
    assert code == 201 and corps["ticket_id"] != annule.id and len(_tickets(engine)) == 2
    assert corps["statut"] == "nouveau" and corps["suivi_actif"] is True
    assert (_avis(engine).statut, _avis(engine).ticket_id) == ("ticket_cree", corps["ticket_id"])


@pytest.mark.parametrize("etat, attendu", [
    ({"statut": "ferme"}, ("ferme", True)),
    ({"suivi_actif": False}, ("nouveau", False)),
])
def test_ticket_ferme_ou_sorti_du_suivi_rendu_avec_son_statut(base, sources, avis_distant, etat, attendu):
    engine, compte, _ = base
    _proposer(engine, sources)
    existant = _ticket_puis_etat(engine, compte, **etat)
    code, corps = _creer(engine, compte)
    assert code == 200 and corps["ticket_id"] == existant.id and len(_tickets(engine)) == 1
    assert (corps["statut"], corps["suivi_actif"]) == attendu


def test_ticket_annule_entre_le_controle_et_le_verrou_un_nouveau_ticket(base, sources, avis_distant, monkeypatch):
    engine, compte, _ = base
    _proposer(engine, sources)
    annule = _ticket_puis_etat(engine, compte)
    portant = service._ticket_portant

    def voir_puis_annuler(session, reference):
        trouve = portant(session, reference)
        monkeypatch.setattr(service, "_ticket_portant", portant)
        with Session(engine) as s:
            s.get(Ticket, annule.id).statut = "annule"
            s.commit()
        return trouve

    monkeypatch.setattr(service, "_ticket_portant", voir_puis_annuler)
    code, corps = _creer(engine, compte)
    assert code == 201 and corps["ticket_id"] != annule.id and len(_tickets(engine)) == 2


def test_reactivation_pendant_l_appel_la_lecture_perimee_est_abandonnee(base, sources, monkeypatch):
    engine, _, _ = base
    _activer(engine)
    activations = []

    def couper_puis_reactiver():
        _regler(engine, correctif_veille_certfr=False)
        monkeypatch.setattr(service, "utcnow", lambda: LE_22 + timedelta(minutes=1))  # la fixture fige l'horloge
        _regler(engine, correctif_veille_certfr=True)
        activations.append(_etat(engine)["activee_le"])

    sources.avis = _rss(_item(REF))
    sources.pendant_appel = couper_puis_reactiver
    assert _lire() is False
    assert _etat(engine) == {"activee_le": activations[-1]}
    with Session(engine) as s:
        assert s.exec(select(CertfrAvisPropose)).all() == []


# --- Produits suivis (lot 9d) ---

def test_9d_3_51_mots_ou_un_seul_caractere_422_et_rien_ne_change(base):
    engine, _, _ = base
    _regler(engine, correctif_veille_mots=["demo"])
    for mots in ([f"mot {n}" for n in range(51)], ["a"]):
        code, detail = _refus(_regler, engine, correctif_veille_mots=mots, cloture_jours=3)
        assert (code, detail) == (422, svc.MOTS_VEILLE_REFUSES)
    apres = _regler(engine)
    assert apres["correctif_veille_mots"] == ["demo"] and apres["cloture_auto_jours"] != 3


def test_9d_audit_le_nombre_de_mots_jamais_les_mots(base):
    engine, _, traces = base
    _regler(engine, correctif_veille_mots=["zzproduit a", "zzproduit b"])
    assert "correctif_veille_mots=0->2 mots" in traces[-1][3]
    _regler(engine, correctif_veille_mots=["zzproduit a", "zzproduit c"])
    assert "correctif_veille_mots=2->2 mots" in traces[-1][3]
    _regler(engine, correctif_veille_mots=[])
    assert "correctif_veille_mots=2->0 mots" in traces[-1][3]
    _regler(engine, cloture_jours=4)
    assert "correctif_veille_mots" not in traces[-1][3]
    assert "zzproduit" not in repr(traces)


def test_9d_3_meme_regle_par_v1_sans_mot_dans_les_differences(base):
    engine, _, _ = base
    profil = parametrage_regles.PROFILS_ADMIN[0]

    def regler(item):
        with Session(engine) as s:
            resultat = parametrage_api.modifier_parametres_tickets(s, Scope(GLOBAL), item, profil=profil)
            s.commit()
            return resultat

    with pytest.raises(arrivees.Refus) as refus:
        regler({"correctif_veille_mots": ["a"]})
    assert refus.value.code == 422
    pose = regler({"correctif_veille_mots": ["zzproduit a"]})
    assert pose["correctif_veille_mots"] == ["zzproduit a"]
    assert "correctif_veille_mots=0->1 mots" in pose["diffs"] and "zzproduit" not in pose["diffs"]


@pytest.mark.parametrize("droits,visibles", [(("parametrage_lecture",), False),
                                             (("parametrage_lecture", "parametrage_ecriture"), True)])
def test_9d_v1_les_mots_ne_sont_rendus_qu_a_qui_regle_la_veille(base, droits, visibles):
    from types import SimpleNamespace

    from app.routers import api_v1

    engine, _, _ = base
    _regler(engine, correctif_veille_mots=["zzproduit a"])
    auth = SimpleNamespace(need=lambda _d: None, has=lambda d: d in droits, scope=Scope(GLOBAL))
    with Session(engine) as s:
        lu = api_v1.lire_parametres_tickets_v1(auth=auth, session=s)
    assert lu["correctif_veille_mots"] == (["zzproduit a"] if visibles else None)
