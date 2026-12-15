"""The platform's ontology: what the ecommerce data means, as OWL + SKOS + SHACL.

    ecommerce.ttl   classes, properties, the business glossary, schema.org alignment
    shapes.ttl      constraints on instances, compiled to SQL tests (compile.py)

Models bind their tables to it (binding.py); lint.py keeps bindings, tags and the ontology in
agreement; export.py materialises the warehouse as a knowledge graph; shacl.py validates one.
"""

from .binding import Binding, Link
from .vocab import CATALOG, DATA, ECO, SCHEMA, Ontology, load

__all__ = ["CATALOG", "DATA", "ECO", "SCHEMA", "Binding", "Link", "Ontology", "load"]
