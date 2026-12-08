# Intégrer le simulateur sur un site web ou WordPress

Ce document couvre trois choses :

1. héberger le service Python ;
2. intégrer le simulateur par iframe sur n'importe quel site ;
3. installer le plugin WordPress `simulateur-parquet`.

État au 04/12/2026 :

| Élément | État |
|---|---|
| Plugin WordPress (ZIP) | **Installable.** Testé depuis le ZIP sur le WordPress local `pose-parquet-dev`. |
| Intégration iframe (widget + plugin) | **Testée** en local, d'une origine à une autre (Chrome). |
| Service hébergé en HTTPS | **Non fait.** Aucun serveur public n'existe ; tout ce qui suit décrit ce qu'il faut monter. |

---

## 1. Architecture

```
Site du marchand (WordPress ou autre)        Serveur du simulateur (HTTPS)
┌──────────────────────────────┐             ┌─────────────────────────────────────┐
│ [simulateur_parquet]         │   iframe    │ /tools/product-concept.html         │
│  ou <script widget.js>  ─────┼────────────▶│ /web/…  (code du visualiseur)       │
│                              │◀─ messages ─│ /v1/analyze-room  (photo → analyse) │
│                              │ postMessage │ /v1/photo-transfers (QR téléphone)  │
└──────────────────────────────┘ (origines   │ /v1/embed-config  (liste des sites) │
                                  listées)   └─────────────────────────────────────┘
```

- **Envoi des photos.** La photo du visiteur part du simulateur, dans l'iframe, vers le serveur du simulateur. Elle ne passe jamais par WordPress ni par le site hôte.
- **Choix du serveur.** Le site hôte ne peut pas changer l'adresse d'analyse : aucun paramètre d'URL, aucun attribut de shortcode ni aucun message ne modifie `apiBase`. Les cas réseau sont vérifiés par `tools/api-exfil.check.mjs`.
- **Liste des sites autorisés.** Une seule liste, côté serveur : `PPAI_EMBED_ORIGINS`. Elle produit deux choses :
  - l'en-tête `Content-Security-Policy: frame-ancestors 'self' <origines>`, posé uniquement sur la page du simulateur. Le navigateur refuse l'affichage partout ailleurs, et toutes les autres réponses gardent `X-Frame-Options: DENY` ;
  - la liste des origines avec lesquelles l'iframe échange des messages (`GET /v1/embed-config`). Le paramètre `parentOrigin` de l'URL sert à **désigner** une origine de la liste, jamais à en **ajouter** une.
- **Lien du QR code.** Il pointe toujours vers le serveur du simulateur : le serveur refuse une origine qui n'est pas la sienne (erreur 422).

---

## 2. Héberger le service Python

### 2.1 Prérequis

- Une machine Linux (VM ou serveur dédié) d'au moins 4 vCPU et 8 Go de RAM. L'analyse tourne sur CPU ; un GPU l'accélère.
- Python 3.12, et le dépôt **avec les poids de modèles** déjà présents sur le poste de développement : segmentation et profondeur.
  - **Attention :** le `Dockerfile` actuel ne copie que `app/`. Il ne contient ni `tools/` ni `web/` ni les modèles : il ne suffit pas pour le simulateur complet.
