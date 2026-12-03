# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Administration des postes par l'API /v1 (lot 1a, partie 2 : 7 routes).

Couvre :
- GET /v1/parametres/postes/demandes (parametrage_lecture, informatique, portee globale) ;
- POST /v1/parametres/postes/demandes/{id}/accepter et /refuser (postes_validation, 0c, jamais sa propre demande) ;
- POST /v1/parametres/postes et PUT /v1/parametres/postes/{id} (parametrage_ecriture, 0c) ;
- PUT /v1/parametres/postes/{id}/code (postes_code_ecriture, 0c, cascade salaries, TOCTOU salaries -> 409) ;
- POST /v1/parametres/postes/import (parametrage_ecriture, 0c, simulation + clic + idempotence) ;
- securite : jeton outil refuse (403) sur les 6 ecritures, RH refuse (403), portee limitee refusee (403),
  droit manquant refuse (403), auto-validation refusee a la simulation ET au clic (403), audit.
- demande faite par un jeton : rattachee au createur (outil) ou au delegant (assistant), qui ne la valide ni a la
  simulation ni au clic (403) ; un autre compte informatique la valide ; createur introuvable : sans compte (comme avant).

Donnees fictives ZZ1A2* uniquement, nettoyees en fin d'execution. Ce fichier reste en ASCII.
"""
import base64
import email
import email.policy
import json
import os
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app import postes as postes_mod  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog,  # noqa: E402
                        Confirmation, Entite, Poste, PosteDemande, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
fails = 0
BOITE = []


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        def w(texte):
            self.wfile.write((texte + "\r\n").encode())
        w("220 faux ESMTP")
        while True:
            ligne = self.rfile.readline()
            if not ligne:
                break
            cmd = ligne.decode(errors="replace").strip().upper()
            if cmd.startswith(("EHLO", "HELO")):
                w("250-faux")
                w("250 OK")
            elif cmd.startswith(("MAIL FROM", "RCPT TO", "RSET")):
                w("250 OK")
            elif cmd == "DATA":
                w("354 go")
                brut = []
                while True:
                    row = self.rfile.readline()
                    if not row or row in (b".\r\n", b".\n"):
                        break
                    brut.append(row)
                BOITE.append(email.message_from_bytes(b"".join(brut), policy=email.policy.default))
                w("250 queued")
            elif cmd == "QUIT":
                w("221 bye")
                break
            else:
                w("250 OK")


class SmtpServeur(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


def creer_jeton(adm_cookie, nom, source, droits, *, assistant=False, roles=None, entites=None):
    payload = {
        "nom": nom,
        "source": source,
        "droits": droits,
        "duree_jours": 30,
        "mode_strict": True,
        "usage": "assistant" if assistant else "outil",
        "portee_globale": entites is None,
    }
    if assistant:
        payload["roles_delegants"] = roles if roles is not None else ["informatique"]
    if entites is not None:
        payload["entites"] = entites
    s, b = call("POST", "/integrations/tokens", payload, cookie=adm_cookie)
    assert s == 201, (s, b)
    return b["id"], b["jeton"]


def creer_delegation(cookie, token_id):
    s, b = call("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert s == 201, (s, b)
    return b["delegation"]


def valider_confirmation(cookie, conf_id):
    s, carte = call("GET", "/confirmations/" + conf_id, cookie=cookie)
    assert s == 200, (s, carte)
    return call("POST", "/confirmations/" + conf_id + "/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)


def verifier_rattachement(cas, demande_id, compte_id, a_cookie, del_a, b_cookie, del_b, tok_ass):
    """Demande faite par un jeton : rattachee au compte A, qui ne la valide ni a la simulation ni au clic (403) ; B la valide."""
    with Session(engine) as ses:
        rattache = ses.get(PosteDemande, demande_id).demande_par_account_id
    show(cas + " : demande rattachee au bon compte", rattache == compte_id, (rattache, compte_id))
    corps = {"libelle": "ZZ1A2 " + cas, "code": "ZZ1A2-R" + str(demande_id)}
    s_acc, _ = call("POST", f"/v1/parametres/postes/demandes/{demande_id}/accepter?dry_run=true", corps,
                    bearer=tok_ass, delegation=del_a)
    s_ref, _ = call("POST", f"/v1/parametres/postes/demandes/{demande_id}/refuser?dry_run=true", {"commentaire": "Auto"},
                    bearer=tok_ass, delegation=del_a)
    show(cas + " : A refuse a la simulation (403)", s_acc == 403 and s_ref == 403, (s_acc, s_ref))

    # Clic : une simulation obtenue avant le rattachement (demande d'avant la regle) ne passe pas au clic de A
    def rattacher(valeur):
        with Session(engine) as ses:
            d = ses.get(PosteDemande, demande_id)
            d.demande_par_account_id = valeur
            ses.add(d)
            ses.commit()
    rattacher(None)
    s_sim, sim = call("POST", f"/v1/parametres/postes/demandes/{demande_id}/accepter?dry_run=true", corps,
                      bearer=tok_ass, delegation=del_a)
    rattacher(compte_id)
    s_clic, b_clic = valider_confirmation(a_cookie, sim["confirmation"]["id"]) if s_sim == 200 else (s_sim, sim)
    with Session(engine) as ses:
        statut = ses.get(PosteDemande, demande_id).statut
    show(cas + " : A refuse au clic (403) et demande intacte", s_sim == 200 and s_clic == 403 and statut == "en_attente",
         (s_sim, s_clic, b_clic, statut))

    s_b, sim_b = call("POST", f"/v1/parametres/postes/demandes/{demande_id}/accepter?dry_run=true", corps,
                      bearer=tok_ass, delegation=del_b)
    s_bc, b_bc = valider_confirmation(b_cookie, sim_b["confirmation"]["id"]) if s_b == 200 else (s_b, sim_b)
    show(cas + " : un autre compte informatique (B) la valide", s_b == 200 and s_bc == 200 and b_bc.get("statut") == "validee",
         (s_b, s_bc, b_bc))


def cleanup():
    with Session(engine) as s:
        for p in s.exec(select(PosteDemande).where(PosteDemande.libelle_propose.like("ZZ1A2%"))).all():
            s.delete(p)
        for u in s.exec(select(User).where(User.nom.like("ZZ1A2%"))).all():
            s.delete(u)
        for p in s.exec(select(Poste).where(Poste.code.like("ZZ1A2%"))).all():
            s.delete(p)
        s.flush()
        tok_ids = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZ1A2%"))).all()]
        if tok_ids:
            for c in s.exec(select(Confirmation).where(Confirmation.token_id.in_(tok_ids))).all():
                s.delete(c)
            s.flush()
            for d in s.exec(select(ApiDelegation).where(ApiDelegation.token_id.in_(tok_ids))).all():
                s.delete(d)
            s.flush()
            for ts in s.exec(select(ApiTokenScope).where(ApiTokenScope.token_id.in_(tok_ids))).all():
                s.delete(ts)
            s.flush()
            for t in s.exec(select(ApiToken).where(ApiToken.id.in_(tok_ids))).all():
                s.delete(t)
            s.flush()
        acc_ids = [a.id for a in s.exec(select(Account).where(Account.username.like("zz1a2_%"))).all()]
        if acc_ids:
            for acs in s.exec(select(AccountScope).where(AccountScope.account_id.in_(acc_ids))).all():
                s.delete(acs)
            s.flush()
            for a in s.exec(select(Account).where(Account.id.in_(acc_ids))).all():
                s.delete(a)
            s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZ1A2%"))).all():
            s.delete(e)
        for al in s.exec(select(AuditLog).where(AuditLog.actor.like("api:ZZ1A2%"))).all():
            s.delete(al)
        s.commit()


def main():
    cleanup()
    adm = login(ADMIN, ADMIN_PW)
    assert adm, "connexion admin impossible"

    smtp = SmtpServeur(("127.0.0.1", 0), Smtp)
    threading.Thread(target=smtp.serve_forever, daemon=True).start()
    try:
        _run(adm, smtp)
    finally:
        call("PUT", "/mail/config", {"actif": False, "hote": "", "port": 25, "securite": "aucune",
                                     "utilisateur": "", "expediteur": "", "verifier_cert": True,
                                     "liste": "", "heure": 23, "renouv": False, "renouv_jours": 30,
                                     "depart": False, "depart_jours": 14, "nonrestit": False,
                                     "nonrestit_sem": 2, "rapport": False, "rapport_jour": 1,
                                     "rapport_pj": "aucune"}, cookie=adm)
        smtp.shutdown()
        cleanup()
    print(f"RESULTAT : {fails} echec(s)")
    sys.exit(1 if fails else 0)


def _run(adm, smtp):
    # Entite fictive et comptes de test : RH (avec e-mail fictif), IT2 global
    s, ent = call("POST", "/entites", {"code": "ZZ1A2E", "nom": "ZZ1A2 Entite"}, cookie=adm)
    assert s in (200, 201), (s, ent)
    ent_id = ent["id"]

    for uname, role, ents in (
        ("zz1a2_rh", "rh", None),
        ("zz1a2_it2", "informatique", None),
    ):
        payload = {"username": uname, "password": PW, "role": role,
                   "portee_globale": ents is None, "entites": ents or []}
        sc, bc = call("POST", "/auth/accounts", payload, cookie=adm)
        assert sc in (200, 201), (sc, bc)

    with Session(engine) as ses:
        acc_rh = ses.exec(select(Account).where(Account.username == "zz1a2_rh")).one()
        acc_rh.email = "zz1a2.rh@exemple.test"
        acc_adm = ses.exec(select(Account).where(Account.username == ADMIN)).one()
        adm_id = acc_adm.id
        it2_id = ses.exec(select(Account.id).where(Account.username == "zz1a2_it2")).one()
        ses.add(acc_rh)
        ses.commit()

    sm_cfg, _ = call("PUT", "/mail/config", {"actif": True, "hote": "127.0.0.1", "port": smtp.server_address[1],
                                             "securite": "aucune", "utilisateur": "", "expediteur": "kikan@exemple.test",
                                             "verifier_cert": True, "liste": "liste@exemple.test", "heure": 23,
                                             "renouv": False, "renouv_jours": 30, "depart": False, "depart_jours": 14,
                                             "nonrestit": False, "nonrestit_sem": 2, "rapport": False, "rapport_jour": 1,
                                             "rapport_pj": "aucune"}, cookie=adm)
    assert sm_cfg == 200, sm_cfg

    rh_c = login("zz1a2_rh", PW)
    it2_c = login("zz1a2_it2", PW)
    assert rh_c and it2_c

    droits_outil = ["parametrage_lecture", "postes_demande"]
    droits_tous = ["parametrage_lecture", "parametrage_ecriture", "postes_validation", "postes_code_ecriture",
                   "postes_demande"]
    tid_ass, tok_ass = creer_jeton(adm, "ZZ1A2 Assistant", "zz1a2_ass", droits_tous, assistant=True, roles=["informatique", "rh"])
    tid_sv, tok_sans_val = creer_jeton(adm, "ZZ1A2 SansVal", "zz1a2_sansval", ["parametrage_lecture", "parametrage_ecriture"],
                                       assistant=True, roles=["informatique"])
    _, tok_outil = creer_jeton(adm, "ZZ1A2 Outil", "zz1a2_outil", droits_outil, assistant=False)
    _, tok_orphelin = creer_jeton(adm, "ZZ1A2 Outil Orphelin", "zz1a2_orph", ["postes_demande"], assistant=False)
    tid_lim, tok_lim = creer_jeton(adm, "ZZ1A2 Limite", "zz1a2_lim", droits_tous, assistant=True, roles=["informatique"],
                                   entites=[ent_id])

    del_adm = creer_delegation(adm, tid_ass)
    del_it2 = creer_delegation(it2_c, tid_ass)
    del_rh = creer_delegation(rh_c, tid_ass)
    del_lim_tok = creer_delegation(adm, tid_lim)
    del_sans_val = creer_delegation(adm, tid_sv)

    # 1. Securite : outil (y compris GET demandes), RH, portee limitee, droit manquant
    for nom, method, path, body in (
        ("lister demandes", "GET", "/v1/parametres/postes/demandes", None),
        ("creer poste", "POST", "/v1/parametres/postes?dry_run=true", {"libelle": "ZZ1A2 Outil"}),
        ("modifier poste", "PUT", "/v1/parametres/postes/1?dry_run=true", {"libelle": "ZZ1A2 Outil"}),
        ("changer code", "PUT", "/v1/parametres/postes/1/code?dry_run=true", {"code": "ZZ1A2-X"}),
        ("importer csv", "POST", "/v1/parametres/postes/import?dry_run=true", {"contenu": "code;libelle\nZZ1A2-O;Outil\n"}),
        ("accepter demande", "POST", "/v1/parametres/postes/demandes/1/accepter?dry_run=true", {"libelle": "ZZ1A2 Outil"}),
        ("refuser demande", "POST", "/v1/parametres/postes/demandes/1/refuser?dry_run=true", {"commentaire": "Non"}),
    ):
        s_o, _ = call(method, path, body, bearer=tok_outil)
        show("outil refuse (403) : " + nom, s_o == 403, s_o)

    s_rh_l, _ = call("GET", "/v1/parametres/postes/demandes", bearer=tok_ass, delegation=del_rh)
    s_rh_w, _ = call("POST", "/v1/parametres/postes?dry_run=true", {"libelle": "ZZ1A2 RH"}, bearer=tok_ass, delegation=del_rh)
    show("RH refuse en lecture et ecriture (403)", s_rh_l == 403 and s_rh_w == 403, (s_rh_l, s_rh_w))

    s_lim2, _ = call("GET", "/v1/parametres/postes/demandes", bearer=tok_lim, delegation=del_lim_tok)
    s_lim3, _ = call("POST", "/v1/parametres/postes?dry_run=true", {"libelle": "ZZ1A2 Lim"}, bearer=tok_lim, delegation=del_lim_tok)
    show("portee limitee refusee (403)", s_lim2 == 403 and s_lim3 == 403, (s_lim2, s_lim3))

    s_nl, _ = call("GET", "/v1/parametres/postes/demandes", bearer=tok_sans_val, delegation=del_sans_val)
    s_nv, _ = call("POST", "/v1/parametres/postes/demandes/1/accepter?dry_run=true", {"libelle": "ZZ1A2 NV"},
                   bearer=tok_sans_val, delegation=del_sans_val)
    s_nc, _ = call("PUT", "/v1/parametres/postes/1/code?dry_run=true", {"code": "ZZ1A2-NC"},
                   bearer=tok_sans_val, delegation=del_sans_val)
    show("droit dedie manquant refuse (403) dont GET demandes", s_nl == 403 and s_nv == 403 and s_nc == 403, (s_nl, s_nv, s_nc))

    # 2. Demandes de poste : lecture, anti-auto-validation (simulation ET clic), acceptation, refus + e-mail
    s_d1, d1 = call("POST", "/postes/demandes", {"libelle": "ZZ1A2 Demande IT2", "motif": "Test acceptation"}, cookie=it2_c)
    s_d2, d2 = call("POST", "/postes/demandes", {"libelle": "ZZ1A2 Demande Refus", "motif": "Motif secret RH"}, cookie=rh_c)
    s_d3, d3 = call("POST", "/postes/demandes", {"libelle": "ZZ1A2 Demande AutoClic", "motif": "Test clic"}, cookie=it2_c)
    assert s_d1 in (200, 201, 202) and s_d2 in (200, 201, 202) and s_d3 in (200, 201, 202)
    dem1_id, dem2_id, dem3_id = d1["id"], d2["id"], d3["id"]

    s_ld, ld = call("GET", "/v1/parametres/postes/demandes", bearer=tok_ass, delegation=del_adm)
    ids_att = {x["id"] for x in (ld or {}).get("en_attente", [])}
    show("GET /v1/parametres/postes/demandes liste en_attente", s_ld == 200 and {dem1_id, dem2_id} <= ids_att, (s_ld, ids_att))

    # Auto-validation interdite a la simulation : it2 tente d'accepter ou refuser sa propre demande (dem1_id)
    s_auto1, _ = call("POST", f"/v1/parametres/postes/demandes/{dem1_id}/accepter?dry_run=true",
                      {"libelle": "ZZ1A2 Demande IT2", "code": "ZZ1A2-AUTO"}, bearer=tok_ass, delegation=del_it2)
    s_auto2, _ = call("POST", f"/v1/parametres/postes/demandes/{dem1_id}/refuser?dry_run=true",
                      {"commentaire": "Auto"}, bearer=tok_ass, delegation=del_it2)
    show("auto-validation refusee a la simulation (403)", s_auto1 == 403 and s_auto2 == 403, (s_auto1, s_auto2))

    # Auto-validation interdite au clic : simule par adm sur dem3 (creee par it2), puis dem3 reattribuee a adm avant clic
    s_ac_sim, ac_sim = call("POST", f"/v1/parametres/postes/demandes/{dem3_id}/accepter?dry_run=true",
                            {"libelle": "ZZ1A2 Demande AutoClic", "code": "ZZ1A2-AUTOCLIC"},
                            bearer=tok_ass, delegation=del_adm)
    assert s_ac_sim == 200, (s_ac_sim, ac_sim)
    with Session(engine) as ses:
        d_mod = ses.get(PosteDemande, dem3_id)
        d_mod.demande_par_account_id = adm_id
        ses.add(d_mod)
        ses.commit()
    sv_ac, bv_ac = valider_confirmation(adm, ac_sim["confirmation"]["id"])
    with Session(engine) as ses:
        d_verif = ses.get(PosteDemande, dem3_id)
        statut_d3 = d_verif.statut
    show("auto-validation refusee au clic (403) et demande intacte",
         sv_ac == 403 and statut_d3 == "en_attente", (sv_ac, bv_ac, statut_d3))

    # Acceptation de dem1 par admin sous 0c
    s_acc, acc = call("POST", f"/v1/parametres/postes/demandes/{dem1_id}/accepter?dry_run=true",
                      {"libelle": "ZZ1A2 Demande IT2", "code": "ZZ1A2-D1", "alias": ["ZZ1A2 Alias D1"],
                       "commentaire": "Accepte via v1"}, bearer=tok_ass, delegation=del_adm)
    show("accepter demande simulation + confirmation",
         s_acc == 200 and acc.get("simulation") is True and acc.get("code_poste") == "ZZ1A2-D1" and acc.get("confirmation"),
         (s_acc, acc))
    sv, bv = valider_confirmation(adm, acc["confirmation"]["id"])
    show("accepter demande clic 0c validee", sv == 200 and bv.get("statut") == "validee", (sv, bv))
    sr, br = call("GET", "/v1/confirmations/" + acc["confirmation"]["id"], bearer=tok_ass, delegation=del_adm)
    show("accepter demande relecture /v1/confirmations/{id}", sr == 200 and br.get("effet") == "cree", (sr, br))

    # Refus de dem2 (faite par zz1a2_rh avec e-mail) par admin sous 0c -> verification de l'e-mail envoye apres clic
    BOITE.clear()
    s_ref, ref = call("POST", f"/v1/parametres/postes/demandes/{dem2_id}/refuser?dry_run=true",
                      {"commentaire": "Doublon fictif"}, bearer=tok_ass, delegation=del_adm)
    show("refuser demande simulation + confirmation", s_ref == 200 and ref.get("confirmation"), (s_ref, ref))
    sv2, bv2 = valider_confirmation(adm, ref["confirmation"]["id"])
    show("refuser demande clic 0c validee", sv2 == 200 and bv2.get("statut") == "validee", (sv2, bv2))
    for _ in range(20):
        if BOITE:
            break
        time.sleep(0.25)
    mail = BOITE[0] if BOITE else None
    corps = mail.get_body(preferencelist=("plain",)).get_content() if mail else ""
    show("e-mail au demandeur apres clic /v1 (destinataire, decision, sans motif)",
         mail is not None and mail["To"] == "zz1a2.rh@exemple.test"
         and "Doublon fictif" in corps and "Motif secret RH" not in corps,
         (mail["To"] if mail else None, corps[:120]))

    # 2b. Demande faite par un jeton : rattachee au createur (outil) ou au delegant (assistant), confirme le 30/11/2026
    s_o, d_o = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZ1A2 Jeton Outil", "motif": "Integration"},
                    bearer=tok_outil)
    assert s_o == 202, (s_o, d_o)
    verifier_rattachement("jeton outil cree par admin", d_o["id"], adm_id, adm, del_adm, it2_c, del_it2, tok_ass)

    s_a, d_a = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZ1A2 Jeton Assistant", "motif": "Conversation"},
                    bearer=tok_ass, delegation=del_it2)
    assert s_a == 202, (s_a, d_a)
    verifier_rattachement("jeton assistant delegue par it2", d_a["id"], it2_id, it2_c, del_it2, adm, del_adm, tok_ass)

    with Session(engine) as ses:
        orphelin = ses.exec(select(ApiToken).where(ApiToken.nom == "ZZ1A2 Outil Orphelin")).one()
        orphelin.cree_par = "zz1a2_compte_supprime"
        orphelin.cree_par_account_id = None
        ses.add(orphelin)
        ses.commit()
    s_orph, d_orph = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZ1A2 Jeton Orphelin"}, bearer=tok_orphelin)
    with Session(engine) as ses:
        d_sans = ses.get(PosteDemande, d_orph["id"]) if s_orph == 202 else None
    show("createur du jeton outil introuvable : demande sans compte rattache (comportement d'avant)",
         d_sans is not None and d_sans.demande_par_account_id is None, (s_orph, d_orph))

    # 2c. Compte createur supprime puis identifiant reutilise : la demande du jeton n'est PAS rattachee au nouveau compte
    sc_a, _ = call("POST", "/auth/accounts",
                   {"username": "zz1a2_reuse", "password": PW, "role": "informatique", "portee_globale": True, "entites": []},
                   cookie=adm)
    assert sc_a in (200, 201), sc_a
    reuse_a_c = login("zz1a2_reuse", PW)
    assert reuse_a_c
    tid_reuse, tok_reuse = creer_jeton(reuse_a_c, "ZZ1A2 Reuse", "zz1a2_reuse", ["postes_demande"], assistant=False)
    with Session(engine) as ses:
        acc_a = ses.exec(select(Account).where(Account.username == "zz1a2_reuse")).one()
        id_a = acc_a.id
        tok_row = ses.get(ApiToken, tid_reuse)
        lien_initial = tok_row.cree_par == "zz1a2_reuse" and tok_row.cree_par_account_id == id_a
        ses.delete(acc_a)
        ses.commit()
    with Session(engine) as ses:
        tok_apres = ses.get(ApiToken, tid_reuse)
        set_null_ok = tok_apres.cree_par == "zz1a2_reuse" and tok_apres.cree_par_account_id is None
    show("suppression du createur passe cree_par_account_id a NULL (ON DELETE SET NULL)",
         lien_initial and set_null_ok, (lien_initial, set_null_ok))

    sc_b, _ = call("POST", "/auth/accounts",
                   {"username": "zz1a2_reuse", "password": PW, "role": "informatique", "portee_globale": True, "entites": []},
                   cookie=adm)
    assert sc_b in (200, 201), sc_b
    reuse_b_c = login("zz1a2_reuse", PW)
    assert reuse_b_c
    del_reuse_b = creer_delegation(reuse_b_c, tid_ass)
    s_rd, d_rd = call("POST", "/v1/referentiels/postes/demandes", {"libelle": "ZZ1A2 Reuse Demande"}, bearer=tok_reuse)
    assert s_rd == 202, (s_rd, d_rd)
    with Session(engine) as ses:
        id_b = ses.exec(select(Account.id).where(Account.username == "zz1a2_reuse")).one()
        dem_rd = ses.get(PosteDemande, d_rd["id"])
        non_rattache = dem_rd is not None and dem_rd.demande_par_account_id is None and id_b != id_a
    s_rb_sim, rb_sim = call("POST", f"/v1/parametres/postes/demandes/{d_rd['id']}/accepter?dry_run=true",
                            {"libelle": "ZZ1A2 Reuse Demande", "code": "ZZ1A2-REUSE"},
                            bearer=tok_ass, delegation=del_reuse_b)
    s_rb_clic, b_rb_clic = (valider_confirmation(reuse_b_c, rb_sim["confirmation"]["id"])
                            if s_rb_sim == 200 else (s_rb_sim, rb_sim))
    show("identifiant reutilise : demande non rattachee au nouveau compte et validable par lui",
         non_rattache and s_rb_sim == 200 and s_rb_clic == 200 and b_rb_clic.get("statut") == "validee",
         (non_rattache, s_rb_sim, s_rb_clic, b_rb_clic))

    # 3. Creation + modification + changement de code + collisions + concurrence + echange salaries + cascade
    s_cp, cp = call("POST", "/v1/parametres/postes?dry_run=true",
                    {"libelle": "ZZ1A2 Poste Direct", "code": "ZZ1A2-DIR", "alias": ["ZZ1A2 Dir"]},
                    bearer=tok_ass, delegation=del_adm)
    show("POST /v1/parametres/postes simulation", s_cp == 200 and cp.get("id") is None and cp.get("confirmation"), (s_cp, cp))
    sv_cp, bv_cp = valider_confirmation(adm, cp["confirmation"]["id"])
    show("POST /v1/parametres/postes clic 0c", sv_cp == 200 and bv_cp.get("statut") == "validee", (sv_cp, bv_cp))
    poste_id = int(bv_cp["reference"])

    # Modification (changement libelle + alias)
    s_mp, mp = call("PUT", f"/v1/parametres/postes/{poste_id}?dry_run=true",
                    {"libelle": "ZZ1A2 Poste Renomme", "alias": ["ZZ1A2 Dir", "ZZ1A2 Alias2"], "actif": True},
                    bearer=tok_ass, delegation=del_adm)
    show("PUT /v1/parametres/postes/{id} simulation", s_mp == 200 and mp.get("resultat") == "modifie" and mp.get("confirmation"),
         (s_mp, mp))
    sv_mp, bv_mp = valider_confirmation(adm, mp["confirmation"]["id"])
    show("PUT /v1/parametres/postes/{id} clic 0c", sv_mp == 200 and bv_mp.get("statut") == "validee", (sv_mp, bv_mp))

    # Idempotence modification sans changement -> inchange, pas de confirmation
    s_mi, mi = call("PUT", f"/v1/parametres/postes/{poste_id}?dry_run=true",
                    {"libelle": "ZZ1A2 Poste Renomme", "alias": ["ZZ1A2 Dir", "ZZ1A2 Alias2"], "actif": True},
                    bearer=tok_ass, delegation=del_adm)
    show("PUT /v1/parametres/postes/{id} inchange sans confirmation",
         s_mi == 200 and mi.get("resultat") == "inchange" and "confirmation" not in mi, (s_mi, mi))

    # Collision de code ou d'alias au changement de code -> 409 (ZZ1A2-D1 existe avec alias ZZ1A2 Alias D1)
    s_col1, _ = call("PUT", f"/v1/parametres/postes/{poste_id}/code?dry_run=true",
                     {"code": "ZZ1A2-D1"}, bearer=tok_ass, delegation=del_adm)
    show("collision de code existant au changement de code -> 409", s_col1 == 409, s_col1)
    s_p2, p2 = call("POST", "/v1/parametres/postes?dry_run=true",
                    {"libelle": "ZZ1A2 Poste Autre", "code": "ZZ1A2-AUTRE", "alias": ["ZZ1A2-COLAL"]},
                    bearer=tok_ass, delegation=del_adm)
    valider_confirmation(adm, p2["confirmation"]["id"])
    s_col2, _ = call("PUT", f"/v1/parametres/postes/{poste_id}/code?dry_run=true",
                     {"code": "ZZ1A2-COLAL"}, bearer=tok_ass, delegation=del_adm)
    show("collision d'alias existant au changement de code -> 409", s_col2 == 409, s_col2)

    # Salaries fictifs rattaches au poste ZZ1A2-DIR
    su, bu = call("POST", "/users", {"nom": "ZZ1A2 Salarie", "prenom": "Test", "matricule": "ZZ1A2M1",
                                     "code_poste": "ZZ1A2-DIR", "entite_code": "ZZ1A2E"}, cookie=adm)
    assert su in (200, 201), (su, bu)
    user_id = bu["id"]

    # Changement de code : simulation avec 1 salarie, puis ajout d'un 2e salarie avant clic -> TOCTOU situation_modifiee
    s_cc_t, cc_t = call("PUT", f"/v1/parametres/postes/{poste_id}/code?dry_run=true",
                        {"code": "ZZ1A2-NEW", "salaries": 1}, bearer=tok_ass, delegation=del_adm)
    show("PUT /v1/parametres/postes/{id}/code simulation (1 salarie)",
         s_cc_t == 200 and cc_t.get("salaries") == 1 and cc_t.get("confirmation"), (s_cc_t, cc_t))
    su2, bu2 = call("POST", "/users", {"nom": "ZZ1A2 Salarie2", "prenom": "Test", "matricule": "ZZ1A2M2",
                                       "code_poste": "ZZ1A2-DIR", "entite_code": "ZZ1A2E"}, cookie=adm)
    assert su2 in (200, 201), (su2, bu2)
    sv_t, bv_t = valider_confirmation(adm, cc_t["confirmation"]["id"])
    show("TOCTOU changement code (nombre salaries modifie -> 409 situation_modifiee)",
         sv_t == 409 and "situation" in str(bv_t).lower(), (sv_t, bv_t))

    # Echange de salarie (total reste 2, mais ensemble des IDs change) -> 409 situation_modifiee
    s_cc_ech, cc_ech = call("PUT", f"/v1/parametres/postes/{poste_id}/code?dry_run=true",
                            {"code": "ZZ1A2-NEW", "salaries": 2}, bearer=tok_ass, delegation=del_adm)
    assert s_cc_ech == 200, (s_cc_ech, cc_ech)
    su3, bu3 = call("POST", "/users", {"nom": "ZZ1A2 Salarie3", "prenom": "Test", "matricule": "ZZ1A2M3",
                                       "code_poste": "ZZ1A2-DIR", "entite_code": "ZZ1A2E"}, cookie=adm)
    assert su3 in (200, 201), (su3, bu3)
    with Session(engine) as ses:
        u2_det = ses.get(User, bu2["id"])
        u2_det.code_poste = None
        ses.add(u2_det)
        ses.commit()
    sv_ech, bv_ech = valider_confirmation(adm, cc_ech["confirmation"]["id"])
    show("TOCTOU echange salarie a total egal -> 409 situation_modifiee",
         sv_ech == 409 and "situation" in str(bv_ech).lower(), (sv_ech, bv_ech))

    # Deux changements de code simultanes par deux comptes distincts : 1er valide, 2e -> 409 situation_modifiee
    s_cc1, cc1 = call("PUT", f"/v1/parametres/postes/{poste_id}/code?dry_run=true",
                      {"code": "ZZ1A2-NEW", "salaries": 2}, bearer=tok_ass, delegation=del_adm)
    s_cc2, cc2 = call("PUT", f"/v1/parametres/postes/{poste_id}/code?dry_run=true",
                      {"code": "ZZ1A2-NEW2", "salaries": 2}, bearer=tok_ass, delegation=del_it2)
    assert s_cc1 == 200 and s_cc2 == 200, (s_cc1, s_cc2)
    sv_cc1, bv_cc1 = valider_confirmation(adm, cc1["confirmation"]["id"])
    sv_cc2, bv_cc2 = valider_confirmation(it2_c, cc2["confirmation"]["id"])
    show("deux changements de code simultanes : 1er passe, 2e -> 409",
         sv_cc1 == 200 and bv_cc1.get("statut") == "validee" and sv_cc2 == 409,
         (sv_cc1, sv_cc2, bv_cc2))

    with Session(engine) as s:
        u1 = s.get(User, user_id)
        u3 = s.get(User, bu3["id"])
        p_apres = s.get(Poste, poste_id)
        show("cascade code_poste sur les 2 salaries et ancien code en alias",
             u1 is not None and u3 is not None and p_apres is not None
             and u1.code_poste == "ZZ1A2-NEW" and u3.code_poste == "ZZ1A2-NEW"
             and p_apres.code == "ZZ1A2-NEW" and "ZZ1A2-DIR" in (p_apres.alias or []),
             (u1.code_poste if u1 else None, p_apres.alias if p_apres else None))

    # 4. Import CSV : source unique, CSV malveillants, encodages, carte detaillee + plafond, TOCTOU, clic, idempotence
    s_bad, _ = call("POST", "/v1/parametres/postes/import?dry_run=true", {}, bearer=tok_ass, delegation=del_adm)
    show("POST /v1/parametres/postes/import sans source refuse (422)", s_bad == 422, s_bad)

    for label, payload in (
        ("caractere Cf (U+200B)", {"contenu": "code;libelle;alias\nZZ1A2-CF;Agent\u200bde silo;\n"}),
        ("caractere Cc (0x07)", {"contenu": "code;libelle;alias\nZZ1A2-CC;Agent\x07de silo;\n"}),
        ("en-tete invalide", {"contenu": "foo;bar;baz\nZZ1A2-H;Bad;\n"}),
        ("plus de 1000 lignes", {"contenu": "code;libelle;alias\n" + "".join(
            f"ZZ1A2-L{i};Poste {i};\n" for i in range(1001))}),
        ("fichier trop gros", {"fichier": base64.b64encode(b"a" * (postes_mod.IMPORT_MAX_OCTETS + 1)).decode("ascii")}),
        ("base64 invalide", {"fichier": "!!!invalide!!!"}),
    ):
        s_m, _ = call("POST", "/v1/parametres/postes/import?dry_run=true", payload, bearer=tok_ass, delegation=del_adm)
        show("import CSV refuse (422) : " + label, s_m == 422, s_m)

    # BOM UTF-8 et Windows-1252 acceptes en simulation
    bom_b64 = base64.b64encode(("\ufeffcode;libelle;alias\nZZ1A2-BOM;ZZ1A2 Poste BOM;\n").encode("utf-8")).decode("ascii")
    s_bom, b_bom = call("POST", "/v1/parametres/postes/import?dry_run=true", {"fichier": bom_b64},
                        bearer=tok_ass, delegation=del_adm)
    show("import CSV BOM UTF-8 accepte (200)", s_bom == 200 and b_bom.get("resume", {}).get("a_creer") == 1, (s_bom, b_bom))

    win_b64 = base64.b64encode(("code;libelle;alias\nZZ1A2-WIN;ZZ1A2 Op" + chr(0xE9) + "rateur;\n").encode("cp1252")).decode("ascii")
    s_win, b_win = call("POST", "/v1/parametres/postes/import?dry_run=true", {"fichier": win_b64},
                        bearer=tok_ass, delegation=del_adm)
    show("import CSV Windows-1252 accepte (200)", s_win == 200 and b_win.get("resume", {}).get("a_creer") == 1, (s_win, b_win))

    # Fins de ligne Windows (CRLF) : acceptees, aucun retour chariot dans les valeurs, lignes numerotees comme le fichier
    crlf = chr(13) + chr(10)
    crlf_txt = crlf.join(["code;libelle;alias", "ZZ1A2-CRLF1;ZZ1A2 Crlf 1;", "ZZ1A2-CRLF2;ZZ1A2 Crlf 2;", ""])
    s_crlf, b_crlf = call("POST", "/v1/parametres/postes/import?dry_run=true",
                          {"fichier": base64.b64encode(crlf_txt.encode("utf-8")).decode("ascii")},
                          bearer=tok_ass, delegation=del_adm)
    lignes_crlf = [(l["ligne"], l["code"], l["libelle"], l["resultat"]) for l in (b_crlf or {}).get("lignes", [])]
    show("import CSV fins de ligne Windows accepte (200, valeurs sans retour chariot)",
         s_crlf == 200 and lignes_crlf == [(2, "ZZ1A2-CRLF1", "ZZ1A2 Crlf 1", "a_creer"),
                                           (3, "ZZ1A2-CRLF2", "ZZ1A2 Crlf 2", "a_creer")], (s_crlf, lignes_crlf))

    # Accents decomposes (NFD) : acceptes, et compares aux accents composes (meme libelle -> doublon refuse)
    nfd = "ZZ1A2 Ope" + chr(0x301) + "rateur NFD"
    nfc = "ZZ1A2 Op" + chr(0xE9) + "rateur NFD"
    nfd_txt = chr(10).join(["code;libelle;alias", "ZZ1A2-NFD1;" + nfd + ";", "ZZ1A2-NFD2;" + nfc + ";", ""])
    s_nfd, b_nfd = call("POST", "/v1/parametres/postes/import?dry_run=true", {"contenu": nfd_txt},
                        bearer=tok_ass, delegation=del_adm)
    res_nfd = [l["resultat"] for l in (b_nfd or {}).get("lignes", [])]
    show("import CSV accents decomposes accepte, doublon compose refuse", s_nfd == 200 and res_nfd == ["a_creer", "refuse"],
         (s_nfd, res_nfd))

    # Caractere invisible : le refus donne la ligne et le code du caractere
    s_inv, b_inv = call("POST", "/v1/parametres/postes/import?dry_run=true",
                        {"contenu": crlf.join(["code;libelle;alias", "ZZ1A2-I1;ZZ1A2 Ok;", "ZZ1A2-I2;ZZ1A2" + chr(0xAD) + "Cache;"])},
                        bearer=tok_ass, delegation=del_adm)
    detail_inv = (b_inv or {}).get("detail", "") if isinstance(b_inv, dict) else ""
    show("import CSV caractere invisible : 422 avec la ligne et le code", s_inv == 422 and "ligne 3" in str(detail_inv)
         and "U+00AD" in str(detail_inv), (s_inv, detail_inv))

    # Carte d'import CSV detaillee (codes, libelles, ligne refusee avec motif) + troncature (> 25)
    csv_txt = ("code;libelle;alias\n"
               "ZZ1A2-IMP1;ZZ1A2 Import 1;Alias 1\n"
               "ZZ1A2-IMP2;ZZ1A2 Import 2;\n"
               "bad code!;ZZ1A2 Invalide;\n")
    csv_b64 = base64.b64encode(csv_txt.encode("utf-8")).decode("ascii")
    s_imp, imp = call("POST", "/v1/parametres/postes/import?dry_run=true", {"fichier": csv_b64},
                      bearer=tok_ass, delegation=del_adm)
    show("POST /v1/parametres/postes/import simulation base64",
         s_imp == 200 and imp.get("resultat") == "cree" and imp.get("resume", {}).get("a_creer") == 2 and imp.get("confirmation"),
         (s_imp, imp))
    s_carte, carte_imp = call("GET", "/confirmations/" + imp["confirmation"]["id"], cookie=adm)
    champs_imp = {r["champ"]: r["valeur"] for r in carte_imp["recapitulatif"]}
    show("carte import CSV montre les postes a creer et les lignes refusees",
         s_carte == 200 and champs_imp.get("creations.0") == "ZZ1A2-IMP1 : ZZ1A2 Import 1"
         and champs_imp.get("creations.1") == "ZZ1A2-IMP2 : ZZ1A2 Import 2"
         and "bad code!" in (champs_imp.get("refus.0") or ""), champs_imp)

    # Plafond 25 + "+ N autres" sur la carte d'import CSV
    csv_28 = "code;libelle;alias\n" + "".join(f"ZZ1A2-B{i:02d};ZZ1A2 Lot {i};\n" for i in range(28))
    s_i28, i28 = call("POST", "/v1/parametres/postes/import?dry_run=true", {"contenu": csv_28},
                      bearer=tok_ass, delegation=del_adm)
    assert s_i28 == 200, (s_i28, i28)
    _, carte_28 = call("GET", "/confirmations/" + i28["confirmation"]["id"], cookie=adm)
    ch28 = {r["champ"]: r["valeur"] for r in carte_28["recapitulatif"]}
    show("carte import CSV plafonnee a 25 + '+ 3 autres'",
         ch28.get("creations.24") == "ZZ1A2-B24 : ZZ1A2 Lot 24"
         and "creations.25" not in ch28 and ch28.get("creations.suite") == "+ 3 autres",
         (ch28.get("creations.24"), ch28.get("creations.suite")))

    # TOCTOU import CSV : texte modifie entre simulation et clic -> 409
    s_imp_t, imp_t = call("POST", "/v1/parametres/postes/import?dry_run=true",
                          {"contenu": "code;libelle;alias\nZZ1A2-T1;ZZ1A2 T1;\n"},
                          bearer=tok_ass, delegation=del_adm)
    assert s_imp_t == 200
    with Session(engine) as ses:
        c_t = ses.get(Confirmation, imp_t["confirmation"]["id"])
        contenu_mod = dict(c_t.contenu)
        contenu_mod["texte"] = "code;libelle;alias\nZZ1A2-T2;ZZ1A2 T2;\n"
        c_t.contenu = contenu_mod
        ses.add(c_t)
        ses.commit()
    sv_it, bv_it = valider_confirmation(adm, imp_t["confirmation"]["id"])
    show("CSV modifie entre simulation et clic -> 409", sv_it == 409, (sv_it, bv_it))

    # Validation reelle de l'import CSV + idempotence
    sv_imp, bv_imp = valider_confirmation(adm, imp["confirmation"]["id"])
    show("POST /v1/parametres/postes/import clic 0c validee", sv_imp == 200 and bv_imp.get("statut") == "validee", (sv_imp, bv_imp))

    s_imp2, imp2 = call("POST", "/v1/parametres/postes/import?dry_run=true",
                        {"contenu": "code;libelle;alias\nZZ1A2-IMP1;ZZ1A2 Import 1;Alias 1\nZZ1A2-IMP2;ZZ1A2 Import 2;\n"},
                        bearer=tok_ass, delegation=del_adm)
    show("POST /v1/parametres/postes/import idempotent (inchange sans confirmation)",
         s_imp2 == 200 and imp2.get("resultat") == "inchange" and "confirmation" not in imp2, (s_imp2, imp2))

    # 5. Audit
    with Session(engine) as s:
        actions = {a.action for a in s.exec(select(AuditLog).where(AuditLog.actor == "api:ZZ1A2 Assistant")).all()}
        show("journal d'audit enregistre les simulations postes",
             {"api_poste_creation_simulation", "api_poste_code_change_simulation", "api_postes_import_simulation"} <= actions,
             sorted(actions))


if __name__ == "__main__":
    main()
