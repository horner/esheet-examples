# PhenX directory

[Browse the directory](phenx.json) or build it from the metadata snapshot in [sources](sources/). Each record represents one protocol on the official **See All** listing. Search by the six-digit PhenX ID or title. Follow `formPath` from the repository root to open a published native eSheet form. A null path means this repository has no published form for that protocol.

| Field | Interpretation |
| --- | --- |
| `url` | Official PhenX protocol page with its sources, instructions and terms. |
| `listedUnder` | The single domain, collection, or subcollection linked on the See All row. A protocol can belong to additional collections. |
| `sourceName` | Source name printed beneath the title on that listing, or null when absent. |
| `availability` | PhenX's **Available** or **Limited Availability** browse filter, stored as `available` or `limited`. |
| `redcapUrl` | Published instrument link from the REDCap index, or null if no link appears. A listed instrument may still have conditions or contain unsupported features. |
| `redistribution.status` | `reviewed` links the evidence for reusing the source questionnaire. `restricted` flags limited availability at PhenX or specific terms such as noncommercial use or limits on distributing adaptations. Follow the evidence for the actual terms. `unreviewed` means the source rights still need review. |
| `formPath` | Relative path to a generated and attributed eSheet definition, or null. |
| `loinc`, `hpo` | Protocol-level code references from the published form’s source manifest, when supplied. HPO references identify topics covered by the questionnaire. |

The catalog's rights review concerns original English questionnaire material. Images, translations, external scoring software and additional third-party materials can have separate terms. The [rights review](rights.json) records the evidence. Each published form has its own source manifest and notice. The [conversion report](build-status.json) identifies reviewed sources with a known obstacle to publication.

PhenX working groups select existing protocols. Use the protocol’s Source section to identify the original questionnaire and check its publisher’s terms. [PhenX selection criteria](https://www.phenxtoolkit.org/about/criteria)

## Reproduce and update

From the repository root, run `python3 scripts/catalog.py --check`. This takes no network access or third-party package. Run `python3 scripts/catalog.py` after changing a rights entry or publishing a form. The build verifies the snapshot hashes, matches published forms to their source IDs and checks for rights evidence and notices. The offline check also verifies that each ID in the conversion report belongs to a listed protocol without a published form.

Run `python3 scripts/catalog.py --verify-upstream` to compare the current four official indexes to the pinned metadata. To import an upstream change, run `python3 scripts/catalog.py --refresh`, inspect the changes to the catalog and [release manifest](sources/release.json), and re-run the repository checks. Check changes in IDs, domain/collection links, availability and download links before committing. Review newly limited or removed records against published forms. Explicit source review must precede adding downloadable forms.

The release manifest records the Toolkit footer, source URLs and SHA-256 checksums of the normalized inputs. The two offline TSVs capture sorted listing rows (including the classification joined on protocol ID from PhenX's two availability filters) and the explicitly advertised REDCap links. Normalization drops page furniture and session-specific HTML. The generator rejects duplicate IDs, unexpected link formats, incomplete availability partitions and inconsistent source releases.

## Attribution

The Web-based PhenX Toolkit currently receives funding from the National Institutes of Health; official current and archived versions of the PhenX Toolkit are available at www.phenxtoolkit.org.

This catalog reorganizes PhenX metadata into TSV and JSON and adds eSheet availability and source-rights information. See the [official protocol directory](https://www.phenxtoolkit.org/protocols), [REDCap instrument index](https://www.phenxtoolkit.org/resources/redcap), [PhenX download notice](https://www.phenxtoolkit.org/resources/download), and [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
