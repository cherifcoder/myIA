# myIA — assistant de bureau local (Ollama + Qwen + Tkinter)

Application de bureau Windows qui fait tourner un modèle **Qwen** **100 % en local**
via [Ollama](https://ollama.com). Interface **Tkinter/ttk**, appels HTTP en streaming,
gestion du serveur Ollama depuis l'interface, glisser-déposer de fichiers et
compilation en un exécutable **`myIA.exe`** autonome avec PyInstaller.

> Aucune donnée n'est envoyée vers le cloud : les prompts, fichiers et réponses
> restent sur la machine (`http://127.0.0.1:11434`).

> **Validé sur** Windows 11 · Python 3.12.10 · PyInstaller 6.22.3 · tkinterdnd2 0.7.0
> (tests unitaires, smoke test de l'interface, streaming simulé, build et lancement de l'exe).

---

## Sommaire

1. [Fonctionnalités](#fonctionnalités)
2. [Structure du projet](#structure-du-projet)
3. [Prérequis](#prérequis)
4. [Installation et lancement](#installation-et-lancement)
5. [Utilisation](#utilisation)
6. [Configuration](#configuration)
7. [Génération de l'exécutable Windows](#génération-de-lexécutable-windows)
8. [Tester le `.exe`](#tester-le-exe)
9. [Pièges PyInstaller et dépannage](#pièges-pyinstaller-et-dépannage)
10. [Dépendances](#dépendances)
11. [Sécurité et limites](#sécurité-et-limites)
12. [Publication GitHub](#publication-github)

---

## Fonctionnalités

- **Démarrage d'Ollama depuis l'interface** : bouton *Démarrer Qwen / Ollama* qui
  vérifie `http://127.0.0.1:11434/api/tags`, lance `ollama serve` en arrière-plan
  (sans console, sans bloquer Tkinter) et affiche l'état *Arrêté*, *Démarrage en
  cours…*, *Prêt / Connecté* ou *Erreur*.
- **Sélection du modèle** : liste déroulante éditable alimentée par `ollama list`,
  avec modèle par défaut configurable. Si le modèle configuré est absent et qu'un
  modèle Qwen est installé, il est sélectionné automatiquement.
- **Téléchargement d'un modèle** : bouton *Télécharger le modèle* (`/api/pull`)
  avec progression dans la barre de statut.
- **Chat en streaming** : `/api/chat` en streaming, exécuté dans un thread dédié,
  rendu progressif dans la conversation. `Ctrl+Entrée` pour envoyer, `Échap` ou
  *Stop* pour interrompre.
- **Copier / effacer** la conversation, statistiques de génération (durée, débit).
- **Glisser-déposer** de un ou plusieurs fichiers (via `tkinterdnd2`), avec repli
  automatique sur *Parcourir…* si le DnD natif n'est pas disponible. Les dossiers
  déposés sont explorés (20 fichiers max).
- **Formats lus localement** : `.txt`, `.csv`, `.tsv`, `.json`, `.md`, `.py`,
  `.log`, `.ini`, `.yaml`, `.toml`, `.xml`, `.html`, `.css`, `.js`, `.ts`, `.sql`,
  `.bat`, `.ps1`, `.sh`, `.pdf` (`pypdf`), `.xlsx`/`.xlsm` (`openpyxl`),
  `.docx` (`python-docx`). Si une dépendance optionnelle manque, un message clair
  est affiché au lieu d'un plantage.
- **Contexte maîtrisé** : troncature début + fin par fichier, budget global de
  contexte, limite de l'historique envoyé, `num_ctx` réglable.
- **Ergonomie** : cartes aérées, barre de statut, aperçu des fichiers (double-clic),
  raccourcis clavier, journal d'erreurs dans `%APPDATA%\myIA\myia.log`.

---

## Structure du projet

```text
2026_12_08__MY_IA/
├── main.py                  # point d'entrée (DPI, hook d'exceptions)
├── myia/
│   ├── __init__.py
│   ├── app.py               # interface Tkinter + orchestration des threads
│   ├── config.py            # Settings + %APPDATA%\myIA\config.json
│   ├── file_loader.py       # extraction txt/csv/json/pdf/xlsx/docx + budgets
│   └── ollama_client.py     # serveur Ollama, /api/tags, /api/chat, /api/pull
├── tests/
│   └── test_myia.py         # tests unitaires sans GUI ni serveur
├── assets/
│   └── myIA.ico             # icône de l'application / de l'exe
├── requirements.txt         # dépendances d'exécution
├── requirements-dev.txt     # + PyInstaller
├── myIA.spec                # recette PyInstaller (collect_all tkinterdnd2)
├── build.ps1                # venv + dépendances + compilation
├── run.ps1                  # lancement depuis le venv
├── .gitignore
└── README.md
```

---

## Prérequis

| Élément | Version conseillée |
|---|---|
| Windows | 10 ou 11, 64 bits |
| Python | 3.10 → 3.13, **avec Tkinter** (installeur python.org) |
| Ollama | version récente ([ollama.com/download](https://ollama.com/download)) |
| Modèle | `qwen2.5:7b` (~4,7 Go) ou tout autre modèle Qwen installé |
| RAM/VRAM | 8 Go minimum pour un 7B en quantification Q4 ; ~20 Go pour un 27B |

> **Important** : n'utilisez pas l'alias Python du Microsoft Store (souvent sans
> Tkinter ni pip fiable). Installez Python depuis python.org en cochant
> **« tcl/tk and IDLE »** et **« Add python.exe to PATH »**.

Installation du modèle :

```powershell
ollama pull qwen2.5:7b
ollama list
```

---

## Installation et lancement

```powershell
cd C:\Users\USER\Documents\Dev\2026_12_08__MY_IA

# 1. Environnement virtuel
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Dépendances
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# 3. Lancer
python main.py
```

Ou avec le script fourni :

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

> Si PowerShell bloque l'activation du venv :
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Tests unitaires (sans interface ni serveur) :

```powershell
python -m unittest discover -s tests -v
```

---

## Utilisation

1. **Démarrer** : cliquez sur **Démarrer Qwen / Ollama**. L'indicateur passe à
   *Prêt / Connecté* et la liste des modèles se remplit. Si le serveur tourne déjà,
   l'app le détecte et ne relance rien.
2. **Choisir le modèle** : sélectionnez-le dans la liste ou tapez son nom exact
   (ex. `qwen2.5:7b`). Le choix est mémorisé.
3. **Discuter** : saisissez un message puis `Ctrl+Entrée` (ou *Envoyer*).
   La réponse s'affiche en streaming ; *Stop* / `Échap` interrompt.
4. **Joindre des fichiers** : glissez-les sur la fenêtre (ou cliquez sur la zone
   *Glissez-déposez* / *Parcourir…*). Double-cliquez sur une ligne pour l'aperçu,
   *Retirer* / *Tout retirer* pour modifier le contexte.
5. **Analyser** : posez la question (« Résume ce PDF », « Explique ce code »,
   « Quelles anomalies dans ce CSV ? »). Les fichiers joints restent dans le
   contexte tant qu'ils ne sont pas retirés, ce qui permet les questions de suivi.
6. **Télécharger un modèle** : tapez son nom puis *Télécharger le modèle*
   (nécessite un serveur Ollama démarré et une connexion Internet).

### Raccourcis

| Raccourci | Action |
|---|---|
| `Ctrl+Entrée` | Envoyer le message |
| `Échap` | Interrompre la génération |
| `F5` | Actualiser la liste des modèles |
| `Suppr` (liste fichiers) | Retirer la sélection |
| Double-clic fichier | Aperçu du contenu |

---

## Configuration

Fichier : `%APPDATA%\myIA\config.json` (créé au premier lancement, éditable à la
fermeture de l'application).

```json
{
  "model": "qwen2.5:7b",
  "host": "http://127.0.0.1:11434",
  "system_prompt": "Tu es myIA, un assistant technique local…",
  "temperature": 0.7,
  "num_ctx": 8192,
  "max_file_chars": 12000,
  "max_total_context_chars": 16000,
  "max_history_messages": 16,
  "max_history_chars": 8000
}
```

| Clé | Rôle |
|---|---|
| `model` | modèle par défaut (nom exact `ollama list`) |
| `host` | URL de l'API Ollama (locale par défaut) |
| `temperature` | créativité, 0 → 2 |
| `num_ctx` | taille de contexte du modèle (tokens) |
| `max_file_chars` | troncature appliquée à **chaque** fichier |
| `max_total_context_chars` | budget total des fichiers joints |
| `max_history_messages` / `max_history_chars` | limite de l'historique renvoyé |

> Adaptez `num_ctx` à votre matériel. Un `num_ctx` élevé consomme beaucoup de
> RAM/VRAM. Les valeurs par défaut visent un 7B confortable sur 8–16 Go.

---

## Génération de l'exécutable Windows

### Méthode recommandée : le fichier `.spec`

```powershell
cd C:\Users\USER\Documents\Dev\2026_12_08__MY_IA

py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

python -m PyInstaller --noconfirm --clean myIA.spec
```

Résultat : **`dist\myIA.exe`** (fichier unique, sans console).

Ou en une commande PowerShell :

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

### Variante en ligne de commande pure

```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed --name myIA ^
  --collect-all tkinterdnd2 ^
  --hidden-import pypdf ^
  --hidden-import openpyxl ^
  --hidden-import docx ^
  main.py
```

`--collect-all tkinterdnd2` est **indispensable** : le paquet embarque les
bibliothèques Tcl `tkdnd` (dossiers `tkdnd/win-x64`, etc.) que PyInstaller ne
détecte pas seul.

### Variante dossier (démarrage plus rapide)

Remplacez `--onefile` par `--onedir` (ou modifiez la spec) : l'exécutable est
accompagné d'un dossier `myIA\` ; le lancement est nettement plus rapide car
aucune extraction dans `%TEMP%` n'est nécessaire. Pour une diffusion interne,
`--onedir` est souvent préférable.

### Icône

Une icône `assets\myIA.ico` est fournie et reprise automatiquement par la spec.
Remplacez-la si vous souhaitez personnaliser l'apparence de l'exécutable.

---

## Tester le `.exe`

1. **Lancement direct** :
   ```powershell
   .\dist\myIA.exe
   ```
   (ou double-clic depuis l'Explorateur). Le premier démarrage d'un `--onefile`
   peut prendre 2 à 5 secondes (extraction dans `%TEMP%\_MEI…`).
2. **Sans console** : aucune fenêtre noire ne doit apparaître.
3. **Ollama déjà lancé** : l'indicateur doit passer à *Prêt / Connecté* en quelques
   secondes et la liste des modèles se remplir.
4. **Ollama arrêté** : quittez Ollama (icône de la barre des tâches → *Quit*),
   lancez `myIA.exe`, cliquez sur *Démarrer Qwen / Ollama* → l'état doit devenir
   *Prêt / Connecté* sans figer la fenêtre.
5. **Chat** : envoyez « Bonjour, réponds en une phrase », vérifiez le streaming.
6. **Interruption** : lancez une réponse longue puis *Échap* → la génération
   s'arrête, l'interface reste utilisable.
7. **Glisser-déposer** : déposez un `.txt`, un `.csv`, un `.pdf` → les lignes
   apparaissent avec type/taille/état ; double-cliquez pour l'aperçu ; posez une
   question sur le contenu.
8. **Erreurs** : renommez temporairement le modèle demandé (`qwen2.5:7b` →
   `modele-inexistant`) → message explicite avec la commande `ollama pull`.
9. **Droits** : testez depuis un compte Windows standard (écriture dans
   `%APPDATA%\myIA`).
10. **Machine propre** : copiez uniquement `myIA.exe` sur un PC **sans Python** ;
    Ollama doit y être installé séparément.
11. **Journal** : en cas de crash, consultez `%APPDATA%\myIA\myia.log`.

---

## Pièges PyInstaller et dépannage

| Symptôme | Cause / solution |
|---|---|
| `ModuleNotFoundError: tkinterdnd2` au lancement de l'exe | `--collect-all tkinterdnd2` absent. La spec fournie le fait déjà. L'app doit sinon basculer en mode *Parcourir…* sans planter. |
| DnD silencieusement inactif | Les binaires `tkdnd` n'ont pas été copiés. Vérifiez la présence de `tkdnd` dans `dist\_internal` (onedir) ou reconstruisez avec `collect_all`. |
| `ModuleNotFoundError: pypdf / openpyxl / docx` | Imports paresseux non détectés par l'analyse statique : ajoutez `--hidden-import` (déjà dans la spec). |
| Fenêtre noire qui clignote | `console=False` est bien dans la spec. Sinon`--windowed` manquant. |
| Aucune erreur visible en cas de crash | Le mode `--windowed` masque la console : consultez `%APPDATA%\myIA\myia.log`. |
| Démarrage lent | Comportement normal de `--onefile` (extraction). Compilez en `--onedir` pour un démarrage rapide. |
| Antivirus / SmartScreen bloque l'exe | Faux positifs fréquents avec PyInstaller. `upx=False` est déjà réglé. Ajoutez une exclusion, signez le binaire (certificat de code) pour la diffusion. |
| `Failed to execute script 'main'` | Lancez l'exe depuis un terminal (`.\dist\myIA.exe`) pour voir l'erreur, ou consultez le journal. Rebuild avec `--clean`. |
| L'exe ne trouve pas Ollama | Ollama n'est pas embarqué (volontairement). Installez-le ; l'app cherche `ollama.exe` dans le `PATH`, `%LOCALAPPDATA%\Programs\Ollama` et `C:\Program Files\Ollama`. |
| `ollama serve` échoue / port occupé | Une instance tourne déjà ou le port 11434 est utilisé. Fermez l'instance, ou lancez `ollama serve` dans un terminal pour lire l'erreur. |
| Le modèle est introuvable | Le nom doit être exact (`qwen2.5:7b`, pas `qwen2.5` si seul `:7b` est installé). Le bouton *Télécharger le modèle* ou `ollama pull …` corrige. |
| Réponses tronquées / lentes | Contexte trop grand ou modèle trop gros pour la machine. Réduisez `num_ctx`, `max_total_context_chars`, ou utilisez un modèle 3B/7B. |
| `python` ouvre le Microsoft Store | Alias Store : installez Python depuis python.org et désactivez l'alias dans *Paramètres → Applications → Alias d'exécution*. |
| Tkinter absent | Réinstallez Python en cochant *tcl/tk*. Test : `python -m tkinter`. |
| Caractères accentués cassés dans un fichier | L'app essaie UTF-8, cp1252 puis latin-1. Convertissez le fichier en UTF-8 si nécessaire. |
| PDF vide | PDF scanné (image) : aucun texte extractible, un OCR est requis. |
| Excel ancien `.xls` | Non pris en charge par `openpyxl` ; convertissez en `.xlsx`. |
| Chemin de build avec accents/espaces | Généralement OK, mais en cas d'échec, compilez depuis un chemin simple (`C:\dev\myIA`). |
| PyInstaller et environnement Anaconda | Préférez un venv Python officiel propre ; sinon `--clean` et vérifiez les conflits de DLL. |
| L'exe plante uniquement sur un autre PC | Testez sur une machine sans Python ; vérifiez l'architecture 64 bits et les DLL Visual C++ (normalement incluses). |

### Rebuild propre

```powershell
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
python -m PyInstaller --noconfirm --clean myIA.spec
```

---

## Dépendances

### Exécution (`requirements.txt`)

- `requests` — appels HTTP vers l'API Ollama.
- `tkinterdnd2` — glisser-déposer natif (facultatif, repli automatique).
- `pypdf` — extraction de texte PDF (facultatif).
- `openpyxl` — lecture `.xlsx`/`.xlsm` (facultatif).
- `python-docx` — lecture `.docx` (facultatif).

Tkinter est fourni avec Python sur Windows (pas de pip).

### Développement (`requirements-dev.txt`)

- `pyinstaller` — compilation en `.exe`.

---

## Sécurité et limites

- L'application ne contacte que l'URL Ollama configurée (`localhost` par défaut).
  Aucun télémétrie, aucun envoi cloud.
- N'exposez **jamais** le port `11434` sur Internet : l'API Ollama n'a pas
  d'authentification.
- Les PDF scannés ne sont pas OCRisés ; les fichiers `.xls` anciens ne sont pas lus.
- Les contenus sont tronqués (budgets configurables) : pour de très gros documents,
  posez des questions ciblées ou augmentez les budgets si la machine le permet.
- L'historique en mémoire est limité ; il n'est pas persisté sur disque.
- Le rendu de la conversation est en texte brut (pas de Markdown enrichi).

---

## Publication GitHub

Dépôt cible : <https://github.com/cherifcoder/myIA>

```powershell
cd C:\Users\USER\Documents\Dev\2026_12_08__MY_IA

git init
git add .
git commit -m "myIA : assistant local Qwen/Ollama en Tkinter + build PyInstaller"
git branch -M main
git remote add origin https://github.com/cherifcoder/myIA.git
git push -u origin main
```

Si le dépôt distant existe déjà et contient un commit initial :

```powershell
git pull --rebase origin main
git push -u origin main
```

Si l'authentification échoue, installez GitHub CLI (`winget install GitHub.cli`),
puis :

```powershell
gh auth login
gh repo set-default cherifcoder/myIA
git push -u origin main
```

Le `.gitignore` exclut `.venv/`, `build/`, `dist/` et les caches : seuls les
sources, tests, scripts et la spec sont versionnés.
