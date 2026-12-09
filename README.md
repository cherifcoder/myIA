# myIA — assistant de bureau local (Ollama + Qwen + Tkinter)

Application de bureau Windows qui fait tourner un modèle **Qwen** **100 % en local**
via [Ollama](https://ollama.com). Interface **Tkinter/ttk**, appels HTTP en streaming,
gestion du serveur Ollama depuis l'interface, glisser-déposer de fichiers et
compilation en un exécutable **`myIA.exe`** autonome avec PyInstaller.

> Aucune donnée n'est envoyée vers le cloud : les prompts, fichiers et réponses
> restent sur la machine (`http://127.0.0.1:11434`).

> **Validé sur** Windows 11 · Python 3.12.10 · PyInstaller 6.22.3 · tkinterdnd2 0.7.0
> (25 tests unitaires, smoke test de l'interface clair/sombre, historique local,
> dialogue de démarrage, arrêt/relance réelle d'Ollama, analyse statistique pandas/NumPy,
> build et lancement de l'exe).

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
- **Arrêt d'Ollama depuis l'interface** : bouton *Arrêter Ollama* (rouge, actif
  lorsque le serveur local est connecté) qui arrête proprement l'instance locale
  sans fermer myIA. Les discussions restent enregistrées ; *Démarrer Qwen /
  Ollama* permet de la relancer. L'app refuse de tuer un processus qui n'est pas
  Ollama.
- **Instance déjà lancée au démarrage** : si Ollama/Qwen tourne déjà, myIA prévient
  et propose soit de s'y connecter directement, soit de l'arrêter puis de le
  relancer pour repartir d'un état propre. Le choix peut être mémorisé
  (`startup_policy`) et l'arrêt refuse de tuer un processus qui n'est pas Ollama.
- **Nouvelle discussion / historique local** : le bouton *Nouvelle discussion*
  (`Ctrl+N`) démarre un échange vierge sans supprimer les précédents. Chaque
  discussion est enregistrée automatiquement dans `%APPDATA%\myIA\conversations`
  (un fichier JSON par conversation, écriture atomique). La fenêtre *Historique*
  (`Ctrl+H`) permet d'ouvrir, renommer et supprimer les discussions ; les fichiers
  joints sont restaurés avec leur contexte. Les discussions restent sur le PC
  jusqu'à suppression manuelle.
- **Mode nuit** : bouton *Mode nuit / Mode clair* (ou `Ctrl+D`), palette complète
  appliquée à l'interface et mémorisée dans la configuration.
- **Sélection du modèle** : liste déroulante alimentée automatiquement par les
  manifestes Ollama locaux (même serveur arrêté) puis par `ollama list`. Si le
  modèle configuré est absent et qu'un modèle Qwen est installé, il est
  sélectionné automatiquement ; l'utilisateur n'a rien à saisir. En cas de
  plusieurs modèles, un simple clic dans la liste suffit.
- **Démarrage d'Ollama robuste** : si l'adresse configurée ne répond plus mais
  qu'Ollama écoute sur `http://127.0.0.1:11434`, myIA corrige automatiquement le
  port. Un port occupé par un autre programme est signalé avec le PID, et le
  journal `%APPDATA%\myIA\ollama-serve.log` aide à diagnostiquer un échec.
- **Téléchargement d'un modèle** : bouton *Télécharger le modèle* (`/api/pull`)
  avec progression dans la barre de statut.
- **Chat en streaming** : `/api/chat` en streaming, exécuté dans un thread dédié,
  rendu progressif dans la conversation. `Ctrl+Entrée` pour envoyer, `Échap` ou le
  bouton rouge *Arrêter* pour interrompre la génération.
- **Animation « IA en réflexion »** : pendant l'attente de la première réponse,
  un indicateur animé (`⠋ Qwen réfléchit...`) s'affiche dans la conversation puis
  disparaît dès que le texte commence à arriver.
- **Analyse statistique locale** : bouton *Analyse statistique (CSV / Excel)* pour
  calculer des statistiques descriptives sur les fichiers tabulaires joints
  (lignes, colonnes, valeurs manquantes, moyenne/médiane/écart-type/quartiles,
  modalités principales, corrélations notables). Les calculs sont faits avec
  **pandas** et **NumPy** sur la machine, sans envoi de données.
- **Copier** la conversation et voir les statistiques de génération (durée, débit).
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
│   ├── history.py           # conversations JSON locales + écriture atomique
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

1. **Démarrer** : les modèles déjà téléchargés apparaissent immédiatement dans la
   liste déroulante, même avant le démarrage d'Ollama. Cliquez sur **Démarrer Qwen /
   Ollama** : l'indicateur passe à *Prêt / Connecté* et la liste est actualisée. Si
   le serveur tourne déjà, l'app le détecte et demande s'il faut l'utiliser tel quel
   ou l'arrêter/relancer.
2. **Choisir le modèle** : sélectionnez-le dans la liste déroulante. Le modèle
   configuré est restauré au lancement ; s'il a disparu, myIA choisit
   automatiquement un modèle Qwen installé. Le choix est mémorisé.
3. **Discuter** : saisissez un message puis `Ctrl+Entrée` (ou *Envoyer*).
   La réponse s'affiche en streaming ; le bouton *Arrêter* / `Échap` interrompt.
4. **Joindre des fichiers** : glissez-les sur la fenêtre (ou cliquez sur la zone
   *Glissez-déposez* / *Parcourir…*). Double-cliquez sur une ligne pour l'aperçu,
   *Retirer* / *Tout retirer* pour modifier le contexte.
5. **Analyser** : posez la question (« Résume ce PDF », « Explique ce code »,
   « Quelles anomalies dans ce CSV ? »). Les fichiers joints restent dans le
   contexte tant qu'ils ne sont pas retirés, ce qui permet les questions de suivi.
6. **Statistiques** : pour un fichier CSV/TSV/Excel joint, cliquez sur
   **Analyse statistique (CSV / Excel)**. myIA calcule localement un rapport
   (pandas + NumPy) que vous pouvez copier ou insérer directement dans le message
   pour demander une interprétation au modèle.
7. **Retrouver un échange** : bouton *Historique* (`Ctrl+H`) → sélectionnez une
   conversation → *Ouvrir*. Elle est rechargée avec ses messages et ses fichiers ;
   vous pouvez la renommer ou la supprimer.
8. **Changer d'apparence** : bouton *Mode nuit* (`Ctrl+D`). Le choix est conservé
   au prochain lancement.
9. **Télécharger un modèle** : saisissez son nom puis *Télécharger le modèle*
   (nécessite un serveur Ollama démarré et une connexion Internet). Le modèle
   rejoint ensuite automatiquement la liste déroulante.

### Raccourcis

| Raccourci | Action |
|---|---|
| `Ctrl+Entrée` | Envoyer le message |
| `Échap` | Interrompre la génération |
| `F5` | Actualiser la liste des modèles |
| `Ctrl+H` | Ouvrir l'historique des conversations |
| `Ctrl+N` | Nouvelle discussion (l'ancienne reste dans l'historique local) |
| `Ctrl+D` | Basculer mode clair / mode nuit |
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
  "max_history_chars": 8000,
  "theme": "light",
  "startup_policy": "ask"
}
```

| Clé | Rôle |
|---|---|
| `model` | modèle par défaut (nom exact `ollama list`, sélectionnable dans la liste) |
| `host` | URL de l'API Ollama (locale par défaut ; corrigée automatiquement si le port local est erroné) |
| `temperature` | créativité, 0 → 2 |
| `num_ctx` | taille de contexte du modèle (tokens) |
| `max_file_chars` | troncature appliquée à **chaque** fichier |
| `max_total_context_chars` | budget total des fichiers joints |
| `max_history_messages` / `max_history_chars` | limite de l'historique **envoyé au modèle** |
| `theme` | `light` ou `dark` (mode nuit) |
| `startup_policy` | `ask` (demander), `use` (utiliser l'instance existante) ou `restart` (arrêter/relancer) |

> L'historique **affiché et enregistré** n'est pas limité par
> `max_history_messages` : seules les dernières lignes sont envoyées au modèle.
> Les conversations sont stockées dans `%APPDATA%\myIA\conversations\`.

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
  --hidden-import pandas ^
  --hidden-import numpy ^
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
   secondes, la liste des modèles se remplir, et un dialogue proposer d'utiliser
   l'instance existante ou de l'arrêter/relancer. Choisissez *Utiliser* pour ne
   rien interrompre ; l'option *Se souvenir* évite le dialogue au prochain lancement.
4. **Ollama arrêté** : quittez Ollama (icône de la barre des tâches → *Quit*),
   lancez `myIA.exe`, cliquez sur *Démarrer Qwen / Ollama* → l'état doit devenir
   *Prêt / Connecté* sans figer la fenêtre.
5. **Chat** : envoyez « Bonjour, réponds en une phrase », vérifiez le streaming.
6. **Interruption** : lancez une réponse longue puis *Échap* → la génération
   s'arrête, l'interface reste utilisable.
7. **Glisser-déposer** : déposez un `.txt`, un `.csv`, un `.pdf` → les lignes
   apparaissent avec type/taille/état ; double-cliquez pour l'aperçu ; posez une
   question sur le contenu.
8. **Historique** : après quelques messages, ouvrez *Historique* (`Ctrl+H`),
   vérifiez la présence de la conversation, renommez-la, rouvrez-la. Fermez myIA,
   relancez-le : elle doit toujours être là. Vérifiez le dossier
   `%APPDATA%\myIA\conversations`.
9. **Mode nuit** : cliquez sur *Mode nuit* (`Ctrl+D`), vérifiez la lisibilité de
   toutes les zones (barre d'outils, listes, champ de saisie, conversation).
   Relancez l'app : le thème doit être conservé.
10. **Erreurs** : renommez temporairement le modèle demandé (`qwen2.5:7b` →
    `modele-inexistant`) → message explicite avec la commande `ollama pull`.
11. **Droits** : testez depuis un compte Windows standard (écriture dans
    `%APPDATA%\myIA`).
12. **Machine propre** : copiez uniquement `myIA.exe` sur un PC **sans Python** ;
    Ollama doit y être installé séparément.
13. **Journal** : en cas de crash, consultez `%APPDATA%\myIA\myia.log`.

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
| `ollama serve` échoue / port occupé | Une instance tourne déjà : myIA la détecte au démarrage et propose de l'utiliser ou de l'arrêter/relancer. Si un **autre** programme occupe le port 11434, l'app refuse de le tuer et affiche son PID. Consultez aussi `%APPDATA%\myIA\ollama-serve.log`. |
| Les modèles n'apparaissent pas | myIA lit `%USERPROFILE%\.ollama\models\manifests` (ou `%OLLAMA_MODELS%`) : vérifiez que le modèle est bien téléchargé (`ollama list`). Après un téléchargement, cliquez sur *Actualiser* (`F5`). |
| Historique introuvable / illisible | Vérifiez `%APPDATA%\myIA\conversations` (droits d'écriture, antivirus). Un fichier JSON corrompu est ignoré sans cacher les autres conversations. |
| Mode nuit partiellement clair | Les thèmes natifs Windows (`vista`) peuvent ignorer certaines couleurs ttk ; myIA bascule sur `clam` en mode sombre. Fermez puis relancez si un élément reste mal stylé. |
| Le modèle est introuvable | Choisissez-le dans la liste déroulante (les modèles installés sont détectés automatiquement). Si le nom a été saisi à la main, il doit être exact (`qwen2.5:7b`, pas `qwen2.5` si seul `:7b` est installé). Le bouton *Télécharger le modèle* ou `ollama pull …` corrige. |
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
- `pandas` + `numpy` — analyse statistique locale des CSV/TSV/Excel (calculs
  vectorisés, descriptifs numériques/catégoriels).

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
- **L'historique est persisté localement** dans `%APPDATA%\myIA\conversations`
  (messages, texte des fichiers joints, modèle). Il n'est jamais envoyé au cloud,
  mais il reste lisible par tout utilisateur du compte Windows : supprimez les
  fichiers si les échanges sont sensibles.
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
