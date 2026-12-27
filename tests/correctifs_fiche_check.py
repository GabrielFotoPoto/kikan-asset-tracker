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

"""Fiche du correctif d'un ticket (etape 2 du lot T2), de bout en bout : droits a l'ecran et sur /v1, lien, motif, textes,
etat en attente, changement de nature, confirmation d'un assistant, ecritures simultanees, anonymisation et purge.
Donnees fictives ZZCF* uniquement, nettoyees en fin d'execution. ASCII strict.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

sys.path.insert(0, "/app")

from fastapi import HTTPException  # noqa: E402
from sqlmodel import Session, func, select, text  # noqa: E402

from app import confirmations, durees_jetons_assistant, tickets as svc  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (AuditAttente, Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog,  # noqa: E402
                        Confirmation, Entite, Ticket, TicketComment, TicketCorrectif, TicketSecurityDetail, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SECRET = "ZZCF_TEXTE_CONFIDENTIEL"
LIEN = "https://editeur.exemple.test/avis/zzcf"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail and not ok else ""))


def call(method, path, payload=None, cookie=None, bearer=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if delegation:
        h["X-Kikan-Delegation"] = delegation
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


def jeton(adm, nom, droits, *, assistant=False, entites=None):
    corps = {"nom": nom, "source": nom.lower().replace("_", "-"), "droits": droits, "duree_jours": 30, "mode_strict": True,
             "usage": "assistant" if assistant else "outil", "portee_globale": entites is None}
    if assistant:
        corps["roles_delegants"] = ["informatique"]
    if entites is not None:
        corps["entites"] = entites
    s, b = call("POST", "/integrations/tokens", corps, cookie=adm)
    assert s == 201, (nom, s, b)
    return b["id"], b["jeton"]


def valider(cookie, conf_id):
    s, carte = call("GET", "/confirmations/" + conf_id, cookie=cookie)
    assert s == 200, (s, carte)
    return carte, *call("POST", "/confirmations/" + conf_id + "/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)


def attendre_file():
    """Les traces passees par la file d'attente arrivent au journal environ une seconde plus tard."""
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        with Session(engine) as s:
            if s.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.3)


def audits(reference, depuis):
    attendre_file()
    with Session(engine) as s:
        return [(a.action, a.detail or "") for a in s.exec(
            select(AuditLog).where(AuditLog.target == reference, AuditLog.id > depuis).order_by(AuditLog.id)).all()]


def dernier_audit():
    attendre_file()
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def ligne(ticket_id):
    with Session(engine) as s:
        cor = s.get(TicketCorrectif, ticket_id)
        return cor.model_dump() if cor else None


def cleanup():
    with Session(engine) as s:
        toks = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZCF%"))).all()]
        for modele in (Confirmation, ApiDelegation, ApiTokenScope):
            for x in s.exec(select(modele).where(modele.token_id.in_(toks))).all():
                s.delete(x)
        s.flush()
        for t in s.exec(select(ApiToken).where(ApiToken.id.in_(toks))).all():
            s.delete(t)
        ids_tickets = set(s.exec(select(Ticket.id).where(Ticket.titre.like("ZZCF%"))).all()) | set(tickets_crees)
        for tid in ids_tickets:
            for modele in (TicketComment, TicketCorrectif, TicketSecurityDetail):
                for x in s.exec(select(modele).where(modele.ticket_id == tid)).all():
                    s.delete(x)
            s.flush()
            t = s.get(Ticket, tid)
            if t:
                s.delete(t)
        s.flush()
        for a in s.exec(select(Account).where(Account.username.like("zzcf_%"))).all():
            for x in s.exec(select(AccountScope).where(AccountScope.account_id == a.id)).all():
                s.delete(x)
            s.flush()
            s.delete(a)
        s.flush()
        for u in s.exec(select(User).where(User.matricule.like("ZZ-TEST-CF%"))).all():
            s.delete(u)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZCF%"))).all():
            s.delete(e)
        s.commit()


tickets_crees = []


