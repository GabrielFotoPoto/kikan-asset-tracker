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

"""Adaptateur /v1 de l'apparence (icone, modele PDF) et des chartes informatiques (lot 1a, partie 3).

Partage par les routes /v1 (routers/api_v1.py) et par le clic de confirmation (confirmations.py).
Aucune fonction n'appelle commit() : la transaction et le point de sauvegarde appartiennent a l'appelant.
Chaque resultat provient de app/resultats.py (verifie statiquement par backend/tests/test_resultats.py).
"""
import base64
import binascii
import hashlib
from datetime import datetime

from sqlalchemy import func, text
from sqlmodel import Session, select

from . import acces_remise, arrivees, charte, parametrage_regles as regles, pdf_template
from .audit import ecrire_dans_session
from .confirmation_regles import empreinte_etat
from .docname import jour_local
from .filestore import StorageError, delete_document, is_pending, read_document, sha256_hex, store_document
from .langue import CLE_LANGUE, LANGUES, ecrire_langue, langue_instance
from .models import Account, Entite, Policy, Setting
from .pdfgen import build_receipt
from .resultats import CREE, INCHANGE, MODIFIE, SUPPRIME
from .routers.branding import ICON_KEY, icon_bytes
from .routers.policies import EXT, MEDIA
from .scope import Scope

CHARTE_INTROUVABLE = "Charte introuvable"
ENTITE_INTROUVABLE = "Entité introuvable"
SOURCE_CHARTE_RESERVEE = "Le fichier d'origine est réservé à un assistant informatique (utilisez /fichier pour le PDF normalisé)"
CHARTE_MAX_B64 = int(charte.MAX_BYTES * 4 / 3) + 64
_VERROU_ICONE = 4_100_002
_VERROU_MODELE_PDF = 4_100_003
_VERROU_LANGUE = 4_100_004


def _verifier_admin(profil: str, scope: Scope, *, lecture: bool = False) -> None:
    autorises = (regles.PROFIL_OUTIL, *regles.PROFILS_ADMIN) if lecture else regles.PROFILS_ADMIN
    if profil not in autorises:
        raise arrivees.RefusDeRole(403, regles.ECRITURE_HUMAINE)
    if not scope.globale:
        raise arrivees.RefusDeRole(403, regles.PORTEE_GLOBALE_REQUISE)


def _sanitizer_logo(image: str) -> tuple[bytes, dict]:
    try:
        return pdf_template.sanitize_logo(image)
    except pdf_template.LogoError as exc:
        msg = str(exc)
        if msg == "Image trop volumineuse (300 Ko maximum)":
            raise arrivees.Refus(422, "Image trop volumineuse (300 Ko maximum)") from exc
        if msg == "Format attendu : PNG ou JPEG":
            raise arrivees.Refus(422, "Format attendu : PNG ou JPEG") from exc
        if msg == "Image illisible":
            raise arrivees.Refus(422, "Image illisible") from exc
        if msg == "Dimensions trop petites":
            raise arrivees.Refus(422, "Dimensions trop petites") from exc
        if msg == "Image trop volumineuse après traitement":
            raise arrivees.Refus(422, "Image trop volumineuse après traitement") from exc
        if msg == f"Dimensions trop grandes (maximum {pdf_template.MAX_W} x {pdf_template.MAX_H} pixels)":
            raise arrivees.Refus(
                422, f"Dimensions trop grandes (maximum {pdf_template.MAX_W} x {pdf_template.MAX_H} pixels)"
            ) from exc
        raise arrivees.Refus(422, "Image illisible") from exc  # fallback 422 sans exposer str(exc)


def _verifier_ecriture_charte(profil: str) -> None:
    if profil not in regles.PROFILS_ADMIN:
        raise arrivees.RefusDeRole(403, regles.ECRITURE_HUMAINE)


def _verrouiller_reglages(session: Session, cle_verrou: int, cles: tuple[str, ...]) -> None:
    """Verrou consultatif transactionnel + FOR UPDATE sur les cles Setting visees (evite les ecrasements concurrents)."""
    session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": cle_verrou})
    session.exec(select(Setting).where(Setting.key.in_(sorted(cles))).order_by(Setting.key)
                 .with_for_update().execution_options(populate_existing=True)).all()


def _set_setting(session: Session, key: str, value: str | None) -> None:
    row = session.get(Setting, key)
    if value is None:
        if row:
            session.delete(row)
        return
    if row:
        row.value = value
    else:
        row = Setting(key=key, value=value)
    session.add(row)


def _ctrl_clean(text_value: str) -> str:
    return "".join(c for c in text_value if c == "\n" or c >= " ").strip()


