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
"""Etape 3 du lot T2 : creation d'un ticket de correctif avec import de l'avis CERT-FR, adresse reglable, actualisation,
exploitation active et droits. SQLite memoire, serveur local ou transport factice : aucun appel reseau reel. ASCII strict.
"""
from datetime import date, datetime, timedelta
import json
import os
import secrets
import socket

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import anti_flood, appsettings, certfr, confirmation_regles, correctifs, correctifs_import, netguard, plafond_tickets  # noqa: E402
from app import tickets as svc  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.models import Account, ApiToken, ExternalLink, Role, Ticket, TicketCorrectif, TicketNature  # noqa: E402
from app.routers import api_v1, correctifs as routes, tickets as routeur_tickets  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_certfr import _FauxServeurCertFr, _brancher_serveur_local, _payload_avis_valide  # noqa: E402
from tests.test_correctifs_nature_delais import doubler_file_du_correctif, session_db as base_correctifs  # noqa: E402,F401

OUVERTURE = datetime(2026, 12, 18, 10, 0, 0)
REF = "CERTFR-2026-AVI-1746"
CLE = "compte:1"


class Transport:
    """Remplace le telechargement : un avis (dict), des octets ou une erreur, et le journal des appels."""

    def __init__(self, session):
        self.session = session
        self.reponse = _payload_avis_valide(REF)
        self.appels: list[str] = []
        self.transaction_ouverte: list[bool] = []

    async def telecharger(self, url, **_options):
        self.appels.append(url)
        self.transaction_ouverte.append(self.session.in_transaction())
        if isinstance(self.reponse, Exception):
            raise self.reponse
        if isinstance(self.reponse, bytes):
            return self.reponse
        return json.dumps(self.reponse).encode()


@pytest.fixture()
def base(base_correctifs, monkeypatch):  # noqa: F811
    s, acc, audits = base_correctifs
    monkeypatch.setattr(svc, "utcnow", lambda: OUVERTURE)
    for module in (correctifs, correctifs_import, routes, routeur_tickets, api_v1):
        if hasattr(module, "audit"):
            monkeypatch.setattr(module, "audit", svc.audit)
    doubler_file_du_correctif(monkeypatch, correctifs, svc.audit)
    monkeypatch.setattr(anti_flood, "engine_annexe", s.get_bind())
    monkeypatch.setattr(anti_flood, "audit", svc.audit)
    s.refresh(acc)
    return s, acc, audits


@pytest.fixture()
def source(base, monkeypatch):
    transport = Transport(base[0])
    monkeypatch.setattr(certfr, "telecharger_octets", transport.telecharger)
    return transport


def _regler(session, *, actif=True, hote=None):
    appsettings.put(session, svc.CORRECTIF_IMPORT_KEY, "1" if actif else "0")
    if hote:
        appsettings.put(session, svc.CORRECTIF_HOTE_KEY, hote)
    session.commit()


def _creer(session, account, saisie=REF, **options):
    preparation = correctifs_import.preparer(session, saisie, cle=CLE)
    ticket = correctifs_import.creer_ticket_certfr(session, account, preparation, **options)
    session.commit()
    session.refresh(ticket)
    return ticket, preparation


def _ligne(session, ticket_id):
    return session.exec(select(TicketCorrectif).where(TicketCorrectif.ticket_id == ticket_id)
                        .execution_options(populate_existing=True)).one()


def _actualiser(session, ticket, *, appliquer=False, empreinte=None):
    return correctifs.actualiser(session, ticket.id, appliquer=appliquer, empreinte=empreinte, acteur="tech.test", cle=CLE)


