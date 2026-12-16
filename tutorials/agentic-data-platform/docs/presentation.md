# Presentation: Building an open ecommerce data platform

**Slides:** https://claude.ai/artifact/EANSii8D5RPjvgZNQAqvvU (private to the owner until shared; exports to PowerPoint or PDF from the deck's Export menu)

Source for the deck is in [`presentation/`](presentation/): `deck.json` (order and sections), `deck.css` (shared styles) and one HTML file per slide.

About 36 minutes; 24 slides. Every number comes from the ecommerce demo ([ECOMMERCE_DEMO.md](ECOMMERCE_DEMO.md)), the merchant shop ([MERCHANT_SHOP.md](MERCHANT_SHOP.md)), the ontology ([ONTOLOGY.md](ONTOLOGY.md)) and the semantic-graph benchmarks ([bench/README.md](../bench/README.md)). The talk track below comes from each slide's speaker notes.

## 1. Building an open ecommerce data platform

This deck walks through the ecommerce demo in the agentic data platform tutorial. It is built on two open datasets, runs end to end in about 12 seconds once the data is downloaded, and every number on these slides comes from that run.

## 2. “What was net revenue last year?” has three wrong answers.

All three traps are real and come from the UCI Online Retail II file. An agent with only SQL access would add up the whole table and answer confidently. The platform's job is to make the right definition and its health visible first.

## 3. Two real sources, both openly licensed

Why these two: Online Retail II is the standard open transactional dataset, with real mess in it. Open Food Facts gives a product catalog with rich attributes for search. The ODbL is share-alike, so derived databases you publish must stay under the ODbL. The data itself is never committed to git.

## 4. Three planes, mapped to ecommerce

Same three planes as the base tutorial, now with concrete contents. The catalog is not hand-written: it is generated from the model definitions, so it cannot drift from what actually runs.

## 5. Four layers, fifteen models, three reports

Dependencies are parsed from each model's SQL and sorted topologically, so table lineage is exact. Owners, domain, glossary terms, column descriptions and tests sit next to the SQL in one place: models.py. The catalog manifest, OpenMetadata requests and semantic graph are all generated from it. Each model also says what it is in the ontology: a binding for tables of things, about for aggregates.

## 6. One file says what the data is. The rest is derived.

The ontology is src/adp/ontology/ecommerce.ttl: OWL classes and properties, a SKOS glossary, aligned to schema.org. Each model declares a binding: what one of its rows is, and which column holds which property. Before this, meaning lived in glossary tags that nothing checked. Now the glossary, 28 of the 67 tests, the lint, an agent tool, the knowledge graph and the shop's product markup all come from the same file.

## 7. A rule written once, compiled to SQL

SHACL is the W3C language for "what valid data looks like". The compiler turns each rule into the platform's ordinary test kinds where it can (not_null, accepted_values), so OpenMetadata shows them as usual, and into a query for the rest. A rule for some rows only, like sale lines but not cancellations, uses the binding's row types. A SHACL engine, pyshacl, is the reference: on the same data, the shapes it reports must be the ones whose SQL tests fail.

## 8. Every problem has a named, tested fix

These came from profiling the real file, not from a textbook. The last row is deliberate: we leave one real defect in so the audience can watch the trust gate react to it, and then fix it as an exercise.

## 9. Saying what a row is found what the tests missed

The first came from writing the sale line shape: "quantity greater than zero" looked obvious and the real data disagreed. The second came from comparing the compiled SQL with a SHACL engine on the sample. We kept stg.order_lines unchanged, so the trust-gate demo still has its failing test.

## 10. 67 tests run on every build

Tests are declared next to each model and map one to one to OpenMetadata test definitions: columnValuesToBeNotNull, columnValuesToBeUnique, columnValuesToBeInSet, tableRowCountToBeBetween and tableCustomSQLQuery. 39 are written by hand; 28 are compiled from the ontology's SHACL shapes (the shapes slide).

## 11. Owner + glossary term + passing tests, all the way upstream.

OpenMetadata has no built-in trusted state, so the platform implements the rule as one function. The upstream part matters: a clean-looking mart is not trusted if a staging table under it is failing.

## 12. One failing test blocks one report, not the platform

This is the slide to demo live. Open the reports index: two reports render, one shows a blocked page that names stg.products. Then ask the graph why, on the next slide.

## 13. Six tools an agent can call

Assets, columns, glossary terms, owners, domains, tests and ontology concepts become nodes; lineage, ownership, term links and bindings become edges. find_by_concept knows that a list price is a price, which a tag search cannot. The same six tools work offline in a few milliseconds, so an agent can check trust before every query.

## 14. Asked for 2×. The real bottleneck was the design.

Be clear with the audience: the baseline is the first version of this code, written earlier in the same project, not someone else's product. All 24 graph tests pass on both versions, and a fingerprint of every answer is compared between them. That check caught a real bug: neighbour lists had no ORDER BY.

## 15. What we measured and did not ship

Treat 2x as a hypothesis, not a target. Several plausible ideas did nothing, and one gave wrong answers. Benchmarks and hypothesis probes are in bench/ with raw JSON results, so anyone can rerun them.

## 16. Publish metadata, load trusted data, schedule it

Every step is also a CLI command: fetch, build, graph, report, publish-openmetadata, load-astra, search. Publishing and loading both support a dry run that prints exactly what would be sent.

## 17. AI agents buy only what the platform trusts

The shop speaks the Universal Commerce Protocol, release 2026-04-08, over MCP and REST, so any MCP client, Claude Code included, can shop in it. Before every search and checkout it asks the control plane whether mart.shop_catalog is trusted, by the same rule the reports use; if not, searches return nothing and checkouts are refused with a message naming the failing table. On its first run against the real data it refused to open: one product sold at £0.001, which rounds to 0p. Agent orders flow back into the warehouse on the next build. Honest status: live agent runs on the sample and real data, and every response is validated against the UCP schemas; UCP's official conformance suite has not been run, and there is no request signing or agent authentication yet. Details in docs/MERCHANT_SHOP.md.

## 18. One script, three modes

The script creates a virtual environment, installs the demo extras and runs the five demo steps. For the live mode, stand up OpenMetadata and Astra first with docs/SETUP.md.

## 19. Fix it, and watch the gate open

Checked against the real data. The product performance report renders after the fix. The point for the audience: the fix is a change of meaning, a new line type, not deleting rows to make a test pass. The ontology adds a finer answer: most of these lines are stock write-offs, see the write-off slide.

## 20. Two ways to stand it up

The two Terraform stacks are separate on purpose: path A never needs AWS credentials. Destroy the VM between sessions to keep path B cheap.

## 21. Least privilege at every layer

Two things to call out to the audience: change the OpenMetadata admin password on first login, and move Terraform state to an encrypted S3 backend before sharing the environment.

## 22. What has run, and what has not

Say this out loud. The last two need live servers that were not available while building the demo. The ontology's SQL-versus-SHACL comparison ran on the sample (with planted errors); on the real data we ran the export, 10.8 million triples, but not SHACL, which is too big for an in-memory engine. The request bodies are checked against the OpenMetadata 2.1.1 schemas, but the first live run may still turn up differences.

## 23. What we still need to decide

The full list of open questions is in docs/CLARIFICATIONS.md. The infrastructure is built on the working defaults; chapters will wait for these answers.

## 24. Define it. Test it. Trust it. Then let agents use it.

Everything is in the repository folder tutorials/agentic-data-platform. Start with the sample mode, then switch to real data.
