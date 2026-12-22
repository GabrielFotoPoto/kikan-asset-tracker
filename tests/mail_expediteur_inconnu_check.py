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

"""Mail d'expediteur inconnu : PUT /v1/tickets/{id_externe} cree un ticket sans demandeur, plafonne a part.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/mail_expediteur_inconnu_check.py

Donnees fictives marquees ZZEI. Code de sortie 1 si un test echoue.
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import delete, func  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (Account, ApiToken, ApiTokenScope, AuditLog, EcheanceNotification, Entite, ExternalLink,  # noqa: E402
                        Ticket, TicketComment, User)
from app.tickets import anonymiser_ticket  # noqa: E402

BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]
DOMAINE = "exemple.test"
PLAFOND_GLOBAL = 20
PLAFOND_EXPEDITEUR = 5
ok_count = 0
fail_count = 0


def show(label, cond, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"PASS  {label}")
    else:
        fail_count += 1
        print(f"FAIL  {label} -- {str(detail)[:300]}")


def appel(methode, chemin, corps=None, jeton=None):
    donnees = json.dumps(corps).encode("utf-8") if corps is not None else None
    entetes = {"Content-Type": "application/json"} if corps is not None else {}
    if jeton:
        entetes["Authorization"] = f"Bearer {jeton}"
    req = urllib.request.Request(BASE + chemin, data=donnees, headers=entetes, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=60) as rep:
            brut = rep.read()
            return rep.status, (json.loads(brut) if brut else None)
    except urllib.error.HTTPError as err:
        brut = err.read()
        try:
            return err.code, (json.loads(brut) if brut else None)
        except ValueError:
            return err.code, brut.decode("utf-8", "replace")


def mail(jeton, id_externe, adresse, titre=None, dry_run=False, extra=None):
    corps = {"nature_code": "autre", "titre": titre or f"ZZEI demande {id_externe}", "canal": "email",
             "demandeur_email": adresse, **(extra or {})}
    return appel("PUT", f"/v1/tickets/{id_externe}" + ("?dry_run=true" if dry_run else ""), corps, jeton)


def ticket_de(ref):
    with Session(engine) as s:
        return s.exec(select(Ticket).where(Ticket.reference == ref)).first()


def notes(ticket_id):
    with Session(engine) as s:
        return [c.contenu for c in s.exec(select(TicketComment).where(TicketComment.ticket_id == ticket_id,
                                                                       TicketComment.interne == True)).all()]  # noqa: E712


def nombre(modele):
    with Session(engine) as s:
        return s.exec(select(func.count()).select_from(modele)).one()


def nettoyer():
    with Session(engine) as s:
        liens = select(ExternalLink.kikan_id).where(ExternalLink.systeme.startswith("zzei_"), ExternalLink.objet == "ticket")
        jetons = select(ApiToken.id).where(ApiToken.nom.startswith("ZZEI"))
        s.exec(delete(Ticket).where(Ticket.id.in_(liens)))
        s.exec(delete(ExternalLink).where(ExternalLink.systeme.startswith("zzei_")))
        s.exec(delete(EcheanceNotification))
        s.exec(delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(jetons)))
        s.exec(delete(ApiToken).where(ApiToken.nom.startswith("ZZEI")))
        s.exec(delete(User).where(User.matricule.startswith("ZZEI-")))
        s.exec(delete(Entite).where(Entite.code.startswith("ZZEI")))
        s.commit()


def purger_inconnus():
    """Repart d'un compte vide entre deux sections (les tickets sans demandeur du test seulement)."""
    with Session(engine) as s:
        liens = select(ExternalLink.kikan_id).where(ExternalLink.systeme.startswith("zzei_"), ExternalLink.objet == "ticket")
        s.exec(delete(Ticket).where(Ticket.id.in_(liens), Ticket.user_id == None))  # noqa: E711
        s.exec(delete(EcheanceNotification))
        s.commit()


