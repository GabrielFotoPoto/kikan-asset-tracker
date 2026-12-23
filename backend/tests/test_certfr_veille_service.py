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

"""Veille CERT-FR, lot 9b : lecture planifiee, avis proposes, ecarter/retablir, accueil, purge et droits.
SQLite memoire, flux fictifs, aucun appel reseau. ASCII strict.
"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import appsettings, certfr, certfr_veille_service as service, reminders  # noqa: E402
from app.accueil_service import compteurs_accueil  # noqa: E402
from app.models import Account, CertfrAvisPropose, Role, Ticket  # noqa: E402
from app.routers import certfr_veille as routes  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402

LE_22 = datetime(2026, 12, 22, 9, 0)
PUB_18 = "Fri, 18 Dec 2026 00:00:00 +0000"
PUB_22 = "Tue, 22 Dec 2026 00:00:00 +0000"
TOUT_STATUT = ("a_valider", "ecarte")


def _item(ref, pub=PUB_22, titre="DEMO avis", resume="DEMO resume", lien=None):
    type_doc = "alerte" if "-ALE-" in ref else "avis"
    lien = lien or f"https://www.cert.cyber.gouv.fr/{type_doc}/{ref}/"
    return (f"<item><title>{titre}</title><link>{lien}</link><description>{resume}</description>"
            f"<pubDate>{pub}</pubDate></item>")


def _rss(*items):
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>{"".join(items)}</channel></rss>'.encode()


ALERTE_STABLE = _rss(_item("CERTFR-2026-ALE-001", PUB_18))


class Sources:
    """Remplace le transport : un contenu (octets) ou une erreur par type de flux, et le journal des appels."""

    def __init__(self):
        self.avis = _rss(_item("CERTFR-2026-AVI-9001"))
        self.alerte = ALERTE_STABLE
        self.appels = []
        self.sessions_ouvertes_pendant_appel = []
        self.pendant_appel = None

    async def telecharger(self, url, **_options):
        self.appels.append(url)
        self.sessions_ouvertes_pendant_appel.append(_SessionComptee.ouvertes)
        if self.pendant_appel:
            self.pendant_appel()
            self.pendant_appel = None
        contenu = self.alerte if "/alerte/" in url else self.avis
        if isinstance(contenu, Exception):
            raise contenu
        return contenu


class _SessionComptee(Session):
    ouvertes = 0

    def __enter__(self):
        _SessionComptee.ouvertes += 1
        return super().__enter__()

    def __exit__(self, *exc):
        _SessionComptee.ouvertes -= 1
        return super().__exit__(*exc)


@contextmanager
def _verrou_libre(_cle):
    yield True


@contextmanager
def _verrou_pris(_cle):
    yield False


@pytest.fixture
def engine(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(service, "engine", eng)
    monkeypatch.setattr(service, "Session", _SessionComptee)
    monkeypatch.setattr(service, "verrou_unique", _verrou_libre)
    return eng


@pytest.fixture
def sources(monkeypatch):
    faux = Sources()
    monkeypatch.setattr(certfr, "telecharger_octets", faux.telecharger)
    return faux


@pytest.fixture
def active(engine):
    """Veille active : l'import et la veille sont regles en base."""
    with Session(engine) as s:
        appsettings.put(s, "correctif_import_certfr", "1")
        appsettings.put(s, service.CLE_VEILLE, "1")
        s.commit()


def _lire(quand=LE_22):
    return service.lire_si_due(quand)


def _lister(engine, statut="a_valider", quand=LE_22, limit=50, offset=0):
    with Session(engine) as s:
        return service.lister(s, statut, limit=limit, offset=offset, maintenant=quand)


def _references(engine, statut="a_valider", quand=LE_22):
    return [ligne["reference"] for ligne in _lister(engine, statut, quand)["lignes"]]


def _nombre_en_base(engine):
    with Session(engine) as s:
        return len(s.exec(select(CertfrAvisPropose)).all())