def _refus(appel, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        appel(*args, **kwargs)
    return exc.value.status_code, exc.value.detail


# --- Reglage d'activation et apercu ---

def test_reference_refusee_dit_de_coller_la_reference_seule(base, source):
    s, acc, _ = base
    _, detail = _refus(correctifs_import.apercu, s, "Voir https://cert.cyber.gouv.fr/avis/", cle=CLE)
    assert detail == correctifs_import.REFERENCE_REFUSEE
    assert detail.endswith("collez la r\u00e9f\u00e9rence seule.")


def test_import_desactive_par_defaut_aucun_appel(base, source):
    s, acc, _ = base
    assert svc.charger_parametres(s)["correctif_import_certfr"] is False
    apercu = correctifs_import.apercu(s, REF, cle=CLE)
    assert apercu["import_actif"] is False and apercu["avis"] is None and source.appels == []


def test_import_desactive_la_creation_garde_le_lien_seul(base, source):
    s, acc, _ = base
    ticket, preparation = _creer(s, acc)
    cor = _ligne(s, ticket.id)
    assert source.appels == [] and preparation.erreur is None
    assert cor.lien == f"https://cert.cyber.gouv.fr/avis/{REF}/" and cor.reference_certfr == REF
    assert cor.avis_copie is None and cor.avis_copie_le is None and ticket.titre == f"Avis {REF}"


def test_apercu_montre_les_champs_sans_rien_ecrire(base, source):
    s, acc, audits = base
    _regler(s)
    apercu = correctifs_import.apercu(s, REF, cle=CLE)
    assert apercu["reference"] == REF and apercu["erreur"] is None
    assert apercu["avis"]["titre"].startswith("Multiples vulnerabilites")
    assert apercu["avis"]["cves"] == ["CVE-2026-99001", "CVE-2026-99002"]
    assert s.exec(select(Ticket)).all() == [] and s.exec(select(TicketCorrectif)).all() == [] and audits == []


@pytest.mark.parametrize("saisie", [
    "CERTFR-26-AVI-1", "n'importe quoi", "", "https://autre.exemple.test/avis/CERTFR-2026-AVI-1746/",
    "http://cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/", "https://127.0.0.1/avis/CERTFR-2026-AVI-1746/",
    "https://u:p@cert.cyber.gouv.fr/avis/CERTFR-2026-AVI-1746/",
])
def test_reference_refusee_sans_appel_sortant(base, source, saisie):
    s, acc, _ = base
    _regler(s)
    assert _refus(correctifs_import.apercu, s, saisie, cle=CLE)[0] == 422
    assert _refus(correctifs_import.preparer, s, saisie, cle=CLE)[0] == 422
    assert source.appels == []


def test_contenu_distant_reste_du_texte_et_lien_non_https_non_cliquable(base, source):
    s, acc, _ = base
    _regler(s)
    source.reponse = {**_payload_avis_valide(REF), "title": "<img src=x onerror=alert(1)> Avis"}
    avis = correctifs_import.apercu(s, REF, cle=CLE)["avis"]
    assert avis["titre"] == "<img src=x onerror=alert(1)> Avis" and "content" not in avis
    assert [(l["url"].split(":")[0], l["cliquable"]) for l in avis["liens"]] == [
        ("https", True), ("http", False), ("javascript", False)]


def test_champ_absent_vide_et_signale(base, source):
    s, acc, _ = base
    _regler(s)
    source.reponse = {"reference": REF, "title": "Avis ZZ"}
    avis = correctifs_import.apercu(s, REF, cle=CLE)["avis"]
    assert avis["resume"] == "" and avis["cves"] == [] and {"resume", "cves", "produits", "risques"} <= set(avis["champs_manquants"])


# --- Creation ---

def test_creation_avec_import_copie_datee_hors_transaction(base, source, monkeypatch):
    s, acc, audits = base
    _regler(s)
    monkeypatch.setattr(correctifs_import, "utcnow", lambda: OUVERTURE)
    ticket, preparation = _creer(s, acc)
    cor = _ligne(s, ticket.id)
    assert source.transaction_ouverte == [False], "aucune transaction ouverte pendant l'appel reseau"
    assert ticket.nature_code == "correctif_securite" and ticket.titre.startswith("Multiples vulnerabilites")
    assert ticket.canal == "it" and ticket.entite_id is None
    assert cor.reference_certfr == REF and cor.avis_copie_le == OUVERTURE
    assert json.loads(cor.avis_copie)["cves"] == ["CVE-2026-99001", "CVE-2026-99002"]
    assert cor.lien == f"https://cert.cyber.gouv.fr/avis/{REF}/" and cor.importance_choisie is None
    assert cor.echeance_le == date(2026, 12, 18) + timedelta(days=14)


def test_titre_saisi_prioritaire_et_titre_long_coupe(base, source):
    s, acc, _ = base
    _regler(s)
    assert _creer(s, acc, titre="ZZ Titre choisi")[0].titre == "ZZ Titre choisi"
    source.reponse = {**_payload_avis_valide(REF), "title": "T" * 300}
    assert len(_creer(s, acc)[0].titre) == 200


def test_creation_sans_nature_avec_suivi_409_sans_appel(base, source):
    s, acc, _ = base
    _regler(s)
    nature = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    nature.actif = False
    s.add(nature)
    s.commit()
    assert _refus(correctifs_import.preparer, s, REF, cle=CLE)[0] == 409
    assert source.appels == []


@pytest.mark.parametrize("erreur, code", [
    (certfr.AvisIntrouvableCertFrError(), "introuvable"),
    (certfr.CertFrInjoignableError(), "injoignable"),
    (certfr.DelaiCertFrError(), "injoignable"),
    (certfr.ReponseTropVolumineuseCertFrError(), "format"),
    (certfr.TypeReponseCertFrError(), "format"),
    (certfr.RedirectionCertFrError(autre_hote=True), "redirection_hote"),
    (certfr.RedirectionCertFrError(autre_hote=False), "introuvable"),
    (b"pas du json", "format"),
])
def test_avis_non_lu_le_ticket_est_cree_avec_le_lien(base, source, erreur, code):
    s, acc, _ = base
    _regler(s)
    source.reponse = erreur
    ticket, preparation = _creer(s, acc)
    cor = _ligne(s, ticket.id)
    assert preparation.erreur == code and cor.avis_copie is None
    assert cor.lien == f"https://cert.cyber.gouv.fr/avis/{REF}/" and cor.reference_certfr == REF


def test_traces_d_import_avec_la_reference_seulement(base, source):
    s, acc, audits = base
    _regler(s)
    ticket, preparation = _creer(s, acc)
    audits.clear()
    correctifs_import.tracer_creation("tech.test", ticket, preparation)
    assert [(a["action"], a["target"], a["detail"]) for a in audits] == [
        ("ticket_creation", ticket.reference, f"nature=correctif_securite criticite=moyenne avis={REF}"),
        ("ticket_correctif_avis_import", ticket.reference, REF)]


# --- Adresse reglable et securite de l'appel sortant ---

def test_adresse_par_defaut_puis_reglee_seule_appelee_et_anciens_liens_acceptes(base, source):
    s, acc, _ = base
    _regler(s)
    correctifs_import.apercu(s, REF, cle=CLE)
    assert source.appels == [f"https://cert.cyber.gouv.fr/avis/{REF}/json/"]
    _regler(s, hote="cert.exemple.org")
    for ancien in ("www.cert.ssi.gouv.fr", "cert.cyber.gouv.fr", "cert.exemple.org"):
        source.appels.clear()
        apercu = correctifs_import.apercu(s, f"https://{ancien}/avis/{REF}/", cle=CLE)
        assert source.appels == [f"https://cert.exemple.org/avis/{REF}/json/"]
        assert apercu["lien"] == f"https://cert.exemple.org/avis/{REF}/"


@pytest.mark.parametrize("hote", [
    "127.0.0.1", "10.0.0.5", "169.254.169.254", "[::1]", "localhost", "intranet", "serveur.local", "cert.internal",
    "cert.exemple.org:8443", "cert.exemple.org/avis", "u@cert.exemple.org", "http://cert.exemple.org", "https://cert.exemple.org",
    "", " ", "cert.exemple.org\n", "a" * 300 + ".org",
])
def test_adresse_invalide_refusee_a_l_enregistrement(base, hote):
    s, _, _ = base
    assert _refus(svc.sauver_parametres, s, "tech.test", correctif_certfr_hote=hote)[0] == 422
    assert svc.charger_parametres(s)["correctif_certfr_hote"] == "cert.cyber.gouv.fr"


def test_changement_d_adresse_et_d_activation_traces(base, monkeypatch):
    s, _, audits = base
    rendu = svc.sauver_parametres(s, "tech.test", correctif_certfr_hote="CERT.Exemple.org", correctif_import_certfr=True)
    assert rendu["correctif_certfr_hote"] == "cert.exemple.org" and rendu["correctif_import_certfr"] is True
    trace = [a for a in audits if a["action"] == "tickets_parametres_maj"][-1]["detail"]
    assert "correctif_certfr_hote=cert.cyber.gouv.fr->cert.exemple.org" in trace and "correctif_import_certfr=False->True" in trace


@pytest.mark.parametrize("adresse", ["127.0.0.1", "10.1.2.3", "192.168.1.10", "169.254.169.254", "::1", "100.64.0.1"])
def test_adresse_resolue_en_interne_refusee_a_chaque_appel(base, monkeypatch, adresse):
    """SSRF : le nom est valide mais pointe vers une adresse interne ; aucune connexion, meme avec le reseau prive autorise
    pour les connecteurs."""
    s, acc, _ = base
    _regler(s, hote="cert.exemple.org")
    monkeypatch.setenv("KIKAN_CONNECTEURS_RESEAU_PRIVE", "autoriser")
    famille = socket.AF_INET6 if ":" in adresse else socket.AF_INET
    monkeypatch.setattr(netguard.socket, "getaddrinfo",
                        lambda *a, **k: [(famille, socket.SOCK_STREAM, 6, "", (adresse, 443))])
    monkeypatch.setattr(certfr.aiohttp, "ClientSession", lambda **_k: pytest.fail("connexion tentee"))
    apercu = correctifs_import.apercu(s, REF, cle=CLE)
    assert apercu["erreur"] == "adresse_refusee" and apercu["avis"] is None


@pytest.mark.parametrize("serveur_options, code", [
    ({"statut": 302, "corps": b"", "entetes": {"Location": "https://autre.exemple.test/x"}}, "redirection_hote"),
    ({"statut": 302, "corps": b"", "entetes": {"Location": "/erreur"}}, "introuvable"),
    # le serveur local tient lieu d'hote appele : une cible sur 127.0.0.1 est " le meme hote"
    ({"statut": 302, "corps": b"", "entetes": {"Location": "http://127.0.0.1/erreur"}}, "introuvable"),
    ({"statut": 301, "corps": b"", "entetes": {"Location": "http://["}}, "introuvable"),
    ({"content_type": "text/html", "corps": b"<html></html>"}, "format"),
    ({"corps": b"x" * (certfr.REPONSE_MAX_OCTETS + 1)}, "format"),
    ({"statut": 404}, "introuvable"),
])
def test_reponses_refusees_par_le_transport(base, monkeypatch, serveur_options, code):
    s, acc, _ = base
    _regler(s)
    serveur = _FauxServeurCertFr(**serveur_options)
    try:
        _brancher_serveur_local(monkeypatch, serveur)
        apercu = correctifs_import.apercu(s, REF, cle=CLE)
        assert apercu["erreur"] == code and apercu["avis"] is None and len(serveur.requetes) == 1
    finally:
        serveur.fermer()


def test_tester_lit_un_avis_sur_l_adresse_saisie_sans_enregistrer(base, source):
    s, _, _ = base
    source.reponse = _payload_avis_valide(correctifs_import.REFERENCE_TEST)
    rendu = correctifs_import.tester_hote(s, "cert.exemple.org", cle=CLE)
    assert source.appels == [f"https://cert.exemple.org/alerte/{correctifs_import.REFERENCE_TEST}/json/"]
    assert rendu["reference"] == correctifs_import.REFERENCE_TEST and rendu["titre"]
    assert svc.charger_parametres(s)["correctif_certfr_hote"] == "cert.cyber.gouv.fr"


@pytest.mark.parametrize("reponse", [b"<html></html>", {"reference": "CERTFR-2021-ALE-022"}, {"reference": "AUTRE", "title": "x"},
                                     certfr.RedirectionCertFrError(autre_hote=True), certfr.CertFrInjoignableError()])
def test_tester_refuse_ce_qui_n_a_pas_le_format(base, source, reponse):
    s, _, _ = base
    source.reponse = reponse
    statut, detail = _refus(correctifs_import.tester_hote, s, "cert.exemple.org", cle=CLE)
    assert statut == 422 and detail in {getattr(correctifs_import, nom) for nom in dir(correctifs_import) if nom.startswith("ESSAI_")}
    assert svc.charger_parametres(s)["correctif_certfr_hote"] == "cert.cyber.gouv.fr"


def test_tester_adresse_invalide_sans_appel(base, source):
    s, _, _ = base
    assert _refus(correctifs_import.tester_hote, s, "10.0.0.1", cle=CLE)[0] == 422
    assert source.appels == []


def test_debit_des_appels_limite(base, source, monkeypatch):
    s, acc, _ = base
    _regler(s)
    monkeypatch.setattr(correctifs_import, "APPELS_PAR_HEURE", 2)
    correctifs_import.apercu(s, REF, cle=CLE)
    correctifs_import.apercu(s, REF, cle=CLE)
    assert _refus(correctifs_import.apercu, s, REF, cle=CLE)[0] == 429
    assert len(source.appels) == 2
    assert correctifs_import.apercu(s, REF, cle="compte:2")["avis"] is not None, "le plafond est par auteur"


# --- Actualiser ---

def test_actualiser_montre_puis_applique_sans_toucher_aux_saisies(base, source):
    s, acc, audits = base
    _regler(s)
    ticket, _ = _creer(s, acc)
    correctifs.modifier_fiche(s, acc, ticket.id, {"titre": "ZZ Mon titre", "analyse": "ZZ analyse", "contournement": "ZZ filtre",
                                                  "exploitation": "preuve_concept", "importance_choisie": "moyenne",
                                                  "lien": "https://editeur.exemple.test/avis"})
    avant = _ligne(s, ticket.id).model_dump()
    revise = _payload_avis_valide(REF)
    revise["cves"].append({"name": "CVE-2026-99003"})
    revise["title"] = "Avis revise"
    source.reponse = revise

    audits.clear()
    montre = _actualiser(s, ticket)
    assert montre["applique"] is False and {d["champ"] for d in montre["differences"]} == {"titre", "cves", "cves_total"}
    assert _ligne(s, ticket.id).model_dump() == avant and audits == [], "rien d'ecrit avant accord"

    assert _refus(_actualiser, s, ticket, appliquer=True, empreinte="0" * 64)[0] == 409
    assert _ligne(s, ticket.id).model_dump() == avant

    fait = _actualiser(s, ticket, appliquer=True, empreinte=montre["empreinte"])
    apres = _ligne(s, ticket.id).model_dump()
    assert fait["applique"] is True and json.loads(apres["avis_copie"])["titre"] == "Avis revise"
    assert {c for c in apres if apres[c] != avant[c]} <= {"avis_copie", "avis_copie_le"}
    assert [(a["action"], a["detail"]) for a in audits] == [("ticket_correctif_avis_actualisation", REF)]


def test_actualiser_importe_plus_tard_un_avis_non_lu(base, source):
    s, acc, _ = base
    _regler(s)
    source.reponse = certfr.CertFrInjoignableError()
    ticket, _ = _creer(s, acc)
    rendu = _actualiser(s, ticket)
    assert rendu["erreur"] == "injoignable" and rendu["differences"] == [] and rendu["applique"] is False
    source.reponse = _payload_avis_valide(REF)
    montre = _actualiser(s, ticket)
    assert {d["champ"] for d in montre["differences"]} >= {"titre", "resume", "cves"}
    assert all(d["avant"] in (None, "", []) for d in montre["differences"])
    _actualiser(s, ticket, appliquer=True, empreinte=montre["empreinte"])
    assert _ligne(s, ticket.id).avis_copie is not None


def test_actualiser_refuse_sans_appel(base, source):
    s, acc, _ = base
    manuel = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="ZZ Sans reference")
    assert _refus(_actualiser, s, manuel)[0] == 409
    ticket, _ = _creer(s, acc)
    assert _refus(_actualiser, s, ticket)[0] == 409  # import coupe
    _regler(s)
    ticket.statut = "ferme"
    s.add(ticket)
    s.commit()
    assert _refus(_actualiser, s, ticket)[0] == 409
    assert source.appels == []


