/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

import { parLocale, t } from "./i18n.js";

// Logique de l'import de machines virtuelles (lot A2), sans React : ce qui part au serveur et ce qui bloque la validation.

export const NOUVELLE_SOURCE = "nouvelle";
const unDecimal = parLocale((locale) => new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }));
export const memoire = (mo) => (mo === null || mo === undefined ? "-" : t("materiel.vm.go", { n: unDecimal().format(mo / 1024) }));

export const choixDeLApercu = (apercu) => (apercu.source.id === null ? NOUVELLE_SOURCE : String(apercu.source.id));

// Un doublon sans choix n'est pas envoyé : le serveur ne l'importe pas et le compte.
export function decisionsDepuis(choix) {
  return Object.entries(choix).filter(([, valeur]) => valeur).map(([cle, valeur]) => {
    const [decision, id] = valeur.split(":");
    return id ? { cle, choix: decision, vm_id: Number(id) } : { cle, choix: decision };
  });
}

export function champsImport({ source, nom, complet, confirmer, choix }, attendu) {
  const decisions = decisionsDepuis(choix);
  return {
    ...(source && source !== NOUVELLE_SOURCE && { source_id: source }),
    ...(source === NOUVELLE_SOURCE && { source_nom: nom }),
    complet,
    confirmer_disparitions: confirmer,
    ...(decisions.length && { decisions: JSON.stringify(decisions) }),
    ...(attendu && { attendu }),
  };
}

export function peutValider(apercu, { source, nom, confirmer }) {
  if (!apercu) return false;
  if (apercu.confirmation_requise && !confirmer) return false;
  return source !== NOUVELLE_SOURCE || Boolean(nom.trim());
}

const CHAMPS = { nom: "col_nom", systeme: "col_systeme", vcpu: "col_vcpu", ram_mo: "col_ram", grappe: "col_grappe" };

export function texteChangement({ champ, avant, apres }) {
  const lisible = (valeur) => (champ === "ram_mo" ? memoire(valeur) : valeur ?? "-");
  return `${t(`materiel.vm.${CHAMPS[champ]}`)} : ${lisible(avant)} → ${lisible(apres)}`;
}
