# Presentation: Building an open ecommerce data platform

**Slides:** https://claude.ai/artifact/EANSii8D5RPjvgZNQAqvvU (private to the owner until shared; exports to PowerPoint or PDF from the deck's Export menu)

Source for the deck is in [`presentation/`](presentation/): `deck.json` (order and sections), `deck.css` (shared styles) and one HTML file per slide.

About 30 minutes; 20 slides. Every number comes from the ecommerce demo ([ECOMMERCE_DEMO.md](ECOMMERCE_DEMO.md)) and the semantic-graph benchmarks ([bench/README.md](../bench/README.md)). The talk track below comes from each slide's speaker notes.

## 1. Building an open ecommerce data platform

This deck walks through the ecommerce demo in the agentic data platform tutorial. It is built on two open datasets, runs end to end in about 12 seconds once the data is downloaded, and every number on these slides comes from that run.

## 2. “What was net revenue last year?” has three wrong answers.

All three traps are real and come from the UCI Online Retail II file. An agent with only SQL access would add up the whole table and answer confidently. The platform's job is to make the right definition and its health visible first.

## 3. Two real sources, both openly licensed

Why these two: Online Retail II is the standard open transactional dataset, with real mess in it. Open Food Facts gives a product catalog with rich attributes for search. The ODbL is share-alike, so derived databases you publish must stay under the ODbL. The data itself is never committed to git.

## 4. Three planes, mapped to ecommerce

Same three planes as the base tutorial, now with concrete contents. The catalog is not hand-written: it is generated from the model definitions, so it cannot drift from what actually runs.

## 5. Four layers, eleven models, three reports

Dependencies are parsed from each model's SQL and sorted topologically, so table lineage is exact. Owners, domain, glossary terms, column descriptions and tests sit next to the SQL in one place: models.py. The catalog manifest, OpenMetadata requests and semantic graph are all generated from it.

## 6. Every problem has a named, tested fix

These came from profiling the real file, not from a textbook. The last row is deliberate: we leave one real defect in so the audience can watch the trust gate react to it, and then fix it as an exercise.

## 7. 31 tests run on every build

Tests are declared next to each model and map one to one to OpenMetadata test definitions: columnValuesToBeNotNull, columnValuesToBeUnique, columnValuesToBeInSet, tableRowCountToBeBetween and tableCustomSQLQuery.

## 8. Owner + glossary term + passing tests, all the way upstream.

OpenMetadata has no built-in trusted state, so the platform implements the rule as one function. The upstream part matters: a clean-looking mart is not trusted if a staging table under it is failing.

## 9. One failing test blocks one report, not the platform

This is the slide to demo live. Open the reports index: two reports render, one shows a blocked page that names stg.products. Then ask the graph why, on the next slide.

## 10. Five tools an agent can call

Assets, columns, glossary terms, owners, domains and tests become nodes; lineage, ownership and term links become edges. The same five tools work offline in a few milliseconds, so an agent can check trust before every query.

## 11. Asked for 2×. The real bottleneck was the design.

Be clear with the audience: the baseline is the first version of this code, written earlier in the same project, not someone else's product. All 24 graph tests pass on both versions, and a fingerprint of every answer is compared between them. That check caught a real bug: neighbour lists had no ORDER BY.

## 12. What we measured and did not ship

Treat 2x as a hypothesis, not a target. Several plausible ideas did nothing, and one gave wrong answers. Benchmarks and hypothesis probes are in bench/ with raw JSON results, so anyone can rerun them.

## 13. Publish metadata, load trusted data, schedule it

Every step is also a CLI command: fetch, build, graph, report, publish-openmetadata, load-astra, search. Publishing and loading both support a dry run that prints exactly what would be sent.

## 14. One script, three modes

The script creates a virtual environment, installs the demo extras and runs the five demo steps. For the live mode, stand up OpenMetadata and Astra first with docs/SETUP.md.

## 15. Fix it, and watch the gate open

Checked against the real data. The product performance report renders after the fix. The point for the audience: the fix is a change of meaning, a new line type, not deleting rows to make a test pass.

## 16. Two ways to stand it up

The two Terraform stacks are separate on purpose: path A never needs AWS credentials. Destroy the VM between sessions to keep path B cheap.

## 17. Least privilege at every layer

Two things to call out to the audience: change the OpenMetadata admin password on first login, and move Terraform state to an encrypted S3 backend before sharing the environment.

## 18. What has run, and what has not

Say this out loud. The last two need live servers that were not available while building the demo. The request bodies are checked against the OpenMetadata 2.1.1 schemas, but the first live run may still turn up differences.

## 19. What we still need to decide

The full list of open questions is in docs/CLARIFICATIONS.md. The infrastructure is built on the working defaults; chapters will wait for these answers.

## 20. Define it. Test it. Trust it. Then let agents use it.

Everything is in the repository folder tutorials/agentic-data-platform. Start with the sample mode, then switch to real data.
