<?php
/**
 * Plugin Name:       Simulateur Parquet
 * Description:       Intègre le simulateur de pose de parquet dans vos pages avec le shortcode [simulateur_parquet].
 * Version:           1.0.1
 * Requires at least: 6.0
 * Requires PHP:      7.4
 * Author:            La Nation du Web
 * License:           GPL-2.0-or-later
 * License URI:       https://www.gnu.org/licenses/gpl-2.0.html
 * Text Domain:       simulateur-parquet
 *
 * Le simulateur s'affiche dans une iframe servie par son propre serveur (backend Python).
 * Ce plugin ne contient aucun secret, n'envoie aucune photo et ne charge aucun script distant :
 * la photo du visiteur part directement du simulateur vers son serveur d'analyse.
 */

defined( 'ABSPATH' ) || exit;

define( 'SPQ_VERSION', '1.0.1' );
define( 'SPQ_OPTION', 'spq_settings' );
define( 'SPQ_PAGE_PATH', '/tools/product-concept.html' );

/** Réglages par défaut. Toute valeur lue passe par spq_settings(), donc par la validation. */
function spq_defaults() {
	return array(
		'url'           => '',
		'height'        => 720,  // px, ordinateur
		'mobile_height' => 88,   // % de la hauteur d'écran, mobile
		'max_width'     => 0,    // px, 0 = toute la largeur
		'radius'        => 12,   // px
		'lazy'          => 1,
		'fullscreen'    => 1,
		'open_link'     => 1,
		'title'         => 'Simulateur de parquet',
	);
}

/** Entier borné. */
function spq_int( $value, $min, $max, $fallback ) {
	if ( ! is_numeric( $value ) ) {
		return $fallback;
	}
	return max( $min, min( $max, (int) $value ) );
}

/** Hôte de développement local, seul cas où http:// est accepté. */
function spq_is_local_host( $host ) {
	$host = strtolower( (string) $host );
	return in_array( $host, array( 'localhost', '127.0.0.1', '[::1]', '::1' ), true )
		|| (bool) preg_match( '/\.(localhost|local|test)$/', $host );
}

/**
 * Adresse du simulateur → origine canonique `https://hôte[:port]`, ou '' si refusée.
 * Un chemin éventuel (ex. /tools/product-concept.html) est ignoré : seule l'origine compte.
 */
function spq_normalize_origin( $raw ) {
	$raw = trim( (string) $raw );
	if ( '' === $raw || preg_match( '/[\s"\'<>`*;]/', $raw ) ) {
		return '';
	}
	$parts = wp_parse_url( $raw );
	if ( ! is_array( $parts ) || empty( $parts['scheme'] ) || empty( $parts['host'] ) ) {
		return '';
	}
	$scheme = strtolower( $parts['scheme'] );
	$host   = strtolower( $parts['host'] );
	if ( isset( $parts['user'] ) || isset( $parts['pass'] ) || isset( $parts['query'] ) || isset( $parts['fragment'] ) ) {
		return '';
	}
	if ( 'https' !== $scheme && ! ( 'http' === $scheme && spq_is_local_host( $host ) ) ) {
		return '';
	}
	if ( ! preg_match( '/^(\[[0-9a-f:]+\]|[a-z0-9.-]+)$/', $host ) ) {
		return '';
	}
	$port    = isset( $parts['port'] ) ? (int) $parts['port'] : 0;
	$default = 'https' === $scheme ? 443 : 80;
	return $scheme . '://' . $host . ( $port && $port !== $default ? ':' . $port : '' );
}

/** Identifiant de produit du catalogue (même règle que le simulateur). */
function spq_product_id( $value ) {
	$value = (string) $value;
	return preg_match( '/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/', $value ) ? $value : '';
}

/** Validation complète des réglages (enregistrement ET lecture). */
function spq_sanitize( $input ) {
	$d   = spq_defaults();
	$in  = is_array( $input ) ? $input : array();
	$out = array();

	$raw_url    = isset( $in['url'] ) ? wp_unslash( $in['url'] ) : '';
	$out['url'] = spq_normalize_origin( $raw_url );
	if ( '' !== trim( (string) $raw_url ) && '' === $out['url'] && function_exists( 'add_settings_error' ) ) {
		add_settings_error(
			SPQ_OPTION,
			'spq_url',
			__( 'Adresse du simulateur refusée : utilisez https://votre-simulateur.exemple (http:// n’est accepté que pour un serveur local).', 'simulateur-parquet' )
		);
	}
	$out['height']        = spq_int( isset( $in['height'] ) ? $in['height'] : null, 400, 1400, $d['height'] );
	$out['mobile_height'] = spq_int( isset( $in['mobile_height'] ) ? $in['mobile_height'] : null, 50, 100, $d['mobile_height'] );
	$mw                   = spq_int( isset( $in['max_width'] ) ? $in['max_width'] : null, 0, 2400, $d['max_width'] );
	$out['max_width']     = ( $mw > 0 && $mw < 320 ) ? 320 : $mw;
	$out['radius']        = spq_int( isset( $in['radius'] ) ? $in['radius'] : null, 0, 32, $d['radius'] );
	foreach ( array( 'lazy', 'fullscreen', 'open_link' ) as $flag ) {
		$out[ $flag ] = empty( $in[ $flag ] ) ? 0 : 1;
	}
	$title        = isset( $in['title'] ) ? sanitize_text_field( wp_unslash( $in['title'] ) ) : '';
	$out['title'] = '' !== $title ? mb_substr( $title, 0, 120 ) : $d['title'];
	return $out;
}

/** Réglages enregistrés, revalidés à chaque lecture. */
function spq_settings() {
	$saved = get_option( SPQ_OPTION, array() );
	return spq_sanitize( array_merge( spq_defaults(), is_array( $saved ) ? $saved : array() ) );
}

/** Origine de CE site, celle qui doit figurer dans PPAI_EMBED_ORIGINS du simulateur. */
function spq_site_origin() {
	$parts = wp_parse_url( home_url( '/' ) );
	if ( ! is_array( $parts ) || empty( $parts['host'] ) ) {
		return '';
	}
	$scheme = isset( $parts['scheme'] ) ? strtolower( $parts['scheme'] ) : 'https';
	$port   = isset( $parts['port'] ) ? (int) $parts['port'] : 0;
	// Port par défaut omis : le navigateur annonce `https://site.fr`, jamais `https://site.fr:443`.
	$default = 'https' === $scheme ? 443 : 80;
	return $scheme . '://' . strtolower( $parts['host'] ) . ( $port && $port !== $default ? ':' . $port : '' );
}

require_once __DIR__ . '/includes/admin.php';
require_once __DIR__ . '/includes/shortcode.php';

/** Lien « Réglages » dans la liste des extensions. */
add_filter(
	'plugin_action_links_' . plugin_basename( __FILE__ ),
	function ( $links ) {
		$url = admin_url( 'options-general.php?page=simulateur-parquet' );
		array_unshift( $links, '<a href="' . esc_url( $url ) . '">' . esc_html__( 'Réglages', 'simulateur-parquet' ) . '</a>' );
		return $links;
	}
);
