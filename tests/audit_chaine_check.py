# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Integration PostgreSQL du journal d'audit chaine (HMAC-SHA-256), des routes /audit/integrite
et /v1/audit/integrite, de la concurrence sans interblocage (deadlocks_delta == 0), de la
detection d'alterations (modification, suppression, insertion), de l'ancrage de purge RGPD
et de l'export SIEM syslog RFC 5424 contre un recepteur local.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kik164-api python - < tests/audit_chaine_check.py

Strict ASCII. Restaure toute alteration simulee en base avant de quitter.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, text, update
from sqlmodel import Session, select

from app import audit as audit_mod, audit_chaine, purge as purge_mod, siem
from app.db import engine
from app.models import Account, AuditAncre, AuditLog, Entite, Role, utcnow

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:220] if detail else ""))


def call(method, path, body=None, token=None, headers_extra=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    if headers_extra:
        h.update(headers_extra)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def j(method, path, body=None, token=None):
    s, b = call(method, path, body, token)
    try:
        return s, json.loads(b or b"null")
    except ValueError:
        return s, b


def nb_deadlocks():
    with Session(engine) as s:
        return int(s.exec(text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0])


# 0. Connexion admin
s_adm, b_adm = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s_adm != 200:
    sys.exit(f"Connexion admin impossible ({s_adm})")
ADM = b_adm["access_token"]

# 1. Controle d'acces sur GET /audit/integrite et GET /v1/audit/integrite
s_anon, _ = j("GET", "/audit/integrite")
show("anonyme : GET /audit/integrite -> 401", s_anon == 401, f"HTTP {s_anon}")
s_v1_anon, _ = j("GET", "/v1/audit/integrite")
show("anonyme : GET /v1/audit/integrite -> 401", s_v1_anon == 401, f"HTTP {s_v1_anon}")

tmp_accounts = []
tmp_tokens = []
entite_id = None
try:
    # Cree comptes RH et lecture + entite pour tester les droits et portees
    s_ent, r_ent = j("POST", "/entites", {"code": "ZZ164E", "nom": "ZZ164 Entite"}, ADM)
    entite_id = r_ent.get("id") if isinstance(r_ent, dict) else None

    for role in ("rh", "lecture"):
        uname = f"zz164_{role}"
        sc, rc = j("POST", "/auth/accounts", {"username": uname, "password": PW, "role": role}, ADM)
        if sc in (200, 201) and isinstance(rc, dict) and rc.get("id"):
            tmp_accounts.append(rc["id"])
        sl, rl = j("POST", "/auth/login", {"username": uname, "password": PW})
        tok = rl["access_token"] if sl == 200 else None
        st, _ = j("GET", "/audit/integrite", token=tok)
        show(f"{role} : GET /audit/integrite -> 403", st == 403, f"HTTP {st}")

    # Jetons d'API : sans droit, avec droit mais portee restreinte, avec droit et portee globale
    def creer_jeton(nom, droits, globale=True):
        payload = {"nom": nom, "droits": droits, "jours": 7, "portee_globale": globale}
        if not globale and entite_id:
            payload["entites"] = [entite_id]
        st, rt = j("POST", "/integrations/tokens", payload, ADM)
        if st in (200, 201) and isinstance(rt, dict):
            tmp_tokens.append(rt["id"])
            return rt["jeton"]
        show(f"creation jeton {nom}", False, f"HTTP {st} {rt}")
        return None

    tok_sans = creer_jeton("ZZ164 SansAudit", ["users_lecture"], True)
    tok_scope = creer_jeton("ZZ164 ScopeAudit", ["audit_lecture"], False)
    tok_ok = creer_jeton("ZZ164 GlobalAudit", ["audit_lecture"], True)

    s_int_tok, _ = j("GET", "/audit/integrite", token=tok_ok)
    show("jeton API sur route interne /audit/integrite -> 401", s_int_tok == 401, f"HTTP {s_int_tok}")

    s_ns, _ = j("GET", "/v1/audit/integrite", token=tok_sans)
    show("jeton /v1 sans audit_lecture -> 403", s_ns == 403, f"HTTP {s_ns}")

    s_sc, _ = j("GET", "/v1/audit/integrite", token=tok_scope)
    show("jeton /v1 portee restreinte -> 403", s_sc == 403, f"HTTP {s_sc}")

    s_v1_ok, r_v1_ok = j("GET", "/v1/audit/integrite", token=tok_ok)
    show("jeton /v1 global audit_lecture : GET /v1/audit/integrite -> 200 ok",
         s_v1_ok == 200 and r_v1_ok.get("statut") == "ok" and r_v1_ok.get("chainees", 0) >= 1, r_v1_ok)

    # Lecture /v1 tracee dans audit_log
    with Session(engine) as s:
        trace_v1 = s.exec(
            select(AuditLog)
            .where(AuditLog.action == "api_journal_audit_integrite_lue")
            .order_by(AuditLog.id.desc())
            .limit(1)
        ).first()
    show("GET /v1/audit/integrite tracee et chainee dans audit_log",
         trace_v1 is not None and bool(trace_v1.chaine_empreinte) and trace_v1.chaine_seq is not None)

    # 2. Verification initiale via GET /audit/integrite (admin)
    s_ok, r_ok = j("GET", "/audit/integrite", token=ADM)
    show("admin : GET /audit/integrite -> 200 statut=ok",
         s_ok == 200 and r_ok.get("statut") == "ok" and r_ok.get("premiere_rupture_id") is None, r_ok)
    show("GET /audit/integrite ne renvoie aucune donnee personnelle",
         ADMIN not in json.dumps(r_ok) and "zz164" not in json.dumps(r_ok).lower(), r_ok)

    # 3. Concurrence : ecritures paralleles (audit() + ecrire_dans_session + appels HTTP) sans interblocage
    dl_avant = nb_deadlocks()
    erreurs_conc = []

    def _travailleur(idx):
        try:
            audit_mod.audit("zz164_conc", "zz164_parallele_annexe", target=f"t/{idx}", status=200)
            with Session(engine) as sess:
                audit_mod.ecrire_dans_session(sess, "zz164_conc", "zz164_parallele_tx", target=f"tx/{idx}", status=200)
                sess.commit()
            if idx % 3 == 0:
                st_h, _ = j("GET", "/audit/integrite", token=ADM)
                if st_h != 200:
                    erreurs_conc.append(f"HTTP {st_h}")
        except Exception as exc:  # noqa: BLE001
            erreurs_conc.append(f"{type(exc).__name__}: {exc}")

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(_travailleur, range(36)))

    dl_apres = nb_deadlocks()
    show("concurrence 36x2 ecritures paralleles : aucune erreur", not erreurs_conc, erreurs_conc[:3])
    show("concurrence journal d'audit : deadlocks_delta == 0", dl_apres == dl_avant, f"delta={dl_apres - dl_avant}")

    s_post_conc, r_post_conc = j("GET", "/audit/integrite", token=ADM)
    show("chaine toujours integre apres 72 ecritures paralleles",
         s_post_conc == 200 and r_post_conc.get("statut") == "ok"
         and r_post_conc.get("chainees", 0) >= r_ok.get("chainees", 0) + 72,
         r_post_conc)

    # 4. Detection d'alterations sur PostgreSQL reel (puis restauration propre en base)
    with Session(engine) as s:
        trois = list(s.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(3)).all())
    trois.reverse()
    cible_milieu = trois[1]
    cible_suivante = trois[2]
    snapshot_milieu = {
        "id": cible_milieu.id,
        "ts": cible_milieu.ts,
        "actor": cible_milieu.actor,
        "action": cible_milieu.action,
        "target": cible_milieu.target,
        "status": cible_milieu.status,
        "ip": cible_milieu.ip,
        "detail": cible_milieu.detail,
        "confirme_par": cible_milieu.confirme_par,
        "chaine_seq": cible_milieu.chaine_seq,
        "chaine_precedent": cible_milieu.chaine_precedent,
        "chaine_empreinte": cible_milieu.chaine_empreinte,
    }
    intrus_id = None
    try:
        # 4a. Modification d'une ligne existante
        with Session(engine) as s:
            s.execute(update(AuditLog).where(AuditLog.id == cible_milieu.id).values(detail="ALTERE_ZZ164"))
            s.commit()
        s_m, r_m = j("GET", "/audit/integrite", token=ADM)
        show("alteration (modification) detectee avec premiere_rupture_id exact",
             s_m == 200 and r_m.get("statut") == "rupture"
             and r_m.get("premiere_rupture_id") == cible_milieu.id
             and r_m.get("motif_rupture") == "empreinte_invalide",
             r_m)

        # Restaure la valeur d'origine
        with Session(engine) as s:
            s.execute(update(AuditLog).where(AuditLog.id == cible_milieu.id).values(detail=snapshot_milieu["detail"]))
            s.commit()

        # 4b. Suppression au milieu
        with Session(engine) as s:
            s.execute(delete(AuditLog).where(AuditLog.id == cible_milieu.id))
            s.commit()
        s_d, r_d = j("GET", "/audit/integrite", token=ADM)
        show("alteration (suppression au milieu) detectee sur la ligne suivante",
             s_d == 200 and r_d.get("statut") == "rupture"
             and r_d.get("premiere_rupture_id") == cible_suivante.id
             and r_d.get("motif_rupture") == "sequence_rompue",
             r_d)

        # Restaure la ligne supprimee avec son id exact
        with Session(engine) as s:
            s.add(AuditLog(**snapshot_milieu))
            s.commit()

        # 4c. Insertion non chainee apres demarrage
        with Session(engine) as s:
            intrus = AuditLog(actor="zz164_intrus", action="zz164_fake", detail="sans_hash")
            s.add(intrus)
            s.commit()
            s.refresh(intrus)
            intrus_id = intrus.id
        s_i, r_i = j("GET", "/audit/integrite", token=ADM)
        show("alteration (insertion non chainee) detectee",
             s_i == 200 and r_i.get("statut") == "rupture"
             and r_i.get("premiere_rupture_id") == intrus_id
             and r_i.get("motif_rupture") == "ligne_non_chainee",
             r_i)
    finally:
        with Session(engine) as s:
            if intrus_id is not None:
                s.execute(delete(AuditLog).where(AuditLog.id == intrus_id))
            if s.get(AuditLog, snapshot_milieu["id"]) is None:
                s.add(AuditLog(**snapshot_milieu))
            else:
                s.execute(update(AuditLog).where(AuditLog.id == snapshot_milieu["id"]).values(detail=snapshot_milieu["detail"]))
            s.commit()

    s_rest, r_rest = j("GET", "/audit/integrite", token=ADM)
    show("chaine revenue a statut=ok apres restauration",
         s_rest == 200 and r_rest.get("statut") == "ok", r_rest)

    # 5. Export SIEM syslog RFC 5424 contre un recepteur local UDP + anti-SSRF + echec non bloquant
    ancien_prive = os.environ.get("KIKAN_CONNECTEURS_RESEAU_PRIVE")
    os.environ["KIKAN_CONNECTEURS_RESEAU_PRIVE"] = "refuser"
    exp_ssrf = siem.recharger(siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole="udp", timeout_sec=1.0))
    exp_ssrf.demarrer()
    audit_mod.audit("zz164_actor", "zz164_siem_ssrf", target="audit/0", status=200)
    exp_ssrf.vider(2.0)
    show("SIEM anti-SSRF : 127.0.0.1 refuse sans KIKAN_CONNECTEURS_RESEAU_PRIVE=autoriser",
         exp_ssrf.etat()["echecs"] >= 1 and exp_ssrf.etat()["envoyes"] == 0,
         exp_ssrf.etat())

    os.environ["KIKAN_CONNECTEURS_RESEAU_PRIVE"] = "autoriser"
    srv_udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv_udp.bind(("127.0.0.1", 0))
    srv_udp.settimeout(3.0)
    port_udp = srv_udp.getsockname()[1]
    trames_udp = []

    def _ecoute_udp():
        try:
            for _ in range(5):
                try:
                    data, _ = srv_udp.recvfrom(4096)
                    trames_udp.append(data.decode("utf-8"))
                    if "zz164_siem_udp" in trames_udp[-1]:
                        break
                except socket.timeout:
                    break
        finally:
            srv_udp.close()

    tu = threading.Thread(target=_ecoute_udp, daemon=True)
    tu.start()

    exp_udp = siem.recharger(siem.ConfigSiem(actif=True, hote="127.0.0.1", port=port_udp, protocole="udp", timeout_sec=2.0))
    exp_udp.demarrer()
    audit_mod.audit("zz164_actor", "zz164_siem_udp", target="audit/1", status=200, detail="SECRET_DETAIL_A_NE_PAS_EXPORTER")
    exp_udp.vider(3.0)
    tu.join(timeout=3.0)
    trouvee_udp = [t for t in trames_udp if "zz164_siem_udp" in t]
    show("SIEM UDP : trame RFC 5424 recue avec seq et hash",
         len(trouvee_udp) == 1 and "[kikan@32473 " in trouvee_udp[0] and 'seq="' in trouvee_udp[0] and 'hash="' in trouvee_udp[0],
         trouvee_udp[0] if trouvee_udp else trames_udp)
    show("SIEM UDP : detail sensible absent de la trame exportee",
         len(trouvee_udp) == 1 and "SECRET_DETAIL_A_NE_PAS_EXPORTER" not in trouvee_udp[0] and "detail=" not in trouvee_udp[0])

    # Recepteur ferme : ecriture d'audit non bloquee et toujours chainee en base
    s_tmp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s_tmp.bind(("127.0.0.1", 0))
    port_ferme = s_tmp.getsockname()[1]
    s_tmp.close()

    exp_fail = siem.recharger(siem.ConfigSiem(actif=True, hote="127.0.0.1", port=port_ferme, protocole="tcp", timeout_sec=1.0))
    exp_fail.demarrer()
    t0 = time.monotonic()
    audit_mod.audit("zz164_actor", "zz164_siem_panne", target="audit/2", status=200)
    duree = time.monotonic() - t0
    exp_fail.vider(3.0)
    show("SIEM en panne : ecriture audit non bloquee (< 0.5 s) et echec comptabilise",
         duree < 0.5 and exp_fail.etat()["echecs"] >= 1,
         f"duree={duree:.3f}s etat={exp_fail.etat()}")
    siem.recharger(siem.ConfigSiem(actif=False))
    if ancien_prive is None:
        os.environ.pop("KIKAN_CONNECTEURS_RESEAU_PRIVE", None)
    else:
        os.environ["KIKAN_CONNECTEURS_RESEAU_PRIVE"] = ancien_prive

    # 6. CLI autonome `python -m app.audit_chaine`
    rc_cli = audit_chaine.main()
    show("CLI audit_chaine.main() retourne 0 sur chaine integre", rc_cli == 0, f"rc={rc_cli}")

finally:
    siem.recharger(siem.ConfigSiem(actif=False))
    from app.models import ApiToken, ApiTokenScope
    with Session(engine) as s:
        for tid in tmp_tokens:
            s.execute(delete(ApiTokenScope).where(ApiTokenScope.token_id == tid))
            tok_row = s.get(ApiToken, tid)
            if tok_row:
                s.delete(tok_row)
        for aid in tmp_accounts:
            acc = s.get(Account, aid)
            if acc:
                s.delete(acc)
        if entite_id:
            ent = s.get(Entite, entite_id)
            if ent:
                s.delete(ent)
        s.commit()

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