def test_actualiser_recupere_cves_manquantes_sur_ancienne_copie_200(base, source):
    s, acc, audits = base
    _regler(s)
    ticket, _ = _creer(s, acc)
    correctifs.modifier_fiche(s, acc, ticket.id, {
        "titre": "ZZ Titre technicien",
        "analyse": "ZZ Analyse technicien",
        "contournement": "ZZ Contournement",
        "exploitation": "preuve_concept",
        "importance_choisie": "moyenne",
        "lien": "https://editeur.exemple.test/avis",
    })
    # Simuler une ancienne copie tronquee a 200 CVE, sans cves_total ni produits_total
    cor = _ligne(s, ticket.id)
    ancienne_copie = json.loads(cor.avis_copie)
    ancienne_copie["cves"] = [f"CVE-2026-{i:05d}" for i in range(200)]
    ancienne_copie.pop("cves_total", None)
    ancienne_copie.pop("produits_total", None)
    cor.avis_copie = json.dumps(ancienne_copie, ensure_ascii=False)
    s.add(cor)
    s.commit()

    avant_cor = _ligne(s, ticket.id).model_dump()
    avant_statut = s.get(Ticket, ticket.id).statut

    # L'avis CERT-FR contient 1568 CVE
    revise = _payload_avis_valide(REF)
    revise["cves"] = [{"name": f"CVE-2026-{i:05d}"} for i in range(1568)]
    source.reponse = revise

    audits.clear()
    montre = _actualiser(s, ticket)
    assert montre["applique"] is False
    assert {d["champ"] for d in montre["differences"]} == {"cves", "cves_total", "produits_total"}
    assert _ligne(s, ticket.id).model_dump() == avant_cor

    fait = _actualiser(s, ticket, appliquer=True, empreinte=montre["empreinte"])
    assert fait["applique"] is True
    apres_cor = _ligne(s, ticket.id).model_dump()
    assert {c for c in apres_cor if apres_cor[c] != avant_cor[c]} <= {"avis_copie", "avis_copie_le"}
    assert s.get(Ticket, ticket.id).statut == avant_statut

    copie_apres = json.loads(apres_cor["avis_copie"])
    assert len(copie_apres["cves"]) == 1568
    assert copie_apres["cves_total"] == 1568
    assert copie_apres["produits_total"] == 1

    fiche = correctifs.lire_fiche(s, s.get(Ticket, ticket.id))
    assert len(fiche["avis"]["cves"]) == 1568
    assert fiche["avis"]["cves_total"] == 1568
    assert fiche["avis"]["produits_total"] == 1