def _compte(engine, role="informatique"):
    with Session(engine) as s:
        compte = Account(username=f"demo-{role}", password_hash="x", role=Role(role))
        s.add(compte)
        s.commit()
        s.refresh(compte)
        return compte


# --- Desactivee par defaut (9.1) ---

def test_installation_neuve_aucun_appel(engine, sources):
    service.passage_planifie(LE_22)
    assert sources.appels == []
    assert _lister(engine)["veille"]["active"] is False


def test_veille_ecrite_en_base_sans_l_import_reste_inactive(engine, sources):
    with Session(engine) as s:
        appsettings.put(s, service.CLE_VEILLE, "1")
        s.commit()
        assert service.veille_active(s) is False
    service.passage_planifie(LE_22)
    assert sources.appels == [] and _nombre_en_base(engine) == 0


# --- Lecture et selection ---

def test_seules_les_entrees_depuis_l_activation_sont_proposees(engine, sources, active):
    sources.avis = _rss(_item("CERTFR-2026-AVI-9000", PUB_18), _item("CERTFR-2026-AVI-9001", PUB_22))
    assert _lire() is True
    assert _references(engine) == ["CERTFR-2026-AVI-9001"]


def test_aucune_seconde_proposition_ni_aucun_ticket(engine, sources, active):
    _lire()
    compte = _compte(engine)
    with Session(engine) as s:
        service.ecarter(s, ["CERTFR-2026-AVI-9001"], compte.id, maintenant=LE_22)
        s.commit()
    assert _lire(LE_22 + timedelta(hours=7)) is True
    assert _nombre_en_base(engine) == 1
    assert _references(engine, "ecarte") == ["CERTFR-2026-AVI-9001"]
    with Session(engine) as s:
        assert s.exec(select(Ticket)).all() == []


def test_alertes_d_abord_puis_les_plus_recents_et_pagination(engine, sources, active):
    sources.avis = _rss(_item("CERTFR-2026-AVI-9001"), _item("CERTFR-2026-AVI-9002"))
    sources.alerte = _rss(_item("CERTFR-2026-ALE-002"))
    _lire()
    assert _references(engine) == ["CERTFR-2026-ALE-002", "CERTFR-2026-AVI-9002", "CERTFR-2026-AVI-9001"]
    page = _lister(engine, limit=1, offset=1)
    assert page["total"] == 3 and [x["reference"] for x in page["lignes"]] == ["CERTFR-2026-AVI-9002"]


def test_lien_reconstruit_sur_l_hote_regle(engine, sources, active):
    sources.avis = _rss(_item("CERTFR-2026-AVI-9001", lien="https://autre.exemple.test/avis/CERTFR-2026-AVI-9001/"))
    _lire()
    assert _lister(engine)["lignes"][0]["lien"] == "https://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-9001/"


def test_titre_hostile_reste_du_texte(engine, sources, active):
    titre = "DEMO &lt;script&gt;x&lt;/script&gt; [ici](https://autre.exemple.test) \u202eabc"
    sources.avis = _rss(_item("CERTFR-2026-AVI-9001", titre=titre))
    _lire()
    lu = _lister(engine)["lignes"][0]["titre"]
    # Stocke comme du texte : rien n'est interprete (ni balise ni lien Markdown), seul le caractere bidirectionnel disparait.
    assert lu == "DEMO <script>x</script> [ici](https://autre.exemple.test) abc"


@pytest.mark.parametrize("contenu", [
    b'<?xml version="1.0"?><!DOCTYPE rss SYSTEM "x.dtd"><rss><channel/></rss>',
    b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "b">]><rss><channel>&a;</channel></rss>',
    b'<rss version="2.0"><channel><item>',
    b"<html><body>page</body></html>",
    b'<feed xmlns="http://www.w3.org/2005/Atom"/>',
], ids=["doctype", "entites", "tronque", "html", "racine"])
def test_flux_rejete_rien_d_ecrit_erreur_visible(engine, sources, active, contenu):
    sources.avis = sources.alerte = contenu
    _lire()
    veille = _lister(engine)["veille"]
    assert _nombre_en_base(engine) == 0
    assert veille["erreur"] == "format_inattendu" and veille["derniere_lecture"] is None


