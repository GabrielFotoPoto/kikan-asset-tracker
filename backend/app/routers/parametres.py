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

"""Parametrage (informatique) : types d'actifs, services, fusion marques/modeles, modele de PDF, etat du scellement."""
import base64
import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlparse

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import and_, func, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .. import (
    accueil_service, acces_remise, charte, durees_connexion, durees_jetons_assistant, horloge, horodatage, ordre_verrous,
    parametrage_service, pdf_template, signature_image, signing,
)
from ..audit import audit, audit_scelle, ecrire_dans_session
from ..auth import get_current_account, require_roles
from ..catalogs import MAX_NAME, homonyme
from ..db import get_session
from ..filestore import active_name
from ..langue import LangueIn, ecrire_langue
from .branding import ICON_KEY
from ..models import Account, Asset, AssetType, Besoin, BesoinCategorie, CoutRemplacement, Service, Setting, User, utcnow
from ..pdfgen import build_receipt
from ..rules import audit_change, changed_fields, count, refuse_delete
from .import_data import MAX_IMPORT_BYTES, MAX_IMPORT_ROWS

router = APIRouter(
    prefix="/parametres", tags=["parametres"],
    dependencies=[Depends(require_roles("informatique"))],
)


class ItemIn(BaseModel):
    nom: str = Field(max_length=MAX_NAME)
    actif: bool = True


class AccueilIn(BaseModel):
    jours_sortis_recents: StrictInt


def _clean_name(value: str) -> str:
    name = re.sub(r"\s+", " ", (value or "")).strip()
    if not name:
        raise HTTPException(400, "Le nom est obligatoire")
    return name


# --- Types d'actifs et services : meme mecanique ---

def _usage(session: Session, kind: str, nom: str) -> int:
    if kind == "types":
        return count(session, Asset, func.lower(Asset.type) == nom.lower())
    if kind == "categories-besoin":
        return count(session, Besoin, func.lower(Besoin.type) == nom.lower())
    return count(session, User, func.lower(User.service) == nom.lower())


def _register(kind: str, model, usage_label: str) -> None:
    @router.get(f"/{kind}", name=f"liste_{kind}")
    def list_items(session: Session = Depends(get_session)):
        rows = session.exec(select(model)).all()
        rows.sort(key=lambda r: r.nom.lower())
        return [{"id": r.id, "nom": r.nom, "actif": r.actif, "utilise": _usage(session, kind, r.nom),
                 **({"gammes": list(r.gammes or [])} if kind == "categories-besoin" else {})} for r in rows]

    @router.post(f"/{kind}", status_code=201, name=f"creer_{kind}")
    def create_item(data: ItemIn, session: Session = Depends(get_session),
                    account: Account = Depends(get_current_account)):
        nom = _clean_name(data.nom)
        existant = homonyme(session, model, nom)
        if existant:
            raise HTTPException(409, f"Déjà présent : {existant.nom}")
        obj = model(nom=nom, actif=data.actif)
        session.add(obj)
        session.commit()
        session.refresh(obj)
        audit(account.username, "parametrage", target=f"{kind}/{obj.id}", detail=f"ajout : {nom}")
        return {"id": obj.id, "nom": obj.nom, "actif": obj.actif, "utilise": 0}

    @router.put(f"/{kind}/{{item_id}}", name=f"modifier_{kind}")
    def update_item(item_id: int, data: ItemIn, session: Session = Depends(get_session),
                    account: Account = Depends(get_current_account)):
        obj = session.get(model, item_id, with_for_update=True)
        if not obj:
            raise HTTPException(404, "Élément introuvable")
        nom = _clean_name(data.nom)
        other = homonyme(session, model, nom, obj)
        if other:
            raise HTTPException(409, f"Déjà présent : {other.nom}")
        old = obj.nom
        if kind == "services" and nom != old and (n := ordre_verrous.verrouiller_service(session, old)):
            raise HTTPException(409, f"Le nombre de salariés du service a changé ({n}) : confirmez de nouveau")
        fields = changed_fields(obj, {"nom": nom, "actif": data.actif})
        obj.nom, obj.actif = nom, data.actif
        session.add(obj)
        renamed = 0
        if nom != old:
            # Le renommage suit : toutes les fiches qui portaient l'ancien nom prennent le nouveau.
            if kind == "types":
                ordre_verrous.verrouiller_materiels_vises(session, func.lower(Asset.type) == old.lower())
                res = session.exec(update(Asset).where(func.lower(Asset.type) == old.lower()).values(type=nom))
                session.exec(update(CoutRemplacement).where(func.lower(CoutRemplacement.type) == old.lower()).values(type=nom))
            elif kind == "categories-besoin":
                res = session.exec(update(Besoin).where(func.lower(Besoin.type) == old.lower()).values(type=nom))
            else:
                res = session.exec(update(User).where(func.lower(User.service) == old.lower()).values(service=nom))
            renamed = res.rowcount or 0
        session.commit()
        audit_change(account.username, kind, obj.id, fields)
        return {"id": obj.id, "nom": obj.nom, "actif": obj.actif, "utilise": _usage(session, kind, obj.nom), "mis_a_jour": renamed}

    @router.delete(f"/{kind}/{{item_id}}", status_code=204, name=f"supprimer_{kind}")
    def delete_item(item_id: int, session: Session = Depends(get_session),
                    account: Account = Depends(get_current_account)):
        obj = session.get(model, item_id)
        if not obj:
            raise HTTPException(404, "Élément introuvable")
        refuse_delete(
            "cet élément", {usage_label: _usage(session, kind, obj.nom)},
            "Désactivez-le plutôt que de le supprimer, ou fusionnez-le avec un autre.",
        )
        nom = obj.nom
        if kind == "types":
            for cout in session.exec(select(CoutRemplacement).where(func.lower(CoutRemplacement.type) == nom.lower())).all():
                session.delete(cout)
        session.delete(obj)
        session.commit()
        audit(account.username, "parametrage", target=f"{kind}/{item_id}", detail=f"suppression : {nom}")


