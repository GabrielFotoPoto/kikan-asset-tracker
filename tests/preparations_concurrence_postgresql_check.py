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

"""Controle HTTP sur PostgreSQL pour les preparations d'echange (#745) :
simulation (/v1/echanges/preparations), carte de validation, validation humaine,
lecture sans verrou, puis deux signatures vraiment simultanees (un 201, un 409, une seule Signature).
ASCII uniquement.
"""
import base64
import datetime
import json
import os
import secrets
import struct
import sys
import threading
import urllib.error
import urllib.request
import zlib

from sqlmodel import Session, select

from app.db import engine
from app.models import ExternalLink, PreparationMouvement, Signature

BASE = "http://127.0.0.1:8000"
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")


def _make_sign_png(w: int = 240, h: int = 100) -> str:
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            ink = (15 <= y <= 85) and (abs(x - (y * 2 + 20)) <= 4)
            row.extend([0, 0, 0, 255] if ink else [0, 0, 0, 0])
        rows.append(bytes(row))
    raw = b"".join(rows)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


SIGN_PNG = _make_sign_png()
fails = 0


def show(name: str, ok: bool, detail="") -> None:
    global fails
    print(("PASS" if ok else "FAIL") + " " + name + (f" ({detail})" if not ok and detail else ""))
    if not ok:
        fails += 1


def call(method: str, path: str, body=None, token: str | None = None, headers: dict | None = None):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw) if raw else None
        except Exception:
            parsed = raw.decode("utf-8", errors="replace")
        return exc.code, parsed


s_log, r_log = call("POST", "/auth/login", {"username": ADMIN_USER, "password": ADMIN_PW})
show("login admin", s_log == 200 and isinstance(r_log, dict), s_log)
adm = r_log["access_token"]

suf = secrets.token_hex(3).upper()
s_ent, r_ent = call("POST", "/entites", {"code": f"ZZ745-{suf}", "nom": f"ZZ745 Entite {suf}"}, token=adm)
show("creation entite test", s_ent in (200, 201), r_ent)
eid = r_ent["id"]

s_u, r_u = call("POST", "/users", {
    "matricule": f"ZZ745-U-{suf}", "nom": "ZZ745Nom", "prenom": "ZZ745Prenom",
    "email": f"zz745.{suf.lower()}@exemple.test", "entite_id": eid,
}, token=adm)
show("creation salarie test", s_u == 201, r_u)
uid = r_u["id"]

s_a1, r_a1 = call("POST", "/assets", {
    "type": "PC portable", "marque": "Nova", "modele": "12",
    "numero_serie": f"ZZ745-ANC-{suf}", "identifiant_interne": f"ZZ745-ANC-{suf}", "entite_id": eid,
}, token=adm)
s_a2, r_a2 = call("POST", "/assets", {
    "type": "PC portable", "marque": "Nova", "modele": "14",
    "numero_serie": f"ZZ745-NV-{suf}", "identifiant_interne": f"ZZ745-NV-{suf}", "entite_id": eid,
}, token=adm)
show("creation actifs test", s_a1 == 201 and s_a2 == 201, (s_a1, s_a2))
anc_id, nv_id = r_a1["id"], r_a2["id"]

s_rem, r_rem = call("POST", "/assignments", {"user_id": uid, "asset_ids": [anc_id], "sans_charte": True}, token=adm)
show("remise initiale", s_rem == 201, r_rem)

exp = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
s_tok, r_tok = call("POST", "/integrations/tokens", {
    "nom": f"ZZ745-ASST-{suf}", "source": "glpi", "droits": ["remises_ecriture", "remises_lecture"],
    "portee_globale": True, "usage": "assistant", "roles_delegants": ["informatique"], "mode_strict": True,
    "expire_le": exp,
}, token=adm)
show("creation jeton assistant", s_tok in (200, 201), r_tok)
tok_raw, tok_id = r_tok["jeton"], r_tok["id"]

