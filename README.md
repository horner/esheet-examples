# PhenX examples for the eSheet builder

Browse the PhenX Toolkit catalog, open a prebuilt form in the eSheet builder, try its questions in Preview, or export an edited copy. This repository holds native eSheet YAML, the source instruments used to build it, and a dated catalog snapshot. The builder reads these files directly on your computer.

## Try a form online

Open an example below and choose **Download raw file** on GitHub. Open the [public eSheet demo](https://esheet.mieweb.org/demo/), choose **Form Builder**, and use **Import** to load the downloaded YAML. Select **Preview** to try the questions or **Build** to edit them.

| Example YAML | What to look for |
| --- | --- |
| [Oral Mucosal Lesions](forms/phenx-081001/form.yaml) | Answer Yes to the first question to see the follow-up. Change it to No to hide it. |
| [Food Insecurity](forms/phenx-270301/form.yaml) | Try the USDA six-item household interview. The meal-size question controls the frequency follow-up. |
| [Rheumatic Fever/Rheumatic Heart Disease](forms/phenx-041401/form.yaml) | Follow the medication history branch of this cardiovascular questionnaire. |
| [Coronavirus Anxiety Scale](forms/phenx-960401/form.yaml) | See how five matrix rows become individual frequency questions under their shared two-week prompt. |
| [Auditory Perception and Noise Exposure](forms/phenx-250201/form.yaml) | Explore a longer interview on hearing and environmental noise exposure. |

## Run the full gallery locally

Use Node.js 22.12 or later and the pnpm version pinned in `package.json`. Start the gallery from the repository root.

```sh
pnpm install --frozen-lockfile
pnpm builder
```

Open the local address printed by Vite. **Ready forms** lists examples you can edit. **All protocols** searches the full catalog by title, topic, source or PhenX ID. Reviewed forms can also be found by their published LOINC or HPO identifiers when available. A catalog entry without a local form links to the official protocol and explains its current status.

Use **Export** to save an edited copy before reloading the gallery.

## What the repository distributes

- [The catalog](catalog/phenx.json) records each protocol's six-digit ID, title, official URL, listed domain or collection, source name, Toolkit availability and listed REDCap download. A local form path means that its YAML is included. The release and input hashes are in the [snapshot manifest](catalog/sources/release.json).
- Each [form folder](forms/) includes its native YAML, pinned input, source citation and notice. Most use an official REDCap ZIP. Where the ZIP is empty, the reviewed [infertility interview](forms/phenx-100204/) and [contraception questionnaire](forms/phenx-100304/) use the official data dictionary CSV. Their manifests record how to regenerate these downloads and which questions accept multiple answers. Form metadata carries the PhenX ID, input hash, original rights, adaptations and terminology references available for that example. A field records its REDCap or data dictionary variable name and a published PhenX variable ID when identified. LOINC and HPO entries are identifiers as cross-referenced by PhenX. Clinical scoring and decision support are outside the scope of these examples.
- The Toolkit database and supporting documentation use CC BY 4.0. Original instrument owners can impose additional terms. Each published example has a source-specific notice. See the [Toolkit downloads and credit](https://www.phenxtoolkit.org/resources/download), [license](https://creativecommons.org/licenses/by/4.0/) and [instrument rights references](catalog/rights.json).
- The [conversion review list](catalog/build-status.json) describes specific upstream or mapping problems found during review. Other entries can await instrument rights review or lack an electronic source in the official ZIP index. A link to the original record remains available in every case.

> The Web-based PhenX Toolkit currently receives funding from the National Institutes of Health; official current and archived versions of the PhenX Toolkit are available at www.phenxtoolkit.org.

## Rebuild and check

Install [uv](https://docs.astral.sh/uv/) and Python 3.10 or later. With the dependencies installed and cached, you can rebuild and check the collection offline.

```sh
uv run --script scripts/build.py
python3 scripts/catalog.py
pnpm check
```

The generator checks each source package's SHA-256 and produces a deterministic YAML file. The tests check conversion behavior, load every form with the pinned eSheet core, and exercise editing, YAML export and reopen, and coded responses. To focus on one form, add `--only 081001` to the generator command.

## Add or refresh a protocol

1. Find the record under **All protocols**. Open the official protocol and read the original instrument's terms. Record the source, reuse terms, and required credits. Include any source-specific conditions with the published copy.
2. Download the official instrument. Inspect the original questions, options, variable IDs, skip patterns and supporting materials. Record the input with its hash in a new `forms/phenx-<id>/` folder. Use [the oral-health source manifest](forms/phenx-081001/source.json) and [its notice](forms/phenx-081001/NOTICE.md) as examples.
3. Build the form, then refresh the catalog and run the checks above. Open it in Preview, take both sides of a branch, and compare it with the original. Check any repeated prompts, units, refused and unknown codes. Record wording or layout changes in the notice and manifest. If the package relies on an attachment, roster or unsupported validation, record the specific issue in the conversion review list.
4. For an update, run `python3 scripts/catalog.py --verify-upstream` to compare the catalog sources, and `uv run --script scripts/build.py --verify-upstream --only 081001` to compare a pinned package. Use `python3 scripts/catalog.py --refresh` to update the normalized metadata, then review the diff. Review changed instruments and their terms before replacing pins. Link downstream users to the commit or tag they tested.