def main():
    adm = login(ADMIN, ADMIN_PW)
    ents, users = {}, {}
    for c in "AB":
        s, e = call("POST", "/entites", {"nom": f"ZZCF Entite {c}", "code": f"ZZCF{c}"}, cookie=adm)
        assert s == 201, (s, e)
        ents[c] = e["id"]
        s, u = call("POST", "/users", {"matricule": f"ZZ-TEST-CF{c}", "nom": f"ZZCF{c}", "prenom": "Test",
                                       "email": f"zzcf.{c.lower()}@exemple.test", "entite_id": e["id"]}, cookie=adm)
        assert s == 201, (s, u)
        users[c] = u["id"]
    from app.auth import hash_password
    with Session(engine) as s:
        for nom, role in (("rh", "rh"), ("lec", "lecture"), ("dem", "demandeur")):
            s.add(Account(username="zzcf_" + nom, hashed_password=hash_password(PW), role=role, actif=True,
                          portee_globale=role != "demandeur", user_id=users["A"] if role == "demandeur" else None))
        s.commit()

    def ouvrir(titre, entite="A", nature="correctif_securite"):
        s, t = call("POST", "/tickets", {"nature_code": nature, "titre": "ZZCF " + titre, "description": "ZZCF",
                                         "user_id": users[entite]}, cookie=adm)
        assert s == 201, (s, t)
        tickets_crees.append(t["id"])
        return t["id"], t["reference"]

    tid, ref = ouvrir("principal")
    url = f"/tickets/{tid}/correctif"
    complet = {"lien": LIEN, "titre": "ZZCF avis", "applicabilite": "concerne", "importance_choisie": "haute",
               "analyse": SECRET + " <script>alert(1)</script>", "contournement": SECRET, "correctif_disponible": False}

    print("== 1. Ecran : droits ==")
    absent = call("GET", "/tickets/99999999/correctif", cookie=adm)
    show("ticket inexistant -> 404", absent[0] == 404, absent)
    for role in ("rh", "lec", "dem"):
        ck = login("zzcf_" + role, PW)
        vus = [call(m, f"/tickets/{i}/correctif", p, cookie=ck) for i in (tid, 99999999)
               for m, p in (("GET", None), ("PUT", complet), ("PUT", {"applicabilite": "zz", "inconnu": 1}))]
        show(f"{role} : 404 identique a un ticket inexistant, corps compris (GET, PUT, PUT invalide)",
             all(v == absent for v in vus), vus)
        if role == "dem":
            portail = [call("GET", p, cookie=ck) for p in ("/tickets", f"/tickets/{tid}")]
            show("portail salarie : rien de la fiche", portail[0][0] == 200 and "echeance_le" not in str(portail)
                 and "applicabilite" not in str(portail), portail)
    show("sans session -> 401", call("GET", url)[0] == 401 and call("PUT", url, complet)[0] == 401)
    show("aucun refus n'a ecrit", ligne(tid)["lien"] is None and ligne(tid)["applicabilite"] == "a_analyser", ligne(tid))

    print("== 2. Ecran : saisie ==")
    depuis = dernier_audit()
    avant = ligne(tid)["echeance_le"]
    s, f = call("PUT", url, complet, cookie=adm)
    show("fiche enregistree et relue, texte garde tel quel, en attente, echeance inchangee",
         s == 200 and f["en_attente_correctif"] is True and f["echeance_le"] == str(avant)
         and all(f[c] == v for c, v in complet.items()) and call("GET", url, cookie=adm) == (200, f), f)
    s, f = call("PUT", url, {"correctif_disponible": True}, cookie=adm)
    show("correctif publie : plus en attente", s == 200 and f["en_attente_correctif"] is False, f)
    s, f = call("PUT", url, {"importance_choisie": "faible"}, cookie=adm)
    show("importance faible : echeance longue", s == 200 and f["echeance_le"] > str(avant), f)
    traces = audits(ref, depuis)
    show("audit : fiche et importance tracees, aucun texte ni lien", {a for a, _ in traces} >=
         {"ticket_correctif_fiche", "ticket_correctif_importance"} and SECRET not in str(traces)
         and "editeur.exemple" not in str(traces) and "ZZCF avis" not in str(traces), traces)
    etat = ligne(tid)
    for nom, corps in (("lien http", {"lien": "http://editeur.exemple.test/"}), ("lien javascript", {"lien": "javascript:alert(1)"}),
                       ("identifiants dans le lien", {"lien": "https://zz:zz@editeur.exemple.test/"}),
                       ("lien avec NUL", {"lien": LIEN + "\x00"}), ("lien trop long", {"lien": LIEN + "a" * 500}),
                       ("NUL dans le titre", {"titre": "a\x00b"}), ("NUL dans l'analyse", {"analyse": "a\x00b"}),
                       ("NUL dans le contournement", {"contournement": "a\x00b"}), ("texte trop long", {"analyse": "a" * 3001}),
                       ("non concerne sans motif", {"applicabilite": "non_concerne", "analyse": " "}),
                       ("applicabilite inconnue", {"applicabilite": "zz"}), ("champ inconnu", {"zz": 1})):
        s, b = call("PUT", url, corps, cookie=adm)
        show(f"{nom} -> 422", s == 422, (s, b))
    show("aucun 422 n'a ecrit", ligne(tid) == etat)
    s, f = call("PUT", url, {"applicabilite": "non_concerne"}, cookie=adm)
    show("non concerne avec motif -> 200", s == 200 and f["applicabilite"] == "non_concerne", f)

    print("== 3. Changement de nature ==")
    _, avant_sortie = call("GET", url, cookie=adm)
    call("PUT", f"/tickets/{tid}", {"nature_code": "autre"}, cookie=adm)
    show("hors suivi : fiche introuvable", call("GET", url, cookie=adm)[0] == 404 and call("PUT", url, complet, cookie=adm)[0] == 404)
    show("hors suivi : donnees gardees", ligne(tid)["analyse"] == complet["analyse"])
    call("PUT", f"/tickets/{tid}", {"nature_code": "correctif_securite"}, cookie=adm)
    s, f = call("GET", url, cookie=adm)
    show("retour dans le suivi : memes donnees", s == 200 and all(f[c] == avant_sortie[c] for c in complet), f)

    print("== 4. /v1 : jeton outil ==")
    _, sans = jeton(adm, "ZZCF_SANS", ["tickets_lecture", "tickets_ecriture"])
    _, lec = jeton(adm, "ZZCF_LEC", ["correctifs_lecture"])
    _, ecr = jeton(adm, "ZZCF_ECR", ["correctifs_ecriture"])
    _, lim = jeton(adm, "ZZCF_LIM", ["correctifs_lecture", "correctifs_ecriture"], entites=[ents["A"]])
    v1 = f"/v1/tickets/{ref}/correctif"
    show("jeton sans droit -> 403 en lecture et en ecriture",
         call("GET", v1, bearer=sans)[0] == 403 and call("PUT", v1, {"titre": "ZZCF"}, bearer=sans)[0] == 403)
    show("lecture seule n'ecrit pas", call("PUT", v1, {"titre": "ZZCF"}, bearer=lec)[0] == 403)
    show("ecriture seule ne lit pas", call("GET", v1, bearer=ecr)[0] == 403)
    depuis = dernier_audit()
    s, f = call("GET", v1, bearer=lec)
    show("lecture : fiche complete et tracee", s == 200 and f["lien"] == LIEN and f["texte_masque"] is False
         and [a for a, _ in audits(ref, depuis)] == ["api_ticket_correctif_lecture"], f)
    etat, depuis = ligne(tid), dernier_audit()
    s, b = call("PUT", v1 + "?dry_run=true", {"contournement": SECRET + "2"}, bearer=ecr)
    show("dry_run : rien n'est ecrit", s == 200 and b["simulation"] is True and b["id"] is None and ligne(tid) == etat
         and [a for a, _ in audits(ref, depuis)] == ["api_ticket_correctif_maj_simulation"], b)
    s, b = call("PUT", v1, {"contournement": SECRET + "2"}, bearer=ecr)
    s2, b2 = call("PUT", v1, {"contournement": SECRET + "2"}, bearer=ecr)
    show("ecriture : reponse sans valeur, identique meme sans changement", s == s2 == 200 and b == b2
         and set(b) == {"simulation", "resultat", "id", "reference"} and ligne(tid)["contournement"] == SECRET + "2", (b, b2))
    show("audit /v1 sans contenu", SECRET not in str(audits(ref, depuis)))
    for nom, corps in (("lien http", {"lien": "http://editeur.exemple.test/"}), ("motif efface", {"analyse": None}),
                       ("NUL", {"titre": "a\x00"}), ("corps vide", {})):
        s, b = call("PUT", v1, corps, bearer=ecr)
        show(f"/v1 {nom} -> 422 sans rendre de valeur", s == 422 and SECRET not in str(b), (s, b))
    _, ref_b = ouvrir("autre entite", "B")
    for m, p in (("GET", None), ("PUT", {"titre": "ZZCF"})):
        hors = call(m, f"/v1/tickets/{ref_b}/correctif", p, bearer=lim)
        inex = call(m, "/v1/tickets/TKT-1999-9999/correctif", p, bearer=lim)
        show(f"{m} hors perimetre d'entite : 404 identique a un ticket inexistant", hors[0] == 404 and hors == inex, (hors, inex))
    show("reference avec NUL : ni 500 ni ecriture", all(call(m, "/v1/tickets/TKT%00/correctif", p, bearer=lim)[0] in (400, 404, 422)
                                                       for m, p in (("GET", None), ("PUT", {"titre": "ZZCF"}))))

    print("== 5. /v1 : ticket de securite ==")
    sid, sref = ouvrir("securite")
    call("PUT", f"/tickets/{sid}/correctif", complet, cookie=adm)
    s, b = call("POST", f"/tickets/{sid}/securite/niveau", {"niveau_securite": "signale"}, cookie=adm)
    assert s == 200, (s, b)
    s, f = call("GET", f"/v1/tickets/{sref}/correctif", bearer=lec)
    show("lecture masquee", s == 200 and f["texte_masque"] is True and SECRET not in str(f)
         and all(f[c] is None for c in ("lien", "titre", "analyse", "contournement")), f)
    show("ecriture refusee 403", call("PUT", f"/v1/tickets/{sref}/correctif", {"titre": "ZZCF"}, bearer=ecr)[0] == 403)

    print("== 6. /v1 : assistant ==")
    id_ass, ass = jeton(adm, "ZZCF_ASS", ["correctifs_lecture", "correctifs_ecriture"], assistant=True)
    s, d = call("POST", "/delegations", {"token_id": id_ass}, cookie=adm)
    assert s == 201, (s, d)
    d = d["delegation"]
    s, b = call("PUT", v1, {"titre": "ZZCF ass"}, bearer=ass, delegation=d)
    show("ecriture directe -> 403 confirmation requise", s == 403 and "confirmation" in str(b), b)
    s, b = call("PUT", v1 + "?dry_run=true", {"titre": "ZZCF ass", "contournement": None}, bearer=ass, delegation=d)
    show("simulation : carte proposee, rien d'ecrit", s == 200 and b["confirmation"]["id"] and ligne(tid)["titre"] == "ZZCF avis", b)
    depuis = dernier_audit()
    carte, s, b = valider(adm, b["confirmation"]["id"])
    show("carte : champs modifies annonces", "contournement" in str(carte) and "ZZCF ass" in str(carte), carte)
    show("clic : seuls les champs annonces changent, null efface", s == 200 and ligne(tid)["titre"] == "ZZCF ass"
         and ligne(tid)["contournement"] is None and ligne(tid)["lien"] == LIEN, (s, b))
    show("clic : audit sans contenu", audits(ref, depuis) and "ZZCF ass" not in str(audits(ref, depuis)), audits(ref, depuis))
    s, b = call("PUT", v1 + "?dry_run=true", {"titre": "ZZCF ass2"}, bearer=ass, delegation=d)
    call("PUT", url, {"titre": "ZZCF humain"}, cookie=adm)
    _, s, b = valider(adm, b["confirmation"]["id"])
    show("fiche changee entre la carte et le clic -> 409", s == 409 and ligne(tid)["titre"] == "ZZCF humain", (s, b))

    print("== 6 bis. Ticket supprime juste apres le commit du clic, puis contenu d'une carte echue ==")

    def supprimer(s, t):
        s.delete(s.get(TicketCorrectif, t.id))
        for c in s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id)).all():
            s.delete(c)
        s.flush()
        s.delete(t)

    def supprimer_a_part(ticket_id):
        with Session(engine) as autre:
            supprimer(autre, autre.get(Ticket, ticket_id))
            autre.commit()

    def proposer(reference, corps):
        s, b = call("PUT", f"/v1/tickets/{reference}/correctif?dry_run=true", corps, bearer=ass, delegation=d)
        assert s == 200, (s, b)
        return b["confirmation"]["id"]

    cid, cref = ouvrir("supprime au clic")
    conf_id, depuis = proposer(cref, {"titre": "ZZCF clic", "importance_choisie": "faible"}), dernier_audit()
    with Session(engine) as s:
        conf = s.get(Confirmation, conf_id)
        clic = confirmations.Clic(account=s.get(Account, conf.account_id), jti=conf.jti, empreinte=conf.empreinte)
        commit = s.commit
        s.commit = lambda: (commit(), supprimer_a_part(cid))
        recu = confirmations.valider(s, conf_id, clic)
    noms = [a for a, _ in audits(cref, depuis)]
    show("clic : recu normal, chaque trace ecrite une seule fois", recu["statut"] == "validee" and ligne(cid) is None
         and sorted(noms) == ["api_ticket_correctif_maj", "ticket_correctif_fiche", "ticket_correctif_importance"], (recu, noms))

    def carte(conf_id):
        with Session(engine) as s:
            return s.get(Confirmation, conf_id).model_dump()

    def sans_copie(conf_id, statut):
        c = carte(conf_id)
        return c["statut"] == statut and c["contenu"] is None and c["cible"] == "" and SECRET not in str(c) and LIEN not in str(c)

    def cliquer(conf_id, sortie):
        sortie.append(call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte(conf_id)["empreinte"]}, cookie=adm)[0])

    def traces_de(conf_id):
        attendre_file()
        with Session(engine) as s:
            return [a.action for a in s.exec(select(AuditLog).where(AuditLog.target == f"confirmations/{conf_id}")).all()]

    corps_carte = {"lien": LIEN, "contournement": SECRET}
    echue = proposer(ouvrir("carte echue")[1], corps_carte)
    with Session(engine) as s:
        confirmations.purger(s, svc.utcnow() + timedelta(minutes=durees_jetons_assistant.BORNES["confirmation_validite_min"][0]))
    show("carte echue : passage du planificateur, plus aucune copie de la fiche", sans_copie(echue, "expiree"), carte(echue)["statut"])

    print("== 6 ter. Anonymisation et cartes en attente ==")
    eid, eref = ouvrir("anonymise, puis clic")
    conf_id, sortie = proposer(eref, corps_carte), []
    with Session(engine) as s:
        svc.anonymiser_ticket(s, s.get(Ticket, eid))
        s.commit()
    show("anonymisation : carte annulee et videe aussitot", sans_copie(conf_id, "annulee"), carte(conf_id)["statut"])
    cliquer(conf_id, sortie)
    show("clic ensuite : 409, rien d'ecrit, une seule trace d'annulation", sortie == [409] and ligne(eid)["lien"] is None
         and traces_de(conf_id).count("confirmation_annulee") == 1, (sortie, traces_de(conf_id)))

    for nom, carte_prise in (("le clic attend la carte", False), ("le clic tient la carte et attend le ticket", True)):
        eid, eref = ouvrir("anonymisation d'abord")
        conf_id, sortie = proposer(eref, corps_carte), []
        with Session(engine) as s:
            t = s.exec(select(Ticket).where(Ticket.id == eid).with_for_update()).one()
            fil = threading.Thread(target=cliquer, args=(conf_id, sortie))
            if carte_prise:
                fil.start()
                time.sleep(0.7)
            # Toute attente de verrou ici echoue aussitot : sinon PostgreSQL sacrifie le clic et cache l'interblocage.
            s.exec(text("SET LOCAL lock_timeout = '50ms'"))
            svc.anonymiser_ticket(s, t)
            s.flush()
            if not carte_prise:
                fil.start()
                time.sleep(0.7)
            attend = fil.is_alive()
            s.commit()
        fil.join()
        show(f"anonymisation d'abord ({nom}) : refus, carte videe, rien d'ecrit, une trace",
             attend and sortie[0] in (404, 409) and sans_copie(conf_id, "annulee") and ligne(eid)["lien"] is None
             and traces_de(conf_id).count("confirmation_annulee") == 1, (attend, sortie, traces_de(conf_id)))

    eid, eref = ouvrir("clic d'abord")
    conf_id, erreurs = proposer(eref, corps_carte), []

    def anonymiser_a_part():
        try:
            with Session(engine) as autre:
                svc.anonymiser_ticket(autre, autre.exec(select(Ticket).where(Ticket.id == eid).with_for_update()).one())
                autre.commit()
        except Exception as exc:  # noqa: BLE001
            erreurs.append(type(exc).__name__)

    fil = threading.Thread(target=anonymiser_a_part)
    with Session(engine) as s:
        conf = s.get(Confirmation, conf_id)
        clic = confirmations.Clic(account=s.get(Account, conf.account_id), jti=conf.jti, empreinte=conf.empreinte)
        commit, attentes = s.commit, []

        def commit_pendant_l_anonymisation():
            if not attentes:
                fil.start()
                time.sleep(0.7)
                attentes.append(fil.is_alive())
            commit()

        s.commit = commit_pendant_l_anonymisation
        recu = confirmations.valider(s, conf_id, clic)
    fil.join()
    show("clic d'abord : valide, puis tout est efface par l'anonymisation", attentes == [True] and not erreurs
         and recu["statut"] == "validee" and sans_copie(conf_id, "validee") and ligne(eid)["lien"] is None
         and ligne(eid)["contournement"] is None, (attentes, erreurs, recu["statut"]))

    eid, eref = ouvrir("carte creee pendant l'anonymisation")
    modele, sortie = proposer(eref, corps_carte), []

    def proposer_a_part():
        """Etat exact apres une simulation reussie : la demande s'enregistre alors que l'anonymisation a deja cherche les cartes."""
        with Session(engine) as autre:
            m = autre.get(Confirmation, modele)
            try:
                confirmations.proposer(
                    autre, token=autre.get(ApiToken, m.token_id), delegation=autre.get(ApiDelegation, m.delegation_id),
                    account=autre.get(Account, m.account_id), genre="ticket_correctif",
                    contenu={**corps_carte, "reference": eref, "champs_modifies": ["contournement", "lien"]},
                    resultat_simule="modifie", objet_id=eid, version_contrat="1")
                sortie.append(200)
            except HTTPException as exc:
                sortie.append(exc.status_code)

    with Session(engine) as s:
        t = s.exec(select(Ticket).where(Ticket.id == eid).with_for_update()).one()
        svc.anonymiser_ticket(s, t)
        s.flush()
        s.expunge_all()
        fil = threading.Thread(target=proposer_a_part)
        fil.start()
        time.sleep(0.7)
        s.commit()
    fil.join()
    with Session(engine) as s:
        restantes = s.exec(select(Confirmation).where(Confirmation.objet_id == eid)).all()
        show("carte creee pendant l'anonymisation : 404, aucune copie gardee", sortie == [404] and restantes
             and all(c.contenu is None and c.statut == "annulee" for c in restantes), (sortie, [c.statut for c in restantes]))

    ids_sal, confs = [], []
    for n in (1, 2):
        s, u = call("POST", "/users", {"matricule": f"ZZ-TEST-CFS{n}", "nom": f"ZZCFS{n}", "prenom": "Test",
                                       "email": f"zzcf.s{n}@exemple.test", "entite_id": ents["A"]}, cookie=adm)
        assert s == 201, (s, u)
        users[f"S{n}"] = u["id"]
        ids_sal.append(u["id"])
        for k in range(2):
            confs.append(proposer(ouvrir(f"salarie {n} {k}", f"S{n}")[1], corps_carte))
    s, b = call("POST", "/users/suppression-lot", {"ids": ids_sal, "simulation": False}, cookie=adm)
    show("suppression de deux salaries en lot : les quatre cartes sont videes", s == 200 and len(b["supprimes"]) == 2
         and all(sans_copie(c, "annulee") for c in confs), (s, b, [carte(c)["statut"] for c in confs]))

    clos, confs = [], []
    for k in range(2):
        eid, eref = ouvrir(f"clos {k}")
        clos.append(eid)
        confs.append(proposer(eref, corps_carte))
    with Session(engine) as s:
        for eid in clos:
            t = s.get(Ticket, eid)
            t.statut, t.ferme_le = "ferme", datetime(2015, 1, 1)
            s.add(t)
        s.commit()
    s, b = call("POST", "/rgpd/purge-tickets", {"ids": clos}, cookie=adm)
    show("purge de deux tickets clos : les deux cartes sont videes", s == 200 and b["anonymises"] == 2
         and all(sans_copie(c, "annulee") for c in confs), (s, b))
    s, b = call("PUT", v1 + "?dry_run=true", {"lien": LIEN + "\n"}, bearer=ass, delegation=d)
    show("assistant : lien termine par un saut de ligne refuse comme a l'ecran", s == 422, (s, b))
    with Session(engine) as s:
        restes = s.exec(select(AuditLog).where(AuditLog.id > depuis)).all()
        show("audit des confirmations : ni lien ni texte", restes and not any(
            SECRET in str(a.model_dump()) or LIEN in str(a.model_dump()) or "ZZCF clic" in str(a.model_dump()) for a in restes))

    print("== 7. Ecritures simultanees ==")
    depuis, statuts = dernier_audit(), []

    def ecrire(chemin, corps):
        statuts.append(call("PUT", chemin, corps, cookie=adm)[0])

    fils = [threading.Thread(target=ecrire, args=(url, {"titre": "ZZCF simultane", "importance_choisie": "critique"})) for _ in range(6)]
    [f.start() for f in fils]
    [f.join() for f in fils]
    noms = [a for a, _ in audits(ref, depuis)]
    show("6 ecritures identiques : toutes 200, une seule trace de chaque", statuts == [200] * 6
         and noms.count("ticket_correctif_fiche") == noms.count("ticket_correctif_importance") == 1, (statuts, noms))

    def pendant(ticket_id, action):
        """PUT lance pendant que `action` tient le verrou du ticket."""
        statuts.clear()
        with Session(engine) as s:
            t = s.exec(select(Ticket).where(Ticket.id == ticket_id).with_for_update()).one()
            fil = threading.Thread(target=ecrire, args=(f"/tickets/{ticket_id}/correctif", complet))
            fil.start()
            time.sleep(0.7)
            attend = fil.is_alive()
            action(s, t)
            s.commit()
        fil.join()
        return attend, statuts[0]

    aid, _ = ouvrir("anonymise pendant")
    r = pendant(aid, svc.anonymiser_ticket)
    show("ecriture pendant une anonymisation : 404, rien n'est remis", r == (True, 404) and ligne(aid)["analyse"] is None, r)
    zid, _ = ouvrir("supprime pendant")
    r = pendant(zid, supprimer)
    show("ecriture pendant une suppression : 404", r == (True, 404), r)

    print("== 8. Fermeture, anonymisation et purge ==")
    fid, fref = ouvrir("clos")
    call("PUT", f"/tickets/{fid}/correctif", complet, cookie=adm)
    s, b = call("POST", f"/tickets/{fid}/statut", {"statut": "annule"}, cookie=adm)
    show("ticket clos : lisible, ecriture 409", s == 200 and call("GET", f"/tickets/{fid}/correctif", cookie=adm)[0] == 200
         and call("PUT", f"/tickets/{fid}/correctif", {"titre": "ZZCF"}, cookie=adm)[0] == 409
         and call("PUT", f"/v1/tickets/{fref}/correctif", {"titre": "ZZCF"}, bearer=ecr)[0] == 409, (s, b))
    with Session(engine) as s:
        svc.anonymiser_ticket(s, s.get(Ticket, fid))
        s.commit()
        anon = s.get(Ticket, fid).reference
    vide = ligne(fid)
    show("anonymisation : textes et lien effaces", all(vide[c] is None for c in ("lien", "titre", "analyse", "contournement"))
         and vide["applicabilite"] == "a_analyser" and vide["echeance_le"].day == 1, vide)
    show("ticket anonymise : meme 404 qu'un inexistant (ecran et /v1)",
         call("GET", f"/tickets/{fid}/correctif", cookie=adm) == absent
         and call("PUT", f"/tickets/{fid}/correctif", complet, cookie=adm) == absent
         and all(call(m, f"/v1/tickets/{x}/correctif", p, bearer=lim)[0] == 404 for x in (anon, fref)
                 for m, p in (("GET", None), ("PUT", {"titre": "ZZCF"}))))
    with Session(engine) as s:
        s.delete(s.get(Ticket, fid))
        s.commit()
    show("suppression du ticket : fiche supprimee en cascade", ligne(fid) is None)


try:
    cleanup()
    main()
finally:
    cleanup()
print(f"\n{'OK' if fails == 0 else 'ECHEC'} : {fails} echec(s)")
sys.exit(1 if fails else 0)