@pytest.mark.parametrize("erreur", [
    certfr.ReponseTropVolumineuseCertFrError, certfr.DelaiCertFrError,
    certfr.RedirectionCertFrError, certfr.AdresseRefuseeCertFrError,
], ids=["trop_volumineux", "delai", "redirection", "adresse_privee"])
def test_echec_de_transport_rien_d_ecrit(engine, sources, active, erreur):
    sources.avis = sources.alerte = erreur()
    _lire()
    assert _nombre_en_base(engine) == 0
    assert _lister(engine)["veille"]["erreur"] == erreur.code


def test_un_flux_en_echec_n_empeche_pas_l_autre(engine, sources, active):
    sources.alerte = certfr.CertFrInjoignableError()
    _lire()
    assert _references(engine) == ["CERTFR-2026-AVI-9001"]
    veille = _lister(engine)["veille"]
    assert veille["erreur"] == certfr.CertFrInjoignableError.code and veille["derniere_lecture"] is None


def test_source_en_echec_les_avis_lus_restent(engine, sources, active):
    _lire()
    sources.avis = sources.alerte = certfr.CertFrInjoignableError()
    _lire(LE_22 + timedelta(hours=7))
    vue = _lister(engine)
    assert [x["reference"] for x in vue["lignes"]] == ["CERTFR-2026-AVI-9001"]
    assert vue["veille"]["derniere_lecture"] == LE_22
    assert vue["veille"]["erreur"] == certfr.CertFrInjoignableError.code


# --- Cadence, instance unique, transaction ---

def test_cadence_6_heures_apres_succes_1_heure_apres_echec(engine, sources, active):
    assert _lire() is True
    assert _lire(LE_22 + timedelta(hours=5, minutes=59)) is False
    sources.avis = certfr.CertFrInjoignableError()
    assert _lire(LE_22 + timedelta(hours=6)) is True
    assert _lire(LE_22 + timedelta(hours=6, minutes=59)) is False
    assert _lire(LE_22 + timedelta(hours=7)) is True


def test_verrou_pris_par_une_autre_instance(engine, sources, active, monkeypatch):
    monkeypatch.setattr(service, "verrou_unique", _verrou_pris)
    assert _lire() is False and sources.appels == []


def test_aucune_session_ouverte_pendant_l_appel(engine, sources, active):
    _lire()
    assert sources.sessions_ouvertes_pendant_appel == [0, 0]


def test_desactivee_pendant_l_appel_rien_d_ecrit(engine, sources, active):
    def desactiver():
        with Session(engine) as s:
            appsettings.put(s, service.CLE_VEILLE, "0")
            s.commit()

    sources.pendant_appel = desactiver
    _lire()
    assert _nombre_en_base(engine) == 0


def test_planificateur_passe_la_veille_meme_sans_e_mail(monkeypatch):
    passages = []
    tours = iter([False, True])
    monkeypatch.setattr(reminders._stop, "wait", lambda _s: next(tours))
    monkeypatch.setattr(reminders, "tick", lambda: (_ for _ in ()).throw(RuntimeError("e-mail indisponible")))
    monkeypatch.setattr(reminders.certfr_veille_service, "passage_planifie", lambda: passages.append(1))
    reminders._loop()
    assert passages == [1]


# --- Trou de lecture ---

