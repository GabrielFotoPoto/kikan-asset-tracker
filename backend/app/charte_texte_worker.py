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
"""Extraction du texte d'un PDF dans un processus separe (lancee par app/charte.py, jamais importee).

PDFium traite ici un PDF depose : l'extraction tourne dans un sous-processus a delai dur (tue par l'appelant), aux
limites de processeur et de memoire fixees avant l'ouverture du document, sans variable d'environnement secrete. Elle ne
lit que le PDF recu sur l'entree standard et n'ecrit que du JSON ASCII borne sur la sortie standard ; aucun detail
d'erreur n'est ecrit (code de sortie 2).

Arguments : mode, pages_max, car_page_max, car_total_max, cpu_s, memoire_octets.
Mode `texte` : {"nb_pages": N, "textes": [texte de la page 1, ...]} ; au plus pages_max pages, texte de la zone visible
de la page (cadre de recadrage), coupe aux bornes.
Mode `controle` (controle de rendu au depot) : {"nb_pages": N} apres avoir dessine la premiere page.
"""
import json
import sys


def _limiter(cpu_s: int, memoire_octets: int) -> None:
    try:
        import resource
    except ImportError:  # Windows : pas de limites de processus, le delai dur de l'appelant reste applicable
        return
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
    resource.setrlimit(resource.RLIMIT_AS, (memoire_octets, memoire_octets))


def main() -> int:
    mode = sys.argv[1]
    pages_max, car_page_max, car_total_max, cpu_s, memoire_octets = (int(a) for a in sys.argv[2:7])
    _limiter(cpu_s, memoire_octets)
    pdf = sys.stdin.buffer.read()
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf)
    try:
        if mode == "controle":
            page = doc[0]
            page.render(scale=0.2).to_pil().close()
            page.close()
            sys.stdout.buffer.write(json.dumps({"nb_pages": len(doc)}).encode("ascii"))
            return 0
        textes, reste = [], car_total_max
        for index in range(min(len(doc), pages_max)):
            page = doc[index]
            textpage = page.get_textpage()
            gauche, bas, droite, haut = page.get_cropbox()
            texte = textpage.get_text_bounded(gauche, bas, droite, haut)[:min(car_page_max, max(reste, 0))]
            textpage.close()
            page.close()
            reste -= len(texte)
            textes.append(texte)
        sortie = {"nb_pages": len(doc), "textes": textes}
    finally:
        doc.close()
    sys.stdout.buffer.write(json.dumps(sortie).encode("ascii"))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except BaseException:  # noqa: BLE001  (aucun detail : le PDF est une entree non fiable)
        code = 2
    sys.exit(code)