# --- Identite visuelle (branding & icone) ---

def lire_branding(session: Session) -> dict:
    """Empreinte courte de l'icone de l'application (ou null si aucune icone definie) et langue de l'instance."""
    png = icon_bytes(session)
    return {"icone": hashlib.sha256(png).hexdigest()[:16] if png else None, "langue": langue_instance(session)}


def lire_icone(session: Session) -> bytes:
    """Image PNG de l'icone de l'application (404 si absente)."""
    png = icon_bytes(session)
    if not png:
        raise arrivees.Refus(404, "Aucune icône")
    return png


def definir_icone(session: Session, scope: Scope, image: str, *,
                  profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Definit ou remplace l'icone de l'application (informatique en portee globale, sous 0c)."""
    _verifier_admin(profil, scope)
    _verrouiller_reglages(session, _VERROU_ICONE, (ICON_KEY,))
    courante = icon_bytes(session)
    sha_avant = hashlib.sha256(courante).hexdigest() if courante else None
    png, meta = _sanitizer_logo(image)
    if sha_avant == meta["sha256"]:
        return {"resultat": INCHANGE, "id": 0, **meta, "etat": empreinte_etat({"icone_sha256": sha_avant})}
    _set_setting(session, ICON_KEY, base64.b64encode(png).decode("ascii"))
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target="parametres/icone",
                            detail=f"icone : {meta['largeur']}x{meta['hauteur']} sha256={meta['sha256'][:12]}")
    return {"resultat": MODIFIE, "id": 0, **meta, "etat": empreinte_etat({"icone_sha256": sha_avant})}


def supprimer_icone(session: Session, scope: Scope, *,
                    profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Supprime l'icone de l'application (informatique en portee globale, sous 0c)."""
    _verifier_admin(profil, scope)
    _verrouiller_reglages(session, _VERROU_ICONE, (ICON_KEY,))
    courante = icon_bytes(session)
    sha_avant = hashlib.sha256(courante).hexdigest() if courante else None
    if not courante:
        return {"resultat": INCHANGE, "id": 0, "etat": empreinte_etat({"icone_sha256": None})}
    _set_setting(session, ICON_KEY, None)
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target="parametres/icone", detail="icone supprimee")
    return {"resultat": SUPPRIME, "id": 0, "sha256_precedent": sha_avant[:16],
            "etat": empreinte_etat({"icone_sha256": sha_avant})}


def definir_langue(session: Session, scope: Scope, langue: str, *,
                   profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Definit la langue de l'instance, fr ou en (informatique en portee globale, sous 0c). Idempotent."""
    _verifier_admin(profil, scope)
    if langue not in LANGUES:
        raise arrivees.Refus(422, "Langue inconnue : fr ou en")
    _verrouiller_reglages(session, _VERROU_LANGUE, (CLE_LANGUE,))
    avant = langue_instance(session)
    etat = empreinte_etat({"langue": avant})
    if avant == langue:
        return {"resultat": INCHANGE, "id": 0, "langue": avant, "etat": etat}
    ecrire_langue(session, langue)
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target="parametres/langue",
                            detail=f"langue de l'instance : {langue}")
    return {"resultat": MODIFIE, "id": 0, "langue": langue, "etat": etat}


# --- Modele PDF ---

def lire_modele_pdf(session: Session, scope: Scope, *, profil: str) -> dict:
    """Parametres actuels du modele PDF des accuses de remise (portee globale)."""
    _verifier_admin(profil, scope, lecture=True)
    return {**pdf_template.public_view(pdf_template.load_template(session)),
            "inclure_acces": acces_remise.include_access(session)}


