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

"""Integration de la veille CERT-FR (lot 9b) : activation, droits, ecarter et retablir et creation d'un ticket sous
concurrence, /v1, accueil, planificateur et purge sur PostgreSQL. Aucun appel a la vraie source : l'adresse reglee est un
nom en .invalid tant que la veille ou l'import sont actifs, et le transport est remplace dans ce processus. Donnees fictives
ZZVEI1* et references CERTFR-2026-AVI-99xxxx, nettoyees en fin d'execution. ASCII strict.
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, func, select  # noqa: E402

from app import appsettings, certfr, certfr_veille_service as service, tickets as svc  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.depot_verrou import verrou_unique  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (Account, ApiToken, AuditLog, CertfrAvisPropose, EmployeeStatus, Role, Setting, Ticket,  # noqa: E402
                        TicketCorrectif, User, utcnow)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026!"
REFS = [f"CERTFR-2026-AVI-99{n:04d}" for n in range(1, 7)]
INCONNUE = "CERTFR-2026-AVI-990999"
HOTE_FICTIF = "certfr.zz-test.invalid"   # ne se resout jamais : le serveur ne peut joindre aucune source
REGLAGES = (service.CLE_VEILLE, "correctif_import_certfr", "correctif_certfr_hote", "correctif_veille_mots",
            *svc.CLES_DUREES_VEILLE)
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, payload=None, cookie=None, token=None):
    h = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        B + path, data=json.dumps(payload).encode("utf-8") if payload is not None else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else None), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            data = json.loads(raw) if raw else None
        except Exception:
            data = raw
        return e.code, data, e.headers


def login(username, password):
    st, _, hdrs = call("POST", "/auth/login", {"username": username, "password": password})
    assert st == 200, f"login {username} -> {st}"
    for h in hdrs.get_all("Set-Cookie") or []:
        if "kikan_session=" in h:
            return h.split("kikan_session=", 1)[1].split(";", 1)[0]
    raise RuntimeError(f"cookie absent pour {username}")


def proposer(*refs):
    with Session(engine) as s:
        for ref in refs:
            s.add(CertfrAvisPropose(reference=ref, type="avis", titre="DEMO ZZVEI1 " + ref, resume="DEMO",
                                    publie_le=jour_local(), lu_le=utcnow()))
        s.commit()


def statuts():
    with Session(engine) as s:
        return {a.reference: a.statut for a in s.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference.in_(REFS)))}


def nettoyer_veille():
    with Session(engine) as s:
        for avis in s.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference.in_(REFS))).all():
            s.delete(avis)
        for cle in (*REGLAGES, service.CLE_ETAT):
            ligne = s.get(Setting, cle)
            if ligne:
                s.delete(ligne)
        s.commit()


async def faux_telechargement(url, **_options):
    type_doc = "alerte" if "/alerte/" in url else "avis"
    ref = REFS[5] if type_doc == "avis" else "CERTFR-2026-ALE-990001"
    # Jour de Paris a midi UTC pour correspondre a activee_le entre 22h et 24h UTC.
    date_rss = jour_local().strftime("%a, %d %b %Y 12:00:00 +0000")
    return (f'<rss version="2.0"><channel><item><title>DEMO ZZVEI1</title>'
            f"<link>https://autre.exemple.test/{type_doc}/{ref}/</link><pubDate>{date_rss}</pubDate>"
            "</item></channel></rss>").encode()


comptes, salaries, jetons, tickets_crees = [], [], [], []
try:
    nettoyer_veille()
    it = login(ADMIN, ADMIN_PW)
    with Session(engine) as s:
        dem = User(nom="ZZVEI1Dem", prenom="Test", email="zzvei1.dem@exemple.test", matricule="ZZ-TEST-VEI1",
                   statut=EmployeeStatus.actif)
        s.add(dem)
        s.flush()
        salaries.append(dem.id)
        for nom, role, uid in (("zzvei1_rh", Role.rh, None), ("zzvei1_lec", Role.lecture, None),
                               ("zzvei1_dem", Role.demandeur, dem.id)):
            compte = Account(username=nom, hashed_password=hash_password(PW), role=role, actif=True,
                             portee_globale=(role != Role.demandeur), user_id=uid)
            s.add(compte)
            s.flush()
            comptes.append(compte.id)
        s.commit()
    autres = {nom: login(nom, PW) for nom in ("zzvei1_rh", "zzvei1_lec", "zzvei1_dem")}
    proposer(*REFS[:5])

    st, vue, _ = call("GET", "/correctifs/avis", cookie=it)
    show("informatique : liste des avis, veille inactive",
         st == 200 and vue["veille"]["active"] is False and vue["total"] >= 5, f"st={st}")
    ligne = next(x for x in vue["lignes"] if x["reference"] == REFS[0])
    show("lien reconstruit sur l'hote officiel",
         ligne["lien"] == f"https://cert.cyber.gouv.fr/avis/{REFS[0]}/", ligne["lien"])

    for nom, cookie in autres.items():
        reponses = []
        for ref in (REFS[0], INCONNUE):
            reponses += [call("POST", "/correctifs/avis/ecarter", {"references": [ref]}, cookie=cookie)[:2],
                         call("POST", "/correctifs/avis/retablir", {"references": [ref]}, cookie=cookie)[:2]]
        reponses.append(call("GET", "/correctifs/avis", cookie=cookie)[:2])
        show(f"{nom} : 404 identique, que la reference existe ou non",
             all(r[0] == 404 and r[1] == reponses[0][1] for r in reponses), str(reponses))
    show("aucun avis modifie par les autres roles", set(statuts().values()) == {"a_valider"})

    st, _, _ = call("PUT", "/parametres/tickets", {"correctif_veille_certfr": True}, cookie=it)
    with Session(engine) as s:
        ecrit = appsettings.get(s, service.CLE_VEILLE)
    show("activer la veille sans l'import : 422 et rien n'est ecrit", st == 422 and ecrit != "1", f"st={st} {ecrit}")

    for corps in ({"references": []}, {"references": ["x"]}, {"references": [REFS[0]] * 101},
                  {"references": [REFS[0]], "autre": 1}):
        st, _, _ = call("POST", "/correctifs/avis/ecarter", corps, cookie=it)
        show(f"corps refuse en 422 ({str(corps)[:40]})", st == 422, f"st={st}")

    st, body, _ = call("POST", "/correctifs/avis/ecarter", {"references": [REFS[0]]}, cookie=it)
    show("ecarter un avis", st == 200 and body == {"ecartes": 1}, f"{st} {body}")
    st, body, _ = call("POST", "/correctifs/avis/ecarter", {"references": REFS[:3]}, cookie=it)
    show("3 avis dont 1 deja traite : 409 et aucun ne change",
         st == 409 and body.get("code") == "avis_certfr_deja_traite"
         and [statuts()[r] for r in REFS[1:3]] == ["a_valider", "a_valider"], f"{st} {body}")
    st, body, _ = call("POST", "/correctifs/avis/ecarter", {"references": [REFS[1], INCONNUE]}, cookie=it)
    show("une reference inconnue : 404 et rien ne change",
         st == 404 and statuts()[REFS[1]] == "a_valider", f"{st} {body}")

    resultats = []
    fils = [threading.Thread(target=lambda: resultats.append(
        call("POST", "/correctifs/avis/ecarter", {"references": [REFS[2]]}, cookie=it)[0])) for _ in range(2)]
    [f.start() for f in fils]
    [f.join() for f in fils]
    show("deux clics simultanes : un 200 et un 409", sorted(resultats) == [200, 409], str(resultats))

    st, body, _ = call("POST", "/correctifs/avis/retablir", {"references": [REFS[0]]}, cookie=it)
    show("retablir : l'avis revient a valider", st == 200 and statuts()[REFS[0]] == "a_valider", f"{st} {body}")

    with Session(engine) as s:
        traces = s.exec(select(AuditLog).where(AuditLog.action.in_(("certfr_avis_ecarte", "certfr_avis_retabli")),
                                               AuditLog.target.in_(REFS))).all()
    show("audit : auteur et reference, sans titre",
         {t.action for t in traces} == {"certfr_avis_ecarte", "certfr_avis_retabli"}
         and all(t.actor == ADMIN and not t.detail for t in traces), str(len(traces)))

    st, compteurs, _ = call("GET", "/accueil/compteurs", cookie=it)
    show("accueil informatique : avis_a_valider", st == 200 and compteurs.get("avis_a_valider", 0) >= 3, str(compteurs))
    st, compteurs, _ = call("GET", "/accueil/compteurs", cookie=autres["zzvei1_rh"])
    show("accueil rh : aucune cle de veille",
         st == 200 and "avis_a_valider" not in compteurs and "veille_jours_sans_lecture" not in compteurs, str(compteurs))

    # Produits suivis (lot 9d) : bornes, droits, et mots visibles seulement de qui regle la veille.
    st, cfg, _ = call("PUT", "/parametres/tickets", {"correctif_veille_mots": ["zzvei1 produit"]}, cookie=it)
    show("produits suivis : enregistrement", st == 200 and cfg["correctif_veille_mots"] == ["zzvei1 produit"], f"st={st}")
    for mots in ([f"mot {n}" for n in range(51)], ["a"]):
        st, body, _ = call("PUT", "/parametres/tickets", {"correctif_veille_mots": mots}, cookie=it)
        _, cfg, _ = call("GET", "/parametres/tickets", cookie=it)
        show(f"produits suivis : {len(mots)} mot(s) refuses en 422, rien ne change",
             st == 422 and body.get("code") == "veille_mots_refuses"
             and cfg["correctif_veille_mots"] == ["zzvei1 produit"], f"st={st} {body}")
    for nom, cookie in autres.items():
        st, body, _ = call("GET", "/parametres/tickets", cookie=cookie)
        st2, _, _ = call("PUT", "/parametres/tickets", {"correctif_veille_mots": []}, cookie=cookie)
        show(f"{nom} : produits suivis ni lus ni modifies",
             st == st2 == (404 if nom == "zzvei1_dem" else 403) and "zzvei1 produit" not in json.dumps(body),
             f"{st} {st2}")
    # Le droit d'ecriture n'existe que sur un jeton assistant, avec delegation : son cas est couvert par les tests unitaires.
    st, res, _ = call("POST", "/integrations/tokens", {
        "nom": "ZZVEI1 parametres", "source": "zzvei1_par", "droits": ["parametrage_lecture"], "portee_globale": True,
        "entites": [], "jours": 7}, cookie=it)
    assert st in (200, 201), f"jeton parametres -> {st} {res}"
    jetons.append(res["id"])
    st, cfg, _ = call("GET", "/v1/parametres/tickets", token=res["jeton"])
    show("/v1 parametrage_lecture : mots masques", st == 200 and cfg["correctif_veille_mots"] is None, f"st={st}")

    jeton_v1 = {}
    for nom, droits in (("lecture", ["correctifs_lecture"]), ("sans", ["tickets_lecture"])):
        st, res, _ = call("POST", "/integrations/tokens", {
            "nom": "ZZVEI1 " + nom, "source": "zzvei1_" + nom, "droits": droits, "portee_globale": True,
            "entites": [], "jours": 7}, cookie=it)
        assert st in (200, 201), f"jeton {nom} -> {st} {res}"
        jeton_v1[nom] = res["jeton"]
        jetons.append(res["id"])
    st, vue, _ = call("GET", "/v1/correctifs/avis?statut=ecarte", token=jeton_v1["lecture"])
    texte = json.dumps(vue)
    show("/v1 : liste des ecartes sans aucun compte",
         st == 200 and REFS[2] in texte and "account" not in texte and ADMIN not in texte, f"st={st}")
    st, _, _ = call("GET", "/v1/correctifs/avis", token=jeton_v1["sans"])
    show("/v1 : sans le droit correctifs_lecture -> 403", st == 403, f"st={st}")
    st, _, _ = call("POST", "/v1/correctifs/avis", {}, token=jeton_v1["lecture"])
    show("/v1 : aucune ecriture", st == 405, f"st={st}")

    # Activation reelle par l'API, sur une adresse qui ne se resout pas : le serveur ne joint aucune source.
    st, _, _ = call("PUT", "/parametres/tickets", {"correctif_certfr_hote": HOTE_FICTIF}, cookie=it)
    assert st == 200, f"adresse fictive -> {st}"
    st, cfg, _ = call("PUT", "/parametres/tickets",
                      {"correctif_import_certfr": True, "correctif_veille_certfr": True}, cookie=it)
    show("activer la veille avec l'import", st == 200 and cfg["correctif_veille_certfr"] is True, f"st={st}")

    cible = REFS[1]
    for nom, cookie in autres.items():
        reponses = [call("POST", f"/correctifs/avis/{ref}/ticket", cookie=cookie)[:2] for ref in (cible, INCONNUE)]
        show(f"{nom} : creation refusee en 404, que la reference existe ou non",
             all(r[0] == 404 and r[1] == reponses[0][1] for r in reponses), str(reponses))
    show("aucun ticket cree par les autres roles", statuts()[cible] == "a_valider")

    creations = []
    fils = [threading.Thread(target=lambda: creations.append(
        call("POST", f"/correctifs/avis/{cible}/ticket", cookie=it)[:2])) for _ in range(2)]
    [f.start() for f in fils]
    [f.join() for f in fils]
    creations.sort(key=lambda c: c[0])
    cree = creations[0][1]
    show("deux creations simultanees : un 201 et un 409",
         [c[0] for c in creations] == [201, 409] and creations[1][1].get("code") == "avis_certfr_deja_traite",
         str(creations))
    show("avis injoignable : ticket cree avec le lien, avis_importe faux",
         creations[0][0] == 201 and cree["avis_importe"] is False and set(cree) == {"ticket_id", "reference", "echeance",
                                                                                    "avis_importe", "statut",
                                                                                    "suivi_actif"}, str(cree))
    with Session(engine) as s:
        fiches = s.exec(select(TicketCorrectif).where(TicketCorrectif.reference_certfr == cible)).all()
        tickets_crees.extend(f.ticket_id for f in fiches)
        lien = fiches[0].lien if fiches else None
        trace = s.exec(select(AuditLog).where(AuditLog.action == "ticket_creation",
                                              AuditLog.target == cree.get("reference"))).first()
    show("un seul ticket pour la reference, lien sur l'adresse reglee",
         len(fiches) == 1 and statuts()[cible] == "ticket_cree" and lien == f"https://{HOTE_FICTIF}/avis/{cible}/",
         f"{len(fiches)} {lien}")
    show("audit de la creation : auteur et reference, sans titre",
         trace is not None and trace.actor == ADMIN and cible in trace.detail and "ZZVEI1" not in trace.detail)

    # Ticket annule : il ne compte plus, et deux clics simultanes n'en creent toujours qu'un.
    with Session(engine) as s:
        s.get(Ticket, cree["ticket_id"]).statut = "annule"
        avis = s.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == cible)).one()
        avis.statut, avis.ticket_id, avis.traite_le, avis.traite_par_account_id = "a_valider", None, None, None
        s.commit()
    creations = []
    fils = [threading.Thread(target=lambda: creations.append(
        call("POST", f"/correctifs/avis/{cible}/ticket", cookie=it)[:2])) for _ in range(2)]
    [f.start() for f in fils]
    [f.join() for f in fils]
    with Session(engine) as s:
        ids = [f.ticket_id for f in s.exec(select(TicketCorrectif).where(TicketCorrectif.reference_certfr == cible))]
    tickets_crees.extend(i for i in ids if i not in tickets_crees)
    show("ticket annule : un seul nouveau ticket pour deux clics simultanes",
         sorted(c[0] for c in creations) == [201, 409] and len(ids) == 2, f"{creations} {ids}")

    st, cfg, _ = call("PUT", "/parametres/tickets", {"correctif_import_certfr": False}, cookie=it)
    with Session(engine) as s:
        veille = appsettings.get(s, service.CLE_VEILLE)
        maj = s.exec(select(AuditLog).where(AuditLog.action == "tickets_parametres_maj")
                     .order_by(AuditLog.id.desc())).first()
    show("couper l'import coupe la veille, et l'audit le dit",
         st == 200 and veille == "0" and "correctif_veille_certfr=True->False" in (maj.detail or ""), f"st={st} {veille}")

    # Planificateur sur PostgreSQL : transport remplace dans ce processus, apres remise a zero de l'etat de lecture.
    certfr.telecharger_octets = faux_telechargement
    st, _, _ = call("PUT", "/parametres/tickets", {"correctif_veille_mots": ["zzvei1"]}, cookie=it)   # present au titre
    assert st == 200, f"produits suivis -> {st}"
    with Session(engine) as s:
        service.regler_veille(s, False, import_apres=True)
        appsettings.put(s, "correctif_import_certfr", "1")
        s.flush()
        service.regler_veille(s, True, import_apres=True)
        s.commit()
    with verrou_unique(service.VERROU_VEILLE) as pris:
        show("verrou deja tenu par une autre instance : aucune lecture", pris and service.lire_si_due() is False)
    lu = service.lire_si_due()
    with Session(engine) as s:
        nouveaux = s.exec(select(func.count()).select_from(CertfrAvisPropose)
                          .where(CertfrAvisPropose.reference.in_([REFS[5], "CERTFR-2026-ALE-990001"]))).one()
    show("lecture due : les deux flux proposes", lu is True and nouveaux == 2, f"lu={lu} n={nouveaux}")
    show("seconde lecture avant 6 h : rien", service.lire_si_due() is False)

    # Produits suivis sur PostgreSQL : l'avis non retenu n'est pas enregistre, l'alerte l'est, seul le nombre reste.
    with Session(engine) as s:
        for avis in s.exec(select(CertfrAvisPropose).where(
                CertfrAvisPropose.reference.in_([REFS[5], "CERTFR-2026-ALE-990001"]))).all():
            s.delete(avis)
        etat = service._lire_etat(s)
        etat.pop("derniere_tentative")
        service._ecrire_etat(s, etat)
        s.commit()
    st, _, _ = call("PUT", "/parametres/tickets", {"correctif_veille_mots": ["absent du flux"]}, cookie=it)
    lu = service.lire_si_due()
    with Session(engine) as s:
        refs = set(s.exec(select(CertfrAvisPropose.reference).where(
            CertfrAvisPropose.reference.in_([REFS[5], "CERTFR-2026-ALE-990001"]))).all())
        maj = s.exec(select(AuditLog).where(AuditLog.action == "tickets_parametres_maj")
                     .order_by(AuditLog.id.desc())).first()
    _, vue, _ = call("GET", "/correctifs/avis", cookie=it)
    show("produits suivis : alerte proposee, avis non retenu absent, 1 ignore",
         st == 200 and lu is True and refs == {"CERTFR-2026-ALE-990001"} and vue["veille"]["ignores"] == 1,
         f"st={st} lu={lu} {refs}")
    show("audit : le nombre de mots, jamais les mots",
         "correctif_veille_mots=1->1 mots" in (maj.detail or "") and "absent" not in (maj.detail or ""), str(maj.detail))

    # Arret demande entre le recontrole et l'ecriture : il attend la fin de la lecture (lignes de reglage verrouillees).
    with Session(engine) as s:
        etat = service._lire_etat(s)
        etat.pop("derniere_tentative")
        service._ecrire_etat(s, etat)
        s.commit()
    arrets, en_attente = [], []
    origine = service._references_connues

    def arreter_pendant_l_ecriture(session, references):
        fil = threading.Thread(target=lambda: arrets.append(
            call("PUT", "/parametres/tickets", {"correctif_veille_certfr": False}, cookie=it)[0]))
        fil.start()
        fil.join(3)
        en_attente.append((fil, fil.is_alive()))
        return origine(session, references)

    service._references_connues = arreter_pendant_l_ecriture
    try:
        lu = service.lire_si_due()
    finally:
        service._references_connues = origine
    [fil.join() for fil, _ in en_attente]
    with Session(engine) as s:
        veille = appsettings.get(s, service.CLE_VEILLE)
    show("arret pendant l'ecriture : il attend la lecture puis s'applique, sans interblocage",
         lu is True and [bloque for _, bloque in en_attente] == [True] and arrets == [200] and veille == "0",
         f"lu={lu} {[b for _, b in en_attente]} {arrets} {veille}")

    # Premiere activation, aucune ligne de reglage : il n'y a rien a verrouiller ligne par ligne, l'enregistrement attend
    # quand meme la lecture (sinon interblocage possible entre les deux).
    with Session(engine) as s:
        for cle in (service.CLE_ETAT, service.CLE_VEILLE, "correctif_import_certfr"):
            ligne = s.get(Setting, cle)
            if ligne:
                s.delete(ligne)
        s.commit()
    activations, en_attente = [], []
    origine = service.veille_active

    def activer_pendant_le_controle(session):
        fil = threading.Thread(target=lambda: activations.append(
            call("PUT", "/parametres/tickets",
                 {"correctif_import_certfr": True, "correctif_veille_certfr": True}, cookie=it)[0]))
        fil.start()
        fil.join(3)
        en_attente.append((fil, fil.is_alive()))
        return origine(session)

    service.veille_active = activer_pendant_le_controle
    try:
        lu = service.lire_si_due()
    finally:
        service.veille_active = origine
    [fil.join() for fil, _ in en_attente]
    show("lignes de reglage absentes : l'activation attend la lecture puis s'applique",
         lu is False and [bloque for _, bloque in en_attente] == [True] and activations == [200],
         f"lu={lu} {[b for _, b in en_attente]} {activations}")

    # Deux ecritures simultanees : intervalle et signalement a 24 h, chacun valide seul. Un declencheur retient la premiere
    # apres ses controles ; la seconde doit attendre son tour et lire la valeur ecrite, sinon les deux passent.
    ecritures = []

    def ecrire(cle):
        ecritures.append((cle, call("PUT", "/parametres/tickets", {cle: 24}, cookie=it)[0]))

    with engine.connect() as verrou:
        for ordre in (
                "CREATE OR REPLACE FUNCTION zzvei_attendre() RETURNS trigger AS $$ BEGIN "
                "PERFORM pg_advisory_xact_lock(990024); RETURN NEW; END $$ LANGUAGE plpgsql",
                "CREATE TRIGGER zzvei_attente BEFORE INSERT ON settings FOR EACH ROW "
                "WHEN (NEW.key LIKE 'correctif_veille_%_heures') EXECUTE FUNCTION zzvei_attendre()"):
            verrou.execute(text(ordre))
        verrou.commit()
        try:
            verrou.execute(text("SELECT pg_advisory_lock(990024)"))
            fils = [threading.Thread(target=ecrire, args=(cle,))
                    for cle in (svc.VEILLE_INTERVALLE_KEY, svc.VEILLE_ALERTE_KEY)]
            for fil in fils:
                fil.start()
                fil.join(2)
            verrou.execute(text("SELECT pg_advisory_unlock(990024)"))
            for fil in fils:
                fil.join(20)
        finally:
            # Sorti avant de rendre le verrou : sans cela le declencheur resterait sur la table des reglages.
            verrou.rollback()
            verrou.execute(text("SELECT pg_advisory_unlock_all()"))
            verrou.execute(text("DROP TRIGGER zzvei_attente ON settings"))
            verrou.execute(text("DROP FUNCTION zzvei_attendre()"))
            verrou.commit()
    with Session(engine) as s:
        durees = (svc.veille_intervalle_heures(s), appsettings.get(s, svc.VEILLE_ALERTE_KEY))
    show("deux durees ecrites en meme temps : la seconde attend et est refusee",
         sorted(statut for _, statut in ecritures) == [200, 422], f"{ecritures} {durees}")

    with Session(engine) as s:
        service.purger(s, utcnow() + timedelta(days=91))
    restants = statuts()
    show("purge : les avis traites depuis 90 jours partent, les non traites restent",
         REFS[2] not in restants and set(restants.values()) == {"a_valider"}, str(restants))
finally:
    nettoyer_veille()
    with Session(engine) as s:
        alerte = s.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-ALE-990001")).first()
        if alerte:
            s.delete(alerte)
        for modele, ids in ((Ticket, tickets_crees), (ApiToken, jetons), (Account, comptes), (User, salaries)):
            for ident in ids:
                ligne = s.get(modele, ident)
                if ligne:
                    s.delete(ligne)
        s.commit()

sys.exit(1 if fails else 0)