def test_actualiser_copie_sans_totaux_200_cves_identiques_propose_et_enregistre_totaux(base, source):
    s, acc, audits = base
    _regler(s)
    cves_200 = [{"name": f"CVE-2026-{i:05d}"} for i in range(200)]
    source.reponse = {**_payload_avis_valide(REF), "cves": cves_200}
    ticket, _ = _creer(s, acc)
    correctifs.modifier_fiche(s, acc, ticket.id, {"analyse": "ZZ Analyse technicien"})

    # Simuler une ancienne copie a 200 CVE exactement, sans cves_total ni produits_total
    cor = _ligne(s, ticket.id)
    ancienne = json.loads(cor.avis_copie)
    ancienne.pop("cves_total", None)
    ancienne.pop("produits_total", None)
    cor.avis_copie = json.dumps(ancienne, ensure_ascii=False)
    s.add(cor)
    s.commit()

    avant_cor = _ligne(s, ticket.id).model_dump()
    audits.clear()
    montre = _actualiser(s, ticket)
    assert montre["applique"] is False
    assert montre["differences"] == [
        {"champ": "cves_total", "avant": None, "apres": "200"},
        {"champ": "produits_total", "avant": None, "apres": "1"},
    ]
    # Compatible avec le contrat /v1 DifferenceAvisOut sans modification OpenAPI
    valide_v1 = api_v1.ActualisationAvisOut.model_validate(montre)
    assert [d.champ for d in valide_v1.differences] == ["cves_total", "produits_total"]
    assert _ligne(s, ticket.id).model_dump() == avant_cor

    fait = _actualiser(s, ticket, appliquer=True, empreinte=montre["empreinte"])
    assert fait["applique"] is True
    apres_cor = _ligne(s, ticket.id).model_dump()
    assert {c for c in apres_cor if apres_cor[c] != avant_cor[c]} <= {"avis_copie", "avis_copie_le"}
    fiche = correctifs.lire_fiche(s, s.get(Ticket, ticket.id))
    assert len(fiche["avis"]["cves"]) == 200
    assert fiche["avis"]["cves_total"] == 200
    assert fiche["avis"]["produits_total"] == 1
    assert fiche["analyse"] == "ZZ Analyse technicien"

    # Une seconde actualisation sans changement ne propose plus rien
    rejoue = _actualiser(s, ticket)
    assert rejoue["differences"] == [] and rejoue["applique"] is False


def test_actualiser_copie_sans_totaux_250_produits_200_identiques_enregistre_total_reel(base, source):
    s, acc, _ = base
    _regler(s)
    produits_250 = [{"description": f"Produit {i:03d}"} for i in range(250)]
    source.reponse = {**_payload_avis_valide(REF), "affected_systems": produits_250}
    ticket, _ = _creer(s, acc)

    # Ancienne copie : 200 produits retenus identiques, sans totaux
    cor = _ligne(s, ticket.id)
    ancienne = json.loads(cor.avis_copie)
    ancienne.pop("cves_total", None)
    ancienne.pop("produits_total", None)
    cor.avis_copie = json.dumps(ancienne, ensure_ascii=False)
    s.add(cor)
    s.commit()

    montre = _actualiser(s, ticket)
    assert montre["applique"] is False
    assert montre["differences"] == [
        {"champ": "cves_total", "avant": None, "apres": "2"},
        {"champ": "produits_total", "avant": None, "apres": "250"},
    ]
    api_v1.ActualisationAvisOut.model_validate(montre)

    fait = _actualiser(s, ticket, appliquer=True, empreinte=montre["empreinte"])
    assert fait["applique"] is True
    fiche = correctifs.lire_fiche(s, s.get(Ticket, ticket.id))
    assert len(fiche["avis"]["produits"]) == 200
    assert fiche["avis"]["produits_total"] == 250
    assert fiche["avis"]["cves_total"] == 2



