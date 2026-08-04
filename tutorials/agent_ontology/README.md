# OntoGuard

OntoGuard is a deterministic neurosymbolic guardrail demo: an LLM proposes an action, a Pydantic Door validates its structure, and an OWL/SHACL Ledger validates it against the world before it becomes eligible for execution.

The canonical project is in [`ontoguard/`](ontoguard/). Start with [`ontoguard/README.md`](ontoguard/README.md).

```bash
cd ontoguard
./install.sh --core
pytest -q
```

Fixture mode requires no API key or network. The demo marks accepted proposals as `committed`; it does not connect to a production side-effect executor.