def test_trou_signale_puis_reduit(engine, sources, active):
    _lire()
    sources.avis = _rss(_item("CERTFR-2026-AVI-9005"))
    _lire(LE_22 + timedelta(hours=7))
    non_lus = _lister(engine, quand=LE_22 + timedelta(hours=7))["veille"]["non_lus"]
    assert non_lus["nombre"] == 3 and non_lus["au_moins"] is False
    assert non_lus["references"] == [f"CERTFR-2026-AVI-{n}" for n in (9002, 9003, 9004)]
    assert non_lus["url_liste"] == "https://cert.cyber.gouv.fr/avis/"
    sources.avis = _rss(_item("CERTFR-2026-AVI-9003"), _item("CERTFR-2026-AVI-9005"))
    _lire(LE_22 + timedelta(hours=14))
    non_lus = _lister(engine, quand=LE_22 + timedelta(hours=14))["veille"]["non_lus"]
    assert non_lus["nombre"] == 2
    assert "CERTFR-2026-AVI-9003" in _references(engine, quand=LE_22 + timedelta(hours=14))


def test_numeros_manques_sous_1000_ecrits_comme_le_cert_fr(engine, sources, active):
    sources.avis = _rss(_item("CERTFR-2026-AVI-0003"))
    _lire()
    sources.avis = _rss(_item("CERTFR-2026-AVI-0006"))
    _lire(LE_22 + timedelta(hours=7))
    non_lus = _lister(engine, quand=LE_22 + timedelta(hours=7))["veille"]["non_lus"]
    assert non_lus["references"] == ["CERTFR-2026-AVI-0004", "CERTFR-2026-AVI-0005"]
    sources.avis = _rss(_item("CERTFR-2026-AVI-0005"), _item("CERTFR-2026-AVI-0006"))
    _lire(LE_22 + timedelta(hours=14))
    non_lus = _lister(engine, quand=LE_22 + timedelta(hours=14))["veille"]["non_lus"]
    assert non_lus["references"] == ["CERTFR-2026-AVI-0004"]


def test_alertes_manquees_en_tete_de_l_apercu(engine, sources, active):
    _lire()
    sources.avis = _rss(_item("CERTFR-2026-AVI-9009"))
    sources.alerte = _rss(_item("CERTFR-2026-ALE-003"))
    _lire(LE_22 + timedelta(hours=7))
    non_lus = _lister(engine, quand=LE_22 + timedelta(hours=7))["veille"]["non_lus"]
    assert non_lus["nombre"] == 8 and non_lus["references"][0] == "CERTFR-2026-ALE-002"
    assert non_lus["url_liste"] == "https://cert.cyber.gouv.fr/alerte/"


def test_trou_masque_apres_7_jours_meme_sans_nouvelle_lecture(engine, sources, active):
    _lire()
    sources.avis = _rss(_item("CERTFR-2026-AVI-9005"))
    _lire(LE_22 + timedelta(hours=7))
    assert _lister(engine, quand=LE_22 + timedelta(days=6))["veille"]["non_lus"]["nombre"] == 3
    assert _lister(engine, quand=LE_22 + timedelta(days=8))["veille"]["non_lus"]["nombre"] == 0


# --- Ecarter et retablir ---

def _trois_avis(engine, sources):
    sources.avis = _rss(*(_item(f"CERTFR-2026-AVI-{n}") for n in (9001, 9002, 9003)))
    _lire()
    return [f"CERTFR-2026-AVI-{n}" for n in (9001, 9002, 9003)]


def test_ecarter_tout_ou_rien(engine, sources, active):
    refs = _trois_avis(engine, sources)
    compte = _compte(engine)
    with Session(engine) as s:
        service.ecarter(s, refs[:1], compte.id, maintenant=LE_22)
        s.commit()
    for demandes, code in ((refs, 409), ([refs[1], "CERTFR-2026-AVI-8000"], 404)):
        with Session(engine) as s, pytest.raises(HTTPException) as refus:
            service.ecarter(s, demandes, compte.id, maintenant=LE_22)
        assert refus.value.status_code == code
    assert sorted(_references(engine)) == refs[1:]