_register("types", AssetType, "actif(s)")
_register("services", Service, "salarié(s)")
_register("categories-besoin", BesoinCategorie, "besoin(s)")


class GammesIn(BaseModel):
    gammes: list[str] = Field(default_factory=list, max_length=10)


@router.put("/categories-besoin/{item_id}/gammes")
def set_gammes(item_id: int, data: GammesIn, session: Session = Depends(get_session),
               account: Account = Depends(get_current_account)):
    """Gammes proposees aux RH pour une categorie de besoin (ex. Normal, Pro, XL) ; liste vide = aucune gamme."""
    cat = session.get(BesoinCategorie, item_id)
    if not cat:
        raise HTTPException(404, "Catégorie introuvable")
    propres, vus = [], set()
    for g in data.gammes:
        g = re.sub(r"[\x00-\x1f\x7f\s]+", " ", g or "").strip()
        if not g:
            continue
        if len(g) > 40:
            raise HTTPException(400, "Une gamme ne peut pas dépasser 40 caractères")
        if g.lower() not in vus:
            vus.add(g.lower())
            propres.append(g)
    cat.gammes = propres
    session.add(cat)
    session.commit()
    audit(account.username, "parametrage", target=f"categories-besoin/{cat.id}", detail=f"gammes : {len(propres)}")
    return {"id": cat.id, "nom": cat.nom, "gammes": propres}


# --- Couts de remplacement estimes (previsions de renouvellement, C3) ---

class CoutIn(BaseModel):
    type: str = Field(max_length=MAX_NAME)
    marque: str | None = Field(default=None, max_length=MAX_NAME)
    modele: str | None = Field(default=None, max_length=MAX_NAME)
    montant: Decimal = Field(ge=0, le=Decimal("1000000"), max_digits=9, decimal_places=2)


def _cout_sortie(session: Session, c: CoutRemplacement) -> dict:
    conditions = [func.lower(Asset.type) == c.type.lower()]
    if c.modele:
        conditions += [func.lower(Asset.marque) == (c.marque or "").lower(), func.lower(Asset.modele) == c.modele.lower()]
    return {"id": c.id, "type": c.type, "marque": c.marque, "modele": c.modele,
            "montant": float(Decimal(c.montant_centimes) / 100), "utilise": count(session, Asset, *conditions)}


