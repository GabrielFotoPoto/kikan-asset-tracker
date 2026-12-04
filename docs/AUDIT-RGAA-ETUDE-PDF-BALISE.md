# Étude P5-5a - PDF scellés de remise et de restitution balisés avant scellement

**Lot** P5-5a (T0, document seul) du plan [AUDIT-RGAA-SYNTHESE.md](AUDIT-RGAA-SYNTHESE.md) §5, défaut S05, critères RGAA 13.3 et 13.4 ; constat C-D1 du [rapport du bot C](AUDIT-RGAA-RAPPORT-BOT-C.md). Date des essais : 4 décembre 2026, révision `262a1ca` de `main`. **Aucun code de production n'est modifié** : les essais ont tourné dans un clone séparé, avec le jeu fictif `DEMO-*` (personnes, matricules, matériels et charte fictifs), le prototype est reproduit en annexe.

## 1. Réponse en bref

**Oui, c'est faisable proprement avec les bibliothèques actuelles (ReportLab 5.1.0, pypdf 7.1.1, pyHanko 0.38.2), sans nouvelle dépendance, et sans toucher à la signature ni à la chaîne de preuve.** Mesuré sur un prototype jetable :

- Les PDF de remise, d'échange et de restitution produits par le vrai `build_receipt` (avec ou sans logo, avec ou sans signature manuscrite, tableaux coupés sur 7 pages) passent **veraPDF 1.30.4 en profil PDF/UA-1 : 0 règle en échec** (accusé de base : 106 règles et 2 240 contrôles réussis ; avant : 6 règles en échec, 79 contrôles).
- Le PDF balisé est ensuite **scellé par le vrai `seal_pdf`** : signature intacte, valide, couverture du fichier entier, **aucune modification détectée**, octets balisés repris tels quels en préfixe, **PDF/UA-1 toujours conforme après scellement**. Une altération d'un octet de la structure après scellement est détectée (`intact: False`).
- Le rendu visuel est **identique au pixel près** (rastérisation pypdfium2 à l'échelle 1,5) entre le PDF actuel et le PDF balisé.
- Surcoût : environ **+4,5 Kio (+10 %)** pour un accusé d'une page ; le balisage prend **4 ms**.

**Ce qui n'est pas possible** : balisage des PDF **déjà scellés** (toute retouche invalide la preuve) ; balisage fidèle d'une **charte annexée** dont le PDF source n'est pas lui-même balisé (annexe traitée en « figure avec alternative », voir §6). Donc 13.3 ne devient pas « conforme » à lui seul : il devient **« à confirmer par un humain »** (lecteur d'écran), la charte restant à couvrir par le lot P5-1.

