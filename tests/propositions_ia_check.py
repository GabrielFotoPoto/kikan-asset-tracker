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

"""Proposition de l'IA locale (lot 16a), de bout en bout : droits sur /v1 et a l'ecran, portail, concurrence, audit,
anonymisation. L'IA est simulee par des appels du jeton. Donnees fictives ZZPI* uniquement, nettoyees en fin d'execution.
ASCII strict.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlmodel import Session, func, select  # noqa: E402

from app import tickets as svc  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog, Entite,  # noqa: E402
                        ExternalLink, Ticket, TicketComment, TicketPropositionIA, TicketSecurityDetail, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
CHANGE = "Le ticket a chang\u00e9 entre-temps"
fails = 0
tickets_crees = []


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail and not ok else ""))


def call(method, path, payload=None, cookie=None, bearer=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    assert s == 200, (user, s)
    return b["access_token"]


def jeton(adm, nom, droits, entite=None):
    corps = {"nom": nom, "source": nom.lower().replace("_", "-"), "droits": droits, "duree_jours": 30, "mode_strict": True,
             "usage": "outil", "portee_globale": entite is None}
    if entite is not None:
        corps["entites"] = [entite]
    s, b = call("POST", "/integrations/tokens", corps, cookie=adm)
    assert s == 201, (nom, s, b)
    return b["jeton"]


def dernier_audit():
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def attendre_file_vide(cookie, delai=30):
    """Une trace passee par la file d'attente arrive au journal environ une seconde plus tard (10 s apres un versement rate)."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        s, etat = call("GET", "/audit/integrite", cookie=cookie)
        if s == 200 and (etat.get("attente") or {}).get("en_attente") == 0:
            return
        time.sleep(0.5)
    show("file d'audit videe avant le repere", False, f"delai {delai} s depasse")
    raise SystemExit(1)


def audits(reference, depuis):
    with Session(engine) as s:
        return [(a.action, a.detail or "") for a in s.exec(
            select(AuditLog).where(AuditLog.target == reference, AuditLog.id > depuis).order_by(AuditLog.id)).all()]


def proposition(ticket_id):
    with Session(engine) as s:
        x = s.get(TicketPropositionIA, ticket_id)
        return x.model_dump() if x else None


def valeurs(ticket_id):
    with Session(engine) as s:
        t = s.get(Ticket, ticket_id)
        return (t.nature_code, t.criticite, t.titre, t.statut, t.niveau_securite)


def cleanup():
    with Session(engine) as s:
        toks = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZPI%"))).all()]
        for modele in (ApiDelegation, ApiTokenScope):
            for x in s.exec(select(modele).where(modele.token_id.in_(toks))).all():
                s.delete(x)
        s.flush()
        for t in s.exec(select(ApiToken).where(ApiToken.id.in_(toks))).all():
            s.delete(t)
        for x in s.exec(select(ExternalLink).where(ExternalLink.systeme.like("zzpi%"))).all():
            s.delete(x)
        ids_tickets = set(s.exec(select(Ticket.id).where(Ticket.titre.like("ZZPI%"))).all()) | set(tickets_crees)
        for tid in ids_tickets:
            for modele in (TicketComment, TicketPropositionIA, TicketSecurityDetail):
                for x in s.exec(select(modele).where(modele.ticket_id == tid)).all():
                    s.delete(x)
        s.flush()
        for t in s.exec(select(Ticket).where(Ticket.id.in_(ids_tickets))).all():
            s.delete(t)
        s.flush()
        comptes = s.exec(select(Account).where(Account.username.like("zzpi_%"))).all()
        for c in comptes:
            for x in s.exec(select(AccountScope).where(AccountScope.account_id == c.id)).all():
                s.delete(x)
        s.flush()
        for c in comptes:
            s.delete(c)
        s.flush()
        for u in s.exec(select(User).where(User.matricule.like("ZZ-TEST-PI%"))).all():
            s.delete(u)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZPI%"))).all():
            s.delete(e)
        s.commit()