@router.get("/couts")
def list_couts(session: Session = Depends(get_session)):
    rows = session.exec(select(CoutRemplacement)).all()
    rows.sort(key=lambda c: (c.type.lower(), (c.marque or "").lower(), (c.modele or "").lower()))
    return [_cout_sortie(session, c) for c in rows]


@router.put("/couts")
def set_cout(data: CoutIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Cree ou remplace le cout d'un type (ou d'un modele precis de ce type)."""
    type_ = session.exec(select(AssetType).where(func.lower(AssetType.nom) == _clean_name(data.type).lower())).first()
    if not type_:
        raise HTTPException(400, "Type inconnu : ajoutez-le d'abord dans l'onglet Types")
    marque = re.sub(r"\s+", " ", data.marque or "").strip() or None
    modele = re.sub(r"\s+", " ", data.modele or "").strip() or None
    if bool(marque) != bool(modele):
        raise HTTPException(400, "Une exception vise un modèle précis : indiquez la marque et le modèle (ou ni l'un ni l'autre)")
    cle = (func.lower(CoutRemplacement.type) == type_.nom.lower(),
           func.lower(func.coalesce(CoutRemplacement.marque, "")) == (marque or "").lower(),
           func.lower(func.coalesce(CoutRemplacement.modele, "")) == (modele or "").lower())
    cout = session.exec(select(CoutRemplacement).where(*cle)).first()
    centimes = int((data.montant * 100).to_integral_value())
    if cout:
        cout.montant_centimes, cout.maj_le, cout.maj_par = centimes, utcnow(), account.username
        action = "modification"
    else:
        cout = CoutRemplacement(type=type_.nom, marque=marque, modele=modele, montant_centimes=centimes, maj_par=account.username)
        action = "ajout"
    session.add(cout)
    session.commit()
    session.refresh(cout)
    audit(account.username, "parametrage", target=f"couts/{cout.id}", detail=f"{action} : cout de remplacement ({type_.nom})")
    return _cout_sortie(session, cout)


@router.delete("/couts/{cout_id}", status_code=204)
def delete_cout(cout_id: int, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    cout = session.get(CoutRemplacement, cout_id)
    if not cout:
        raise HTTPException(404, "Coût introuvable")
    session.delete(cout)
    session.commit()
    audit(account.username, "parametrage", target=f"couts/{cout_id}", detail="suppression : cout de remplacement")


# --- Fusion des marques et des modeles ---

class MergeIn(BaseModel):
    sources: list[str] = Field(min_length=1, max_length=200)
    cible: str = Field(max_length=MAX_NAME)
    marque: str | None = None  # modeles : marque concernee
    apercu: bool = False


def _grouped(session: Session, column, *conditions) -> list[dict]:
    stmt = select(column, func.count()).where(column.is_not(None), *conditions).group_by(column)
    rows = session.exec(stmt).all()
    return sorted(({"nom": nom, "count": n} for nom, n in rows if nom and nom.strip()), key=lambda r: r["nom"].lower())


@router.get("/marques")
def list_marques(session: Session = Depends(get_session)):
    return _grouped(session, Asset.marque)


@router.get("/modeles")
def list_modeles(marque: str = Query(min_length=1), session: Session = Depends(get_session)):
    return _grouped(session, Asset.modele, Asset.marque == marque)


def _merge(session: Session, account: Account, data: MergeIn, column, extra, label: str):
    cible = _clean_name(data.cible)
    sources = sorted({s for s in data.sources if s and s.strip()})
    if not sources:
        raise HTTPException(400, "Aucune valeur à fusionner")
    where = (column.in_(sources), *extra)
    n = count(session, Asset, *where)
    if data.apercu:
        return {"apercu": True, "materiels": n, "cible": cible}
    ids = ordre_verrous.verrouiller_materiels_vises(session, and_(*where))
    session.exec(update(Asset).where(Asset.id.in_(ids)).values({column.key: cible, "maj_le": datetime.utcnow()}))
    session.commit()
    n = len(ids)   # ce qui a ete ecrit, pas le compte d'avant le verrou
    audit(account.username, "fusion_" + label, target=cible,
          detail=f"{len(sources)} valeur(s) vers {cible} ; {n} materiel(s)")
    return {"apercu": False, "materiels": n, "cible": cible}


@router.post("/marques/fusion")
def merge_marques(data: MergeIn, session: Session = Depends(get_session),
                  account: Account = Depends(get_current_account)):
    return _merge(session, account, data, Asset.marque, (), "marques")


@router.post("/modeles/fusion")
def merge_modeles(data: MergeIn, session: Session = Depends(get_session),
                  account: Account = Depends(get_current_account)):
    if not data.marque:
        raise HTTPException(400, "La marque est obligatoire")
    return _merge(session, account, data, Asset.modele, (Asset.marque == data.marque,), "modeles")


# --- Modele de PDF ---

class PdfIn(BaseModel):
    organisation: str = Field(default="", max_length=pdf_template.MAX_LEN["organisation"])
    mentions: str = Field(default="", max_length=pdf_template.MAX_LEN["mentions"])
    pied: str = Field(default="", max_length=pdf_template.MAX_LEN["pied"])
    inclure_acces: bool | None = None  # None = inchange


class LogoIn(BaseModel):
    image: str = Field(max_length=pdf_template.MAX_B64_CHARS)


def _set_setting(session: Session, key: str, value: str | None) -> None:
    row = session.get(Setting, key)
    if row:
        row.value = value
    else:
        row = Setting(key=key, value=value)
    session.add(row)


def _ctrl_clean(text: str) -> str:
    """Retire les caracteres de controle (hors retour a la ligne) ; les textes sont de toute facon echappes."""
    return "".join(c for c in text if c == "\n" or c >= " ").strip()


@router.get("/pdf")
def get_pdf_template(session: Session = Depends(get_session)):
    return {**pdf_template.public_view(pdf_template.load_template(session)),
            "inclure_acces": acces_remise.include_access(session)}


@router.put("/pdf")
def set_pdf_template(data: PdfIn, session: Session = Depends(get_session),
                     account: Account = Depends(get_current_account)):
    current = pdf_template.load_template(session)
    new = {k: _ctrl_clean(getattr(data, k)) for k in pdf_template.TEXT_KEYS}
    fields = [k for k, v in new.items() if current[k] != v]
    for name, key in pdf_template.TEXT_KEYS.items():
        _set_setting(session, key, new[name])
    if data.inclure_acces is not None:
        if data.inclure_acces != acces_remise.include_access(session):
            fields.append("inclure_acces")
        acces_remise.set_include_access(session, data.inclure_acces)
    session.commit()
    audit_change(account.username, "parametres/pdf", 0, fields)
    return {**pdf_template.public_view(pdf_template.load_template(session)),
            "inclure_acces": acces_remise.include_access(session)}


def _sanitizer_logo(image: str) -> tuple[bytes, dict]:
    try:
        return pdf_template.sanitize_logo(image)
    except pdf_template.LogoError as exc:
        msg = str(exc)
        if msg == "Image trop volumineuse (300 Ko maximum)":
            raise HTTPException(400, "Image trop volumineuse (300 Ko maximum)") from exc
        if msg == "Format attendu : PNG ou JPEG":
            raise HTTPException(400, "Format attendu : PNG ou JPEG") from exc
        if msg == "Image illisible":
            raise HTTPException(400, "Image illisible") from exc
        if msg == "Dimensions trop petites":
            raise HTTPException(400, "Dimensions trop petites") from exc
        if msg == "Image trop volumineuse après traitement":
            raise HTTPException(400, "Image trop volumineuse après traitement") from exc
        if msg == f"Dimensions trop grandes (maximum {pdf_template.MAX_W} x {pdf_template.MAX_H} pixels)":
            raise HTTPException(
                400, f"Dimensions trop grandes (maximum {pdf_template.MAX_W} x {pdf_template.MAX_H} pixels)"
            ) from exc
        raise HTTPException(400, "Image illisible") from exc  # fallback 400 sans exposer str(exc)


@router.post("/pdf/logo")
def upload_logo(data: LogoIn, session: Session = Depends(get_session),
                account: Account = Depends(get_current_account)):
    png, meta = _sanitizer_logo(data.image)
    _set_setting(session, pdf_template.LOGO_KEY, base64.b64encode(png).decode())
    session.commit()
    audit(account.username, "parametrage", target="parametres/pdf",
          detail=f"logo : {meta['largeur']}x{meta['hauteur']} sha256={meta['sha256'][:12]}")
    return meta


@router.put("/icone")
def set_icone(data: LogoIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Icone de l'application (affichee sans connexion sur la page de connexion) : meme verification que le logo des PDF."""
    png, meta = _sanitizer_logo(data.image)
    _set_setting(session, ICON_KEY, base64.b64encode(png).decode())
    session.commit()
    audit(account.username, "parametrage", target="parametres/icone",
          detail=f"icone : {meta['largeur']}x{meta['hauteur']} sha256={meta['sha256'][:12]}")
    return meta