def modifier_modele_pdf(session: Session, scope: Scope, item: dict, *,
                        profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Modifie les textes du modele PDF et l'option inclure_acces (informatique en portee globale, sous 0c)."""
    _verifier_admin(profil, scope)
    _verrouiller_reglages(session, _VERROU_MODELE_PDF, (*pdf_template.TEXT_KEYS.values(), acces_remise.KEY))
    current = pdf_template.load_template(session)
    inclure_avant = acces_remise.include_access(session)
    situation = {**{k: current[k] for k in pdf_template.TEXT_KEYS}, "inclure_acces": inclure_avant}
    new = {k: _ctrl_clean(str(item.get(k) or "")) for k in pdf_template.TEXT_KEYS}
    for k, lim in pdf_template.MAX_LEN.items():
        if len(new[k]) > lim:
            raise arrivees.Refus(422, f"Champ {k} trop long (maximum {lim} caractères)")
    fields = [k for k, v in new.items() if current[k] != v]
    inclure_voulu = item.get("inclure_acces")
    if inclure_voulu is not None and bool(inclure_voulu) != inclure_avant:
        fields.append("inclure_acces")
    if not fields:
        vue = {**pdf_template.public_view(current), "inclure_acces": inclure_avant}
        return {"resultat": INCHANGE, "id": 0, **vue, "etat": empreinte_etat(situation)}
    for name, key in pdf_template.TEXT_KEYS.items():
        _set_setting(session, key, new[name])
    if inclure_voulu is not None:
        acces_remise.set_include_access(session, bool(inclure_voulu))
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target="parametres/pdf", detail="champs : " + ", ".join(fields))
    apres = pdf_template.load_template(session)
    vue = {**pdf_template.public_view(apres), "inclure_acces": acces_remise.include_access(session)}
    return {"resultat": MODIFIE, "id": 0, **vue, "etat": empreinte_etat(situation)}


def lire_logo_pdf(session: Session, scope: Scope, *, profil: str) -> bytes:
    """Logo PNG du modele PDF (404 si absent)."""
    _verifier_admin(profil, scope, lecture=True)
    logo = pdf_template.load_template(session)["logo"]
    if not logo:
        raise arrivees.Refus(404, "Aucun logo")
    return logo


def definir_logo_pdf(session: Session, scope: Scope, image: str, *,
                     profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Definit ou remplace le logo du modele PDF (informatique en portee globale, sous 0c)."""
    _verifier_admin(profil, scope)
    _verrouiller_reglages(session, _VERROU_MODELE_PDF, (pdf_template.LOGO_KEY,))
    courant = pdf_template.load_template(session)["logo"]
    sha_avant = hashlib.sha256(courant).hexdigest() if courant else None
    png, meta = _sanitizer_logo(image)
    if sha_avant == meta["sha256"]:
        return {"resultat": INCHANGE, "id": 0, **meta, "etat": empreinte_etat({"logo_sha256": sha_avant})}
    _set_setting(session, pdf_template.LOGO_KEY, base64.b64encode(png).decode("ascii"))
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target="parametres/pdf",
                            detail=f"logo : {meta['largeur']}x{meta['hauteur']} sha256={meta['sha256'][:12]}")
    return {"resultat": MODIFIE, "id": 0, **meta, "etat": empreinte_etat({"logo_sha256": sha_avant})}


def supprimer_logo_pdf(session: Session, scope: Scope, *,
                       profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Supprime le logo du modele PDF (informatique en portee globale, sous 0c)."""
    _verifier_admin(profil, scope)
    _verrouiller_reglages(session, _VERROU_MODELE_PDF, (pdf_template.LOGO_KEY,))
    courant = pdf_template.load_template(session)["logo"]
    sha_avant = hashlib.sha256(courant).hexdigest() if courant else None
    if not courant:
        return {"resultat": INCHANGE, "id": 0, "etat": empreinte_etat({"logo_sha256": None})}
    _set_setting(session, pdf_template.LOGO_KEY, None)
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target="parametres/pdf", detail="logo supprime")
    return {"resultat": SUPPRIME, "id": 0, "sha256_precedent": sha_avant[:16],
            "etat": empreinte_etat({"logo_sha256": sha_avant})}


def apercu_modele_pdf(session: Session, scope: Scope, fmt: str, *, profil: str) -> tuple[bytes, str]:
    """Apercu factice (non signe, non scelle) du modele PDF courant (PNG ou PDF)."""
    _verifier_admin(profil, scope, lecture=True)
    template = pdf_template.load_template(session)
    pdf = build_receipt(
        user={"nom": "Exemple", "prenom": "Alice", "matricule": "E0000"},
        entite_nom="Entité d'exemple",
        assets=[{"type": "PC portable", "marque": "Marque", "modele": "Modèle", "numero_serie": "SN-EXEMPLE",
                 "identifiant_interne": "PC-0000"}],
        title="Aperçu - accusé de remise de matériel (document factice, non signé)",
        signataire="Alice Exemple",
        temoin="apercu",
        template=template,
    )
    if fmt == "pdf":
        return pdf, "application/pdf"
    return charte.render_page_png(pdf, 0), "image/png"


# --- Chartes informatiques ---

