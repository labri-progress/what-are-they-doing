# Zenodo deposits of the dataset

One Zenodo concept record, two versions, so each citing document gets its own DOI and both resolve to
the same dataset lineage:

1. `metadata-emse.json`: the version cited by the Empirical Software Engineering submission.
2. `metadata-arxiv.json`: a new version of the same record (Zenodo "New version"), cited by the arXiv
   preprint.

The EMSE version is record 25485975, DOI `10.5281/zenodo.25485975`, published on 2026-12-21 from
dataset commit `fd2c423`; its concept DOI is `10.5281/zenodo.25485974`. Its build files stay in
`tiramisu:~/wat-zenodo-build` until the paper is accepted.

The paper prints the DOI through `\datasetURL` (top of `paper.tex`): set it to the EMSE version's DOI
for the submission build and to the arXiv version's DOI for the arXiv build.

## Before depositing

- Set `version` in both files to the dataset commit the archives are built from. The creators
  follow the author order of the email of 2026-12-17 ("paper what-are-they-doing").
- Build the archives with `build-archives.py COMMIT OUTDIR` (on a server: it clones the 1 GB
  repository). Zenodo takes at most 100 files per record, so it uploads archives, not the tree: the
  package without `data/commits/` (1,726 files) and `data/commits/` as its own archive (146,587
  files), both under one top directory so they extract into one tree. Its exclusions are section 5
  of the dataset's `replication-package/MANIFEST.md`, plus the paper's writing tooling;
  `--list-only` prints the counts without building.

## Depositing (Zenodo REST API)

```bash
# the token (scope deposit:write) stays in the keyring: it reaches curl as a header on stdin,
# never in argv or the environment
z() { keyring get login2 zenodo_access_token | sed 's/^/Authorization: Bearer /' | curl -sS -H @- "$@"; }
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

Before building the arXiv version's archives, add `CITATION.cff` to the dataset repository, citing
the arXiv preprint (the dataset's `replication-package/README.md` lists it as deferred to this step).
