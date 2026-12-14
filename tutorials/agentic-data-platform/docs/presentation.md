# Presentation: Building an agentic data platform

**Slides:** https://claude.ai/artifact/EANSii8D5RPjvgZNQAqvvU (private to the owner until shared; exports to PowerPoint or PDF from the deck's Export menu)

Source for the deck is in [`presentation/`](presentation/): `deck.json` (order and sections), `deck.css` (shared styles) and one HTML file per slide.

About 20 minutes; 15 slides. The talk track below comes from each slide's speaker notes.

## 1. Building an agentic data platform

This deck introduces the agentic data platform tutorial: what we are building, why it is split into three planes, how agents use it, and how to stand it up with Terraform and Docker.

## 2. Agents can run SQL. They can’t tell which table to trust.

The pitch in one line: execution is cheap, context is not. This platform keeps context (meaning, freshness, lineage) in a control plane that agents query before they touch the data plane.

## 3. Three planes, kept apart

Read top to bottom. Agents never go straight to the data plane: they ask the control plane first. Prefect is the glue that makes every action repeatable and observable. Reports are first-class catalog assets, not loose files.

## 4. Each tool has one job

Keep this slide short in the talk. The point is the separation: if you swap Prefect for Dagster, or DuckDB for another engine, the other planes don’t change.

## 5. Five flows connect the planes

Every flow either reads from or writes to the control plane. That is what keeps the catalog true: nothing reaches the data plane, or comes out of it, without leaving a trace in OpenMetadata.

## 6. Reason first, then act

This is the “choose your own adventure” pattern from the spec. Different questions take different paths through the same four steps, but step 2 is never skipped.

## 7. Owner + passing tests + glossary link = trusted.

OpenMetadata has no built-in “trusted” state, so the tutorial implements the spec’s governance rule as one small function. The same check gates report flows and agent tools, so humans and agents follow one rule.

## 8. What held up, and what we changed

Checked against OpenMetadata 2.1 and DuckDB documentation in December 2026. Also: OpenMetadata has no “HTML report” entity, so reports are modelled as Dashboards under a custom service, pending confirmation.

## 9. Two ways to stand it up

The two Terraform stacks are separate on purpose: path A never needs AWS credentials. Destroy the VM between sessions to keep path B cheap.

## 10. Two modules, two stacks

The cloud-init template embeds the same Prefect compose file used on the laptop, and downloads OpenMetadata’s official compose file at the pinned release, so the two paths can’t drift. The Astra stack has not been applied yet: the provider registry was unreachable from the build sandbox.

## 11. Least privilege at every layer

Two things to call out to the audience: change the OpenMetadata admin password on first login, and move Terraform state to an encrypted S3 backend before sharing the environment.

## 12. From zero to running in five commands

Live demo option: run these ahead of time and show the health check output, then open OpenMetadata and Prefect side by side. The Astra database takes three to eight minutes to start the first time.

## 13. Five parts, thirteen chapters

Each chapter ends with a checkpoint the reader can run, for example: a failing quality test flips an asset to untrusted and the report flow refuses to run on it.

## 14. What we still need to decide

The full list of eleven questions is in docs/CLARIFICATIONS.md. The infrastructure is built on the working defaults; chapters will wait for these answers.

## 15. Context first. Then action. Every time.

Close by pointing people to the three documents in the repository folder tutorials/agentic-data-platform.