def essais(admin):
    st, ent = appel("POST", "/entites", {"code": "ZZEI", "nom": "ZZEI Entite fictive"}, admin)
    assert st in (200, 201), ent
    st, salarie = appel("POST", "/users", {"matricule": "ZZEI-001", "nom": "ZZEI_Martin", "prenom": "Kim",
                                           "email": f"kim.zzei@{DOMAINE}", "entite_id": ent["id"]}, admin)
    assert st in (200, 201), salarie

    def jeton(nom, droits, entites, globale=False):
        st_, c = appel("POST", "/integrations/tokens", {"nom": nom, "source": nom.lower().replace(" ", "_"), "droits": droits,
                                                        "portee_globale": globale, "entites": entites, "jours": 30}, admin)
        assert st_ in (200, 201), c
        return c["jeton"]

    tok = jeton("ZZEI A", ["tickets_ecriture", "tickets_lecture"], [ent["id"]])
    tok2 = jeton("ZZEI B", ["tickets_ecriture"], [ent["id"]])
    tok_ro = jeton("ZZEI RO", ["tickets_lecture"], [ent["id"]])

    print("== 1. Ticket sans demandeur ==")
    avant = (nombre(User), nombre(Account))
    st, sim = mail(tok, "zzei-sim", f"sim.zzei@{DOMAINE}", dry_run=True)
    show("simulation : cree, rien ecrit", st == 200 and sim["simulation"] and sim["resultat"] == "cree", (st, sim))
    st, r = mail(tok, "zzei-1", f"Nouveau.ZZEI@{DOMAINE}")
    show("adresse inconnue : ticket cree, non verifie", st == 200 and r["resultat"] == "cree" and r["demandeur_verifie"] is False, (st, r))
    t = ticket_de(r.get("reference"))
    show("sans demandeur, dans l'entite unique du jeton", t is not None and t.user_id is None and t.entite_id == ent["id"], t)
    show("aucun compte ni salarie cree", (nombre(User), nombre(Account)) == avant)
    contenu = " ".join(notes(t.id)) if t else ""
    show("note interne : expediteur inconnu et adresse", "inconnu" in contenu and f"nouveau.zzei@{DOMAINE}" in contenu, contenu)
    st, r2 = mail(tok, "zzei-1", f"Nouveau.ZZEI@{DOMAINE}")
    show("rejeu : inchange", st == 200 and r2["resultat"] == "inchange", (st, r2))
    st, connu = mail(tok, "zzei-connu", f"  KIM.zzei@{DOMAINE} ")
    tc = ticket_de(connu.get("reference"))
    show("expediteur connu (casse, espaces) : rattache comme avant, sans note", st == 200 and tc.user_id == salarie["id"]
         and notes(tc.id) == [], (st, connu))
    show("meme forme de reponse connu et inconnu", set(connu) == set(r), (connu, r))

    print("== 2. Usurpation : reste inconnue ==")
    for i, adresse in enumerate((f"\u212aim.zzei@{DOMAINE}", f"kim.zze\u0456@{DOMAINE}", f"kim.zzei\u200b@{DOMAINE}",
                                 f"kim.zzei@{DOMAINE}.attaquant.exemple.test")):
        st, x = mail(tok, f"zzei-usurp-{i}", adresse)
        tx = ticket_de(x.get("reference")) if st == 200 else None
        show(f"usurpation {i} : ticket sans demandeur", tx is not None and tx.user_id is None, (st, x))
    st, x = mail(tok, "zzei-nom", f"Kim ZZEI_Martin <faux@{DOMAINE}>")
    show("nom affiche dans le champ adresse : 422, comme avant", st == 422, (st, x))

    for canal in ("email", "api"):
        st, x = appel("PUT", f"/v1/tickets/zzei-nul-{canal}", {"nature_code": "autre", "titre": "ZZEI caractere nul", "canal": canal,
                                                              "demandeur_email": f"a\x00.zzei@{DOMAINE}"}, tok)
        show(f"caractere NUL dans l'adresse, canal {canal} : 422", st == 422, (st, x))

    print("== 3. Droits ==")
    st, _ = mail("kik_inconnu", "zzei-401", f"a.zzei@{DOMAINE}")
    show("jeton inconnu : 401", st == 401, st)
    st, _ = mail(tok_ro, "zzei-403", f"a.zzei@{DOMAINE}")
    show("jeton sans droit d'ecriture : 403", st == 403, st)
    st, x = appel("PUT", "/v1/tickets/zzei-api", {"nature_code": "autre", "titre": "ZZEI canal api", "canal": "api",
                                                  "demandeur_email": f"a.zzei@{DOMAINE}"}, tok)
    show("canal api : adresse inconnue toujours refusee (422)", st == 422, (st, x))

    print("== 4. Plafond par expediteur inconnu ==")
    purger_inconnus()
    codes = [mail(tok, f"zzei-e-{i}", f"meme.zzei@{DOMAINE}")[0] for i in range(PLAFOND_EXPEDITEUR + 2)]
    show("meme inconnu : 5 puis 429, le 6e refuse", codes == [200] * PLAFOND_EXPEDITEUR + [429] * 2, codes)

    st, x = mail(tok, "zzei-e-autre", f"autre.zzei@{DOMAINE}")
    show("une autre adresse inconnue passe toujours", st == 200 and x["resultat"] == "cree", (st, x))

    print("== 5. Plafond global des inconnus, adresse changeante, salaries epargnes ==")
    purger_inconnus()
    codes = [mail(tok if i % 2 else tok2, f"zzei-g-{i}", f"x{i}.zzei@{DOMAINE}")[0] for i in range(PLAFOND_GLOBAL + 3)]
    show("adresse changeante, deux sources : 20 puis 429", codes == [200] * PLAFOND_GLOBAL + [429] * 3, codes)
    st, x = mail(tok, "zzei-apres-global", f"kim.zzei@{DOMAINE}")
    show("un salarie passe toujours", st == 200 and x["resultat"] == "cree", (st, x))
    st, x = mail(tok2, "zzei-g-0", f"x0.zzei@{DOMAINE}")  # cree par la source B
    show("rejeu au plafond : inchange", st == 200 and x["resultat"] == "inchange", (st, x))

    purger_inconnus()
    codes = []
    fils = [threading.Thread(target=lambda i=i: codes.append(mail(tok, f"zzei-p-{i}", f"p{i}.zzei@{DOMAINE}")[0])) for i in range(40)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    show("40 simultanes : jamais plus de 20", codes.count(200) == PLAFOND_GLOBAL and codes.count(429) == 20, codes)

    with Session(engine) as s:
        lignes = s.exec(select(AuditLog).where(AuditLog.action.in_(
            ["ticket_plafond_email_inconnu", "ticket_creation_plafond_refusee"]))).all()
    texte = " ".join(f"{a.action} {a.target} {a.detail}" for a in lignes)
    show("refus traces, sans adresse", "ticket_plafond_email_inconnu" in texte and "email_inconnu" in texte and "zzei@" not in texte, texte)

    print("== 6. Campagne d'inconnus ==")
    purger_inconnus()
    res = [mail(tok, f"zzei-c-{i}", f"c{i}.zzei@{DOMAINE}", titre="ZZEI votre colis est bloque en douane")[1] for i in range(8)]
    show("5 tickets puis regroupement", [x.get("resultat") for x in res] == ["cree"] * 5 + ["modifie"] * 3
         and res[-1]["reference"] == res[0]["reference"], res)
    st, x = mail(tok, "zzei-c-connu", f"kim.zzei@{DOMAINE}", titre="ZZEI votre colis est bloque en douane")
    show("un salarie n'est jamais fondu dans une campagne d'inconnus", st == 200 and x["resultat"] == "cree", (st, x))

    print("== 7. Anonymisation ==")
    with Session(engine) as s:
        ticket = s.exec(select(Ticket).where(Ticket.reference == res[0]["reference"])).one()
        ident = ticket.id
        anonymiser_ticket(s, ticket)
        s.commit()
    show("l'adresse disparait avec le ticket", notes(ident) == [])


def main():
    nettoyer()
    st, session_admin = appel("POST", "/auth/login", {"username": ADMIN_USER, "password": ADMIN_PASS})
    assert st == 200
    admin = session_admin["access_token"]
    _, param = appel("GET", "/parametres/tickets", jeton=admin)

    def regler(heures):
        appel("PUT", "/parametres/tickets", {"cloture_auto_jours": param["cloture_auto_jours"],
                                             "campagne_fenetre_heures": heures}, admin)

    try:
        regler(24)
        essais(admin)
    finally:
        regler(param.get("campagne_fenetre_heures", 0))
        nettoyer()
    print(f"\n{ok_count} PASS, {fail_count} FAIL")
    sys.exit(1 if fail_count else 0)


if __name__ == "__main__":
    main()
