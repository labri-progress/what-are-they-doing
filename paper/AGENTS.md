Before writing or revising, read the global writing taste and `taste.md` (`taste show` prints both); add a rule to `taste.md` whenever the author corrects a draft or edits it themselves (`taste add`, `taste author-edits`).

## Figures: vector fonts (open task)

Five figures embed bitmap Type 3 fonts (DejaVuSans from matplotlib), blurry when zoomed: `figures/temporal-spatial/weekday-profile.pdf`, `figures/temporal-spatial/hourly-local.pdf`, `figures/commit-characteristics/churn-scattering-evolution.pdf`, `figures/commit-characteristics/commit-categories.pdf`, `figures/growth_accounting.pdf`. They were uploaded to arXiv as is (v1). To fix:
1. In the data repo (labri-progress/what-are-they-doing, `script/`: `plot-temporal-spatial-shape.py`, `plot-hourly-local.py`, `rq5_pipeline.py`; the generator of the two commit-characteristics figures is listed in `replication-package/MANIFEST.md`), set `matplotlib.rcParams["pdf.fonttype"] = 42` before plotting and regenerate the five PDFs, data and layout unchanged.
2. Copy them here and check: `for f in $(find figures -name '*.pdf'); do pdffonts $f | grep -q 'Type 3' && echo $f; done` prints nothing.
3. Remove the `\todo{Vector fonts: ...}` in `paper.tex` and this section.
