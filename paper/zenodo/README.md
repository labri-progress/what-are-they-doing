# Zenodo deposits of the dataset

One Zenodo concept record, two versions, so each citing document gets its own DOI and both resolve to
the same dataset lineage:

1. `metadata-emse.json`: the version cited by the Empirical Software Engineering submission.
2. `metadata-arxiv.json`: a new version of the same record (Zenodo "New version"), cited by the arXiv
   preprint.

The paper prints the DOI through `\datasetURL` (top of `paper.tex`): set it to the EMSE version's DOI
for the submission build and to the arXiv version's DOI for the arXiv build.

## Before depositing

- Fill every `TODO` in both files: creators (name as `Family, Given`, affiliation, optional `orcid`)
  and, in `version`, the dataset commit the archive is built from.
- The dataset repository has no `LICENSE` file although its README says MIT
  (`replication-package/README.md`, "Known gaps"). `license: mit` here assumes that file is added.
- Build the archives from the manifest (`replication-package/MANIFEST.md`). Zenodo takes at most 100
  files per record, so upload archives, not the tree: the package without `data/commits/`
  (848 MB) and `data/commits/` as its own archive (3.8 GB, 146,587 files).

## Depositing (Zenodo REST API)

```bash
# the token (scope deposit:write) stays in the keyring: it reaches curl as a header on stdin,
# never in argv or the environment
z() { keyring get zenodo token | sed 's/^/Authorization: Bearer /' | curl -sS -H @- "$@"; }
# create the draft with its metadata
z -H 'Content-Type: application/json' -d @metadata-emse.json \
  https://zenodo.org/api/deposit/depositions > draft.json
BUCKET=$(jq -r .links.bucket draft.json)
# upload each archive to the draft's bucket
z --upload-file package.zip "$BUCKET/package.zip"
z --upload-file commits.tar.gz "$BUCKET/commits.tar.gz"
# check the draft in the web UI, then publish
z -X POST "$(jq -r .links.publish draft.json)"
```

For the arXiv version: `POST .../depositions/<emse id>/actions/newversion`, then `PUT` the new draft's
metadata from `metadata-arxiv.json`, replace the archives, and publish.
