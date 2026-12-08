<?php
/**
 * Réglages → Simulateur parquet. Réservé à `manage_options`.
 * L'API Settings de WordPress fournit le nonce et la vérification de capacité ;
 * toute valeur passe par spq_sanitize().
 */

defined( 'ABSPATH' ) || exit;

add_action(
	'admin_init',
	function () {
		register_setting(
			'spq_settings_group',
			SPQ_OPTION,
			array(
				'type'              => 'array',
				'sanitize_callback' => 'spq_sanitize',
				'default'           => spq_defaults(),
				'show_in_rest'      => false,
			)
		);
	}
);

add_action(
	'admin_menu',
	function () {
		add_options_page(
			__( 'Simulateur parquet', 'simulateur-parquet' ),
			__( 'Simulateur parquet', 'simulateur-parquet' ),
			'manage_options',
			'simulateur-parquet',
			'spq_render_settings_page'
		);
	}
);

/**
 * Diagnostic de connexion, fait par le serveur WordPress (admin seulement, adresse choisie par
 * l'admin) : le simulateur répond-il, et ce site figure-t-il dans sa liste d'intégration ?
 */
function spq_connection_report( $origin ) {
	$report = array(
		'reachable' => false,
		'allowed'   => null,
		'message'   => '',
	);
	if ( '' === $origin ) {
		return $report;
	}
	$args   = array(
		'timeout'     => 5,
		'redirection' => 0,
		'sslverify'   => ! spq_is_local_host( wp_parse_url( $origin, PHP_URL_HOST ) ),
	);
	$health = wp_remote_get( $origin . '/health', $args );
	if ( is_wp_error( $health ) || 200 !== wp_remote_retrieve_response_code( $health ) ) {
		$report['message'] = is_wp_error( $health ) ? $health->get_error_message() : 'HTTP ' . wp_remote_retrieve_response_code( $health );
		return $report;
	}
	$report['reachable'] = true;
	$config              = wp_remote_get( $origin . '/v1/embed-config', $args );
	if ( ! is_wp_error( $config ) && 200 === wp_remote_retrieve_response_code( $config ) ) {
		$data = json_decode( wp_remote_retrieve_body( $config ), true );
		if ( is_array( $data ) && isset( $data['parentOrigins'] ) && is_array( $data['parentOrigins'] ) ) {
			$report['allowed'] = in_array( spq_site_origin(), $data['parentOrigins'], true );
		}
	}
	return $report;
}