# --- Fiche : exploitation, importance proposee, masquage, anonymisation ---

def test_exploitation_active_propose_critique_sans_toucher_au_choix(base, source):
    s, acc, _ = base
    ticket, _ = _creer(s, acc)
    fiche = correctifs.lire_fiche(s, ticket)
    assert fiche["exploitation"] is None and fiche["importance_proposee"] is None
    fiche = correctifs.modifier_fiche(s, acc, ticket.id, {"exploitation": "active", "importance_choisie": "moyenne"})
    assert fiche["importance_proposee"] == {"valeur": "critique", "raison": "exploitation_active"}
    assert fiche["importance_choisie"] == "moyenne" and fiche["echeance_le"] == "2027-01-17"
    fiche = correctifs.modifier_fiche(s, acc, ticket.id, {"exploitation": "preuve_concept"})
    assert fiche["importance_proposee"] is None and fiche["importance_choisie"] == "moyenne"


def test_exploitation_inconnue_refusee():
    with pytest.raises(ValidationError):
        routeur_tickets.CorrectifFicheUpdate(exploitation="massive")


def test_fiche_rend_la_copie_et_reconstruit_la_source_sur_l_adresse_reglee(base, source):
    s, acc, _ = base
    _regler(s)
    ticket, _ = _creer(s, acc)
    _regler(s, hote="cert.exemple.org")
    fiche = correctifs.lire_fiche(s, ticket)
    assert fiche["reference_certfr"] == REF and fiche["import_certfr_actif"] is True
    assert fiche["avis"]["url_source"] == f"https://cert.exemple.org/avis/{REF}/" and fiche["avis_copie_le"]
    masquee = correctifs.lire_fiche(s, ticket, masquer=True)
    assert masquee["reference_certfr"] is None and masquee["avis"] is None and masquee["lien"] is None


def test_anonymisation_efface_reference_copie_et_exploitation(base, source):
    s, acc, _ = base
    _regler(s)
    ticket, _ = _creer(s, acc)
    correctifs.modifier_fiche(s, acc, ticket.id, {"exploitation": "active"})
    assert svc.anonymiser_ticket(s, ticket) is True
    s.commit()
    cor = _ligne(s, ticket.id)
    assert (cor.reference_certfr, cor.avis_copie, cor.avis_copie_le, cor.exploitation, cor.lien) == (None,) * 5


def test_cartes_de_confirmation_nomment_les_nouveaux_champs():
    lignes = {l["champ"] for l in confirmation_regles.recapitulatif(
        "parametres_tickets.modifier", {"correctif_import_certfr": True, "correctif_certfr_hote": "cert.exemple.org"})}
    assert {"correctif_import_certfr", "correctif_certfr_hote"} <= lignes
    lignes = {l["champ"] for l in confirmation_regles.recapitulatif(
        "ticket_correctif.modifier", {"reference": "TKT-2026-0001", "champs_modifies": ["exploitation"], "exploitation": "active"})}
    assert "exploitation" in lignes


# --- Droits ---

def _jeton(session, droits, *, portee_globale=True):
    jeton = ApiToken(nom="ZZ Outil", token_hash=secrets.token_hex(8), prefixe="zz", source="zz", droits=",".join(droits),
                     portee_globale=portee_globale, expire_le=date.today() + timedelta(days=30), cree_par="tech.test",
                     confirmation_requise=False)
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    scope = GLOBAL if portee_globale else Scope(globale=False, ids=frozenset({1}))
    return ApiAuth(token=jeton, scope=scope, droits=frozenset(droits))


@pytest.mark.parametrize("role", [Role.rh, Role.lecture, Role.demandeur])
def test_ecran_404_hors_informatique(role):
    """Toutes les routes d'import portent la garde neutre : 404 avant toute lecture, donc aucun appel sortant."""
    gardees = [r for r in (*routes.router.routes, *routeur_tickets.router.routes)
               if r.path in ("/correctifs", "/correctifs/apercu", "/correctifs/certfr/tester",
                             "/tickets/{ticket_id}/correctif/actualisation")]
    assert len(gardees) == 4
    compte = Account(username="zz", nom_affiche="ZZ", password_hash="x", role=role, actif=True)
    for route in gardees:
        gardes = [d.call for d in route.dependant.dependencies if "require_roles_or_404" in d.call.__qualname__]
        assert len(gardes) == 1, route.path
        assert _refus(gardes[0], compte)[0] == 404


def test_v1_droits_et_portee(base, source):
    s, _, _ = base
    _regler(s)
    sans = _jeton(s, {"tickets_ecriture"})
    corps = api_v1.CorrectifImportIn(reference=REF)
    assert _refus(api_v1.put_correctif_certfr_v1, None, "zz-1", corps, dry_run=False, auth=sans, session=s)[0] == 403
    assert _refus(api_v1.apercu_correctif_v1, api_v1.ApercuCorrectifIn(reference=REF), auth=sans, session=s)[0] == 403
    assert _refus(api_v1.actualiser_correctif_v1, None, api_v1.ActualisationIn(), reference="TKT-2026-0001", auth=sans,
                  session=s)[0] == 403
    bornee = _jeton(s, {"correctifs_ecriture"}, portee_globale=False)
    assert _refus(api_v1.put_correctif_certfr_v1, None, "zz-2", corps, dry_run=False, auth=bornee, session=s)[0] == 404
    assert source.appels == [] and s.exec(select(Ticket)).all() == []


def test_v1_creation_idempotente_par_id_externe(base, source, monkeypatch):
    s, _, audits = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    auth = _jeton(s, {"correctifs_ecriture"})
    corps = api_v1.CorrectifImportIn(reference=REF)
    simule = api_v1.put_correctif_certfr_v1(None, "zz-1", corps, dry_run=True, auth=auth, session=s)
    assert simule["resultat"] == "cree" and source.appels == [] and s.exec(select(Ticket)).all() == []
    cree = api_v1.put_correctif_certfr_v1(None, "zz-1", corps, dry_run=False, auth=auth, session=s)
    assert cree["resultat"] == "cree" and cree["avis_importe"] is True and cree["reference"].startswith("TKT-")
    rejoue = api_v1.put_correctif_certfr_v1(None, "zz-1", corps, dry_run=False, auth=auth, session=s)
    assert rejoue["resultat"] == "inchange" and rejoue["reference"] == cree["reference"] and len(source.appels) == 1
    assert len(s.exec(select(Ticket)).all()) == 1 and len(s.exec(select(ExternalLink)).all()) == 1
    assert s.exec(select(Ticket)).one().canal == "api"