def _vue_charte(session: Session, p: Policy) -> dict:
    """Vue minimisee (RGPD) d'une charte : sans le nom du compte qui l'a deposee."""
    ent = session.get(Entite, p.entite_id) if p.entite_id else None
    return {
        "id": p.id, "titre": p.titre, "version": p.version, "statut": p.statut,
        "entite_id": p.entite_id, "entite_code": ent.code if ent else None,
        "portee": f"Entité : {ent.nom}" if ent else "Globale (toutes les entités)",
        "format_source": p.format_source, "source_nom": p.source_nom, "nb_pages": p.nb_pages,
        "sha256": p.sha256, "depose_le": p.depose_le, "date_version": p.date_version,
        "en_attente_depot": is_pending(p.fichier_ref),
    }


def _trouver_charte(session: Session, scope: Scope, policy_id: int, *, verrou: bool = False) -> Policy:
    q = select(Policy).where(Policy.id == policy_id)
    if verrou:
        q = q.with_for_update().execution_options(populate_existing=True)
    p = session.exec(q).first()
    if not p or not p.fichier_ref or not scope.allows_policy(p.entite_id):
        raise arrivees.Refus(404, CHARTE_INTROUVABLE)
    return p


def lister_chartes(session: Session, scope: Scope) -> list[dict]:
    """Liste des chartes accessibles dans le perimetre (actives d'abord, puis globales, puis recentes)."""
    rows = [p for p in session.exec(select(Policy).where(Policy.fichier_ref.is_not(None))).all()
            if scope.allows_policy(p.entite_id)]
    rows.sort(key=lambda p: (p.statut != "active", p.entite_id is not None, -(p.id or 0)))
    return [_vue_charte(session, p) for p in rows]


def lire_fichier_charte(session: Session, scope: Scope, policy_id: int) -> tuple[bytes, Policy]:
    """PDF normalise de la charte, avec controle d'integrite SHA-256."""
    p = _trouver_charte(session, scope, policy_id)
    try:
        data = read_document(p.fichier_ref)
    except StorageError as exc:
        raise arrivees.Refus(503, f"Charte inaccessible sur le stockage : {exc}") from exc
    if sha256_hex(data) != p.sha256:
        raise arrivees.Refus(500, "Intégrité de la charte compromise (empreinte différente)")
    return data, p


def lire_source_charte(session: Session, scope: Scope, policy_id: int, *, profil: str) -> tuple[bytes, str, str, Policy]:
    """Fichier d'origine de la charte (non nettoye) : reserve a un assistant informatique, avec controle SHA-256."""
    if profil not in regles.PROFILS_ADMIN:
        raise arrivees.RefusDeRole(403, SOURCE_CHARTE_RESERVEE)
    p = _trouver_charte(session, scope, policy_id)
    try:
        data = read_document(p.source_ref)
    except StorageError as exc:
        raise arrivees.Refus(503, f"Fichier inaccessible sur le stockage : {exc}") from exc
    if sha256_hex(data) != p.source_sha256:
        raise arrivees.Refus(500, "Intégrité du fichier compromise (empreinte différente)")
    media = MEDIA.get(p.format_source, "application/octet-stream")
    ext = EXT.get(p.format_source, "bin")
    return data, media, ext, p


