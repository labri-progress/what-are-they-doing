# What the author's feedback teaches

Rules learned from the author's comments on drafts in this project. Read before writing or revising,
together with the global taste (`taste show` prints both). One rule per bullet, ending with the occasion
that taught it, in parentheses. Rules inferred from the author's own edits (not stated) start with
`Inferred:`. Add a rule in the same turn as the correction (`taste add`).

## Definitions and terms

## Structure
- Related Work goes after the Discussion, just before the Conclusion, so it can contrast prior work with our findings. (Q1.1)
- Each topic (e.g. project size and growth) is discussed at a single location; other sections point to it instead of restating it. (RQ5 corpus paragraph vs Code Growth results)
- Implications subsections: one idea per paragraph, each opened by a \textbf{...} header naming it. (Discussion, implications subsections)
- Inferred: Results subtopics of an RQ are \subsubsection, not \paragraph. (RQ5 results, author turned paragraphs into subsubsections)
- Inferred: Contributions are short and situate the study in time (agentic coding in early 2026) rather than listing every artifact. (contribution list, author edit)
- Every Results paragraph opens with a \textbf header; ./check-headers.py checks it. (RQ2 harness-rate paragraph, author todos, 2026-12-20 pass)
- Open with the positive, interesting finding; caveats such as noise come last or go to the threats. (RQ1 collapse paragraph, author todos, 2026-12-20 pass)
- Selection criteria, estimators and statistics go in the method sections, not in Results. (RQ4 quality trends, author todos, 2026-12-20 pass)

## Method
- Drop cliché SE metrics (e.g. cyclomatic complexity) that say nothing new about the studied phenomenon, even when they yield a result. (RQ5 quality metrics)

## Style
- State the measured value (median, min, max) instead of a rounded paraphrase such as 'about three months' or 'two-thousand-fold'. (RQ5 corpus paragraph, observation span)
- Inferred: Paragraph headers are the shortest noun phrase naming the topic ('Code quality', not 'Code quality measurements'). (RQ5 method, paragraph header renamed by author)
- End a non-significant result on a positive recommendation (what to watch), not on a 'remains a hypothesis, would need more data' disclaimer. (RQ5 duplication paragraph)
- Remove text that names no concrete metric or number, and any figure that only repeats a table. (RQ5 slope-distribution paragraph and figure)
- A growth figure always carries its time unit; prefer a rate (doubling every 33 days) over a bare ratio (x7.3). (RQ5 growth summary)
- Leave llmism's 'rather than', colon-clause and hedge-stacking flags as they are; fix only one-word swaps (in order to, genuine, robust). (push-to-arxiv llmism warnings, Q1.2)
- A \textbf header states new knowledge about the developers and their work in plain words, never the measurement ('Agents continue work while the developer sleeps', not 'Commits continue through a rest phase of about nine hours'). (RQ1 rhythm headers, author todos, 2026-12-20 pass)
- Prefer headers that contrast agentic work with pre-agent practice ('The cohort reaches more active repositories per week than pre-agent prolific developers'). (RQ1 dispersion header, author todos, 2026-12-20 pass)
- No footnotes naming scripts; the artifact URL is enough. (Data Collection footnotes, author todos, 2026-12-20 pass)

## Claims
- An RQ answer box (rqanswer) gives sharp measured claims, then ends with a clear implication for research or practice. (RQ answer boxes, Q2.2)
- Inferred: An answer box states the contrast with pre-agent practice in words rather than a raw percentage, and drops facts that do not carry the implication. (RQ1/RQ3 answer boxes, author edits)
- Never report two near-identical counts of the same set (146,940 and 146,587): keep one and explain the gap. (Data Collection, author todos, 2026-12-20 pass)
- A surprising result is followed by one or two sentences speculating on its cause, and a weak observation by what it enables. (RQ2 task-harness coupling, author todos, 2026-12-20 pass)

## Voice
