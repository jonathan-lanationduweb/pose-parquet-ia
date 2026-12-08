<?php
/** Suppression du plugin : on retire ses réglages, rien d'autre (aucune table, aucun fichier). */
defined( 'WP_UNINSTALL_PLUGIN' ) || exit;
delete_option( 'spq_settings' );
