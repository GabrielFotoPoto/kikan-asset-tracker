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

"""Controle anti-bombe de decompression pour les archives ZIP (XLSX, DOCX).

Verifie a la fois :
- le nombre maximal d'entrees ;
- la taille totale decompressee (en-tete puis lecture reelle par blocs, pour parer les en-tetes ZIP falsifies) ;
- le ratio de compression au-dela d'un plancher de 1 Mo decompresse (evite les faux positifs sur les petits XML).
"""
import io
import zipfile

from .db import entier_env

MAX_ENTRIES = 2000
DEFAUT_XLSX_MO = 40
DEFAUT_DOCX_MO = 50
DEFAUT_RATIO = 100
SEUIL_RATIO_OCTETS = 1 * 1024 * 1024
_TAILLE_BLOC = 64 * 1024


class ArchiveTropVolumineuseError(ValueError):
    """Archive refusee car elle depasse la taille decompressee, le nombre d'entrees ou le ratio autorise."""


def plafond_xlsx_decompresse() -> int:
    return entier_env("KIKAN_MAX_XLSX_DECOMPRESSE_MO", DEFAUT_XLSX_MO, 5, 200) * 1024 * 1024


def plafond_docx_decompresse() -> int:
    return entier_env("KIKAN_MAX_DOCX_DECOMPRESSE_MO", DEFAUT_DOCX_MO, 5, 200) * 1024 * 1024


def plafond_ratio_zip() -> int:
    return entier_env("KIKAN_MAX_ZIP_RATIO", DEFAUT_RATIO, 10, 5000)


def verifier_archive_zip(
    raw: bytes,
    *,
    max_decompresse: int,
    max_entries: int = MAX_ENTRIES,
    max_ratio: int | None = None,
) -> list[zipfile.ZipInfo]:
    """Valide une archive ZIP en memoire et renvoie ses ZipInfo.

    Leve zipfile.BadZipFile / ValueError / OSError si l'archive est corrompue,
    ou ArchiveTropVolumineuseError si un plafond (entrees, taille decompressee, ratio) est depasse.
    """
    ratio = plafond_ratio_zip() if max_ratio is None else max_ratio
    plafond_ratio_octets = max(len(raw), 1) * ratio

    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise ArchiveTropVolumineuseError("Trop d'entrees dans l'archive")
        total_declare = sum(max(0, i.file_size) for i in infos)
        if total_declare > max_decompresse or (total_declare > SEUIL_RATIO_OCTETS and total_declare > plafond_ratio_octets):
            raise ArchiveTropVolumineuseError("Taille decompressee declaree excessive")

        total_reel = 0
        for info in infos:
            if info.is_dir():
                continue
            with zf.open(info, "r") as stream:
                while True:
                    bloc = stream.read(_TAILLE_BLOC)
                    if not bloc:
                        break
                    total_reel += len(bloc)
                    if total_reel > max_decompresse or (total_reel > SEUIL_RATIO_OCTETS and total_reel > plafond_ratio_octets):
                        raise ArchiveTropVolumineuseError("Taille decompressee reelle excessive")
        return infos
