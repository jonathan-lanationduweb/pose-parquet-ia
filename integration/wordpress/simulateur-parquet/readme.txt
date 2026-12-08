=== Simulateur Parquet ===
Tags: parquet, simulateur, iframe, shortcode
Requires at least: 6.0
Tested up to: 7.1
Requires PHP: 7.4
Stable tag: 1.0.1
License: GPLv2 or later
License URI: https://www.gnu.org/licenses/gpl-2.0.html

Affiche le simulateur de pose de parquet dans vos pages avec le shortcode [simulateur_parquet].

== Description ==

Le simulateur permet au visiteur d'importer la photo de sa pièce et d'y voir le parquet posé.
Il est servi par son propre serveur (backend Python, à héberger séparément) et s'affiche dans une
iframe. Le plugin :

* ne contient aucun secret et ne charge aucun script distant dans vos pages ;
* n'envoie aucune photo : la photo part du simulateur vers SON serveur, jamais vers WordPress ;
* n'a aucun attribut d'adresse dans le shortcode : seul l'administrateur choisit le serveur.

== Installation ==

1. Extensions → Ajouter → Téléverser une extension → choisir le fichier ZIP → Activer.
2. Réglages → Simulateur parquet : saisir l'adresse HTTPS du simulateur.
3. Sur le serveur du simulateur, ajouter l'origine de ce site (affichée dans la page de réglages)
   à la variable PPAI_EMBED_ORIGINS, puis redémarrer le service.
4. Cliquer « Tester la connexion ».
5. Insérer [simulateur_parquet] dans une page.

== Shortcode ==

[simulateur_parquet]
[simulateur_parquet hauteur="800" hauteur_mobile="90" largeur_max="1200" produit="CHENF36015" titre="Essayez nos parquets"]

* hauteur : px sur ordinateur (400 à 1400)
* hauteur_mobile : % de la hauteur d'écran sur mobile (50 à 100)
* largeur_max : px (0 = toute la largeur)
* produit : référence du parquet affiché à l'ouverture
* titre : titre accessible de l'iframe

Plusieurs shortcodes peuvent figurer sur la même page.

== Événements JavaScript (facultatif) ==

Chaque bloc .spq-embed émet des événements DOM `simulateur-parquet:ready`,
`simulateur-parquet:product_selected`, `simulateur-parquet:analysis_completed`… (detail = données
publiques : identifiants et états, jamais de photo).

== Changelog ==

= 1.0.1 =
* Origine du site : le port par défaut (:443 / :80) n’est plus ajouté, l’iframe est donc bien reconnue par le simulateur.
* Simulateur (côté serveur) : l’événement READY n’arrive plus qu’une fois le parquet demandé affiché ; une commande envoyée à READY n’est plus écrasée.

= 1.0.0 =
* Première version : shortcode, réglages, diagnostic de connexion, plusieurs simulateurs par page.
