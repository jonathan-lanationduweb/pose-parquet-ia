<?php
/**
 * Shortcode [simulateur_parquet].
 *
 * Attributs (tous facultatifs, tous validés) :
 *   hauteur="720"          hauteur sur ordinateur, en px (400–1400)
 *   hauteur_mobile="88"    hauteur sur mobile, en % de l'écran (50–100)
 *   largeur_max="1200"     largeur maximale en px (0 = toute la largeur)
 *   produit="CHENF36015"   parquet affiché à l'ouverture
 *   titre="…"              titre accessible de l'iframe
 *
 * Il n'existe volontairement AUCUN attribut d'adresse : seul l'administrateur choisit le serveur
 * du simulateur (Réglages → Simulateur parquet). Un auteur de page ne peut pas envoyer les photos
 * des visiteurs vers un autre serveur.
 */

defined( 'ABSPATH' ) || exit;

add_action(
	'wp_enqueue_scripts',
	function () {
		$base = plugin_dir_url( __DIR__ );
		wp_register_style( 'simulateur-parquet', $base . 'assets/simulateur-parquet.css', array(), SPQ_VERSION );
		wp_register_script( 'simulateur-parquet', $base . 'assets/simulateur-parquet.js', array(), SPQ_VERSION, true );
		if ( function_exists( 'wp_script_add_data' ) ) {
			wp_script_add_data( 'simulateur-parquet', 'strategy', 'defer' );
		}
	}
);

add_shortcode( 'simulateur_parquet', 'spq_shortcode' );

function spq_shortcode( $atts ) {
	$s    = spq_settings();
	$atts = shortcode_atts(
		array(
			'hauteur'        => $s['height'],
			'hauteur_mobile' => $s['mobile_height'],
			'largeur_max'    => $s['max_width'],
			'produit'        => '',
			'titre'          => $s['title'],
		),
		is_array( $atts ) ? $atts : array(),
		'simulateur_parquet'
	);

	if ( '' === $s['url'] ) {
		if ( current_user_can( 'manage_options' ) ) {
			return '<p class="spq-admin-notice">' . esc_html__( 'Simulateur parquet : renseignez l’adresse du simulateur dans Réglages → Simulateur parquet. (Message visible par les administrateurs seulement.)', 'simulateur-parquet' ) . '</p>';
		}
		return '';
	}

	$height        = spq_int( $atts['hauteur'], 400, 1400, $s['height'] );
	$mobile_height = spq_int( $atts['hauteur_mobile'], 50, 100, $s['mobile_height'] );
	$max_width     = spq_int( $atts['largeur_max'], 0, 2400, $s['max_width'] );
	$product       = spq_product_id( $atts['produit'] );
	$title         = sanitize_text_field( $atts['titre'] );
	if ( '' === $title ) {
		$title = $s['title'];
	}

	static $instance = 0;
	++$instance;
	$id = 'spq-' . $instance;

	$args = array(
		'retailerId' => 'demo',
		'catalogId'  => 'default',
		'locale'     => 'fr-FR',
		'mode'       => 'inline',
	);
	$parent = spq_site_origin();
	if ( '' !== $parent ) {
		$args['parentOrigin'] = $parent;
	}
	if ( '' !== $product ) {
		$args['productId'] = $product;
	}
	$src      = add_query_arg( array_map( 'rawurlencode', $args ), $s['url'] . SPQ_PAGE_PATH );
	$open_url = add_query_arg( array_map( 'rawurlencode', array_diff_key( $args, array( 'parentOrigin' => 1, 'mode' => 1 ) ) ), $s['url'] . SPQ_PAGE_PATH );

	wp_enqueue_style( 'simulateur-parquet' );
	wp_enqueue_script( 'simulateur-parquet' );

	$style = sprintf(
		'--spq-h:%dpx;--spq-mh:%ddvh;--spq-mh-fallback:%dvh;--spq-mw:%s;--spq-r:%dpx;',
		$height,
		$mobile_height,
		$mobile_height,
		$max_width > 0 ? $max_width . 'px' : '100%',
		$s['radius']
	);

	ob_start();
	?>
	<div class="spq-embed" id="<?php echo esc_attr( $id ); ?>" style="<?php echo esc_attr( $style ); ?>"
		data-spq-origin="<?php echo esc_attr( $s['url'] ); ?>"
		data-spq-fullscreen="<?php echo $s['fullscreen'] ? '1' : '0'; ?>">
		<div class="spq-frame">
			<iframe
				src="<?php echo esc_url( $src ); ?>"
				title="<?php echo esc_attr( $title ); ?>"
				<?php echo $s['lazy'] ? 'loading="lazy"' : ''; ?>
				allow="fullscreen; clipboard-write; web-share"
				allowfullscreen
				referrerpolicy="strict-origin-when-cross-origin"
				sandbox="allow-scripts allow-same-origin allow-downloads allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals"></iframe>
			<div class="spq-status" role="status" aria-live="polite">
				<span class="spq-status-text"><?php esc_html_e( 'Ouverture du simulateur…', 'simulateur-parquet' ); ?></span>
			</div>
		</div>
		<?php if ( $s['open_link'] || $s['fullscreen'] ) : ?>
		<p class="spq-actions">
			<?php if ( $s['fullscreen'] ) : ?>
				<button type="button" class="spq-fullscreen" hidden><?php esc_html_e( 'Plein écran', 'simulateur-parquet' ); ?></button>
			<?php endif; ?>
			<?php if ( $s['open_link'] ) : ?>
				<a class="spq-open" href="<?php echo esc_url( $open_url ); ?>" target="_blank" rel="noopener noreferrer"><?php esc_html_e( 'Ouvrir le simulateur dans un nouvel onglet', 'simulateur-parquet' ); ?></a>
			<?php endif; ?>
		</p>
		<?php endif; ?>
	</div>
	<?php
	return trim( ob_get_clean() );
}