**Recommandation** : option A (ReportLab balisé + structure ajoutée par pypdf **après** la fusion de l'annexe et **avant** le scellement), lot P5-5b confirmé à **4,75 jours-bot** (plan actuel : 4,5 j, écart dans la marge de 30 %), chiffrage en §9. L'option « HTML vers PDF/UA » (WeasyPrint) fonctionne aussi mais coûte plus du double (§5).

## 2. Constat de départ (reproduit)

PDF produit par le `build_receipt` actuel (données `DEMO-*`, 1 page) :

| Contrôle | Résultat |
| --- | --- |
| pypdf : `/StructTreeRoot`, `/MarkInfo`, `/Lang`, `/ViewerPreferences`, `/Metadata` | tous absents (le titre `/Info` existe, `pdfgen.py:60`) |
| veraPDF PDF/UA-1 | **échec, 6 règles** : 6.2-1 (`MarkInfo`), 7.1-3 (47 contenus ni balisés ni artefacts), 7.1-8 (`Metadata` XMP), 7.1-10 (`DisplayDocTitle`), 7.2-34 (langue), 7.1-11 (structure) |

Cela confirme C-D1 (`pdfgen.py:60` : `SimpleDocTemplate(buf, pagesize=A4, title=title)`, aucun `lang`, aucun `displayDocTitle`, aucune structure).

## 3. Méthode et environnement

- Clone séparé, environnement Python 3.11 jetable avec les versions **fixées par `backend/requirements.txt`** : ReportLab 5.1.0, pypdf 7.1.1, pyHanko 0.38.2, pyhanko-certvalidator 0.33.0, pypdfium2 5.15.2. Le vrai `app.pdfgen.build_receipt` est appelé sans modification (seules les classes `SimpleDocTemplate`, `Table` et `Image` du module sont remplacées dans le processus de l'essai).
- Validateur : **veraPDF 1.30.4** (image Docker officielle `verapdf/cli`, profil `ua1`, sortie JSON), vérifications par pypdf (`/StructTreeRoot`, `/MarkInfo`, `/Lang`, `/ViewerPreferences`, arbre de structure, `ParentTree`), validation de signature par pyHanko (`validate_pdf_signature`, confiance limitée au certificat de l'essai, aucun réseau), rendu par pypdfium2.
- Scellement : le vrai `app.signing.seal_pdf` avec un certificat auto-signé jetable.
- Cas : remise avec charte en texte, remise avec logo et mentions, échange (deux tableaux), restitution, remise sans signature manuscrite, remise longue (90 matériels, 30 accès, 40 paragraphes : 7 pages, tableaux coupés), remise avec annexe de charte (2 pages).

## 4. Ce que ReportLab sait faire et ne sait pas faire

| Besoin | ReportLab 5.1.0 | Preuve |
| --- | --- | --- |
| Langue du document | **natif** : `SimpleDocTemplate(lang="fr-FR")` | écrit `/Lang` dans le catalogue |
| Titre affiché | **natif** : `displayDocTitle=True` | écrit `/ViewerPreferences/DisplayDocTitle` |
| Contenu marqué, structure, arbre parent | **non natif** (`StructTreeRoot`, `BDC`, `MarkInfo` absents de `pdfbase/pdfdoc.py` et `platypus`) | recherche dans la bibliothèque installée |
| Hook de table | **natif** : `Table(renderCB=...)` rappelle `startTable`, `startRow`, `startCell`, `endCell`, `endRow`, `endTable` | `platypus/tables.py:2344-2399`, conservé lors des coupes de page |
| Hook de flux | `handle_flowable` de `BaseDocTemplate` et `drawOn` de chaque flowable | essai |

Le balisage se fait donc en **deux temps** : (1) pendant la mise en page, chaque élément dessine entre `/<Rôle> <</MCID n>> BDC` et `EMC`, et tout le reste de la page (fonds de tableau, filets, pied de page, logo décoratif) est enveloppé dans `/Artifact BMC ... EMC` à l'appel de `showPage` ; (2) après la mise en page, pypdf ajoute `StructTreeRoot`, `ParentTree`, `MarkInfo`, `Lang`, `DisplayDocTitle`, le flux XMP (`pdfuaid:part` = 1) et `/Tabs /S`. Rôles produits : `Document`, `H1` (titre), `H2`, `P`, `Table` > `TR` > `TH` (`Scope` = `Column`) / `TD`, `Figure` (avec `/Alt`). **L'ordre de lecture est l'ordre de dessin**, donc l'ordre de la pile `story` de `build_receipt`.

## 5. Options comparées

| Option | Verdict | Coût P5-5b | Risques |
| --- | --- | --- | --- |
| **A. ReportLab balisé + structure pypdf avant scellement** (prototype de l'annexe) | **Recommandée.** veraPDF 0 échec sur les 7 cas, signature intacte, rendu identique | **4,75 j** | Accès à `canvas._code` (attribut privé de ReportLab) : épingler la version et couvrir par test ; en-têtes de table répétés (traités) ; cellules fusionnées (`SPAN`) non utilisées aujourd'hui, non testées |
| B. Post-traitement générique d'un PDF non balisé (sans changer la génération) | **Écartée.** Aucun moyen fiable de deviner titres, tableaux et ordre de lecture à partir d'un flux de dessin ; il faudrait une analyse de mise en page | n/a | Résultat faux, donc pire que non balisé |
| C. HTML vers PDF/UA (WeasyPrint 70.0) | Fonctionne : essai minimal (titre, tableau avec `caption`, image avec `alt`) **conforme PDF/UA-1 en 0 échec**. Mais il faut réécrire les trois gabarits en HTML/CSS, refaire la mise en page (logo, pied, mentions, police Liberation) et revalider le rendu | environ 8 à 10 j | Dépendances système Pango dans l'image backend (`python:3.12-slim`, aujourd'hui sans paquet `apt`), image plus lourde, mise en page à revalider au pixel, **PDF visuellement différent** des remises existantes |
| D. LibreOffice (service `converter`) pour générer l'accusé | Écartée : le service est isolé, sans réseau, prévu pour la conversion Word ; il faudrait des modèles DOCX | > 6 j | Surface d'attaque et dépendance accrues |
| E. Statu quo, 13.3 non conforme | Reste possible (décision de l'utilisateur) | 0 | Défaut S05 maintenu |

Alternatives non retenues sans essai : pikepdf (fait aussi bien que pypdf pour la structure, mais ajoute une dépendance binaire de plus pour un gain nul ici) ; pyHanko seul (il signe, il ne balise pas).

## 6. Signature, chaîne de preuve, charte annexée

### 6.1 Scellement PAdES et empreintes

Essai sur `seal_pdf` (`signing.py:198-234`) : le scellement est une **mise à jour incrémentale** (`IncrementalPdfFileWriter`) ; les octets du PDF balisé restent **intacts en préfixe** du PDF scellé (`startswith` : vrai). Les empreintes de la chaîne de preuve (`empreinte_doc`, `routers/assignments.py:519` et `:337`) sont calculées **sur le PDF scellé** : elles ne dépendent donc que de l'ordre « balisage, puis scellement », qui est celui que la synthèse impose. Aucune table, aucune migration, aucun contrat `/v1` ne change.

| Mesure | Résultat |
| --- | --- |
| Signature après scellement du PDF balisé | `intact: True`, `valid: True`, `trusted: True`, couverture `ENTIRE_FILE`, modification `NONE` |
| Un octet modifié dans `/StructTreeRoot` après scellement | `intact: False` (la structure est bien couverte par la signature) |
| veraPDF sur le PDF scellé | conforme PDF/UA-1, 0 règle en échec (champ de signature invisible accepté) |
| Structure toujours présente après scellement (pypdf) | `/StructTreeRoot`, `/MarkInfo`, `/Lang`, `DisplayDocTitle` : oui |

### 6.2 Ordre des opérations : la fusion de la charte détruit la structure

`charte.append_annex` (`charte.py:261-269`) fusionne reçu et charte avec `PdfWriter.append`. Essai : un reçu **déjà balisé** puis fusionné **perd tout** (`StructTreeRoot`, `MarkInfo`, `Lang`, `StructParents` absents). **L'ordre doit donc être : générer le reçu, fusionner l'annexe, ajouter la structure, sceller.** Cela change `append_annex` et les deux appels de `routers/assignments.py` (`:331` pour l'échange, `:517` pour la remise), pas leur contrat.

### 6.3 Pages d'annexe (charte)

Le PDF de la charte vient d'un téléversement ou d'une conversion Word (`converter/server.py:47-49`, `pdf:writer_pdf_Export` **sans** option de balisage). Dans l'essai, les pages d'annexe sont enveloppées chacune dans une `Figure` avec une alternative courte (titre, version, nombre de pages, renvoi vers le texte consultable dans l'application) : veraPDF 0 échec, signature valide. Limites, à dire franchement :

- Une `Figure` + `Alt` **n'est pas le texte de la charte** : un lecteur d'écran ne lit que l'alternative. Le texte intégral doit rester disponible par ailleurs (lot P5-1, défaut S01, décision D-5).
- Les polices de la charte doivent être **incorporées** : un PDF de charte à police non incorporée fait échouer la règle 7.21.4.1 (vu dans l'essai avec Helvetica non incorporée, corrigé avec la police Liberation incorporée). Les PDF issus de LibreOffice incorporent leurs polices ; un PDF téléversé n'offre aucune garantie.
- **Non essayé** : greffer la structure d'une charte déjà balisée (export LibreOffice avec `UseTaggedPDF`) dans l'arbre du reçu, en renumérotant `MCID`, `ParentTree` et `StructParents`. Estimation : +1,5 j, utile seulement si P5-1 produit des chartes balisées ; **non recommandé dans P5-5b**.
- Les annotations de la charte (liens, formulaires) ne sont pas balisées par l'essai ; à vérifier en P5-5b.

### 6.4 Remises déjà scellées

**Elles ne peuvent pas être balisées après coup.** Essai : une remise scellée non balisée, à laquelle on ajoute `/Lang` et `/MarkInfo` par mise à jour incrémentale (pyHanko), voit sa signature rester cryptographiquement valide mais la couverture tomber à `ENTIRE_REVISION`, la modification passer à `OTHER` et `docmdp_ok` à `False` (pyHanko : « Dict keys differ » sur le catalogue). Retoucher casserait la lecture de la preuve. **Décision proposée** : ne rien faire sur l'existant ; la déclaration d'accessibilité dit que les PDF scellés **avant la version X** ne sont pas balisés et que les informations restent consultables dans l'écran de la remise. Seules les remises créées après le lot P5-5b sont balisées. Aucun PDF stocké n'est régénéré ni réécrit.

## 7. Taille et performance

| Cas (données `DEMO-*`) | Avant balisage | Balisé | Écart |
| --- | --- | --- | --- |
| Accusé d'une page, charte en texte | 43 914 o | 48 494 o | +4,5 Kio (+10 %) |
| Même accusé avec 2 pages d'annexe | 64 170 o | 69 507 o | +5,2 Kio (+8 %) |
| Remise longue : 7 pages, 120 lignes de tableaux, 40 paragraphes | 56 572 o | 132 991 o | +76 Kio (x2,35) |

Le coût est surtout proportionnel au nombre de cellules et de paragraphes (environ 110 octets par élément de structure, mesuré). Un accusé courant reste sous 80 Kio après scellement (76 320 o avec annexe et signature). Durée du balisage pypdf : **4 ms** (accusé de 3 pages). Aucune optimisation n'est justifiée aujourd'hui.

## 8. Tests de vérification proposés pour P5-5b

1. **Tests unitaires pypdf** (rapides, sans Docker) sur les trois cas (remise, échange, restitution) : `/StructTreeRoot`, `/MarkInfo/Marked`, `/Lang` = `fr-FR`, `/ViewerPreferences/DisplayDocTitle`, `Figure` avec `/Alt`, `TH` avant `TD` dans chaque `TR`, ordre de lecture (titre, identité, tableaux, charte, déclaration, signature).
2. **Test de scellement** : balisage puis `seal_pdf`, signature `intact` et `valid` avec pyHanko, structure toujours présente, préfixe inchangé.
3. **Test de rendu** : le PDF balisé est identique au pixel au PDF non balisé (pypdfium2), pour détecter toute régression de mise en page.
4. **Contrôle veraPDF en CI** (`--flavour ua1`) sur les PDF de l'essai e2e, via l'image Docker officielle **épinglée par empreinte** (même pratique que `actionlint` dans `ci.yml:47`). Le contrôle automatique ne prouve pas la bonne lecture : il reste une vérification humaine (NVDA, Acrobat : fiche humaine du plan).
5. **Test de garde de version** : échec explicite si ReportLab change d'un attribut utilisé (`canvas._code`, `Table._renderCB`), pour que Dependabot ne casse pas silencieusement le balisage.
6. **Données** : `DEMO-*`, aucun fichier réel ; PDF de test nettoyés après usage.

## 9. Recommandation chiffrée (jours-bot, estimation non mesurée, marge +/- 30 %)

| Tâche | Jours |
| --- | --- |
| Module de balisage (marquage, rappel de table, artefacts, structure pypdf), à partir du prototype | 1,5 |
| Intégration : `build_receipt` (langue, titre affiché, `alt` de l'image de signature), ordre fusion puis balisage puis scellement dans `append_annex` et `assignments.py` (2 sites), aperçu `apparence_chartes_api.py` | 0,75 |
| Annexe de charte en `Figure` + alternative, contrôle de la police incorporée | 0,25 |
| Tests (pypdf, scellement, rendu, veraPDF en CI, garde de version) | 1,25 |
| `docs/ACCESSIBILITE.md`, CHANGELOG, déclaration, mention de l'alternative HTML près du bouton de téléchargement | 0,5 |
| Relecture par un second bot et corrections | 0,5 |
| **Total P5-5b** | **4,75** |

Écart de +0,25 j avec la fiche du plan (4,5 j), dans la marge. P5-6 (rapports et classeurs) réutilise le même module (le `seal_pdf` de `revue_acces.py:313` aussi) : le chiffrage de 1,5 j tient, à condition que P5-5b livre le module de façon générique. Niveau : **T2** confirmé (code de scellement et preuve touchés indirectement, relecture d'un second bot).

**Décision à demander à l'utilisateur** : lancer P5-5b selon l'option A, en acceptant que (a) les remises déjà scellées ne soient pas balisées et (b) l'annexe de charte reste une figure avec alternative tant que P5-1 n'a pas livré le texte lisible. Sinon, rester en 13.3 non conforme.

## 10. Ce qui reste impossible ou non vérifié

- **Impossible** : baliser un PDF déjà scellé sans invalider la lecture de la preuve ; rendre le texte d'une charte non balisée lisible au lecteur d'écran dans le PDF lui-même ; garantir l'accessibilité d'un PDF téléversé (police non incorporée, image seule).
- **Non vérifié** : lecture réelle au lecteur d'écran (NVDA, Acrobat, VoiceOver) ; PAC 2024 (Windows seulement) ; qualité éditoriale de l'alternative de la signature et de la charte ; greffe d'une structure de charte balisée (§6.3) ; cellules fusionnées ; annotations de la charte ; scellement avec horodatage RFC 3161 (`KIKAN_TSA_URL`) ; autres PDF générés (rapports, revue des droits : lot P5-6) ; comportement de ReportLab après une montée de version ; rendu sous Acrobat ; image Docker `verapdf/cli` non épinglée dans l'essai (à épingler en CI).
- **Limite de méthode** : veraPDF vérifie les règles machine de PDF/UA-1 (structure, métadonnées, langue, alternatives présentes). Il ne dit pas si l'ordre de lecture est pertinent ni si une alternative est bien rédigée. Ces deux points relèvent d'une vérification humaine ; 13.3 passe donc de « non conforme » à « à vérifier par un humain » après P5-5b, pas à « conforme ».

## Annexe - prototype jeté (non livré)

Reproduction des essais : remplacer dans le processus `pdfgen.SimpleDocTemplate` par `DocBalise`, `pdfgen.Table` et `pdf_template.Table` par `TableBalisee`, donner `alt` à l'`Image` de signature, appeler `build_receipt`, fusionner l'annexe, puis `ajouter_structure(...)` avant `seal_pdf`. Contrôles : `docker run --rm -v "$PWD:/data" verapdf/cli --flavour ua1 --format json /data/fichier.pdf`.

<details>
<summary>balisage.py (environ 250 lignes)</summary>

```python
"""Prototype jetable (etude P5-5a) : balisage PDF/UA d'un PDF ReportLab, sans toucher au code de production.

Principe : (1) pendant la mise en page, chaque flowable dessine entre BDC/EMC avec un MCID, le reste est
marque Artifact a la fin de la page ; (2) apres ReportLab, une structure (StructTreeRoot, ParentTree, MarkInfo,
Lang, DisplayDocTitle, XMP pdfuaid) est ajoutee avec pypdf, AVANT le scellement PAdES.
"""
import io
from dataclasses import dataclass, field

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject, NameObject, NumberObject,
                           StreamObject, TextStringObject)
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Table

LANG = "fr-FR"
CRLF = bytes([10])


@dataclass
class Noeud:
    tag: str
    page: int | None = None
    mcid: int | None = None
    alt: str | None = None
    scope: str | None = None
    enfants: list = field(default_factory=list)


class Etat:
    def __init__(self):
        self.racine = Noeud("Document")
        self.pile = [self.racine]
        self.mcid = {}          # page -> prochain MCID
        self.plages = {}        # page -> [(debut, fin)] dans canvas._code
        self.dedans = False     # contenu deja marque (cellule de tableau)
        self.derniere = None
        self.suite = self.repetee = False

    def ouvrir(self, canv, tag, alt=None, scope=None):
        p = canv.getPageNumber()
        m = self.mcid.get(p, 0)
        self.mcid[p] = m + 1
        n = Noeud(tag, p, m, alt, scope)
        self.pile[-1].enfants.append(n)
        debut = len(canv._code)
        canv._code.append(f"/{tag} <</MCID {m}>> BDC")
        return debut

    def fermer(self, canv, debut):
        canv._code.append("EMC")
        self.plages.setdefault(canv.getPageNumber(), []).append((debut, len(canv._code)))


class CanvasBalise(Canvas):
    """Marque Artifact tout ce qui n'a pas ete balise (fonds, filets, pied de page)."""
    etat: Etat = None

    def showPage(self):
        plages = sorted(self.etat.plages.pop(self.getPageNumber(), []))
        code, curseur, sortie = self._code, 0, []
        for debut, fin in plages:
            if debut > curseur:
                sortie += ["/Artifact BMC", *code[curseur:debut], "EMC"]
            sortie += code[debut:fin]
            curseur = fin
        if curseur < len(code):
            sortie += ["/Artifact BMC", *code[curseur:], "EMC"]
        self._code[:] = sortie
        super().showPage()


class TableBalisee(Table):
    """Table qui ecrit sa structure (Table, TR, TH/TD) par le rappel officiel renderCB."""
    def __init__(self, *a, **k):
        k.setdefault("renderCB", self._rappel)
        super().__init__(*a, **k)

    def _rappel(self, table, cmd, *args):
        etat = DocBalise.courant.etat
        canv = table.canv
        layout = not table.repeatRows          # sans ligne d'en-tete : tableau de mise en page, pas de structure Table
        if cmd == "startTable" and layout:
            for ligne in table._cellvalues:
                for c in ligne:
                    for f in (c if isinstance(c, (list, tuple)) else [c]):
                        DocBalise.courant._equiper(f)
            return
        if layout:
            return
        if cmd == "startTable":
            entete = tuple(map(str, table._cellvalues[0]))
            suite = etat.derniere is not None and etat.derniere[0] == entete
            if suite:
                t = etat.derniere[1]
            else:
                t = Noeud("Table"); etat.pile[-1].enfants.append(t); etat.derniere = (entete, t)
            etat.pile.append(t); etat.dedans = True; etat.suite = suite
        elif cmd == "startRow":
            etat.repetee = etat.suite and args[0] == 0      # ligne d'en-tete repetee : Artifact
            if not etat.repetee:
                r = Noeud("TR"); etat.pile[-1].enfants.append(r); etat.pile.append(r)
        elif cmd == "startCell":
            if etat.repetee:
                return
            ligne = args[0]
            tag = "TH" if ligne == 0 else "TD"
            etat.dedans = False
            etat._debut = etat.ouvrir(canv, tag, scope="Column" if tag == "TH" else None)
            etat.dedans = True
        elif cmd == "endCell":
            if not etat.repetee:
                etat.fermer(canv, etat._debut)
        elif cmd == "endRow":
            if not etat.repetee:
                etat.pile.pop()
        elif cmd == "endTable":
            etat.pile.pop(); etat.dedans = False


class DocBalise(SimpleDocTemplate):
    courant = None

    def __init__(self, *a, **k):
        k.setdefault("lang", LANG)
        k.setdefault("displayDocTitle", True)
        super().__init__(*a, **k)
        self.etat = Etat()
        DocBalise.courant = self

    def build(self, flowables, **k):
        etat = self.etat

        class _Canvas(CanvasBalise):
            pass
        _Canvas.etat = etat
        k["canvasmaker"] = _Canvas
        super().build(flowables, **k)

    def handle_flowable(self, flowables):
        if flowables:
            self._equiper(flowables[0])
        super().handle_flowable(flowables)

    def _equiper(self, f):
        if getattr(f, "_balise", False) or isinstance(f, Table):
            return
        etat = self.etat
        if isinstance(f, Paragraph):
            nom = f.style.name
            tag = {"Title": "H1", "Heading1": "H1", "Heading2": "H2", "Heading3": "H3"}.get(nom, "P")
        elif isinstance(f, Image):
            if not getattr(f, "alt", None):
                return          # image decorative (logo a cote du nom) : Artifact
            tag = "Figure"
        else:
            return
        original = f.drawOn

        def drawOn(canv, x, y, _sW=0):
            if etat.dedans:
                return original(canv, x, y, _sW)
            debut = etat.ouvrir(canv, tag, alt=getattr(f, "alt", None) if tag == "Figure" else None)
            original(canv, x, y, _sW)
            etat.fermer(canv, debut)
        f.drawOn = drawOn
        f._balise = True


# ---------------------------------------------------------------- structure (pypdf)

def _xmp(titre: str) -> bytes:
    return (
        '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:pdfuaid="http://www.aiim.org/pdfua/ns/id/">'
        f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{titre}</rdf:li></rdf:Alt></dc:title>'
        '<dc:language><rdf:Bag><rdf:li>fr-FR</rdf:li></rdf:Bag></dc:language>'
        '<pdfuaid:part>1</pdfuaid:part></rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode("utf-8")


def ajouter_structure(pdf: bytes, racine: Noeud, titre: str, annexe_alt: str | None = None, nb_pages_recu: int | None = None) -> bytes:
    """Ajoute StructTreeRoot, ParentTree, MarkInfo, Lang, DisplayDocTitle et XMP (avant scellement).

    Les pages au-dela de nb_pages_recu (annexe non balisee) sont enveloppees dans une Figure avec alternative."""
    w = PdfWriter(clone_from=io.BytesIO(pdf))
    if nb_pages_recu is not None:
        for i in range(nb_pages_recu, len(w.pages)):
            page = w.pages[i]
            flux = StreamObject()
            flux.set_data(b"/Figure <</MCID 0>> BDC" + CRLF + b"q" + CRLF + page.get_contents().get_data() + CRLF + b"Q" + CRLF + b"EMC")
            page[NameObject("/Contents")] = w._add_object(flux)
            racine.enfants.append(Noeud("Figure", i + 1, 0, annexe_alt))
    catalogue = w._root_object
    pages = [p.indirect_reference for p in w.pages]
    parent_tree: dict[int, dict[int, object]] = {}

    str_root = DictionaryObject({NameObject("/Type"): NameObject("/StructTreeRoot")})
    str_root_ref = w._add_object(str_root)

    def construire(n: Noeud, parent_ref):
        d = DictionaryObject({NameObject("/Type"): NameObject("/StructElem"), NameObject("/S"): NameObject("/" + n.tag),
                              NameObject("/P"): parent_ref})
        ref = w._add_object(d)
        if n.page is not None:
            d[NameObject("/Pg")] = pages[n.page - 1]
            d[NameObject("/K")] = NumberObject(n.mcid)
            parent_tree.setdefault(n.page - 1, {})[n.mcid] = ref
        else:
            d[NameObject("/K")] = ArrayObject([construire(e, ref) for e in n.enfants])
        if n.alt:
            d[NameObject("/Alt")] = TextStringObject(n.alt)
        if n.scope:
            d[NameObject("/A")] = DictionaryObject({NameObject("/O"): NameObject("/Table"),
                                                    NameObject("/Scope"): NameObject("/" + n.scope)})
        return ref

    doc_ref = construire(racine, str_root_ref)
    str_root[NameObject("/K")] = doc_ref
    nums = ArrayObject()
    for idx in sorted(parent_tree):
        arr = parent_tree[idx]
        liste = ArrayObject([arr.get(i) for i in range(max(arr) + 1)])
        nums += [NumberObject(idx), liste]
        w.pages[idx][NameObject("/StructParents")] = NumberObject(idx)
    str_root[NameObject("/ParentTree")] = w._add_object(DictionaryObject({NameObject("/Nums"): nums}))
    str_root[NameObject("/ParentTreeNextKey")] = NumberObject(len(w.pages))
    for p in w.pages:
        p[NameObject("/Tabs")] = NameObject("/S")

    catalogue[NameObject("/StructTreeRoot")] = str_root_ref
    catalogue[NameObject("/MarkInfo")] = DictionaryObject({NameObject("/Marked"): BooleanObject(True)})
    catalogue[NameObject("/Lang")] = TextStringObject(LANG)
    vp = catalogue["/ViewerPreferences"].get_object() if "/ViewerPreferences" in catalogue else DictionaryObject()
    vp[NameObject("/DisplayDocTitle")] = BooleanObject(True)
    catalogue[NameObject("/ViewerPreferences")] = vp
    flux = StreamObject()
    flux.set_data(_xmp(titre))
    flux[NameObject("/Type")] = NameObject("/Metadata")
    flux[NameObject("/Subtype")] = NameObject("/XML")
    catalogue[NameObject("/Metadata")] = w._add_object(flux)
    w.add_metadata({"/Title": titre})
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()

```

</details>