def test_essai_d_adresse_absent_de_v1():
    """Un appel sortant vers un hote choisi par l'appelant n'est pas offert a une machine."""
    assert not [r.path for r in api_v1.router.routes if "tester" in r.path and "certfr" in r.path]


def test_v1_ecritures_nouvelles_fermees_aux_assistants():
    """Sans entree dans CONFIRMABLES, un jeton assistant est refuse par apitoken (refus par defaut). La creation
    depuis un avis et l'actualisation de l'avis sont ouvertes sous carte : jamais sans confirmation."""
    for cle in (("PUT", "/v1/correctifs/{id_externe}"),
                ("POST", "/v1/tickets/{reference}/correctif/actualisation")):
        assert cle in confirmation_regles.CONFIRMABLES
        assert cle not in confirmation_regles.SANS_CONFIRMATION
        assert cle not in confirmation_regles.LECTURES_PAR_POST
    assert ("POST", "/v1/correctifs/apercu") in confirmation_regles.LECTURES_PAR_POST
    assert ("POST", "/v1/correctifs/apercu") not in confirmation_regles.SANS_CONFIRMATION


def _assistant(session, droits, *, role=Role.informatique, portee_globale=True, username=None):
    from app.models import ApiDelegation, utcnow
    uname = username or f"it.{secrets.token_hex(4)}@exemple.test"
    acc = Account(username=uname, nom_affiche="IT Assistant", password_hash="x", role=role, actif=True)
    session.add(acc)
    session.commit()
    session.refresh(acc)
    jeton = ApiToken(nom="ZZ Assistant", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
                     droits=",".join(droits), portee_globale=portee_globale,
                     expire_le=date.today() + timedelta(days=30), cree_par="it.assistant@exemple.test",
                     confirmation_requise=True, roles_delegants=role.value if isinstance(role, Role) else role)
    session.add(jeton)
    session.commit()
    session.refresh(jeton)
    deleg = ApiDelegation(secret_hash=secrets.token_hex(16), token_id=jeton.id, account_id=acc.id, jti="jti-test",
                          expire_le=utcnow() + timedelta(hours=1))
    session.add(deleg)
    session.commit()
    session.refresh(deleg)
    scope = GLOBAL if portee_globale else Scope(globale=False, ids=frozenset({1}))
    effectifs = confirmation_regles.droits_effectifs(jeton.droits, acc.role.value, jeton.roles_delegants)
    auth = ApiAuth(token=jeton, scope=scope, droits=effectifs, delegation=deleg, account=acc)
    return auth, acc, jeton, deleg


def test_v1_assistant_apercu_en_lecture(base, source, monkeypatch):
    s, _, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setattr(correctifs_import, "APPELS_PAR_HEURE", 1)
    auth, _, _, _ = _assistant(s, {"correctifs_lecture"})
    res = api_v1.apercu_correctif_v1(api_v1.ApercuCorrectifIn(reference=REF), auth=auth, session=s)
    assert res["reference"] == REF and res["avis"]["titre"].startswith("Multiples vulnerabilites")
    assert len(source.appels) == 1 and s.exec(select(Ticket)).all() == []
    # 2e appel au-dela du plafond -> 429
    assert _refus(api_v1.apercu_correctif_v1, api_v1.ApercuCorrectifIn(reference=REF), auth=auth, session=s)[0] == 429
    assert len(source.appels) == 1

    assert _refus(api_v1.apercu_correctif_v1, api_v1.ApercuCorrectifIn(reference="https://autre.exemple.test/avis/CERTFR-2026-AVI-0001/"),
                  auth=auth, session=s)[0] == 422
    assert len(source.appels) == 1

    sans, _, _, _ = _assistant(s, {"correctifs_creation"})
    assert _refus(api_v1.apercu_correctif_v1, api_v1.ApercuCorrectifIn(reference=REF), auth=sans, session=s)[0] == 403


def test_v1_assistant_creation_correctif_droits_et_refus(base, source, monkeypatch):
    from app.models import Confirmation
    s, _, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    corps = api_v1.CorrectifImportIn(reference=REF)

    # Droit correctifs_ecriture seul insuffisant pour un assistant (pas de fuite 404 meme hors portee)
    ecriture_seule, _, _, _ = _assistant(s, {"correctifs_ecriture"}, portee_globale=False)
    assert _refus(api_v1.put_correctif_certfr_v1, None, "zz-test-1", corps, dry_run=True, auth=ecriture_seule, session=s)[0] == 403

    # Sans dry_run -> 403
    auth, _, _, _ = _assistant(s, {"correctifs_creation"})
    assert _refus(api_v1.put_correctif_certfr_v1, None, "zz-test-1", corps, dry_run=False, auth=auth, session=s)[0] == 403

    # Reference d'un autre hote -> 422, aucun appel sortant
    autre_hote = api_v1.CorrectifImportIn(reference="https://autre.exemple.test/avis/CERTFR-2026-AVI-0001/")
    assert _refus(api_v1.put_correctif_certfr_v1, None, "zz-test-1", autre_hote, dry_run=True, auth=auth, session=s)[0] == 422

    # Portee limitee -> 404
    borne, _, _, _ = _assistant(s, {"correctifs_creation"}, portee_globale=False)
    assert _refus(api_v1.put_correctif_certfr_v1, None, "zz-test-1", corps, dry_run=True, auth=borne, session=s)[0] == 404

    assert source.appels == [] and s.exec(select(Ticket)).all() == [] and s.exec(select(Confirmation)).all() == []


