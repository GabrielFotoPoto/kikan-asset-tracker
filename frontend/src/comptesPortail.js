/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Comptes du portail crees en lot : un conflit d'ecriture ou un journal occupe n'est pas un refus, ces salaries sont a renvoyer.
import { errorText } from "./api.js";

export function trierIgnores(ignores = []) {
  const aRenvoyer = ignores.filter((i) => ["modification_concurrente", "journal_occupe"].includes(i.code));
  return { aRenvoyer, autres: ignores.filter((i) => !aRenvoyer.includes(i)) };
}

// Raison rendue par l'API, traduite par son code comme toute erreur.
export function raisonIgnore({ raison, code }) {
  return errorText(new Error(JSON.stringify({ detail: raison, code })));
}