def test_retablir_revient_dans_a_valider(engine, sources, active):
    refs = _trois_avis(engine, sources)
    compte = _compte(engine)
    with Session(engine) as s:
        assert service.ecarter(s, refs[:2], compte.id, maintenant=LE_22) == 2
        s.commit()
    with Session(engine) as s:
        assert service.retablir(s, refs[:1]) == 1
        s.commit()
    with Session(engine) as s:
        ligne = s.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == refs[0])).one()
        assert (ligne.statut, ligne.traite_par_account_id, ligne.traite_le) == ("a_valider", None, None)
    with Session(engine) as s, pytest.raises(HTTPException) as refus:
        service.retablir(s, [refs[0]])
    assert refus.value.status_code == 409


def test_routes_auditent_auteur_et_reference_sans_titre(engine, sources, active, monkeypatch):
    traces = []
    monkeypatch.setattr(routes, "audit", lambda acteur, action, **kw: traces.append((acteur, action, kw)))
    _lire()
    compte = _compte(engine)
    corps = routes.ReferencesIn(references=["CERTFR-2026-AVI-9001"])
    with Session(engine) as s:
        assert routes.ecarter_avis(corps, account=compte, session=s) == {"ecartes": 1}
    with Session(engine) as s:
        assert routes.retablir_avis(corps, account=compte, session=s) == {"retablis": 1}
    assert [(a, b, c["target"]) for a, b, c in traces] == [
        ("demo-informatique", "certfr_avis_ecarte", "CERTFR-2026-AVI-9001"),
        ("demo-informatique", "certfr_avis_retabli", "CERTFR-2026-AVI-9001"),
    ]
    assert "DEMO" not in repr(traces)


@pytest.mark.parametrize("corps", [[], ["CERTFR-2026-AVI-9001"] * 101, ["x"], ["certfr-2026-avi-9001/../"]])
def test_corps_refuse(corps):
    with pytest.raises(ValueError):
        routes.ReferencesIn(references=corps)


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
@pytest.mark.parametrize("chemin,methode", [
    ("/correctifs/avis", "GET"), ("/correctifs/avis/ecarter", "POST"), ("/correctifs/avis/retablir", "POST"),
])
def test_autres_roles_404(engine, role, chemin, methode):
    route = next(r for r in routes.router.routes if r.path == chemin and methode in r.methods)
    garde = next(d.call for d in route.dependant.dependencies if d.name == "account")
    with pytest.raises(HTTPException) as refus:
        garde(Account(username="demo", password_hash="x", role=Role(role)))
    assert (refus.value.status_code, refus.value.detail) == (404, "Not Found")


# --- Accueil ---

def _compteurs(engine, quand=LE_22, role="informatique"):
    with Session(engine) as s:
        return compteurs_accueil(s, Scope(GLOBAL), role, aujourd_hui=date(2026, 12, 22), maintenant=quand)


def test_accueil_avis_a_valider_pour_l_informatique_seule(engine, sources, active):
    assert "avis_a_valider" not in _compteurs(engine)
    _lire()
    assert _compteurs(engine)["avis_a_valider"] == 1
    for role in ("rh", "lecture"):
        cles = _compteurs(engine, role=role)
        assert "avis_a_valider" not in cles and "veille_jours_sans_lecture" not in cles


def test_accueil_veille_sans_lecture_apres_48_heures(engine, sources, active):
    _lire()
    sources.avis = sources.alerte = certfr.CertFrInjoignableError()
    _lire(LE_22 + timedelta(hours=7))
    assert "veille_jours_sans_lecture" not in _compteurs(engine, LE_22 + timedelta(hours=47))
    assert _compteurs(engine, LE_22 + timedelta(hours=49))["veille_jours_sans_lecture"] == 2
    sources.avis, sources.alerte = _rss(_item("CERTFR-2026-AVI-9001")), ALERTE_STABLE
    _lire(LE_22 + timedelta(hours=50))
    assert "veille_jours_sans_lecture" not in _compteurs(engine, LE_22 + timedelta(hours=51))