def test_v1_assistant_creation_correctif_carte_et_validation(base, source, monkeypatch):
    from app import confirmations
    s, _, _ = base
    _regler(s)
    scellees = []
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: scellees.extend(traces))
    auth, acc, _, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF, titre="  ZZ-TEST Correctif urgent  ")

    sim = api_v1.put_correctif_certfr_v1(None, "zz-test-4", corps, dry_run=True, auth=auth, session=s)
    assert sim["simulation"] is True and sim["resultat"] == "cree" and sim["id"] is None
    assert sim["confirmation"] is not None
    conf_info = sim["confirmation"]
    assert conf_info["operation"] == "ticket_correctif_creation.creer"
    recap_champs = {l["champ"]: l["valeur"] for l in conf_info["recapitulatif"]}
    assert recap_champs["reference"] == REF
    assert recap_champs["lien"] == f"https://cert.cyber.gouv.fr/avis/{REF}/"
    assert recap_champs["titre"] == "ZZ-TEST Correctif urgent"
    assert source.appels == [] and s.exec(select(Ticket)).all() == []

    # Validation humaine de la carte
    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=conf_info["empreinte"], ip=None)
    valide = confirmations.valider(s, conf_info["id"], clic)
    assert valide["statut"] == "validee" and valide["resultat"] == "cree"
    assert len(source.appels) == 1
    ticket = s.exec(select(Ticket)).one()
    assert ticket.canal == "api" and ticket.titre == "ZZ-TEST Correctif urgent"
    assert any(a["action"] == "api_ticket_correctif_creation" and a.get("confirme_par") == acc.username for a in scellees)

    # Rejeu -> inchange, sans carte
    rejeu = api_v1.put_correctif_certfr_v1(None, "zz-test-4", corps, dry_run=True, auth=auth, session=s)
    assert rejeu["resultat"] == "inchange" and rejeu.get("confirmation") is None
    assert len(s.exec(select(Ticket)).all()) == 1


def test_v1_assistant_creation_correctif_concurrence_et_droit_retire(base, source, monkeypatch):
    from app import confirmations
    s, _, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    auth, acc, jeton, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF)

    sim1 = api_v1.put_correctif_certfr_v1(None, "zz-test-conc", corps, dry_run=True, auth=auth, session=s)
    # Une seconde carte validee pour le meme id_externe avant le clic sur la premiere -> 409
    sim_concurrente = api_v1.put_correctif_certfr_v1(None, "zz-test-conc", corps, dry_run=True, auth=auth, session=s)
    clic_conc = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim_concurrente["confirmation"]["empreinte"], ip=None)
    confirmations.valider(s, sim_concurrente["confirmation"]["id"], clic_conc)
    clic1 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim1["confirmation"]["empreinte"], ip=None)
    assert _refus(confirmations.valider, s, sim1["confirmation"]["id"], clic1)[0] == 409

    # Droit retire avant le clic -> 403
    sim2 = api_v1.put_correctif_certfr_v1(None, "zz-test-retire", corps, dry_run=True, auth=auth, session=s)
    jeton.droits = "correctifs_lecture"
    s.add(jeton)
    s.commit()
    clic2 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim2["confirmation"]["empreinte"], ip=None)
    assert _refus(confirmations.valider, s, sim2["confirmation"]["id"], clic2)[0] == 403


def test_v1_assistant_plafond_avant_creation_laisse_carte_en_attente(base, source, monkeypatch):
    from app import confirmations
    from app.models import Confirmation

    monkeypatch.setattr(plafond_tickets, "utcnow", lambda: OUVERTURE)
    monkeypatch.setattr(
        plafond_tickets, "audit",
        lambda actor, action, target=None, status=None, detail=None: audits.append(
            {"actor": actor, "action": action, "target": target, "status": status, "detail": detail}
        ),
    )
    plafond_tickets._dernieres_traces.clear()
    plafond_tickets._refus_non_traces.clear()
    s, _, audits = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setenv(plafond_tickets.CANAUX["api"][0], "1")
    auth, acc, _, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF)

    sim1 = api_v1.put_correctif_certfr_v1(None, "zz-plaf-1", corps, dry_run=True, auth=auth, session=s)
    sim2 = api_v1.put_correctif_certfr_v1(None, "zz-plaf-2", corps, dry_run=True, auth=auth, session=s)
    clic1 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim1["confirmation"]["empreinte"], ip=None)
    confirmations.valider(s, sim1["confirmation"]["id"], clic1)
    assert len(s.exec(select(Ticket)).all()) == 1

    audits.clear()
    clic2 = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim2["confirmation"]["empreinte"], ip=None)
    with pytest.raises(HTTPException) as exc:
        confirmations.valider(s, sim2["confirmation"]["id"], clic2)
    assert exc.value.status_code == 429
    assert int(exc.value.headers["Retry-After"]) >= 1
    assert any(a["action"] == "ticket_creation_plafond_refusee" and a["status"] == 429 for a in audits)
    assert len(s.exec(select(Ticket)).all()) == 1
    assert s.get(Confirmation, sim2["confirmation"]["id"]).statut == "en_attente"


def test_v1_assistant_plafond_apres_creation_en_cours_laisse_carte_en_attente(base, source, monkeypatch):
    from app import confirmations
    from app.models import Confirmation

    monkeypatch.setattr(plafond_tickets, "utcnow", lambda: OUVERTURE)
    monkeypatch.setattr(
        plafond_tickets, "audit",
        lambda actor, action, target=None, status=None, detail=None: audits.append(
            {"actor": actor, "action": action, "target": target, "status": status, "detail": detail}
        ),
    )
    plafond_tickets._dernieres_traces.clear()
    plafond_tickets._refus_non_traces.clear()
    s, _, audits = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setenv(plafond_tickets.CANAUX["api"][0], "1")
    auth, acc, _, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF)

    sim = api_v1.put_correctif_certfr_v1(None, "zz-plaf-conc", corps, dry_run=True, auth=auth, session=s)

    creer_orig = correctifs_import.creer_ticket_certfr
    systeme_assistant = confirmation_regles.espace_liens(auth.token.source, acc.id)

    def creer_avec_concurrent(session, account, preparation, **kwargs):
        monkeypatch.setattr(correctifs_import, "creer_ticket_certfr", creer_orig)
        concurrent = creer_orig(session, None, preparation, canal="api", actor_name=auth.actor)
        session.add(ExternalLink(systeme=systeme_assistant, objet="ticket", externe_id="zz-conc-autre", kikan_id=concurrent.id))
        session.flush()
        return creer_orig(session, account, preparation, **kwargs)

    monkeypatch.setattr(correctifs_import, "creer_ticket_certfr", creer_avec_concurrent)
    audits.clear()
    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim["confirmation"]["empreinte"], ip=None)
    with pytest.raises(HTTPException) as exc:
        confirmations.valider(s, sim["confirmation"]["id"], clic)
    assert exc.value.status_code == 429
    assert int(exc.value.headers["Retry-After"]) >= 1
    assert any(a["action"] == "ticket_creation_plafond_refusee" and a["status"] == 429 for a in audits)
    assert len(s.exec(select(Ticket)).all()) == 0
    assert s.get(Confirmation, sim["confirmation"]["id"]).statut == "en_attente"


