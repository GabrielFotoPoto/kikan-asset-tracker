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

"""Horodatages de l'API /v1 (issue #484) : suffixe Z en sortie, stockage, entrees, empreintes, exports et PDF inchanges.

Le parcours des modeles de sortie couvre toutes les routes /v1 (champs imbriques compris), pas un champ isole."""
import io
from datetime import datetime, timedelta, timezone
from typing import Annotated, get_args

import pytest
from pydantic import BaseModel, NaiveDatetime, TypeAdapter
from pypdf import PdfReader

from app import audit_chaine, confirmation_regles as regles, tickets, xlsx_io
from app.models import Confirmation
from app.pdfgen import build_receipt
from app.routers import api_v1

NAIF = datetime(2026, 12, 8, 21, 8, 0, 123456)


def _contient_datetime(annotation) -> bool:
    return annotation is datetime or any(_contient_datetime(arg) for arg in get_args(annotation))


def _modeles_de_sortie(annotation, vus: set) -> set:
    """Modeles de sortie atteignables depuis une annotation : listes, unions, dictionnaires et champs imbriques."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation not in vus:
            vus.add(annotation)
            for champ in annotation.model_fields.values():
                _modeles_de_sortie(champ.annotation, vus)
        return vus
    for arg in get_args(annotation):
        _modeles_de_sortie(arg, vus)
    return vus


def _annotation_complete(champ):
    """Pydantic sort les metadonnees Annotated (dont le serialiseur) du champ : les remettre pour tester la sortie reelle."""
    return Annotated[(champ.annotation, *champ.metadata)] if champ.metadata else champ.annotation


def _champs_horodatage() -> list[tuple[str, str, object]]:
    vus: set = set()
    for route in api_v1.router.routes:
        _modeles_de_sortie(getattr(route, "response_model", None), vus)
    return sorted((modele.__name__, nom, _annotation_complete(champ))
                  for modele in vus for nom, champ in modele.model_fields.items()
                  if _contient_datetime(champ.annotation))


CHAMPS = _champs_horodatage()


def test_le_parcours_couvre_bien_les_horodatages():
    """Garde-fou du parcours : sans lui, la liste vide ferait passer le test parametre sans rien verifier."""
    trouves = {(modele, nom) for modele, nom, _ in CHAMPS}
    assert len(CHAMPS) > 20
    for attendu in (("ConfirmationProposeeOut", "expire_le"), ("ConfirmationStatutOut", "expire_le"),
                    ("TicketOut", "maj_le"), ("RemiseOut", "date_signature"), ("EntreeJournalOut", "ts")):
        assert attendu in trouves


@pytest.mark.parametrize("modele, nom, annotation", CHAMPS, ids=[f"{m}.{n}" for m, n, _ in CHAMPS])
def test_tout_horodatage_de_sortie_se_termine_par_z(modele, nom, annotation):
    sortie = TypeAdapter(annotation).dump_python(NAIF, mode="json")
    assert sortie.endswith("Z"), f"{modele}.{nom} sort sans suffixe Z : {sortie}"
    assert "+00:00" not in sortie, f"{modele}.{nom} sort en +00:00 (frontend/src/support.js:84 n'accepte que Z)"


def _champ(modele, nom):
    return _annotation_complete(modele.model_fields[nom])


def test_un_champ_facultatif_vide_reste_null():
    """Un horodatage facultatif non renseigne sort `null` : le serialiseur ne doit jamais le transformer en texte."""
    assert TypeAdapter(_champ(api_v1.RemiseOut, "date_signature")).dump_python(None, mode="json") is None


def test_un_horodatage_qui_porte_deja_un_fuseau_sort_en_z_avec_l_heure_convertie():
    """Une valeur deja decalee (+01:00) sort en Z a l'heure UTC correspondante, jamais 22:08 avec un suffixe Z."""
    decale = datetime(2026, 12, 8, 22, 8, tzinfo=timezone(timedelta(hours=1)))
    assert TypeAdapter(_champ(api_v1.TicketOut, "maj_le")).dump_python(decale, mode="json") == "2026-12-08T21:08:00Z"


def _proposition(expire_le: datetime) -> api_v1.ConfirmationProposeeOut:
    return api_v1.ConfirmationProposeeOut(id="a" * 32, statut="en_attente", operation="user_creation", empreinte="0" * 64,
                                          expire_le=expire_le, recapitulatif=[])


def _relecture(expire_le: datetime) -> api_v1.ConfirmationStatutOut:
    return api_v1.ConfirmationStatutOut(id="a" * 32, operation="user_creation", statut="en_attente", motif=None,
                                        expire_le=expire_le, resultat=None, reference=None)


def test_expire_le_a_la_proposition_et_a_la_relecture():
    assert '"expire_le":"2026-12-08T21:08:00.123456Z"' in _proposition(NAIF).model_dump_json()
    assert '"expire_le":"2026-12-08T21:08:00.123456Z"' in _relecture(NAIF).model_dump_json()


def test_la_serialisation_ne_modifie_pas_la_valeur_source():
    expire_le = datetime(2026, 12, 8, 21, 8)
    _proposition(expire_le).model_dump_json()
    assert expire_le == datetime(2026, 12, 8, 21, 8) and expire_le.tzinfo is None


def test_une_valeur_relue_puis_renvoyee_en_entree_est_acceptee():
    """Une valeur lue (suffixe Z) renvoyee telle quelle ne doit pas etre refusee, et reste comprise en UTC."""
    relu = api_v1.TicketSecuriteDossierIn(date_decouverte_violation="2026-12-08T21:08:00Z").date_decouverte_violation
    assert tickets._to_utc_naive(relu) == datetime(2026, 12, 8, 21, 8)
    filtre = TypeAdapter(datetime).validate_python("2026-12-08T21:08:00Z")   # parametre modifie_depuis de GET /v1/tickets
    assert tickets._to_utc_naive(filtre) == datetime(2026, 12, 8, 21, 8)


def test_stockage_empreintes_exports_et_pdf_inchanges():
    """Aucune migration : les colonnes restent en UTC sans fuseau, la chaine d'audit, l'empreinte d'une confirmation,
    l'export et le PDF reprennent les memes valeurs qu'avant."""
    assert Confirmation.model_fields["expire_le"].annotation is NaiveDatetime
    assert audit_chaine._horodatage_canonique(NAIF) == "2026-12-08T21:08:00.123456"
    assert regles.empreinte("user_creation", "DEMO-1", {"quand": NAIF.isoformat()}, "1.36.0") == (
        "eafe48147b122070d58409beae1bac5540f8774dafc869e61e9edddced4bc5df")
    assert xlsx_io._text(NAIF) == "2026-12-08 21:08:00.123456"
    pdf = build_receipt(user={"nom": "DEMO-NOM", "prenom": "DEMO-PRENOM", "matricule": "DEMO-001"},
                        entite_nom="DEMO-ENTITE", assets=[], acces=[], signataire="DEMO-PRENOM DEMO-NOM", signed_at=NAIF)
    texte = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert "2026-12-08" in texte and "21:08Z" not in texte