def test_accueil_jamais_lu_compte_depuis_la_premiere_tentative(engine, sources, active):
    sources.avis = sources.alerte = certfr.CertFrInjoignableError()
    _lire()
    _lire(LE_22 + timedelta(days=3))
    assert _compteurs(engine, LE_22 + timedelta(days=3))["veille_jours_sans_lecture"] == 3


def test_accueil_rien_sur_la_lecture_si_veille_inactive(engine):
    assert "veille_jours_sans_lecture" not in _compteurs(engine, LE_22 + timedelta(days=30))


# --- Purge ---

def test_purge_90_jours_meme_veille_desactivee_sans_nouvelle_proposition(engine, sources, active):
    refs = _trois_avis(engine, sources)
    compte = _compte(engine)
    with Session(engine) as s:
        service.ecarter(s, refs[:2], compte.id, maintenant=LE_22)
        appsettings.put(s, service.CLE_VEILLE, "0")
        s.commit()
    service.passage_planifie(LE_22 + timedelta(days=90))
    assert _nombre_en_base(engine) == 3
    service.passage_planifie(LE_22 + timedelta(days=91))
    assert _references(engine) == refs[2:] and _nombre_en_base(engine) == 1
    with Session(engine) as s:
        appsettings.put(s, service.CLE_VEILLE, "1")
        s.commit()
    service.passage_planifie(LE_22 + timedelta(days=92))
    assert _nombre_en_base(engine) == 1


# --- Produits suivis (lot 9d) ---

def _suivre(engine, *mots):
    with Session(engine) as s:
        appsettings.put(s, "correctif_veille_mots", json.dumps(list(mots)))
        s.commit()


def test_9d_1_avis_non_retenu_jamais_enregistre_seul_leur_nombre(engine, sources, active):
    _suivre(engine, "demo")
    sources.avis = _rss(_item("CERTFR-2026-AVI-9001", titre="Produit D\u00c9MO", resume=""),
                        _item("CERTFR-2026-AVI-9002", titre="Autre produit", resume=""))
    sources.alerte = _rss(_item("CERTFR-2026-ALE-002", titre="Autre produit", resume=""))
    _lire()
    assert sorted(_references(engine)) == ["CERTFR-2026-ALE-002", "CERTFR-2026-AVI-9001"]
    assert _nombre_en_base(engine) == 2
    assert _lister(engine)["veille"]["ignores"] == 1
    # Le meme flux relu : l'avis est ecarte de nouveau, compte une fois par lecture, et n'est pas un numero manque.
    _lire(LE_22 + timedelta(hours=7))
    veille = _lister(engine)["veille"]
    assert (veille["ignores"], veille["non_lus"]["nombre"]) == (1, 0)


def test_9d_2_liste_vide_tout_est_propose(engine, sources, active):
    _suivre(engine)
    sources.avis = _rss(_item("CERTFR-2026-AVI-9001", titre="Autre produit", resume=""))
    _lire()
    assert "CERTFR-2026-AVI-9001" in _references(engine)
    assert _lister(engine)["veille"]["ignores"] == 0


def test_9d_compte_garde_si_le_flux_des_avis_echoue(engine, sources, active):
    _suivre(engine, "demo")
    sources.avis = _rss(_item("CERTFR-2026-AVI-9002", titre="Autre produit", resume=""))
    _lire()
    sources.avis = certfr.CertFrInjoignableError()
    _lire(LE_22 + timedelta(hours=7))
    assert _lister(engine)["veille"]["ignores"] == 1


def test_9d_aucun_mot_dans_les_journaux(engine, sources, active, caplog):
    _suivre(engine, "zzproduitsecret")
    sources.avis = certfr.CertFrInjoignableError()
    with caplog.at_level("DEBUG"):
        service.passage_planifie(LE_22)
    assert "zzproduitsecret" not in caplog.text
