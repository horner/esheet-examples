import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { EsheetBuilder, useUI } from '@esheet/builder';
import { formDefinitionSchema } from '@esheet/core';
import { load } from 'js-yaml';
import {
  protocols,
  defaultId,
  matchingProtocols,
  attribution,
  catalogLicense,
  readyCount,
} from './library.js';
import '@mieweb/ui/brands/bluehive.css';
import '@mieweb/ui/styles.css';
import './gallery.css';

const pageSize = 30;
const fromLocation = () =>
  new URLSearchParams(location.search).get('protocol') ?? defaultId;

function Library({ selectedId, openProtocol }) {
  const [query, setQuery] = useState('');
  const [onlyForms, setOnlyForms] = useState(true);
  const [count, setCount] = useState(pageSize);
  const matches = useMemo(
    () => matchingProtocols(query, onlyForms),
    [query, onlyForms]
  );
  function changeMode(next) {
    setOnlyForms(next);
    setCount(pageSize);
  }
  return (
    <>
      <h2>Protocol library</h2>
      <label className="search-label" htmlFor="filter">
        Search by title, topic or ID
      </label>
      <input
        id="filter"
        type="search"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setCount(pageSize);
        }}
      />
      <div
        className="library-modes"
        role="group"
        aria-label="Protocols to show"
      >
        <button
          type="button"
          aria-pressed={onlyForms}
          onClick={() => changeMode(true)}
        >
          Ready forms ({readyCount})
        </button>
        <button
          type="button"
          aria-pressed={!onlyForms}
          onClick={() => changeMode(false)}
        >
          All protocols ({protocols.length})
        </button>
      </div>
      <p className="result-count" role="status">
        {matches.length
          ? `${Math.min(count, matches.length)} of ${matches.length} results`
          : 'No matching protocols'}
      </p>
      <ul className="results">
        {matches.slice(0, count).map((entry) => (
          <li key={entry.id}>
            <button
              type="button"
              aria-current={selectedId === entry.id ? 'true' : undefined}
              onClick={() => openProtocol(entry.id)}
            >
              <strong>{entry.title}</strong>
              <span>
                PX{entry.id}
                {entry.listedUnder?.name && ' · ' + entry.listedUnder.name}
                {!onlyForms && entry.formUrl && ' · Ready to edit'}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {count < matches.length && (
        <button
          className="more"
          type="button"
          onClick={() => setCount(count + pageSize)}
        >
          Show more results
        </button>
      )}
    </>
  );
}

function LinkPreviewMode() {
  const ui = useUI();
  useEffect(() => {
    if (new URLSearchParams(location.search).get('view') === 'preview') {
      ui.getState().setMode('preview');
    }
    return ui.subscribe((next, previous) => {
      if (next.mode === previous.mode) return;
      const url = new URL(window.location.href);
      if (next.mode === 'preview') url.searchParams.set('view', 'preview');
      else url.searchParams.delete('view');
      window.history.replaceState(null, '', url);
    });
  }, [ui]);
  return null;
}

function SourceDetails({ phenx }) {
  if (!phenx) return null;
  const terminology = [
    ...(phenx.loinc ?? []).map((id) => ({
      label: 'LOINC ' + id,
      href: 'https://loinc.org/' + encodeURIComponent(id),
    })),
    ...(phenx.hpo ?? []).map((id) => ({
      label: id,
      href:
        'https://www.ebi.ac.uk/ols4/ontologies/hp/classes/' +
        encodeURIComponent(
          'http://purl.obolibrary.org/obo/' + id.replace(':', '_')
        ),
    })),
  ];
  return (
    <details className="source-details">
      <summary>Source and reuse terms</summary>
      <dl>
        {phenx.originalSource && (
          <>
            <dt>Original instrument</dt>
            <dd>
              {phenx.originalSource}{' '}
              {phenx.originalQuestionnaireUrl && (
                <a
                  href={phenx.originalQuestionnaireUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  View original source ↗
                </a>
              )}
            </dd>
          </>
        )}
        {phenx.originalRights && (
          <>
            <dt>Reuse terms</dt>
            <dd>
              {phenx.originalRights}{' '}
              {phenx.originalRightsUrl && (
                <a
                  href={phenx.originalRightsUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  Read the rights evidence ↗
                </a>
              )}
            </dd>
          </>
        )}
        {phenx.adaptations?.length > 0 && (
          <>
            <dt>Changes in this edition</dt>
            <dd>
              <ul>
                {phenx.adaptations.map((change) => (
                  <li key={change}>{change}</li>
                ))}
              </ul>
            </dd>
          </>
        )}
        {terminology.length > 0 && (
          <>
            <dt>Protocol terminology</dt>
            <dd className="term-links">
              {terminology.map(({ label, href }) => (
                <a key={label} href={href} target="_blank" rel="noreferrer">
                  {label}
                </a>
              ))}
            </dd>
          </>
        )}
      </dl>
    </details>
  );
}

function ProtocolEditor({ protocol, drafts }) {
  const [definition, setDefinition] = useState(() =>
    drafts.current.get(protocol.id)
  );
  const [error, setError] = useState('');
  useEffect(() => {
    if (!protocol.formUrl || drafts.current.has(protocol.id)) return;
    const abort = new AbortController();
    async function read() {
      const response = await fetch(protocol.formUrl, { signal: abort.signal });
      if (!response.ok) throw new Error('Form file could not be loaded.');
      const result = formDefinitionSchema.safeParse(
        load(await response.text())
      );
      if (!result.success || result.data.id !== 'phenx-' + protocol.id)
        throw new Error('Form file has an unexpected definition.');
      if (!abort.signal.aborted) setDefinition(result.data);
    }
    read().catch((cause) => {
      if (!abort.signal.aborted) setError(cause.message);
    });
    return () => abort.abort();
  }, [protocol, drafts]);
  if (!protocol.formUrl) {
    const reasons = [];
    const rights = protocol.redistribution?.status;
    const evidence = protocol.redistribution?.evidence;
    const evidenceUrl = evidence?.url ?? protocol.redistribution?.evidenceUrl;
    if (rights === 'restricted')
      reasons.push(
        'Check the original instrument’s terms before publishing a copy.'
      );
    if (rights === 'unreviewed')
      reasons.push(
        'Permission to redistribute the instrument has not been established.'
      );
    if (!protocol.redcapUrl)
      reasons.push('The catalog lists no REDCap instrument download.');
    if (protocol.buildStatus?.reason) reasons.push(protocol.buildStatus.reason);
    if (reasons.length === 0)
      reasons.push(
        'A local eSheet form has not been published for this reviewed source.'
      );
    return (
      <section className="record-note">
        <h2>Available from the Toolkit</h2>
        {protocol.sourceName && (
          <p>
            <strong>Source instrument</strong> / {protocol.sourceName}
          </p>
        )}
        {reasons.map((reason) => (
          <p key={reason}>{reason}</p>
        ))}
        {evidence?.basis && <p>{evidence.basis}</p>}
        {evidenceUrl && (
          <p>
            <a href={evidenceUrl} target="_blank" rel="noreferrer">
              Review the rights evidence ↗
            </a>
          </p>
        )}
        <a href={protocol.url} target="_blank" rel="noreferrer">
          Read the official protocol and availability details ↗
        </a>
      </section>
    );
  }
  if (error)
    return (
      <p role="alert" className="record-note">
        {error}
      </p>
    );
  if (!definition)
    return (
      <p role="status" className="record-note">
        Opening form…
      </p>
    );
  const phenx = definition._sourceData?.phenx;
  return (
    <>
      {phenx?.usageNote && (
        <section className="usage-note" aria-label="Instrument guidance">
          <h2>Using this instrument</h2>
          <p>{phenx.usageNote}</p>
          {phenx.usageNoteUrl && (
            <a href={phenx.usageNoteUrl} target="_blank" rel="noreferrer">
              Read the source guidance ↗
            </a>
          )}
        </section>
      )}
      <SourceDetails phenx={phenx} />
      <div className="builder-frame">
        <EsheetBuilder
          definition={definition}
          onChange={(latest) => drafts.current.set(protocol.id, latest)}
        >
          <LinkPreviewMode />
        </EsheetBuilder>
      </div>
    </>
  );
}

function App() {
  const [id, setId] = useState(fromLocation);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const drafts = useRef(new Map());
  const title = useRef(null);
  const active = protocols.find((protocol) => protocol.id === id);
  useEffect(() => {
    const navigate = () => {
      setId(fromLocation());
      setLibraryOpen(false);
    };
    window.addEventListener('popstate', navigate);
    return () => window.removeEventListener('popstate', navigate);
  }, []);
  function openProtocol(next) {
    if (next !== id) {
      const url = new URL(window.location.href);
      url.searchParams.set('protocol', next);
      window.history.pushState(null, '', url);
      setId(next);
    }
    setLibraryOpen(false);
    requestAnimationFrame(() => title.current?.focus());
  }
  return (
    <>
      <a className="skip" href="#workspace">
        Skip to selected protocol
      </a>
      <header className="app-bar">
        <span className="brand">eSheet</span>
        <span className="divider" />
        <span>PhenX forms</span>
        <button
          type="button"
          className="mobile-library"
          aria-expanded={libraryOpen}
          aria-controls="library"
          onClick={() => setLibraryOpen(!libraryOpen)}
        >
          {libraryOpen ? 'Close library' : 'Browse protocols'}
        </button>
      </header>
      <div className="layout">
        <aside
          id="library"
          className={'library' + (libraryOpen ? ' open' : '')}
        >
          <Library selectedId={id} openProtocol={openProtocol} />
        </aside>
        <main id="workspace" className="workspace">
          {active ? (
            <>
              <div className="feature-heading">
                <div className="heading-copy">
                  <div className="protocol-meta">
                    PX{active.id}
                    {active.listedUnder?.name &&
                      ' / ' + active.listedUnder.name}
                  </div>
                  <h1 ref={title} tabIndex={-1}>
                    {active.title}
                  </h1>
                </div>
                <div className="resources">
                  {active.formUrl && (
                    <a href={active.url} target="_blank" rel="noreferrer">
                      PhenX source ↗
                    </a>
                  )}
                  {active.formUrl && (
                    <a
                      href={active.formUrl}
                      download={'phenx-' + active.id + '.esheet.yaml'}
                    >
                      Download source YAML
                    </a>
                  )}
                </div>
              </div>
              {active.formUrl && (
                <p className="edit-help">
                  Use Preview to try the form. Use Export to keep an edited
                  copy.
                </p>
              )}
              <ProtocolEditor key={id} protocol={active} drafts={drafts} />
              {attribution && (
                <footer className="catalog-notice">
                  <p>{attribution}</p>
                  {catalogLicense && (
                    <a href={catalogLicense}>
                      Toolkit database license (CC BY 4.0)
                    </a>
                  )}
                </footer>
              )}
            </>
          ) : (
            <div className="record-note">
              <h1 ref={title} tabIndex={-1}>
                Protocol unavailable
              </h1>
              <p>Select a protocol from the library.</p>
              {defaultId && (
                <button onClick={() => openProtocol(defaultId)}>
                  Open a ready form
                </button>
              )}
            </div>
          )}
        </main>
      </div>
    </>
  );
}
createRoot(document.getElementById('root')).render(<App />);