- Un nom de domaine et un certificat TLS (Caddy l'obtient automatiquement).

### 2.2 Variables d'environnement

| Variable | Valeur | Rôle |
|---|---|---|
| `PPAI_EMBED_ORIGINS` | `https://www.magasin.fr,https://boutique.magasin.fr` | Sites autorisés à afficher le simulateur. HTTPS obligatoire hors poste local, sans chemin ni joker. Une entrée invalide **empêche le démarrage**. |
| `PPAI_PUBLIC_URL` | `https://simulateur.magasin.fr` | Adresse publique utilisée dans les QR codes. Elle doit être **l'adresse même du serveur**. |
| `PPAI_MAX_ACTIVE_UPLOADS` | `4` (défaut) | Analyses traitées ou en attente en même temps. Au-delà : réponse 429 « très sollicité », sans garder la photo. Les envois trop gros sont refusés avant lecture, et aucune photo n'est écrite sur le disque. |
| `PPAI_RATE_LIMIT` | `true` (défaut) | Limite d'envois par personne (adresse IP), sur une fenêtre glissante : 30 analyses / 10 min, 60 calculs de pose / 10 min, 10 photos conservées / h, 30 suppressions / h, 20 QR codes / h, 20 envois depuis le téléphone / h. Au-delà : réponse 429 « Trop de demandes depuis votre connexion. Réessayez dans X minutes. » |
| `PPAI_RATE_LIMIT_SCALE` | `1` (défaut) | Multiplie tous ces quotas (par ex. `3` pour une borne en magasin partagée par beaucoup de clients). |
| `PPAI_RATE_LIMIT_CLIENT_HEADER` | vide (défaut) | Derrière un proxy, en-tête portant l'adresse du visiteur : `cf-connecting-ip` (Cloudflare, posé automatiquement par `lancer-avec-telephone.ps1`) ou `x-forwarded-for` (nginx, Caddy). Lu seulement si la connexion vient d'un proxy de confiance. **Sans ce réglage derrière un proxy, tous les visiteurs partagent le même quota.** |
| `PPAI_RATE_LIMIT_TRUSTED_PROXIES` | `127.0.0.1/32,::1/128` | Adresses des proxys de confiance. À élargir seulement si le proxy tourne sur une autre machine. |
| `PPAI_FORCE_HTTPS` | `false` (défaut) ; **`true` en production** | Redirige tout `http://` vers `https://` (301 pour une page, 308 pour un envoi, dont le corps n'est jamais lu) et envoie `Strict-Transport-Security`. Sans effet sur `localhost` / `127.0.0.1` et `/health`. Derrière un proxy, le protocole vient de `X-Forwarded-Proto`, lu seulement depuis un proxy de confiance (`PPAI_RATE_LIMIT_TRUSTED_PROXIES`). |
| `PPAI_HSTS_MAX_AGE` | `31536000` (un an) | Durée HSTS. Lors d'une première mise en ligne, commencer à `300` (5 min) puis passer à un an une fois le HTTPS confirmé. |
| `PPAI_CANONICAL_HOST` | vide (défaut) | Adresse officielle du simulateur, sans `https://` ni `/` (ex. `www.simulateur.fr` ou `simulateur.fr`). La variante avec ou sans `www` y est redirigée en une seule étape (et en `https` si `PPAI_FORCE_HTTPS`). Les autres noms (tunnel de test, adresse interne) ne sont pas touchés. Le DNS et le certificat doivent couvrir les deux variantes. Une valeur invalide arrête le service au démarrage. |
| `PPAI_DEV_SERVE_STATIC` | `1` | Sert `tools/` et `web/` depuis le processus (voir 2.4). |
| Profil produit | *(automatique)* | `python -m scripts.product_dev` applique les mêmes réglages qu'en local. |

**Avant toute exposition publique**, retirer la valeur `PPAI_PUBLIC_URL` du `.env` de développement : elle pointe vers un tunnel temporaire. Fermer aussi tout tunnel de développement encore ouvert.

### 2.3 Lancement

```bash
cd /srv/pose-parquet-ai
python3.12 -m venv .venv && .venv/bin/pip install -e .
export PPAI_EMBED_ORIGINS="https://www.magasin.fr"
export PPAI_PUBLIC_URL="https://simulateur.magasin.fr"
export PPAI_DEV_SERVE_STATIC=1
.venv/bin/python -m scripts.product_dev --port 8000      # écoute 127.0.0.1:8000
```

`product_dev` accepte aussi `--embed-origin URL` (option répétable), validée de la même façon que la variable.

Pour un service permanent, créer une unité systemd. Elle lance la même commande, sous un utilisateur dédié, avec `Restart=always`.

### 2.4 Reverse proxy HTTPS (Caddy)

```caddy
simulateur.magasin.fr {
    encode gzip
    # Pages et fichiers de développement à ne pas publier.
    @prive path /docs* /redoc* /openapi.json /tools/*.check.mjs /tools/*.audit.mjs /tools/*.bench.mjs
    respond @prive 404
    request_body max_size 20MB
    reverse_proxy 127.0.0.1:8000
}
```

- **En-têtes de sécurité.** C'est le service lui-même qui pose `X-Frame-Options`, `frame-ancestors`, `nosniff` et `Referrer-Policy`. **Le proxy ne doit ni les supprimer ni les écraser.**
- **Variante nginx.** Si nginx sert directement `tools/` et `web/`, il doit reproduire exactement ces en-têtes :

```nginx
location = /tools/product-concept.html {
    add_header Content-Security-Policy "frame-ancestors 'self' https://www.magasin.fr" always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy no-referrer always;
}
location /web/integration/ { add_header Access-Control-Allow-Origin "*" always; }   # widget.js (modules publics)
location / { add_header X-Frame-Options DENY always; proxy_pass http://127.0.0.1:8000; }
```

### 2.5 Vérification du service

```bash
curl -sI https://simulateur.magasin.fr/tools/product-concept.html | grep -i -E "frame|content-security"
curl -s  https://simulateur.magasin.fr/v1/embed-config       # {"parentOrigins":["https://www.magasin.fr"]}
curl -s  https://simulateur.magasin.fr/health
```

---

### 2.6 Photos conservées avec consentement (option, désactivée par défaut)

Par défaut, **aucune photo n'est conservée**. L'option permet au visiteur qui le souhaite de laisser sa photo au magasin pour préparer un devis.

**Côté visiteur**
- Après l'import de sa photo : menu `⋯` → « Conserver ma photo pour mon devis ».
- La case de consentement est **décochée** par défaut ; le bouton reste inactif tant qu'elle ne l'est pas.
- Il reçoit un code `PQ-XXXX-XXXX` à donner au magasin, et la date de suppression automatique.
- Il peut supprimer sa photo à tout moment depuis la même fenêtre (le navigateur garde son code et sa clé de suppression, jamais la photo).

**Ce qui est gardé** : la photo réencodée **sans métadonnées** (GPS, appareil) et le parquet choisi. Aucune donnée de contact. La preuve du consentement (version du texte, date) est enregistrée.

**Sécurité**
- Chaque photo est chiffrée avant d'atteindre le disque (Fernet : AES + HMAC).
- Suppression automatique après la durée choisie, au démarrage puis chaque heure.
- **Aucune route web ne permet de lire une photo** : la consultation se fait sur le serveur, avec l'outil ci-dessous.
- Le dossier de stockage ne peut pas être placé dans un dossier servi (`tools/`, `web/`) : le service refuse de démarrer.

**Réglages**

| Variable | Valeur | Rôle |
|---|---|---|
| `PPAI_PHOTO_STORAGE` | `1` | Active l'option. Absent : rien n'est conservé, le bouton n'apparaît pas. |
| `PPAI_PHOTO_STORAGE_KEY` | clé de 44 caractères | Générée par `python -m scripts.photos_conservees cle`. **Hors Git.** Perdre la clé, c'est perdre les photos. |
| `PPAI_PHOTO_STORAGE_DIR` | `/srv/photos-conservees` | Dossier des fichiers chiffrés (défaut : `var/photos-conservees`, ignoré par Git). |
| `PPAI_PHOTO_RETENTION_DAYS` | `30` | Durée de conservation, de 1 à 365 jours. |
| `PPAI_PHOTO_STORAGE_MAX_ITEMS` | `2000` | Plafond ; au-delà, refus poli, rien n'est écrasé. |

**Consulter les photos (administrateur, sur le serveur)**

```bash
python -m scripts.photos_conservees liste
python -m scripts.photos_conservees exporter PQ-XXXX-XXXX /tmp/devis
python -m scripts.photos_conservees supprimer PQ-XXXX-XXXX
```

**RGPD** : mentionner l'option dans la politique de confidentialité du site : finalité (préparation du devis), durée, droit de suppression.

---

## 3. Intégration hors WordPress (une ligne par simulateur)

```html
<script src="https://simulateur.magasin.fr/web/integration/widget.js"
  data-retailer-id="demo" data-catalog-id="default" data-locale="fr-FR"
  data-mode="inline" data-product-id="CHENF39031"
  data-height="760px" data-mobile-height="88dvh" data-max-width="1200px"></script>
```

| Attribut | Valeurs acceptées |
|---|---|
| `data-height`, `data-mobile-height` | `px`, `vh`, `dvh` ou `svh` (le mode mobile s'applique sous 700 px de large). |
| `data-max-width` | `px` ou `%`. Toute autre valeur garde la valeur par défaut. |
| `data-mode` | `inline` (affiché tout de suite) ou `modal` (ouvert par `api.open()`). |

**Plusieurs simulateurs sur une page.** Chaque balise crée son propre simulateur, indépendant des autres. L'API de chacun est annoncée par l'événement `pose-parquet-widget-ready` (`event.detail`). `api.anchor` donne la balise `<script>` d'origine. Inscrire l'écouteur **avant** les balises du widget.

```js
window.addEventListener('pose-parquet-widget-ready', (e) => {
  const api = e.detail;
  api.on('PRODUCT_SELECTED', (p) => console.log(p.productId));
  // api.setProduct('CHENF36015'); api.setFavorites([...]); api.resetSession();
});
```

**Démonstration.** La page `integration/demo/index.html` intègre deux simulateurs dans un thème volontairement hostile. Pour la lancer :

```bash
python -m scripts.product_dev --embed-origin http://localhost:8140
python -m http.server 8140 --bind 127.0.0.1 --directory integration/demo
# ouvrir http://localhost:8140/
```

---

## 4. Plugin WordPress « Simulateur Parquet »

**Installation**

1. Extensions → Ajouter → Téléverser → `simulateur-parquet-1.0.1.zip` → Activer.
2. Réglages → Simulateur parquet :
   - saisir l'adresse **HTTPS** du simulateur (`https://simulateur.magasin.fr`) ;
   - régler les hauteurs, la largeur maximale, l'arrondi, le chargement différé, le bouton plein écran et le lien « nouvel onglet ».
3. Copier l'« origine de ce site » affichée sur la page dans `PPAI_EMBED_ORIGINS` du serveur, puis redémarrer le service.
4. Cliquer « Tester la connexion ». Le test vérifie que le serveur répond **et** que le site est bien autorisé.
5. Insérer `[simulateur_parquet]` dans une page.

**Shortcode**

```
[simulateur_parquet hauteur="800" hauteur_mobile="90" largeur_max="1200" produit="CHENF39031" titre="Essayez nos parquets"]
```

**Garanties**

- **Aucun attribut d'adresse.** Le shortcode n'en accepte pas : seul l'administrateur (`manage_options`) choisit le serveur, et l'adresse est revalidée à chaque lecture.
- **Valeurs bornées.** Les valeurs numériques sont limitées (hauteur 400 à 1400, hauteur mobile 50 à 100 %…). L'identifiant produit doit correspondre à `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`. Toutes les sorties sont échappées.
- **Styles limités au bloc.** Ils sont confinés à `.spq-embed`, qui neutralise les règles des thèmes sur `iframe`. Le script, sans dépendance, n'écoute que les messages venant de **sa** propre iframe et de l'origine configurée.
- **Simulateur injoignable.** Après 15 s sans réponse, le bloc affiche « Le simulateur est momentanément indisponible… » avec un bouton Réessayer. Le lien « Ouvrir dans un nouvel onglet » reste disponible.
- **Contenu du plugin.** Il ne contient aucun secret et ne charge aucun script distant dans les pages.
- **Désinstallation.** Elle supprime l'option `spq_settings`.

**Événements DOM** (facultatif) : `simulateur-parquet:ready`, `:product_selected`, `:analysis_completed`… Ils sont émis par le bloc `.spq-embed` concerné.

---

## 5. Limites connues

- **Navigateurs.** Seul Chrome (bureau et émulation mobile 390 px) a été testé. Firefox, Safari et iOS réels ne l'ont pas été.
- **Revendeur.** Il est fixé à `demo` / `default` (registre `web/integration/retailer-config.js`). Un vrai multi-revendeurs demande un registre côté serveur.
- **CSP.** Elle se limite à `frame-ancestors`. Le script de la page reste en ligne : aucune CSP `script-src` stricte n'est posée.
- **Fichiers statiques.** Ils passent par le montage `PPAI_DEV_SERVE_STATIC`, avec `Cache-Control: no-store` sur le code. Ce fonctionnement est correct mais non optimisé ; un CDN ou nginx serait préférable.
- **Iframes hors écran.** Chrome met en pause une iframe tierce hors écran. Une commande envoyée par l'hôte, par exemple `setProduct`, s'applique dès que le simulateur redevient visible.
- **Largeur dans WordPress.** Dans un thème à colonne étroite, la largeur du simulateur est celle de la colonne de contenu. Utiliser un modèle de page « pleine largeur » si nécessaire.