def _decoder_charte(contenu_base64: str) -> bytes:
    if not contenu_base64 or len(contenu_base64) > CHARTE_MAX_B64:
        raise arrivees.Refus(422, f"Fichier trop volumineux (maximum {charte.MAX_BYTES // (1024 * 1024)} Mo)")
    try:
        raw = base64.b64decode(contenu_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise arrivees.Refus(422, "Fichier illisible (base64 invalide)") from exc
    if len(raw) > charte.MAX_BYTES:
        raise arrivees.Refus(422, f"Fichier trop volumineux (maximum {charte.MAX_BYTES // (1024 * 1024)} Mo)")
    return raw


def deposer_charte(session: Session, scope: Scope, item: dict, *,
                   profil: str, account: Account | None, acteur: str,
                   simulation: bool, ecrire_audit: bool = False,
                   etat_attendu: str | None = None) -> dict:
    """Depose une nouvelle charte (PDF, DOCX ou Markdown) : archive l'ancienne active de la meme portee.

    En simulation, normalise et valide completement sans ecrire sur le stockage ni en base.
    Si etat_attendu est fourni, la situation est comparee sous verrou AVANT toute ecriture sur le stockage.
    """
    _verifier_ecriture_charte(profil)
    titre = _ctrl_clean(str(item.get("titre") or ""))[:120] or "Charte informatique"
    nom_fichier = charte.nom_fichier_propre(str(item.get("nom_fichier") or ""))
    if not nom_fichier:
        raise arrivees.Refus(422, "Nom de fichier requis")
    entite_code = (item.get("entite_code") or "").strip() or None
    entite: Entite | None = None
    if entite_code is None:
        if not scope.globale:
            raise arrivees.RefusDeRole(403, regles.PORTEE_GLOBALE_REQUISE)
    else:
        entite = session.exec(select(Entite).where(func.lower(Entite.code) == entite_code.lower())).first()
        if entite is None or not scope.allows(entite.id):
            raise arrivees.Refus(404, ENTITE_INTROUVABLE)
    entite_id = entite.id if entite else None

    raw = _decoder_charte(str(item.get("contenu_base64") or ""))
    try:
        fmt, pdf, pages = charte.normalize(nom_fichier, raw, titre)
    except charte.CharteError as exc:
        raise arrivees.Refus(422, str(exc)) from exc

    actives = session.exec(charte._scope(select(Policy).where(Policy.statut == "active"), entite_id)
                           .with_for_update().execution_options(populate_existing=True)).all()
    version = charte.next_version(session, entite_id)
    pdf_sha = sha256_hex(pdf)
    src_sha = sha256_hex(raw)
    portee_txt = f"Entité : {entite.nom}" if entite else "Globale (toutes les entités)"
    situation = {"entite_id": entite_id, "actives": sorted(a.id for a in actives if a.id is not None),
                 "version": version}
    etat_reel = empreinte_etat(situation)
    if simulation:
        return {
            "resultat": CREE, "id": None, "titre": titre, "version": version, "statut": "active",
            "entite_id": entite_id, "entite_code": entite.code if entite else None, "portee": portee_txt,
            "format_source": fmt, "source_nom": nom_fichier, "nb_pages": pages, "sha256": pdf_sha,
            "source_sha256": src_sha, "depose_le": None, "date_version": jour_local(),
            "en_attente_depot": False, "etat": etat_reel,
        }
    if etat_attendu is not None and etat_reel != etat_attendu:
        raise arrivees.Refus(409, "situation_modifiee")

    now = datetime.utcnow()
    for old in actives:
        old.statut = "archivee"
        session.add(old)
    session.flush()
    p = Policy(
        version=version, titre=titre, entite_id=entite_id, format_source=fmt, statut="active",
        sha256=pdf_sha, source_sha256=src_sha, source_nom=nom_fichier, nb_pages=pages,
        depose_par=account.username if account is not None else acteur,
        depose_le=now, date_version=jour_local(now),
    )
    session.add(p)
    session.flush()
    refs: list[str] = []
    try:
        p.fichier_ref = store_document(f"chartes/{p.id}/charte.pdf", pdf)
        refs.append(p.fichier_ref)
        p.source_ref = store_document(f"chartes/{p.id}/origine.{EXT[fmt]}", raw)
        refs.append(p.source_ref)
        session.add(p)
        session.flush()
    except Exception as exc:  # noqa: BLE001
        for ref in refs:
            delete_document(ref)
        if isinstance(exc, StorageError):   # message redige par Kikan (filestore), sans detail interne
            raise arrivees.Refus(503, f"Dépôt de la charte impossible : {exc}") from exc
        raise   # autre erreur (SQL...) : _appliquer (409 sur conflit d'integrite) ou gestionnaires globaux (500 sans texte)
    session.info.setdefault("refs_stockees_confirmation", []).extend(refs)
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "charte_deposee", target=f"chartes/{p.id}",
                            detail=f"version={p.version} format={fmt} pages={pages} "
                                   f"portee={entite.code if entite else 'globale'}")
    vue = _vue_charte(session, p)
    return {"resultat": CREE, **vue, "source_sha256": src_sha, "etat": etat_reel}


def archiver_charte(session: Session, scope: Scope, policy_id: int, *,
                    profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Archive une charte active (informatique dans le perimetre, sous 0c)."""
    _verifier_ecriture_charte(profil)
    p = _trouver_charte(session, scope, policy_id, verrou=True)
    if p.entite_id is None and not scope.globale:
        raise arrivees.RefusDeRole(403, regles.PORTEE_GLOBALE_REQUISE)
    if p.entite_id is not None and not scope.allows(p.entite_id):
        raise arrivees.Refus(404, CHARTE_INTROUVABLE)
    if p.statut != "active":
        raise arrivees.Refus(409, "Cette charte est déjà archivée")
    situation = {"policy_id": p.id, "statut": p.statut, "version": p.version}
    p.statut = "archivee"
    session.add(p)
    session.flush()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "charte_archivee", target=f"chartes/{p.id}", detail=f"version={p.version}")
    vue = _vue_charte(session, p)
    return {"resultat": MODIFIE, **vue, "etat": empreinte_etat(situation)}
