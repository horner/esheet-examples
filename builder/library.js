// Vite emits URL references so only the selected instrument is fetched.
const yamlFiles = import.meta.glob('../forms/phenx-*/form.yaml', {
  query: '?url&no-inline',
  import: 'default',
  eager: true,
});
const forms = new Map(
  Object.entries(yamlFiles).map(([path, href]) => [
    path.split('/')[2].slice('phenx-'.length),
    href,
  ])
);
const catalogs = import.meta.glob('../catalog/{phenx,build-status}.json', {
  import: 'default',
  eager: true,
});
const catalog = catalogs['../catalog/phenx.json'];
const statuses = catalogs['../catalog/build-status.json'] ?? {};
const byId = new Map(
  (catalog?.protocols ?? []).map((protocol) => [protocol.id, protocol])
);
for (const id of forms.keys()) {
  if (!byId.has(id))
    byId.set(id, {
      id,
      title: 'PhenX ' + id,
      url: 'https://www.phenxtoolkit.org/protocols/view/' + id,
    });
}

export const protocols = [...byId.values()]
  .map((protocol) => ({
    ...protocol,
    formUrl: forms.get(protocol.id),
    buildStatus: statuses[protocol.id],
  }))
  .sort((a, b) => a.title.localeCompare(b.title) || a.id.localeCompare(b.id));

export const attribution = catalog?.attribution;
export const catalogLicense = catalog?.license;
export const readyCount = forms.size;
export const defaultId = forms.has('770101')
  ? '770101'
  : protocols.find((p) => p.formUrl)?.id ?? protocols[0]?.id;

export function matchingProtocols(query, onlyForms) {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return protocols.filter((protocol) => {
    if (onlyForms && !protocol.formUrl) return false;
    const text = [
      protocol.title,
      protocol.listedUnder?.name,
      protocol.sourceName,
      protocol.id,
      'PX' + protocol.id,
      'phenx-' + protocol.id,
      'PX' + protocol.id.replace(/^0+/, ''),
      ...(protocol.loinc ?? []),
      ...(protocol.hpo ?? []),
    ]
      .join(' ')
      .toLowerCase();
    return terms.every((term) => text.includes(term));
  });
}
