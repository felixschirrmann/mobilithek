<script>
	import '@evidence-dev/tailwind/fonts.css';
	import '../app.css';
	import { EvidenceDefaultLayout } from '@evidence-dev/core-components';
	import { showQueries } from '@evidence-dev/component-utilities/stores';
	export let data;
	// SQL-Blöcke auch im Entwicklungsmodus ausblenden (dort sonst standardmäßig sichtbar)
	showQueries.set(false);
</script>

<!-- Dashboard-Ansicht: ohne Menü, Inhaltsverzeichnis, Brotkrumen und SQL-Blöcke, volle Breite -->
<EvidenceDefaultLayout
	{data}
	title="Mobilithek Ladeinfrastruktur"
	hideSidebar
	hideTOC
	hideBreadcrumbs
	fullWidth
	neverShowQueries
	builtWithEvidence={false}
>
	<slot slot="content" />
</EvidenceDefaultLayout>