def main():
    adm = login(ADMIN, ADMIN_PW)
    ents = {}
    for c in "AB":
        s, e = call("POST", "/entites", {"nom": f"ZZPI Entite {c}", "code": f"ZZPI{c}"}, cookie=adm)
        assert s == 201, (s, e)
        ents[c] = e["id"]
    s, u = call("POST", "/users", {"matricule": "ZZ-TEST-PI", "nom": "ZZPINOM", "prenom": "Test",
                                   "email": "zzpi.a@exemple.test", "entite_id": ents["A"]}, cookie=adm)
    assert s == 201, (s, u)
    from app.auth import hash_password
    with Session(engine) as s:
        for nom, role in (("rh", "rh"), ("lec", "lecture"), ("dem", "demandeur")):
            s.add(Account(username="zzpi_" + nom, hashed_password=hash_password(PW), role=role, actif=True,
                          portee_globale=role != "demandeur", user_id=u["id"] if role == "demandeur" else None))
        s.commit()

    flux = jeton(adm, "ZZPI_flux", ["tickets_creation", "tickets_proposition"], ents["A"])
    with Session(engine) as session:
        flux_id = session.exec(select(func.max(ApiToken.id)).where(ApiToken.nom == "ZZPI_flux")).one()
    seul = jeton(adm, "ZZPI_seul", ["tickets_proposition"], ents["A"])
    autre = jeton(adm, "ZZPI_autre", ["tickets_proposition"], ents["A"])
    sans = jeton(adm, "ZZPI_sans", ["tickets_creation", "tickets_lecture", "tickets_ecriture"], ents["A"])

    def ouvrir(cle, jet=None, demandeur=True):
        corps = {"nature_code": "panne_materiel", "titre": "ZZPI " + cle, "description": "ZZPI", "canal": "email",
                 "entite_code": "ZZPIA"}
        if demandeur:
            corps["demandeur_email"] = "zzpi.a@exemple.test"
        s, t = call("PUT", "/v1/tickets/zzpi-" + cle, corps, bearer=jet or flux)
        assert s == 200, (s, t)
        tickets_crees.append(t["id"])
        return t["id"], t["reference"]

    def envoyer(ref, corps, jet=None):
        return call("PUT", f"/v1/tickets/{ref}/proposition", corps, bearer=jet or flux)

    def appliquer(tid, champs, version=1, cookie=adm):
        return call("POST", f"/tickets/{tid}/proposition/appliquer", {"version": version, "champs": champs}, cookie=cookie)

    tid, ref = ouvrir("principal")
    TOUT = {"nature_code": "incident_logiciel", "criticite": "critique", "titre": "ZZPI <img>\n\u202efige",
            "modele": "modele-local"}
    VUS = {"nature_code": "panne_materiel", "criticite": "moyenne", "titre": "ZZPI principal"}

    print("== 1. /v1 : droits et portee ==")
    show("sans jeton -> 401", call("PUT", f"/v1/tickets/{ref}/proposition", TOUT)[0] == 401)
    show("sans le droit -> 403", envoyer(ref, TOUT, sans)[0] == 403)
    show("jeton tickets_proposition seul : lire, statut et note -> 403",
         call("GET", f"/v1/tickets/{ref}", bearer=seul)[0] == 403
         and call("POST", f"/v1/tickets/{ref}/statut", {"statut": "en_cours"}, bearer=seul)[0] == 403
         and call("POST", f"/v1/tickets/{ref}/commentaires", {"contenu": "ZZPI", "interne": True}, bearer=seul)[0] == 403)
    inconnu = envoyer("TKT-1999-9999", TOUT)
    show("ticket inconnu -> 404", inconnu[0] == 404, inconnu)
    show("cree par un autre systeme -> meme 404", envoyer(ref, TOUT, autre) == inconnu, envoyer(ref, TOUT, autre))
    s, t = call("POST", "/tickets", {"nature_code": "panne_materiel", "titre": "ZZPI ecran", "entite_id": ents["A"],
                                     "user_id": u["id"]}, cookie=adm)
    assert s == 201, (s, t)
    tickets_crees.append(t["id"])
    show("ticket saisi a l'ecran -> meme 404", envoyer(t["reference"], TOUT) == inconnu)
    hors = jeton(adm, "ZZPI_hors", ["tickets_proposition"], ents["B"])
    show("hors perimetre -> meme 404", envoyer(ref, TOUT, hors) == inconnu)
    s, b = call("POST", "/integrations/tokens", {"nom": "ZZPI_assist", "source": "zzpi-assist",
                "droits": ["tickets_proposition"], "duree_jours": 30, "usage": "assistant",
                "roles_delegants": ["informatique"], "portee_globale": True}, cookie=adm)
    show("jeton assistant avec tickets_proposition -> 422", s == 422, (s, b))
    for nom, corps in (("champ inconnu", {"criticite": "haute", "statut": "ferme"}),
                       ("modele avec espace", {"criticite": "haute", "modele": "a b"}),
                       ("modele trop long", {"criticite": "haute", "modele": "a" * 81}),
                       ("indisponible avec un champ", {"indisponible": True, "criticite": "haute"}),
                       ("aucune valeur valable", {"criticite": "urgente"}),
                       ("nature avec caractere nul", {"nature_code": "panne\x00", "criticite": "haute"}),
                       ("nature avec substitut isole", {"nature_code": "\ud800"})):
        s, b = envoyer(ref, corps)
        show(f"{nom} -> 422, rien d'enregistre", s == 422 and proposition(tid) is None, (s, b))

    print("== 2. Reception et lecture ==")
    attendre_file_vide(adm)
    depuis = dernier_audit()
    avant = valeurs(tid)
    s, r = envoyer(ref, TOUT)
    show("enregistree", s == 200 and r == {"reference": ref, "resultat": "enregistree", "version": 1,
                                           "champs_retenus": ["nature_code", "criticite", "titre"], "champs_ignores": []}, r)
    show("le ticket ne change pas", valeurs(tid) == avant, valeurs(tid))
    trace = audits(ref, depuis)
    show("audit de reception sans contenu", trace == [("ticket_proposition_ia_recue",
         f"retenus=nature_code,criticite,titre ignores=- jeton={flux_id}")], trace)
    s, vue = call("GET", f"/tickets/{tid}", cookie=adm)
    show("lue a l'ecran : titre sur une ligne sans caractere bidirectionnel",
         s == 200 and vue["proposition_ia"]["titre"] == "ZZPI <img> fige" and vue["proposition_ia"]["statut"] == "a_verifier"
         and vue["proposition_ia"]["nature_libelle"], vue)
    s, vue = call("GET", f"/tickets/{tid}", cookie=login("zzpi_dem", PW))
    show("portail : cle proposition_ia absente", s == 200 and "proposition_ia" not in vue and "fige" not in str(vue), vue)
    s, vue = call("GET", f"/v1/tickets/{ref}", bearer=sans)
    show("/v1 lecture du ticket : pas de proposition", s == 200 and "proposition_ia" not in vue and "fige" not in str(vue), vue)

    print("== 3. Ecran : droits ==")
    routes = [("appliquer", {"version": 1, "champs": VUS}), ("ecarter", {"version": 1}), ("retablir-titre", {"version": 1}),
              ("appliquer", {"inconnu": 1})]
    absent = call("POST", "/tickets/99999999/proposition/ecarter", {"version": 1}, cookie=adm)
    show("ticket inexistant -> 404", absent[0] == 404, absent)
    for role in ("rh", "lec", "dem"):
        ck = login("zzpi_" + role, PW)
        vus = [call("POST", f"/tickets/{i}/proposition/{a}", c, cookie=ck) for i in (tid, 99999999) for a, c in routes]
        show(f"{role} : 404 identique a un ticket inexistant, corps invalide compris", all(v == absent for v in vus), vus)
    show("sans session -> 401", all(call("POST", f"/tickets/{tid}/proposition/{a}", c)[0] == 401 for a, c in routes))
    show("aucun refus n'a ecrit", valeurs(tid) == avant and proposition(tid)["statut"] == "a_verifier")

    print("== 4. Appliquer : concurrence ==")
    s, _ = call("PUT", f"/tickets/{tid}", {"criticite": "faible"}, cookie=adm)
    s, r = appliquer(tid, VUS)
    show("valeur changee depuis l'affichage -> 409", s == 409 and r["detail"] == CHANGE and valeurs(tid)[1] == "faible", (s, r))
    attendre_file_vide(adm)
    depuis = dernier_audit()
    reponses = []
    barriere = threading.Barrier(2)

    def clic():
        barriere.wait()
        reponses.append(appliquer(tid, {**VUS, "criticite": "faible"}))

    fils = [threading.Thread(target=clic) for _ in range(2)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    show("deux clics simultanes : un 200, un 409", sorted(x[0] for x in reponses) == [200, 409], reponses)
    show("valeurs ecrites une fois", valeurs(tid)[:3] == ("incident_logiciel", "critique", "ZZPI <img> fige"), valeurs(tid))
    trace = audits(ref, depuis)
    show("une seule trace, codes avant et apres, sans le titre", trace == [("ticket_proposition_ia_appliquee",
         "nature=panne_materiel->incident_logiciel, criticite=faible->critique, titre modifi\u00e9")], trace)
    ok = next(x[1] for x in reponses if x[0] == 200)
    show("la reponse porte le ticket et qui a applique",
         ok["titre"] == "ZZPI <img> fige" and ok["proposition_ia"]["traitee_par"] and ok["proposition_ia"]["traitee_le"], ok)
    s, r = envoyer(ref, TOUT)
    show("renvoi apres application -> inchange", s == 200 and (r["resultat"], r["version"]) == ("inchange", None), r)

    attendre_file_vide(adm)
    depuis = dernier_audit()
    s, r = call("POST", f"/tickets/{tid}/proposition/retablir-titre", {"version": 1}, cookie=adm)
    show("ancien titre retabli, avec une trace", s == 200 and r["titre"] == "ZZPI principal"
         and [a for a, _ in audits(ref, depuis)] == ["ticket_proposition_ia_titre_retabli"], (s, r))

    print("== 5. Ecarter, indisponible, ticket clos, securite ==")
    tid2, ref2 = ouvrir("ecarter")
    show("indisponible enregistre", envoyer(ref2, {"indisponible": True})[1]["resultat"] == "enregistree"
         and proposition(tid2)["statut"] == "indisponible")
    s, r = envoyer(ref2, {"nature_code": "message_suspect", "criticite": "haute"})
    show("vraie proposition ensuite : remplace la ligne", (s, r["version"]) == (200, 2), r)
    s, r = envoyer(ref2, {"indisponible": True})
    show("indisponible sur une proposition en attente -> inchange, proposition gardee",
         (s, r["resultat"]) == (200, "inchange") and proposition(tid2)["statut"] == "a_verifier", r)
    s, r = appliquer(tid2, {"nature_code": "panne_materiel"}, version=2)
    show("nature de securite -> 422, niveau inchange", s == 422 and valeurs(tid2)[4] == "aucun", (s, r))
    attendre_file_vide(adm)
    depuis = dernier_audit()
    s, r = call("POST", f"/tickets/{tid2}/proposition/ecarter", {"version": 2}, cookie=adm)
    show("ecartee, tracee", s == 200 and r["proposition_ia"]["statut"] == "ecartee"
         and [a for a, _ in audits(ref2, depuis)] == ["ticket_proposition_ia_ecartee"], (s, r))
    show("renvoi -> inchange", envoyer(ref2, {"criticite": "haute"})[1]["resultat"] == "inchange")
    tid3, ref3 = ouvrir("clos", demandeur=False)
    envoyer(ref3, {"criticite": "haute"})
    call("POST", f"/tickets/{tid3}/statut", {"statut": "annule"}, cookie=adm)
    s, r = appliquer(tid3, {"criticite": "moyenne"})
    show("ticket clos : appliquer -> 409", s == 409 and valeurs(tid3)[1] == "moyenne", (s, r))
    show("ticket clos : reception inchange", envoyer(ref3, {"criticite": "faible"})[1]["resultat"] == "inchange"
         and proposition(tid3)["criticite"] == "haute")

    print("== 6. Anonymisation ==")
    with Session(engine) as s:
        svc.anonymiser_ticket(s, s.get(Ticket, tid))
        s.commit()
    show("ligne supprimee, ancien titre compris", proposition(tid) is None)
    show("ticket anonymise -> 404 a l'ecran et sur /v1", appliquer(tid, VUS)[0] == 404 and envoyer(ref, TOUT)[0] == 404)


if __name__ == "__main__":
    cleanup()
    try:
        main()
    finally:
        cleanup()
    print("ECHECS: %d" % fails)
    sys.exit(1 if fails else 0)