try:
    hdr_cookie = {"Cookie": f"kikan_session={adm}", "X-Kikan-Request": "1"}
    s_del, r_del = call("POST", "/delegations", {"token_id": tok_id}, headers=hdr_cookie)
    show("ouverture delegation", s_del == 201, r_del)
    del_secret = r_del["delegation"]

    with Session(engine) as sdb:
        from app import confirmation_regles as regles
        s_me, r_me = call("GET", "/auth/me", token=adm)
        sys_code = regles.espace_liens("glpi", r_me["id"])
        sdb.add(ExternalLink(systeme=sys_code, objet="user", kikan_id=uid, externe_id=f"ZZ745-EXT-U-{suf}"))
        sdb.commit()

    hdr_asst = {"Authorization": f"Bearer {tok_raw}", "X-Kikan-Delegation": del_secret}
    s_sim, r_sim = call("POST", "/v1/echanges/preparations?dry_run=true", {
        "id_externe": f"ZZ745-PREP-{suf}",
        "salarie_id_externe": f"ZZ745-EXT-U-{suf}",
        "nouveaux_ids": [nv_id],
        "anciens": [{"asset_id": anc_id, "destination": "stock"}],
        "joindre_charte": False,
        "note": "Test concurrence PG",
    }, headers=hdr_asst)
    show("simulation /v1/echanges/preparations -> 200 confirmation",
         s_sim == 200 and isinstance((r_sim or {}).get("confirmation"), dict) and "id" in r_sim["confirmation"],
         (s_sim, r_sim))
    conf_id = r_sim["confirmation"]["id"]

    s_carte, r_carte = call("GET", f"/confirmations/{conf_id}", headers=hdr_cookie)
    recap = {l["champ"]: l["valeur"] for l in (r_carte or {}).get("recapitulatif") or []}
    show("carte de validation complete",
         s_carte == 200
         and "ZZ745Prenom ZZ745Nom" in (recap.get("salarie") or "")
         and f"ZZ745-NV-{suf}" in (recap.get("nouveaux_materiels") or "")
         and f"ZZ745-ANC-{suf}" in (recap.get("anciens_materiels") or "")
         and "anciens" in recap,
         recap)

    s_val, r_val = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": r_carte["empreinte"]}, headers=hdr_cookie)
    show("validation confirmation -> 200", s_val == 200, (s_val, r_val))

    s_lst, r_lst = call("GET", "/assignments/preparations", token=adm)
    prep = next((p for p in (r_lst or []) if p["user_id"] == uid and p["statut"] == "a_signer"), None)
    show("preparation visible dans GET /assignments/preparations", prep is not None, r_lst)
    prep_id = prep["id"]

    s_get, r_get = call("GET", f"/assignments/preparations/{prep_id}", token=adm)
    show("GET /assignments/preparations/{id} -> 200 situation_valide",
         s_get == 200 and r_get.get("situation_valide") is True, r_get)

    bar = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def _sign():
        bar.wait(timeout=10)
        st, bd = call("POST", f"/assignments/preparations/{prep_id}/signer", {
            "consent": True, "signature_image": SIGN_PNG, "strokes": 1, "duration_ms": 100,
        }, token=adm)
        with lock:
            results.append((st, bd))

    t1 = threading.Thread(target=_sign)
    t2 = threading.Thread(target=_sign)
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    codes = sorted(st for st, _ in results)
    show("deux signatures simultanees -> un 201 et un 409", codes == [201, 409], results)

    with Session(engine) as sdb:
        prep_db = sdb.get(PreparationMouvement, prep_id)
        sigs = sdb.exec(select(Signature).where(Signature.assignment_id == prep_db.assignment_id)).all() if prep_db and prep_db.assignment_id else []
        show("une seule Signature creee en PostgreSQL",
             prep_db is not None and prep_db.statut == "signee" and len(sigs) == 1,
             (prep_db.statut if prep_db else None, len(sigs)))

    # Suppression salarie avec preparation active (409) puis annulee (204) sur PostgreSQL (FK actives)
    s_u, u_tmp = call("POST", "/users", {
        "matricule": f"ZZ-TEST-PG-SUPP-{suf}", "nom": "Test", "prenom": "PgSupp",
        "email": f"zz.pg.supp.{suf.lower()}@exemple.test", "entite_id": eid,
    }, token=adm)
    assert s_u in (200, 201), u_tmp
    u_tmp_id = u_tmp["id"]
    try:
        s_a_tmp, a_tmp = call("POST", "/assets", {
            "type": "PC portable", "marque": "Test", "modele": "PG",
            "numero_serie": f"ZZ-TEST-PG-SN-{suf}", "identifiant_interne": f"ZZ-TEST-PG-AST-{suf}",
            "entite_id": eid,
        }, token=adm)
        assert s_a_tmp in (200, 201), a_tmp
        a_tmp_id = a_tmp["id"]
        # Remise simple pour pouvoir preparer une restitution
        s_rem, _ = call("POST", "/assignments", {
            "user_id": u_tmp_id, "asset_ids": [a_tmp_id], "sans_charte": True,
        }, token=adm)
        assert s_rem in (200, 201), s_rem

        with Session(engine) as sdb:
            from app import preparations_service
            from app.models import User
            from app.scope import Scope
            u_obj = sdb.get(User, u_tmp_id)
            p_pg = preparations_service.creer_preparation_restitution(
                sdb, Scope(globale=True, ids=frozenset()), u_obj,
                asset_ids=[a_tmp_id], note=None, cree_par="admin",
            )
            sdb.commit()
            p_pg_id = p_pg.id

        s_del_ko, b_del_ko = call("DELETE", f"/users/{u_tmp_id}", token=adm)
        detail_del_ko = (b_del_ko or {}).get("detail", "") if isinstance(b_del_ko, dict) else str(b_del_ko)
        show(
            "PostgreSQL DELETE /users/{id} avec preparation active -> 409 (cite preparation)",
            s_del_ko == 409 and "pr\u00e9paration" in detail_del_ko.lower(),
            (s_del_ko, detail_del_ko),
        )

        s_ann, _ = call("POST", f"/assignments/preparations/{p_pg_id}/annuler", token=adm)
        assert s_ann == 200, s_ann

        # Cloture l'affectation pour ne garder que la preparation close comme blocage potentiel
        with Session(engine) as sdb:
            from app.models import Assignment, AssignmentAsset, Asset, AssetStatus
            for aa in sdb.exec(select(AssignmentAsset).where(AssignmentAsset.asset_id == a_tmp_id)).all():
                sdb.delete(aa)
            for asg in sdb.exec(select(Assignment).where(Assignment.user_id == u_tmp_id)).all():
                sdb.delete(asg)
            ast_obj = sdb.get(Asset, a_tmp_id)
            if ast_obj:
                ast_obj.statut = AssetStatus.stock
                sdb.add(ast_obj)
            sdb.commit()

        s_del_ok, b_del_ok = call("DELETE", f"/users/{u_tmp_id}", token=adm)
        show("PostgreSQL DELETE /users/{id} avec preparation close -> 204 (pas de 500 FK)", s_del_ok == 204, (s_del_ok, b_del_ok))
    finally:
        call("DELETE", f"/users/{u_tmp_id}", token=adm)
finally:
    call("POST", f"/integrations/tokens/{tok_id}/revoquer", token=adm)

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
