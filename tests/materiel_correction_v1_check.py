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

"""Controle HTTP de PATCH /v1/materiel/{asset_id} (droit materiel_correction, issue #758 ligne 4).

Couvre les 7 criteres du cadrage :
1. Correction saisie manuelle + carte avant/apres + audit sans valeurs + confirme_par + inchange + null efface.
2. Remise en stock rendu -> stock.
3. Statuts interdits (reforme, non_restitue -> 409 ; affecte -> stock 409) et champs exclus (notes, echeance, source, id_externe -> 422).
4. Droits et jetons (assets_ecriture seul 403, sans dry_run 403, rh/lecture 403, outil 422 a la creation / 403 a l'usage).
5. Portee 404 uniforme (inexistant vs hors entite), entite cible hors portee 403, autre compte IT sur la carte 404.
6. Numero de serie deja pris ailleurs (409 neutre), regle minimale (422), caractere invisible (422), serie prise entre carte et clic (409).
7. Concurrence TOCTOU (dont modification de notes) -> 409, double clic -> 409, PUT /v1/assets/{id_externe} anti-ecrasement preserve.

Donnees fictives ZZMC* uniquement, nettoyees en fin d'execution. Ce fichier reste en ASCII strict.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import text as sql_text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, AssetStatus, AssetType,
    AuditLog, Confirmation, Entite, ExternalLink,
)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zzmc-Test-" + secrets.token_hex(6) + "!A"
TAG = "ZZMC" + secrets.token_hex(3).upper()

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:180] if detail else ""))


def call(method, path, payload=None, *, bearer=None, cookie=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(
        B + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers=h,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            body = json.loads(raw)
        except Exception:
            body = raw
        return e.code, body


def login(username, password):
    req = urllib.request.Request(
        B + "/auth/login",
        data=json.dumps({"username": username, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        for header in r.headers.get_all("Set-Cookie") or []:
            if header.startswith("kikan_session="):
                return header.split(";", 1)[0].split("=", 1)[1]
    raise RuntimeError("Pas de cookie de session pour " + username)


def jeton(cookie, nom, droits, *, assistant=True, roles=None, entite_ids=None, globale=True):
    body = {
        "nom": nom,
        "source": "tool_" + TAG.lower() if not assistant else "assistant_" + TAG.lower(),
        "droits": droits,
        "jours": 30,
        "usage": "assistant" if assistant else "outil",
        "portee_globale": globale,
        "hebergement": "externe",
    }
    if assistant:
        body["roles_delegants"] = roles or ["informatique"]
    if not globale:
        body["entites"] = entite_ids or []
    return call("POST", "/integrations/tokens", body, cookie=cookie)


def deleg(cookie, token_id):
    s, b = call("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert s == 201, f"delegation {s}: {b}"
    return b["delegation"]


def valider_carte(cookie, conf_id):
    s, carte = call("GET", f"/confirmations/{conf_id}", cookie=cookie)
    assert s == 200, f"GET carte {s}: {carte}"
    return carte, call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)


def run():
    adm = login(ADMIN, ADMIN_PW)

    # Setup : 2 entites, comptes IT (global, entite A, IT2), RH, lecture
    s, ent_a = call("POST", "/entites", {"code": TAG + "_A", "nom": "Entite A " + TAG}, cookie=adm)
    assert s == 201, f"ent_a {s}: {ent_a}"
    s, ent_b = call("POST", "/entites", {"code": TAG + "_B", "nom": "Entite B " + TAG}, cookie=adm)
    assert s == 201, f"ent_b {s}: {ent_b}"
    ea_id, eb_id = ent_a["id"], ent_b["id"]

    comptes = {}
    for clef, role, eids in (
        ("it_a", "informatique", [ea_id]),
        ("it_2", "informatique", []),
        ("rh", "rh", []),
        ("lec", "lecture", []),
    ):
        u = f"{TAG.lower()}_{clef}"
        payload = {"username": u, "password": PW, "role": role, "entite_ids": eids}
        s, b = call("POST", "/auth/accounts", payload, cookie=adm)
        assert s == 201, f"compte {u} {s}: {b}"
        comptes[clef] = (u, b["id"], login(u, PW))

    # Jetons
    s, tok_ok = jeton(adm, TAG + "_ASS_OK", ["materiel_correction", "fiche_materiel_lecture"], assistant=True, roles=["informatique", "rh", "lecture"])
    assert s == 201, f"tok_ok {s}: {tok_ok}"
    s, tok_corr_seul = jeton(adm, TAG + "_ASS_CORR_SEUL", ["materiel_correction"], assistant=True, roles=["informatique"])
    assert s == 201, f"tok_corr_seul {s}: {tok_corr_seul}"
    s, tok_old = jeton(adm, TAG + "_ASS_OLD", ["assets_ecriture"], assistant=True, roles=["informatique"])
    assert s == 201, f"tok_old {s}: {tok_old}"
    s, tok_a = jeton(adm, TAG + "_ASS_A", ["materiel_correction"], assistant=True, roles=["informatique"],
                     globale=False, entite_ids=[ea_id])
    assert s == 201, f"tok_a {s}: {tok_a}"
    s, tok_tool = jeton(adm, TAG + "_TOOL", ["assets_ecriture", "assets_lecture"], assistant=False)
    assert s == 201, f"tok_tool {s}: {tok_tool}"

    # Critere 4a : creation jeton outil avec materiel_correction -> 422
    s_tool_422, _ = jeton(adm, TAG + "_TOOL_BAD", ["materiel_correction"], assistant=False)
    show("c4_creation_jeton_outil_materiel_correction_422", s_tool_422 == 422, s_tool_422)

    d_adm = deleg(adm, tok_ok["id"])
    d_corr_seul = deleg(adm, tok_corr_seul["id"])
    d_old = deleg(adm, tok_old["id"])
    d_it_a = deleg(comptes["it_a"][2], tok_a["id"])
    d_rh = deleg(comptes["rh"][2], tok_ok["id"])
    d_lec = deleg(comptes["lec"][2], tok_ok["id"])

    type_actif = "Type " + TAG
    with Session(engine) as session:
        session.add(AssetType(nom=type_actif, actif=True))
        session.commit()

    # Materiels de test
    def creer_actif(ident, sn, statut="stock", entite_id=ea_id, notes=None):
        with Session(engine) as session:
            a = Asset(
                type=type_actif,
                marque="Dell",
                modele="Latitude 5440",
                numero_serie=sn,
                identifiant_interne=ident,
                statut=AssetStatus(statut),
                entite_id=entite_id,
                notes=notes,
            )
            session.add(a)
            session.commit()
            session.refresh(a)
            return a.id

    a_man = creer_actif(TAG + "-042", TAG + "-SN042", "stock", ea_id, notes="Note privee " + TAG)
    a_rendu = creer_actif(TAG + "-RENDU", TAG + "-SNRENDU", "rendu", ea_id)
    a_ref = creer_actif(TAG + "-REF", TAG + "-SNREF", "reforme", ea_id)
    a_nr = creer_actif(TAG + "-NR", TAG + "-SNNR", "non_restitue", ea_id)
    a_aff = creer_actif(TAG + "-AFF", TAG + "-SNAFF", "affecte", ea_id)
    a_b = creer_actif(TAG + "-ENTB", TAG + "-SNENTB", "stock", eb_id)
    a_toctou = creer_actif(TAG + "-TOC", TAG + "-SNTOC", "stock", ea_id, notes="Note initiale")
    a_race = creer_actif(TAG + "-RACE", TAG + "-SNRACE", "stock", ea_id)

    # ------------------------------------------------------------------ Critere 1
    sn_new = TAG + "-SN042-NEW"
    s, sim = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true",
                  {"modele": "Latitude 5450", "numero_serie": sn_new},
                  bearer=tok_ok["jeton"], delegation=d_adm)
    show("c1_sim_200_modifie", s == 200 and sim["resultat"] == "modifie" and sim["champs"] == ["modele", "numero_serie"], (s, sim))
    conf_id = sim["confirmation"]["id"]
    # Rien ecrit avant le clic
    with Session(engine) as session:
        cur = session.get(Asset, a_man)
        show("c1_rien_ecrit_avant_clic", cur.modele == "Latitude 5440" and cur.numero_serie == TAG + "-SN042")
    # Carte avant -> apres, sans notes
    carte, (sv, val) = valider_carte(adm, conf_id)
    par_champ = {l["champ"]: l for l in carte["recapitulatif"]}
    show("c1_carte_avant_apres_sans_notes",
         "notes" not in par_champ
         and par_champ["modele"]["avant"] == "Latitude 5440"
         and par_champ["modele"]["valeur"] == "Latitude 5450"
         and par_champ["numero_serie"]["avant"] == TAG + "-SN042"
         and par_champ["numero_serie"]["valeur"] == sn_new,
         par_champ.get("modele"))
    show("c1_validation_200", sv == 200 and val["resultat"] == "modifie", (sv, val))
    with Session(engine) as session:
        cur = session.get(Asset, a_man)
        show("c1_fiche_mise_a_jour", cur.modele == "Latitude 5450" and cur.numero_serie == sn_new and cur.notes == "Note privee " + TAG)
        logs = session.exec(select(AuditLog).where(
            AuditLog.action == "api_materiel_correction",
            AuditLog.target == f"assets/{a_man}",
        )).all()
        show("c1_audit_noms_champs_seuls_et_confirme_par",
             len(logs) == 1
             and logs[0].confirme_par == ADMIN
             and "modele" in (logs[0].detail or "")
             and "numero_serie" in (logs[0].detail or "")
             and sn_new not in (logs[0].detail or "")
             and "Note privee" not in (logs[0].detail or ""),
             logs[0].detail if logs else "aucun log")

    # Double clic -> 409 (Critere 7)
    s_dup, _ = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=adm)
    show("c7_double_clic_409", s_dup == 409, s_dup)

    # Inchange -> pas de carte
    s_inc, b_inc = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "Latitude 5450"},
                        bearer=tok_ok["jeton"], delegation=d_adm)
    show("c1_inchange_sans_carte", s_inc == 200 and b_inc["resultat"] == "inchange" and "confirmation" not in b_inc, (s_inc, b_inc))

    # null efface un champ facultatif (marque)
    s_nul, b_nul = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"marque": None},
                        bearer=tok_ok["jeton"], delegation=d_adm)
    carte_nul, (sv_nul, _) = valider_carte(adm, b_nul["confirmation"]["id"])
    pm = {l["champ"]: l for l in carte_nul["recapitulatif"]}["marque"]
    with Session(engine) as session:
        show("c1_null_efface_champ_facultatif",
             s_nul == 200 and sv_nul == 200 and pm["avant"] == "Dell" and pm["valeur"] is None
             and session.get(Asset, a_man).marque is None)

    # Non-fuite sans assets_lecture + exactitude canonique de la carte
    marque_sec = "MarqueSecrete" + TAG
    modele_sec = "ModeleSecret" + TAG
    sn_sec = TAG + "-SNSEC"
    id_sec = TAG + "-IDSEC"
    note_sec = "NoteSecrete" + TAG
    with Session(engine) as session:
        a_sec_obj = Asset(
            type=type_actif, marque=marque_sec, modele=modele_sec,
            numero_serie=sn_sec, identifiant_interne=id_sec,
            statut=AssetStatus.stock, entite_id=ea_id, notes=note_sec,
        )
        session.add(a_sec_obj)
        session.commit()
        session.refresh(a_sec_obj)
        a_sec = a_sec_obj.id
    s_nf, b_nf = call("PATCH", f"/v1/materiel/{a_sec}?dry_run=true",
                      {"marque": marque_sec.lower(), "modele": "Latitude 5450"},
                      bearer=tok_corr_seul["jeton"], delegation=d_corr_seul)
    assert s_nf == 200, f"non_fuite {s_nf}: {b_nf}"
    cid_nf = b_nf["confirmation"]["id"]
    s_st, b_st = call("GET", f"/v1/confirmations/{cid_nf}", bearer=tok_corr_seul["jeton"], delegation=d_corr_seul)
    brut_assistant = json.dumps({"sim": b_nf, "statut": b_st})
    fuites = [v for v in (modele_sec, sn_sec, id_sec, note_sec, '"avant"', '"contexte"') if v in brut_assistant]
    s_cn, carte_nf = call("GET", f"/confirmations/{cid_nf}", cookie=adm)
    par_nf = {l["champ"]: l for l in carte_nf["recapitulatif"]}
    tete_nf = carte_nf["recapitulatif"][0] if carte_nf.get("recapitulatif") else {}
    show("c1_non_fuite_sans_assets_lecture_et_canonisation",
         s_st == 200 and s_cn == 200 and not fuites
         and b_nf["champs"] == ["modele"]
         and tete_nf.get("champ") == "materiel" and tete_nf.get("contexte") is True
         and f"#{a_sec}" in (tete_nf.get("valeur") or "")
         and id_sec in (tete_nf.get("valeur") or "")
         and sn_sec in (tete_nf.get("valeur") or "")
         and par_nf["marque"]["avant"] == marque_sec and par_nf["marque"]["valeur"] == marque_sec
         and par_nf["modele"]["avant"] == modele_sec and par_nf["modele"]["valeur"] == "Latitude 5450",
         (fuites, b_nf["champs"], tete_nf, par_nf.get("marque"), par_nf.get("modele")))

    # ------------------------------------------------------------------ Critere 2 : rendu -> stock
    s_r, b_r = call("PATCH", f"/v1/materiel/{a_rendu}?dry_run=true", {"statut": "stock"},
                    bearer=tok_ok["jeton"], delegation=d_adm)
    show("c2_sim_rendu_vers_stock", s_r == 200 and b_r["champs"] == ["statut"], (s_r, b_r))
    carte_r, (sv_r, _) = valider_carte(adm, b_r["confirmation"]["id"])
    ps = {l["champ"]: l for l in carte_r["recapitulatif"]}["statut"]
    with Session(engine) as session:
        show("c2_carte_et_effet_rendu_vers_stock",
             sv_r == 200 and ps["avant"] == "rendu" and ps["valeur"] == "stock"
             and session.get(Asset, a_rendu).statut == AssetStatus.stock)

    # ------------------------------------------------------------------ Critere 3 : statuts/champs interdits
    s_ref_st, _ = call("PATCH", f"/v1/materiel/{a_ref}?dry_run=true", {"statut": "stock"},
                       bearer=tok_ok["jeton"], delegation=d_adm)
    s_ref_ch, _ = call("PATCH", f"/v1/materiel/{a_ref}?dry_run=true", {"modele": "Latitude 5450"},
                       bearer=tok_ok["jeton"], delegation=d_adm)
    s_nr_st, _ = call("PATCH", f"/v1/materiel/{a_nr}?dry_run=true", {"statut": "stock"},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    s_nr_ch, _ = call("PATCH", f"/v1/materiel/{a_nr}?dry_run=true", {"modele": "Latitude 5450"},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    s_aff_st, _ = call("PATCH", f"/v1/materiel/{a_aff}?dry_run=true", {"statut": "stock"},
                       bearer=tok_ok["jeton"], delegation=d_adm)
    show("c3_statuts_fermes_et_affecte_409",
         all(c == 409 for c in (s_ref_st, s_ref_ch, s_nr_st, s_nr_ch, s_aff_st)),
         (s_ref_st, s_ref_ch, s_nr_st, s_nr_ch, s_aff_st))

    # Champs exclus (422) : notes, echeance_renouvellement, source, id_externe, statut reforme, statut null, vide
    codes_422 = []
    for body in (
        {"notes": "interdit"},
        {"echeance_renouvellement": "2028-01-01"},
        {"source": "manuel"},
        {"id_externe": "EXT-1"},
        {"statut": "reforme"},
        {"statut": None},
        {},
    ):
        sc, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", body, bearer=tok_ok["jeton"], delegation=d_adm)
        codes_422.append(sc)
    show("c3_champs_interdits_422", all(c == 422 for c in codes_422), codes_422)

    # ------------------------------------------------------------------ Critere 4 : droits et jetons
    s_old, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "X"},
                    bearer=tok_old["jeton"], delegation=d_old)
    s_nodry, _ = call("PATCH", f"/v1/materiel/{a_man}", {"modele": "X"},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    s_rh, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "X"},
                   bearer=tok_ok["jeton"], delegation=d_rh)
    s_lec, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "X"},
                    bearer=tok_ok["jeton"], delegation=d_lec)
    s_tool, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "X"},
                     bearer=tok_tool["jeton"])
    s_tool_nodry, _ = call("PATCH", f"/v1/materiel/{a_man}", {"modele": "X"},
                           bearer=tok_tool["jeton"])
    # Defense en profondeur : meme si un jeton outil avait materiel_correction en base, 403 en simulation
    with Session(engine) as session:
        t_row = session.get(ApiToken, tok_tool["id"])
        t_row.droits = "assets_ecriture,materiel_correction"
        session.add(t_row)
        session.commit()
    s_tool_force, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "X"},
                           bearer=tok_tool["jeton"])
    show("c4_refus_403_droits_dryrun_roles_outil",
         all(c == 403 for c in (s_old, s_nodry, s_rh, s_lec, s_tool, s_tool_nodry, s_tool_force)),
         (s_old, s_nodry, s_rh, s_lec, s_tool, s_tool_nodry, s_tool_force))

    # ------------------------------------------------------------------ Critere 5 : portee 404 uniforme & autre IT
    s_404_abs, b_404_abs = call("PATCH", "/v1/materiel/99999999?dry_run=true", {"modele": "X"},
                                bearer=tok_a["jeton"], delegation=d_it_a)
    s_404_hp, b_404_hp = call("PATCH", f"/v1/materiel/{a_b}?dry_run=true", {"modele": "X"},
                              bearer=tok_a["jeton"], delegation=d_it_a)
    show("c5_404_uniforme_hors_perimetre", s_404_abs == 404 and s_404_hp == 404 and b_404_abs == b_404_hp,
         (s_404_abs, s_404_hp, b_404_abs, b_404_hp))
    s_ent_hp, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"entite_code": TAG + "_B"},
                       bearer=tok_a["jeton"], delegation=d_it_a)
    show("c5_entite_cible_hors_portee_403", s_ent_hp == 403, s_ent_hp)

    # Autre compte IT tentant de lire/valider une carte -> 404
    s_c5, b_c5 = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "Latitude 5460"},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_c5 == 200
    s_other_get, _ = call("GET", f"/confirmations/{b_c5['confirmation']['id']}", cookie=comptes["it_2"][2])
    s_other_val, _ = call("POST", f"/confirmations/{b_c5['confirmation']['id']}/valider",
                          {"empreinte": "0" * 64}, cookie=comptes["it_2"][2])
    show("c5_autre_compte_it_carte_404", s_other_get == 404 and s_other_val == 404, (s_other_get, s_other_val))

    # ------------------------------------------------------------------ Critere 6 : unicite neutre, regle minimale, invisible, race
    s_dup_sn, b_dup_sn = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"numero_serie": TAG + "-SNENTB"},
                              bearer=tok_a["jeton"], delegation=d_it_a)
    detail_sn = str((b_dup_sn or {}).get("detail", ""))
    show("c6_numero_serie_deja_pris_409_neutre",
         s_dup_sn == 409 and "d\u00e9j\u00e0 utilis\u00e9" in detail_sn and str(a_b) not in detail_sn and (TAG + "_B") not in detail_sn,
         (s_dup_sn, detail_sn))

    s_min, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true",
                    {"numero_serie": None, "identifiant_interne": None},
                    bearer=tok_ok["jeton"], delegation=d_adm)
    show("c6_regle_minimale_dernier_identifiant_422", s_min == 422, s_min)

    s_inv, _ = call("PATCH", f"/v1/materiel/{a_man}?dry_run=true", {"modele": "Dell\u202e5450"},
                    bearer=tok_ok["jeton"], delegation=d_adm)
    show("c6_caractere_invisible_422", s_inv == 422, s_inv)

    # Numero de serie pris entre simulation et clic -> 409, rollback, carte annulee
    sn_race = TAG + "-SN-CONFLICT"
    s_rc, b_rc = call("PATCH", f"/v1/materiel/{a_race}?dry_run=true", {"numero_serie": sn_race},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_rc == 200
    cid_rc = b_rc["confirmation"]["id"]
    with Session(engine) as session:
        other = session.get(Asset, a_b)
        other.numero_serie = sn_race
        session.add(other)
        session.commit()
    _, (sv_rc, _) = valider_carte(adm, cid_rc)
    with Session(engine) as session:
        show("c6_serie_prise_entre_carte_et_clic_409",
             sv_rc == 409
             and session.get(Asset, a_race).numero_serie == TAG + "-SNRACE"
             and session.get(Confirmation, cid_rc).statut == "annulee",
             sv_rc)

    # ------------------------------------------------------------------ Critere 7 : TOCTOU (dont notes) & PUT anti-ecrasement
    s_tc, b_tc = call("PATCH", f"/v1/materiel/{a_toctou}?dry_run=true", {"modele": "Latitude 5499"},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_tc == 200
    cid_tc = b_tc["confirmation"]["id"]
    with Session(engine) as session:
        at = session.get(Asset, a_toctou)
        at.notes = "Note modifiee entre-temps"
        session.add(at)
        session.commit()
    _, (sv_tc, _) = valider_carte(adm, cid_tc)
    with Session(engine) as session:
        show("c7_toctou_modification_concurrente_409",
             sv_tc == 409
             and session.get(Asset, a_toctou).modele == "Latitude 5440"
             and session.get(Confirmation, cid_tc).statut == "annulee",
             sv_tc)

    # Ecrit = valide : changement de catalogue entre carte et clic -> 409 situation_modifiee, rien d'ecrit
    marque_cat = "CatMarque" + TAG
    s_cat, b_cat = call("PATCH", f"/v1/materiel/{a_toctou}?dry_run=true", {"marque": marque_cat},
                        bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_cat == 200, f"s_cat {s_cat}: {b_cat}"
    cid_cat = b_cat["confirmation"]["id"]
    with Session(engine) as session:
        session.add(Asset(type=type_actif, marque=marque_cat.upper(), modele="M1",
                          numero_serie=TAG + "-SNCAT1", statut=AssetStatus.stock, entite_id=ea_id))
        session.add(Asset(type=type_actif, marque=marque_cat.upper(), modele="M2",
                          numero_serie=TAG + "-SNCAT2", statut=AssetStatus.stock, entite_id=ea_id))
        session.commit()
    _, (sv_cat, r_cat) = valider_carte(adm, cid_cat)
    with Session(engine) as session:
        conf_cat = session.get(Confirmation, cid_cat)
        show("c7_ecrit_egal_valide_changement_catalogue_409",
             sv_cat == 409
             and session.get(Asset, a_toctou).marque == "Dell"
             and conf_cat.statut == "annulee"
             and conf_cat.motif == "situation_modifiee",
             (sv_cat, conf_cat.statut, conf_cat.motif, r_cat))

    # Ecrit = valide : code d'entite reattribue entre carte et clic -> 409 situation_modifiee, rien d'ecrit ;
    # puis carte legitime avec entite_code validee sans fuite de l'id interne de l'entite
    code_reatt = TAG + "_REATT"
    with Session(engine) as session:
        ent_r1 = Entite(code=code_reatt, nom="Entite Reatt 1 " + TAG)
        session.add(ent_r1)
        session.commit()
        ent_r1_id = ent_r1.id
    s_er, b_er = call("PATCH", f"/v1/materiel/{a_toctou}?dry_run=true", {"entite_code": code_reatt},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_er == 200, f"s_er {s_er}: {b_er}"
    cid_er = b_er["confirmation"]["id"]
    with Session(engine) as session:
        e1 = session.get(Entite, ent_r1_id)
        e1.code = TAG + "_REATT_OLD"
        session.add(e1)
        session.flush()
        ent_r2 = Entite(code=code_reatt, nom="Entite Reatt 2 " + TAG)
        session.add(ent_r2)
        session.commit()
        ent_r2_id = ent_r2.id
    _, (sv_er, r_er) = valider_carte(adm, cid_er)
    with Session(engine) as session:
        conf_er = session.get(Confirmation, cid_er)
        show("c7_ecrit_egal_valide_entite_reattribuee_409",
             sv_er == 409
             and session.get(Asset, a_toctou).entite_id == ea_id
             and conf_er.statut == "annulee"
             and conf_er.motif == "situation_modifiee",
             (sv_er, conf_er.statut, conf_er.motif, r_er))

    # Carte legitime avec entite_code : passe, et id interne de l'entite absent de la carte et de la reponse assistant
    s_el, b_el = call("PATCH", f"/v1/materiel/{a_toctou}?dry_run=true", {"entite_code": code_reatt},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_el == 200, f"s_el {s_el}: {b_el}"
    cid_el = b_el["confirmation"]["id"]
    sc_el, carte_el = call("GET", f"/confirmations/{cid_el}", cookie=adm)
    assert sc_el == 200, f"sc_el {sc_el}: {carte_el}"
    # Verifier qu'aucun id interne d'entite n'apparait dans les champs de la carte ou de la reponse assistant
    champs_carte_el = {c["champ"]: c for c in carte_el["recapitulatif"]}
    champs_asst_el = {c["champ"]: c for c in b_el["confirmation"]["recapitulatif"]}
    aucun_id_entite = (
        "entite_id" not in json.dumps(carte_el)
        and "entite_id" not in json.dumps(b_el)
        and "entite_cible_id" not in json.dumps(carte_el)
        and "entite_cible_id" not in json.dumps(b_el)
        and champs_carte_el["entite_code"]["valeur"] == code_reatt
        and champs_asst_el["entite_code"]["valeur"] == code_reatt
    )
    _, (sv_el, _) = valider_carte(adm, cid_el)
    with Session(engine) as session:
        at_el = session.get(Asset, a_toctou)
        ok_el = sv_el == 200 and at_el.entite_id == ent_r2_id and aucun_id_entite
        # Remettre l'entite initiale ea_id pour ne pas perturber les tests suivants
        at_el.entite_id = ea_id
        session.add(at_el)
        session.commit()
        show("c7_carte_legitime_entite_code_sans_fuite_id", ok_el, (sv_el, aucun_id_entite))

    # Critere 7 : journal d'audit occupe (verrou 4_100_841) -> 503, rien d'ecrit, carte reste en_attente
    s_503, b_503 = call("PATCH", f"/v1/materiel/{a_toctou}?dry_run=true", {"modele": "Latitude 5488"},
                        bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_503 == 200, f"s_503 {s_503}: {b_503}"
    cid_503 = b_503["confirmation"]["id"]
    with engine.connect() as conn_lock:
        conn_lock.execute(sql_text("SELECT pg_advisory_xact_lock(4100841)"))
        _, (sv_503, r_503) = valider_carte(adm, cid_503)
        conn_lock.rollback()
    with Session(engine) as session:
        show("c7_journal_occupe_503_rollback_et_carte_en_attente",
             sv_503 == 503
             and session.get(Asset, a_toctou).modele == "Latitude 5440"
             and session.get(Confirmation, cid_503).statut == "en_attente",
             (sv_503, r_503))

    # PUT /v1/assets/{id_externe} apres correction assistant : anti-ecrasement preserve (CONFLIT)
    ext_id = TAG + "-EXT-SYNC"
    s_put1, b_put1 = call("PUT", f"/v1/assets/{ext_id}", {
        "type": type_actif, "marque": "Dell", "modele": "Latitude 5440",
        "numero_serie": TAG + "-SNSYNC", "entite_code": TAG + "_A",
    }, bearer=tok_tool["jeton"])
    assert s_put1 in (200, 201) and b_put1.get("id"), f"PUT init {s_put1}: {b_put1}"
    a_sync = b_put1["id"]
    s_cs, b_cs = call("PATCH", f"/v1/materiel/{a_sync}?dry_run=true", {"modele": "Latitude 5450"},
                      bearer=tok_ok["jeton"], delegation=d_adm)
    assert s_cs == 200, f"s_cs {s_cs}: {b_cs}"
    _, (sv_cs, val_cs) = valider_carte(adm, b_cs["confirmation"]["id"])
    assert sv_cs == 200, f"sv_cs {sv_cs}: {val_cs}"
    s_put2, b_put2 = call("PUT", f"/v1/assets/{ext_id}", {
        "type": type_actif, "marque": "Dell", "modele": "Latitude 5440",
        "numero_serie": TAG + "-SNSYNC", "entite_code": TAG + "_A",
    }, bearer=tok_tool["jeton"])
    show("c7_put_v1_anti_ecrasement_preserve",
         s_put2 == 409 or (s_put2 == 200 and (b_put2 or {}).get("resultat") == "conflit"),
         (s_put2, b_put2))


def cleanup():
    with Session(engine) as session:
        tok_ids = [t.id for t in session.exec(select(ApiToken).where(ApiToken.nom.startswith(TAG))).all()]
        acc_ids = [a.id for a in session.exec(select(Account).where(Account.username.startswith(TAG.lower()))).all()]
        asset_ids = [a.id for a in session.exec(select(Asset).where(
            (Asset.identifiant_interne.startswith(TAG)) | (Asset.numero_serie.startswith(TAG))
        )).all()]
        ent_ids = [e.id for e in session.exec(select(Entite).where(Entite.code.startswith(TAG))).all()]
        if tok_ids:
            for c in session.exec(select(Confirmation).where(Confirmation.token_id.in_(tok_ids))).all():
                session.delete(c)
            for d in session.exec(select(ApiDelegation).where(ApiDelegation.token_id.in_(tok_ids))).all():
                session.delete(d)
            for s in session.exec(select(ApiTokenScope).where(ApiTokenScope.token_id.in_(tok_ids))).all():
                session.delete(s)
        if asset_ids:
            for l in session.exec(select(ExternalLink).where(ExternalLink.objet == "asset", ExternalLink.kikan_id.in_(asset_ids))).all():
                session.delete(l)
            for a in session.exec(select(Asset).where(Asset.id.in_(asset_ids))).all():
                session.delete(a)
        if tok_ids:
            for t in session.exec(select(ApiToken).where(ApiToken.id.in_(tok_ids))).all():
                session.delete(t)
        if acc_ids:
            for sc in session.exec(select(AccountScope).where(AccountScope.account_id.in_(acc_ids))).all():
                session.delete(sc)
            for a in session.exec(select(Account).where(Account.id.in_(acc_ids))).all():
                session.delete(a)
        if ent_ids:
            for e in session.exec(select(Entite).where(Entite.id.in_(ent_ids))).all():
                session.delete(e)
        for at in session.exec(select(AssetType).where(AssetType.nom == "Type " + TAG)).all():
            session.delete(at)
        session.commit()


if __name__ == "__main__":
    try:
        run()
    finally:
        cleanup()
    sys.exit(1 if fails else 0)