function spq_render_settings_page() {
	if ( ! current_user_can( 'manage_options' ) ) {
		return;
	}
	$s      = spq_settings();
	$site   = spq_site_origin();
	$report = isset( $_GET['spq_test'] ) && check_admin_referer( 'spq_test' ) ? spq_connection_report( $s['url'] ) : null; // phpcs:ignore WordPress.Security.NonceVerification
	$name   = SPQ_OPTION;
	?>
	<div class="wrap">
		<h1><?php esc_html_e( 'Simulateur parquet', 'simulateur-parquet' ); ?></h1>
		<p><?php esc_html_e( 'Insérez le simulateur dans une page ou un article avec le shortcode', 'simulateur-parquet' ); ?> <code>[simulateur_parquet]</code>.</p>

		<form method="post" action="options.php">
			<?php settings_fields( 'spq_settings_group' ); ?>
			<table class="form-table" role="presentation">
				<tr>
					<th scope="row"><label for="spq-url"><?php esc_html_e( 'Adresse du simulateur', 'simulateur-parquet' ); ?></label></th>
					<td>
						<input type="url" id="spq-url" class="regular-text" name="<?php echo esc_attr( $name ); ?>[url]" value="<?php echo esc_attr( $s['url'] ); ?>" placeholder="https://simulateur.votre-site.fr" required>
						<p class="description"><?php esc_html_e( 'Adresse HTTPS du serveur qui héberge le simulateur (backend Python). http:// n’est accepté que pour un serveur local de test.', 'simulateur-parquet' ); ?></p>
					</td>
				</tr>
				<tr>
					<th scope="row"><label for="spq-height"><?php esc_html_e( 'Hauteur sur ordinateur', 'simulateur-parquet' ); ?></label></th>
					<td><input type="number" id="spq-height" min="400" max="1400" step="10" name="<?php echo esc_attr( $name ); ?>[height]" value="<?php echo esc_attr( $s['height'] ); ?>"> px</td>
				</tr>
				<tr>
					<th scope="row"><label for="spq-mheight"><?php esc_html_e( 'Hauteur sur mobile', 'simulateur-parquet' ); ?></label></th>
					<td><input type="number" id="spq-mheight" min="50" max="100" name="<?php echo esc_attr( $name ); ?>[mobile_height]" value="<?php echo esc_attr( $s['mobile_height'] ); ?>"> <?php esc_html_e( '% de la hauteur de l’écran', 'simulateur-parquet' ); ?></td>
				</tr>
				<tr>
					<th scope="row"><label for="spq-mw"><?php esc_html_e( 'Largeur maximale', 'simulateur-parquet' ); ?></label></th>
					<td><input type="number" id="spq-mw" min="0" max="2400" step="10" name="<?php echo esc_attr( $name ); ?>[max_width]" value="<?php echo esc_attr( $s['max_width'] ); ?>"> px <span class="description"><?php esc_html_e( '(0 = toute la largeur du contenu)', 'simulateur-parquet' ); ?></span></td>
				</tr>
				<tr>
					<th scope="row"><label for="spq-radius"><?php esc_html_e( 'Arrondi des angles', 'simulateur-parquet' ); ?></label></th>
					<td><input type="number" id="spq-radius" min="0" max="32" name="<?php echo esc_attr( $name ); ?>[radius]" value="<?php echo esc_attr( $s['radius'] ); ?>"> px</td>
				</tr>
				<tr>
					<th scope="row"><label for="spq-title"><?php esc_html_e( 'Titre accessible', 'simulateur-parquet' ); ?></label></th>
					<td><input type="text" id="spq-title" class="regular-text" maxlength="120" name="<?php echo esc_attr( $name ); ?>[title]" value="<?php echo esc_attr( $s['title'] ); ?>">
					<p class="description"><?php esc_html_e( 'Lu par les lecteurs d’écran pour décrire le simulateur.', 'simulateur-parquet' ); ?></p></td>
				</tr>
				<tr>
					<th scope="row"><?php esc_html_e( 'Options d’affichage', 'simulateur-parquet' ); ?></th>
					<td>
						<label><input type="checkbox" name="<?php echo esc_attr( $name ); ?>[fullscreen]" value="1" <?php checked( $s['fullscreen'] ); ?>> <?php esc_html_e( 'Bouton « Plein écran »', 'simulateur-parquet' ); ?></label><br>
						<label><input type="checkbox" name="<?php echo esc_attr( $name ); ?>[open_link]" value="1" <?php checked( $s['open_link'] ); ?>> <?php esc_html_e( 'Lien « Ouvrir dans un nouvel onglet »', 'simulateur-parquet' ); ?></label><br>
						<label><input type="checkbox" name="<?php echo esc_attr( $name ); ?>[lazy]" value="1" <?php checked( $s['lazy'] ); ?>> <?php esc_html_e( 'Charger le simulateur seulement quand il devient visible', 'simulateur-parquet' ); ?></label>
					</td>
				</tr>
			</table>
			<?php submit_button(); ?>
		</form>

		<h2><?php esc_html_e( 'Autoriser ce site sur le simulateur', 'simulateur-parquet' ); ?></h2>
		<p><?php esc_html_e( 'Le serveur du simulateur n’accepte d’être affiché que sur les sites qu’il connaît. Ajoutez l’origine de ce site à sa variable PPAI_EMBED_ORIGINS :', 'simulateur-parquet' ); ?></p>
		<p><code><?php echo esc_html( $site ); ?></code></p>

		<?php if ( '' !== $s['url'] ) : ?>
			<p><a class="button" href="<?php echo esc_url( wp_nonce_url( admin_url( 'options-general.php?page=simulateur-parquet&spq_test=1' ), 'spq_test' ) ); ?>"><?php esc_html_e( 'Tester la connexion', 'simulateur-parquet' ); ?></a></p>
		<?php endif; ?>

		<?php if ( is_array( $report ) ) : ?>
			<?php if ( ! $report['reachable'] ) : ?>
				<div class="notice notice-error inline"><p><?php echo esc_html( sprintf( /* translators: %s: error */ __( 'Le simulateur ne répond pas (%s). Vérifiez l’adresse et que le serveur est démarré.', 'simulateur-parquet' ), $report['message'] ) ); ?></p></div>
			<?php elseif ( true === $report['allowed'] ) : ?>
				<div class="notice notice-success inline"><p><?php esc_html_e( 'Le simulateur répond et ce site est autorisé à l’afficher.', 'simulateur-parquet' ); ?></p></div>
			<?php elseif ( false === $report['allowed'] ) : ?>
				<div class="notice notice-warning inline"><p><?php echo esc_html( sprintf( /* translators: %s: origin */ __( 'Le simulateur répond, mais ce site (%s) n’est pas dans sa liste PPAI_EMBED_ORIGINS : le navigateur refusera de l’afficher.', 'simulateur-parquet' ), $site ) ); ?></p></div>
			<?php else : ?>
				<div class="notice notice-warning inline"><p><?php esc_html_e( 'Le simulateur répond, mais sa version ne permet pas de vérifier la liste des sites autorisés.', 'simulateur-parquet' ); ?></p></div>
			<?php endif; ?>
		<?php endif; ?>
	</div>
	<?php
}
