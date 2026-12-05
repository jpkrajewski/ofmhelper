---
name: code-rules
description: The code rules of this repo, the owner's own words. Load BEFORE writing, changing, reviewing or debugging any Python file (src, tests, scripts, alembic, hooks); the skills guard refuses a Python edit until it is loaded. Patterns to use, what is banned (uppercase constants, dynamic unpacking, list comprehensions, abbreviated names, runtime registration, swallowed errors), services as classes with composition, ABC only, explicit over dynamic, validation at the schema.
---

Rules a check enforces are not repeated here: ruff ALL and mypy strict (pyproject.toml), semgrep (.semgrep.yml for the whole repo, .semgrep/new-code.yml for what a change adds), scripts/check_no_comments.py, scripts/check_no_getattr.py, scripts/check_slop.py and tests/unit/architecture/ run on every edit (guards), every commit (pre-commit) and in CI; the message of the check that blocks you says why, the typed-language standard and what to write instead. Never silence one.

Patterns to use: Composite, Dependency Injection, Facade.

Dynamic unpacking is banned. dict(value) is bad. Use explicit attribute access instead: x = value.x, z = value.z. Similarly, **dict(value) is an anti-pattern. Use {"x": value.x} so we can see exactly what is being passed.

Pydantic models that don't need imports from ofmhelpers belong in schemas.py. Models that import application code and transform data belong in models.py.

Services are classes, not standalone functions. Services group related functions and receive clients and repositories through composition.

Web routes must inject services through Depends, not standalone functions. This also enforces how services are created.

The core of this application is Storage and AI Creation. They must define their own services and functions.

UI is just as important as the backend. Deliver working UI, click through it, and discover bugs or missing functionality.

Do not repeat the same mistake twice.

Make small changes that complete the task. Delete code when possible. Every code change should make the code cleaner.

Unimportant logs must not be propagated to Logfire.

Write code that is understandable without comments or Markdown files. The codebase must be self-documenting through its code and tests.

Use ABC exclusively; never bypass, weaken, or circumvent contracts or strict typing to make code work—fix the underlying design instead.

Explicitd code instead of dyanmic

Maximum possible validation of data should be at schema fastapi level, for example list length, url parsing the shecma should take care of this,
and prepare a validated object for a service, so we dont depend on the fastapi contract

use TDD, becouse that forces you to first understand the problem, not just write a implementation and write passing tests

HTTP Response Parsing
ALWAYS parse HTTP JSON responses using Pydantic's Model.model_validate(response.json()).
NEVER manually extract, map, or coerce response dictionary fields.
Use Field(alias=...) or validation_alias for API field names.
Use populate_by_name=True when both Python field names and aliases should be accepted.
Use Pydantic validators for necessary type conversions.

No deleting on Storage, Phones or devices paths. only revisions and current state for exmaple "untracked", "unsued"

Concrete implementations should build towards abstraction

Good engineering isn't maximizing standard-library API usage. It's minimizing unnecessary complexity while meeting actual requirements.