def test_v1_assistant_avis_illisible_au_clic_cree_ticket_avec_lien_sans_copie(base, source, monkeypatch):
    from app import confirmations
    s, _, _ = base
    _regler(s)
    scellees = []
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    monkeypatch.setattr(confirmations, "sceller", lambda _s, traces, **_kw: scellees.extend(traces))
    auth, acc, _, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF)

    sim = api_v1.put_correctif_certfr_v1(None, "zz-illisible", corps, dry_run=True, auth=auth, session=s)
    source.reponse = certfr.ErreurCertFr("404")
    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim["confirmation"]["empreinte"], ip=None)
    valide = confirmations.valider(s, sim["confirmation"]["id"], clic)
    assert valide["statut"] == "validee" and valide["resultat"] == "cree"
    assert len(source.appels) == 1
    ticket = s.exec(select(Ticket)).one()
    cor = _ligne(s, ticket.id)
    assert cor.reference_certfr == REF
    assert cor.lien == f"https://cert.cyber.gouv.fr/avis/{REF}/"
    assert cor.avis_copie is None and cor.avis_copie_le is None
    assert not any(a["action"] == "ticket_correctif_avis_import" for a in scellees)


def test_v1_assistant_import_desactive_au_clic_cree_ticket_sans_appel(base, source, monkeypatch):
    from app import confirmations
    s, _, _ = base
    _regler(s, actif=True)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    auth, acc, _, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF)

    sim = api_v1.put_correctif_certfr_v1(None, "zz-desactive", corps, dry_run=True, auth=auth, session=s)
    _regler(s, actif=False)
    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim["confirmation"]["empreinte"], ip=None)
    valide = confirmations.valider(s, sim["confirmation"]["id"], clic)
    assert valide["statut"] == "validee" and valide["resultat"] == "cree"
    assert source.appels == []
    ticket = s.exec(select(Ticket)).one()
    cor = _ligne(s, ticket.id)
    assert cor.reference_certfr == REF
    assert cor.lien == f"https://cert.cyber.gouv.fr/avis/{REF}/"
    assert cor.avis_copie is None


@pytest.mark.parametrize("cible", ["jeton", "personne"])
def test_v1_assistant_portee_reduite_entre_carte_et_clic(base, source, monkeypatch, cible):
    from app import confirmations
    s, _, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    auth, acc, jeton, deleg = _assistant(s, {"correctifs_creation"})
    corps = api_v1.CorrectifImportIn(reference=REF)

    sim = api_v1.put_correctif_certfr_v1(None, f"zz-portee-{cible}", corps, dry_run=True, auth=auth, session=s)
    if cible == "jeton":
        jeton.portee_globale = False
        s.add(jeton)
        s.commit()
    else:
        monkeypatch.setattr(confirmations, "compute_scope", lambda _s, _a: Scope(False, frozenset({1})))
    clic = confirmations.Clic(account=acc, jti=deleg.jti, empreinte=sim["confirmation"]["empreinte"], ip=None)
    status, _ = _refus(confirmations.valider, s, sim["confirmation"]["id"], clic)
    assert status in (403, 404, 409)
    assert source.appels == [] and s.exec(select(Ticket)).all() == []


# --- Revue : plafond, identifiant externe partage, simulation ---

def _put_v1(session, auth, ext_id, *, reference=REF, dry_run=False):
    return api_v1.put_correctif_certfr_v1(None, ext_id, api_v1.CorrectifImportIn(reference=reference), dry_run=dry_run,
                                          auth=auth, session=session)


@pytest.fixture
def outil(base, source, monkeypatch):
    monkeypatch.setattr(plafond_tickets, "utcnow", lambda: OUVERTURE)  # l'horloge figee des tickets
    s, _, _ = base
    _regler(s)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    return s, _jeton(s, {"correctifs_ecriture"})


def test_v1_plafond_relu_apres_l_appel_au_certfr(outil, monkeypatch):
    """Une autre creation passee pendant la lecture de l'avis prend la derniere place : la premiere est refusee."""
    s, auth = outil
    monkeypatch.setenv(plafond_tickets.CANAUX["api"][0], "1")
    preparer = correctifs_import.preparer

    def preparer_pendant_qu_une_autre_passe(session, saisie, *, cle):
        preparation = preparer(session, saisie, cle=cle)
        monkeypatch.setattr(correctifs_import, "preparer", preparer)
        _put_v1(session, auth, "zz-concurrent")
        return preparation

    monkeypatch.setattr(correctifs_import, "preparer", preparer_pendant_qu_une_autre_passe)
    with pytest.raises(plafond_tickets.PlafondCreationsAtteint):
        _put_v1(s, auth, "zz-premiere")
    assert [lien.externe_id for lien in s.exec(select(ExternalLink)).all()] == ["zz-concurrent"]
    assert len(s.exec(select(Ticket)).all()) == 1


def test_v1_rejeu_rend_l_etat_reel_de_l_avis(outil):
    s, auth = outil
    _put_v1(s, auth, "zz-1")
    rejoue = _put_v1(s, auth, "zz-1")
    assert rejoue["resultat"] == "inchange" and rejoue["avis_importe"] is True


@pytest.mark.parametrize("autre", ["autre_avis", "ticket_ordinaire"])
def test_v1_identifiant_deja_pris_par_un_autre_ticket(outil, autre):
    s, auth = outil
    _put_v1(s, auth, "zz-1")
    if autre == "ticket_ordinaire":
        s.delete(s.exec(select(TicketCorrectif)).one())
        s.commit()
    reference = "CERTFR-2026-AVI-0002" if autre == "autre_avis" else REF
    assert _refus(_put_v1, s, auth, "zz-1", reference=reference)[0] == 409
    assert len(s.exec(select(Ticket)).all()) == 1


def test_v1_simulation_refuse_ce_que_la_creation_refuserait(outil, source, monkeypatch):
    s, auth = outil
    monkeypatch.setenv(plafond_tickets.CANAUX["api"][0], "1")
    _put_v1(s, auth, "zz-1")
    with pytest.raises(plafond_tickets.PlafondCreationsAtteint):
        _put_v1(s, auth, "zz-2", dry_run=True)
    monkeypatch.setenv(plafond_tickets.CANAUX["api"][0], "0")
    for nature in s.exec(select(TicketNature)).all():
        nature.actif = False
        s.add(nature)
    s.commit()
    appels = len(source.appels)
    assert _refus(_put_v1, s, auth, "zz-3", dry_run=True)[0] == 409
    assert len(source.appels) == appels