@router.delete("/icone", status_code=204)
def delete_icone(session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    _set_setting(session, ICON_KEY, None)
    session.commit()
    audit(account.username, "parametrage", target="parametres/icone", detail="icone supprimee")


@router.get("/durees-jetons-assistant")
def get_durees_jetons_assistant(session: Session = Depends(get_session)):
    """Durees reglables des jetons d'API et de l'assistant (A1-A6)."""
    return durees_jetons_assistant.lire(session)


@router.put("/durees-jetons-assistant")
def put_durees_jetons_assistant(
    data: durees_jetons_assistant.DureesJetonsAssistantIn,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
):
    """Met a jour les durees fournies (mise a jour partielle), avec verrou, controle A6 <= A5 et trace d'audit scellee."""
    _avant, apres, detail = durees_jetons_assistant.appliquer(session, data)
    try:
        if detail:
            audit_scelle(
                session,
                account.username,
                "durees_jetons_assistant_reglages",
                target="parametres/durees-jetons-assistant",
                detail=detail,
            )
        session.commit()
    except IntegrityError as exc:  # premiere ecriture d'une cle encore absente par deux comptes en meme temps
        session.rollback()
        raise HTTPException(409, durees_jetons_assistant.CONFLIT_MODIFICATION_MSG) from exc
    except HTTPException:
        session.rollback()
        raise
    return apres


@router.put("/langue")
def set_langue(data: LangueIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Langue de toute l'instance (fr ou en), lue sans session par GET /branding. Valeur hors liste blanche : 422."""
    ecrire_langue(session, data.langue)
    ecrire_dans_session(session, account.username, "parametrage", target="parametres/langue",
                        detail=f"langue de l'instance : {data.langue}")
    session.commit()
    return {"langue": data.langue}


@router.get("/pdf/logo")
def get_logo(session: Session = Depends(get_session)):
    logo = pdf_template.load_template(session)["logo"]
    if not logo:
        raise HTTPException(404, "Aucun logo")
    return Response(logo, media_type="image/png")


@router.delete("/pdf/logo", status_code=204)
def delete_logo(session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    _set_setting(session, pdf_template.LOGO_KEY, None)
    session.commit()
    audit(account.username, "parametrage", target="parametres/pdf", detail="logo supprime")


@router.get("/pdf/apercu")
def preview(format: str = Query("png", pattern="^(png|pdf)$"), session: Session = Depends(get_session)):
    """Accuse factice (non signe, non scelle) avec le modele courant."""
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
    if format == "pdf":
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": 'inline; filename="apercu.pdf"'})
    return Response(charte.render_page_png(pdf, 0), media_type="image/png")


@router.get("/durees-connexion")
def get_durees_connexion(session: Session = Depends(get_session)):
    """Durees reglables liees a la connexion (reinitialisation, activation portail, premiere liaison, alerte secret SSO)."""
    return durees_connexion.lire(session)


@router.put("/durees-connexion")
def put_durees_connexion(
    data: durees_connexion.DureesConnexionIn,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
):
    """Met a jour les durees de connexion fournies (mise a jour partielle), avec trace d'audit scellee avant/apres."""
    _avant, apres, detail = durees_connexion.appliquer(session, data)
    try:
        if detail:
            audit_scelle(
                session,
                account.username,
                "durees_connexion_reglages",
                target="parametres/durees-connexion",
                detail=detail,
            )
        session.commit()
    except IntegrityError as exc:  # premiere ecriture d'une cle encore absente par deux comptes en meme temps
        session.rollback()
        raise HTTPException(409, "Les durées de connexion ont été modifiées entre-temps : réessayez.") from exc
    return apres


# --- Etat du scellement et des limites (lecture), essai de l'autorite de temps (a la demande) ---

@router.get("/etat")
def state():
    """Ecran Parametrage : cree le certificat auto-signe s'il manque, a partir de la cle chiffree configuree."""
    try:
        signing.ensure_self_signed_cert()
    except signing.ErreurCleScellement:
        # Ecran de diagnostic : un secret ou un certificat absent est affiche par etat_scellement.
        pass
    return etat_scellement()


# --- Tableau de bord : duree des sortis recents (reglage global, trace dans le journal) ---

@router.get("/accueil")
def get_accueil_reglage(session: Session = Depends(get_session)):
    return parametrage_service.reglage_accueil(session)


@router.put("/accueil")
def set_accueil_reglage(data: AccueilIn, session: Session = Depends(get_session),
                        account: Account = Depends(get_current_account)):
    resultat = parametrage_service.enregistrer_jours_sortis_recents(
        session, data.jours_sortis_recents,
        profil=getattr(account.role, "value", account.role),
    )
    if resultat["diffs"]:
        audit_scelle(session, account.username, "parametrage", target="parametres/accueil",
                     detail=resultat["diffs"])
        session.commit()
    return parametrage_service.reglage_accueil(session)


@router.post("/horodatage/essai")
def essayer_horodatage(admin: Account = Depends(require_roles("informatique"))):
    """Essai a la demande de l'informatique : horodate une empreinte aleatoire (aucun document) chez l'autorite configuree."""
    if not (signing.TSA_URL or "").strip():
        raise HTTPException(409, "Aucune autorité de temps n'est configurée (KIKAN_TSA_URL)")
    try:
        etat = horodatage.essayer(signing.TSA_URL)
    except horodatage.EssaiTropRapproche:
        raise HTTPException(
            429,
            f"Un essai a eu lieu depuis moins de {int(horodatage.ESSAI_INTERVALLE_SEC)} s (ou est en cours) : patientez",
        ) from None
    audit(admin.username, "horodatage_essai", status=200 if etat["statut"] == "ok" else 502,
          detail=None if etat["statut"] == "ok" else "echec")
    return etat


def _certificat(cert: x509.Certificate) -> dict:
    return {
        "sujet": cert.subject.rfc4514_string(),
        "emetteur": cert.issuer.rfc4514_string(),
        "auto_signe": cert.subject == cert.issuer,
        "valide_du": cert.not_valid_before_utc.date().isoformat(),
        "valide_au": cert.not_valid_after_utc.date().isoformat(),
        "jours_restants": (cert.not_valid_after_utc.replace(tzinfo=None) - datetime.utcnow()).days,
        "empreinte_sha256": cert.fingerprint(hashes.SHA256()).hex(),
    }


def etat_scellement() -> dict:
    """Etat du scellement et des limites, en lecture pure (ecran et /v1) : un certificat absent est rapporte None, jamais cree."""
    try:
        with open(signing.CERT_PATH, "rb") as f:
            certificat = _certificat(x509.load_pem_x509_certificate(f.read()))
    except FileNotFoundError:
        certificat = None
    chaine = signing.etat_chaine()
    tsa = None
    if signing.TSA_URL:
        tsa = urlparse(signing.TSA_URL).hostname or "configuree"
    return {
        "certificat": certificat,
        # Secret de scellement : etat, concordance avec le certificat, ancienne cle en clair oubliee dans /certs.
        "secret": signing.etat_secret(),
        # Chaine embarquee dans les PDF : absente, valide ou invalide (ignoree, motif dans "message").
        "chaine": {
            "etat": chaine.etat,
            "certificats": chaine.certificats,
            "emetteurs": list(chaine.emetteurs),
            "message": chaine.message,
        },
        "autorite_de_temps": tsa,
        "horodatage": horodatage.etat(signing.TSA_URL),
        "horloge": horloge.etat(),
        "signature_manuscrite_obligatoire": signature_image.HANDWRITTEN_REQUIRED,
        "stockage": active_name(),
        "limites": {
            "import_mo": MAX_IMPORT_BYTES // 1024 // 1024,
            "import_lignes": MAX_IMPORT_ROWS,
            "charte_mo": charte.MAX_BYTES // 1024 // 1024,
            "charte_pages": charte.MAX_PAGES,
        },
    }
