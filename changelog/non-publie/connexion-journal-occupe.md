### Corrige
- Les connexions locales et LDAP réussies n'attendent plus le verrou du journal d'audit. Si le verrou est occupé, la trace est mise en file avec son horodatage d'origine.
  La mise en file attend la libération de la table si elle est également verrouillée.
