# Autonoma — Connecteur d'import structuré (UnifyQA & co)

Autonoma accepte un **cas de test structuré** et le transforme en test Playwright
fiable (+ Gherkin), sans aucun parsing de langage naturel. C'est le pont idéal
avec **UnifyQA** : un cas de test manuel (étapes + environnement + résultat attendu)
devient un test automatisé vérifié vert, en un appel.

## Endpoint

`POST /runs/testcases`  (auth Bearer)

```json
{
  "name": "Connexion espace sécurisé",
  "base_url": "https://the-internet.herokuapp.com",
  "auto_approve": false,
  "steps": [
    { "action": "click",  "target": "Form Authentication" },
    { "action": "fill",   "target": "username", "value": "tomsmith" },
    { "action": "fill",   "target": "password", "value": "SuperSecretPassword!" },
    { "action": "click",  "target": "button[type=submit]" },
    { "action": "verify", "value":  "You logged into a secure area" }
  ]
}
```

Réponse : un `run` (id, status). Ensuite, comme pour un run NL :
`GET /runs/{id}` (steps, verdict), `GET /runs/{id}/automation[.zip]` (spec + `.feature`),
`POST /runs/{id}/verify` (exécute le test généré et compare), preuves vidéo/captures.

## Actions supportées (mapping)

| `action` (+ synonymes) | Champs | Playwright généré |
|---|---|---|
| navigate / goto / open | `url` | `page.goto(...)` |
| fill / type / enter / input | `target`, `value` | `locator.fill(...)` |
| select / choose | `target`, `value` | `selectOption(...)` |
| check / uncheck | `target` | `.check()` / `.uncheck()` |
| upload / attach | `target`, `value` (fichier) | `setInputFiles(...)` |
| press | `value` (touche) | `keyboard.press(...)` |
| click / tap / submit | `target` | `.click()` |
| verify / assert / expect | `value` (texte) | `toContainText(...)` |
| assert_url | `value` | `toHaveURL(...)` |
| assert_title | `value` | `toHaveTitle(...)` |
| assert_visible / hidden / enabled / disabled / checked | `target` | `toBeVisible()` … |

- `target` peut être un **sélecteur CSS** (`#username`) OU une **description** (`username`,
  `the CV field`) : la description est ancrée **en direct** sur la page (label / placeholder /
  rôle / texte) et le test généré reçoit le **sélecteur stable** (`#username`).
- Une étape peut aussi être une **chaîne libre** (langage naturel) ; elle est alors parsée
  sur la page courante — utile pour un cas de test mixte.
- Multi-page géré : un `click` qui change de page → les champs suivants sont ancrés sur
  la nouvelle page.

## Côté UnifyQA (mapping recommandé)

Chaque **étape de cas de test** UnifyQA → un objet `steps[]` (action/target/value).
L'**environnement** → `base_url` (+ credentials en `value`). Le **résultat attendu** →
une étape `verify`/`assert_url`/… Le **nom du cas** → `name` (titre du test généré).

Bénéfice : l'input structuré supprime les ambiguïtés du langage naturel → fiabilité
maximale, et le testeur récupère un test Playwright **+ un `.feature` Gherkin** qu'il peut
relire/éditer.
